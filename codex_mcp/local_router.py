"""Built-in local account-pool HTTP/SSE router for seamless mid-task account failover.

Decouples Pi Agent and Codex CLI processes from individual ChatGPT/OpenAI accounts:
- Clients speak HTTP/SSE to ``http://127.0.0.1:<port>/r/<route_token>/...``.
- The router injects real OAuth / API-key credentials, refreshes expired OAuth tokens
  atomically with restrictive permissions, preserves prompt cache via sticky account
  affinity, switches preemptively before hitting hard quota walls, buffers SSE streams
  pre-commit (past heartbeats and non-content lifecycle preambles) to fail over
  transparently on 429 / usage-limit / 401 / 5xx / 529 errors, and sanitizes
  account-bound payload fields when replaying across accounts.
"""

from __future__ import annotations

import base64
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
import gzip
import hashlib
import http.server
import io
import json
import logging
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import threading
import time
from typing import Any, Callable
import urllib.error
import urllib.parse
import urllib.request
import zlib

from .account_pool import (
    AccountPoolStore,
    QUOTA_PAUSE_REASONS,
    _read_auth_identity,
    atomic_write_secret_bytes,
    is_account_auto_eligible,
    is_usage_limit_error,
    parse_usage_limit_reset_hint,
)
from .pi_runtime import find_node_exe, inspect_codex_auth
from .prefs import effective_codex_guard_threshold
from .proc import run_noninteractive_bytes
from .progress import redact_sensitive_text

logger = logging.getLogger(__name__)

OPENAI_OAUTH_TOKEN_URL = "https://auth.openai.com/oauth/token"
OPENAI_OAUTH_CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"
DEFAULT_CHATGPT_BACKEND_BASE = "https://chatgpt.com/backend-api"
DEFAULT_OPENAI_API_BASE = "https://api.openai.com/v1"

_MAX_REQUEST_BODY_BYTES = 64 * 1024 * 1024
_MAX_DECOMPRESSED_BODY_BYTES = 64 * 1024 * 1024
_MAX_SSE_PRECOMMIT_BYTES = 256 * 1024
_MAX_SSE_PRECOMMIT_EVENTS = 8
_LOCAL_SOCKET_TIMEOUT_SEC = 60.0
_OAUTH_REFRESH_LEAD_SEC = 300.0
_ROUTE_PATH_RE = re.compile(r"^/r/([A-Za-z0-9_-]{8,128})(/.*)?$")
_HOP_BY_HOP_HEADERS = frozenset({
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
    "authorization",
    "chatgpt-account-id",
    "accept-encoding",
})
_ACCOUNT_SCOPED_ITEM_KEYS = frozenset({
    "internal_chat_message_metadata_passthrough",
})
_RETRYABLE_STATUS_CODES = frozenset({408, 429, 500, 502, 503, 504, 529})
_SSE_PRECOMMIT_PREAMBLE_TYPES = frozenset({
    "response.created",
    "response.in_progress",
    "response.queued",
    "ping",
    "keepalive",
})
_QUOTA_ERROR_RE = re.compile(
    r"usage[_\s-]*limit|rate[_\s-]*limit|quota[_\s-]*exceeded|insufficient[_\s-]*quota|"
    r"too many requests|out of budget|gousagelimiterr|freeusagelimiterr|"
    r"limit reached|try again at|available balance",
    re.I,
)
_OVERLOADED_ERROR_RE = re.compile(
    r"overloaded|service[_\s-]*unavailable|temporarily unavailable|server_error|bad gateway",
    re.I,
)
_AUTH_ERROR_RE = re.compile(
    r"unauthorized|invalid[_\s-]*token|token[_\s-]*expired|authentication|expired_token|invalid_api_key",
    re.I,
)


class PayloadTooLargeError(ValueError):
    """Raised when a raw or decompressed HTTP request body exceeds safety limits."""


class _CrossAccountSanitizeError(RuntimeError):
    """Raised when a payload cannot be decoded/sanitized before cross-account replay."""


class _StreamingDeflateReader:
    """Incremental streaming deflate reader supporting readline() without buffering whole SSE responses."""

    def __init__(self, upstream: Any, *, chunk_size: int = 4096) -> None:
        self._upstream = upstream
        self._chunk_size = chunk_size
        self._decompressor = zlib.decompressobj(zlib.MAX_WBITS | 32)
        self._raw_fallback: zlib._Decompress | None = None  # type: ignore[name-defined]
        self._raw_tried = False
        self._buf = bytearray()
        self._eof = False

    def _decompress_chunk(self, chunk: bytes) -> bytes:
        if self._raw_fallback is not None:
            return self._raw_fallback.decompress(chunk)
        try:
            return self._decompressor.decompress(chunk)
        except zlib.error:
            if not self._raw_tried:
                self._raw_tried = True
                self._raw_fallback = zlib.decompressobj(-zlib.MAX_WBITS)
                return self._raw_fallback.decompress(chunk)
            raise

    def readline(self) -> bytes:
        while True:
            nl = self._buf.find(b"\n")
            if nl >= 0:
                line = bytes(self._buf[: nl + 1])
                del self._buf[: nl + 1]
                return line
            if self._eof:
                if self._buf:
                    line = bytes(self._buf)
                    self._buf.clear()
                    return line
                return b""
            # Read incrementally (read1 when available so we don't block waiting to fill chunk_size).
            if hasattr(self._upstream, "read1"):
                raw = self._upstream.read1(self._chunk_size)
            else:
                raw = self._upstream.read(self._chunk_size)
            if not raw:
                self._eof = True
                d = self._raw_fallback or self._decompressor
                tail = d.flush()
                if tail:
                    self._buf.extend(tail)
                continue
            out = self._decompress_chunk(raw)
            if out:
                self._buf.extend(out)

    def close(self) -> None:
        pass


def make_virtual_router_jwt(account_id: str = "acct_agy_local_router") -> str:
    """Create a synthetic JWT matching ChatGPT OAuth claim structure for local client validation."""
    header = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}').decode("ascii").rstrip("=")
    payload_obj = {
        "email": "router@agy-codex-hub.local",
        "https://api.openai.com/auth": {
            "chatgpt_account_id": account_id,
            "chatgpt_plan_type": "plus",
        },
        "exp": int(time.time()) + 86400 * 365,
    }
    payload = base64.urlsafe_b64encode(
        json.dumps(payload_obj, separators=(",", ":")).encode("utf-8")
    ).decode("ascii").rstrip("=")
    return f"{header}.{payload}.router"


def _decompress_zstd(data: bytes, *, max_bytes: int = _MAX_DECOMPRESSED_BODY_BYTES) -> bytes:
    """Decompress zstd payloads with bounded output size and zero hard third-party dependencies."""
    if not data:
        return b""
    # 1. Python 3.14+ stdlib compression.zstd (strictly bounded streaming read)
    try:
        from compression import zstd as stdlib_zstd  # type: ignore[import-not-found]
        if hasattr(stdlib_zstd, "open"):
            with stdlib_zstd.open(io.BytesIO(data), "rb") as reader:
                out = reader.read(max_bytes + 1)
        elif hasattr(stdlib_zstd, "ZstdDecompressor"):
            out = stdlib_zstd.ZstdDecompressor().decompress(data, max_length=max_bytes + 1)
        else:
            out = stdlib_zstd.decompress(data)
        if len(out) > max_bytes:
            raise PayloadTooLargeError("Decompressed zstd body exceeds limit")
        return out
    except PayloadTooLargeError:
        raise
    except Exception:
        pass
    # 2. Optional zstandard package (supports streaming without content size)
    try:
        import zstandard  # type: ignore[import-not-found]
        dctx = zstandard.ZstdDecompressor()
        with dctx.stream_reader(io.BytesIO(data)) as reader:
            out = reader.read(max_bytes + 1)
        if len(out) > max_bytes:
            raise PayloadTooLargeError("Decompressed zstd body exceeds limit")
        return out
    except PayloadTooLargeError:
        raise
    except Exception:
        pass
    # 3. Node.js >= 22 built-in zlib.zstdDecompressSync (present whenever Pi runtime is installed)
    node_exe = find_node_exe() or shutil.which("node")
    if node_exe:
        js = (
            f"const z=require('node:zlib'),c=[];process.stdin.on('data',d=>c.push(d));"
            f"process.stdin.on('end',()=>{{const out=z.zstdDecompressSync(Buffer.concat(c),{{maxOutputLength:{int(max_bytes) + 1}}});"
            f"if(out.length>{int(max_bytes)}){{process.stderr.write('PAYLOAD_TOO_LARGE');process.exit(2);}}"
            f"process.stdout.write(out);}});"
        )
        proc = run_noninteractive_bytes(
            [node_exe, "-e", js],
            input_bytes=data,
            timeout=10.0,
        )
        if proc.returncode == 0:
            if len(proc.stdout) > max_bytes:
                raise PayloadTooLargeError("Decompressed zstd body exceeds limit")
            return proc.stdout
        stderr_txt = proc.stderr.decode("utf-8", errors="replace")[:200]
        if proc.returncode == 2 or "PAYLOAD_TOO_LARGE" in stderr_txt or "maxOutputLength" in stderr_txt:
            raise PayloadTooLargeError("Decompressed zstd body exceeds limit")
        raise RuntimeError(f"zstd decompression via node failed: {stderr_txt}")
    raise RuntimeError("zstd decompression unavailable: install zstandard or Node.js >= 22")


def _decompress_gzip_bounded(data: bytes, *, max_bytes: int = _MAX_DECOMPRESSED_BODY_BYTES) -> bytes:
    with gzip.GzipFile(fileobj=io.BytesIO(data), mode="rb") as gz:
        out = gz.read(max_bytes + 1)
    if len(out) > max_bytes:
        raise PayloadTooLargeError("Decompressed gzip body exceeds limit")
    return out


def _decompress_deflate_bounded(data: bytes, *, max_bytes: int = _MAX_DECOMPRESSED_BODY_BYTES) -> bytes:
    for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
        try:
            dobj = zlib.decompressobj(wbits)
            out = dobj.decompress(data, max_bytes + 1)
            if len(out) > max_bytes or dobj.unconsumed_tail:
                raise PayloadTooLargeError("Decompressed deflate body exceeds limit")
            tail = dobj.flush(max_bytes + 1 - len(out))
            out += tail
            if len(out) > max_bytes:
                raise PayloadTooLargeError("Decompressed deflate body exceeds limit")
            return out
        except PayloadTooLargeError:
            raise
        except zlib.error:
            if wbits == -zlib.MAX_WBITS:
                raise
    return b""


def decode_request_body(
    body: bytes,
    content_encoding: str | None,
    *,
    max_bytes: int = _MAX_DECOMPRESSED_BODY_BYTES,
) -> bytes:
    """Decode HTTP request body according to Content-Encoding with bounded output size."""
    if not body:
        return b""
    enc = (content_encoding or "").strip().lower()
    if not enc or enc == "identity":
        if len(body) > max_bytes:
            raise PayloadTooLargeError("Request body exceeds limit")
        return body
    if enc == "gzip":
        return _decompress_gzip_bounded(body, max_bytes=max_bytes)
    if enc == "deflate":
        return _decompress_deflate_bounded(body, max_bytes=max_bytes)
    if enc in ("zstd", "x-zstd"):
        return _decompress_zstd(body, max_bytes=max_bytes)
    raise ValueError(f"Unsupported Content-Encoding: {enc!r}")


def _strip_account_scoped_keys(obj: Any) -> Any:
    """Recursively strip account-scoped passthrough metadata fields from request items."""
    if isinstance(obj, dict):
        cleaned: dict[str, Any] = {}
        for k, v in obj.items():
            if k in _ACCOUNT_SCOPED_ITEM_KEYS:
                continue
            cleaned[k] = _strip_account_scoped_keys(v)
        return cleaned
    if isinstance(obj, list):
        return [_strip_account_scoped_keys(item) for item in obj]
    return obj


def _derive_account_cache_key(original_key: Any, target_account_id: str) -> str:
    """Salt prompt_cache_key with the new target account while respecting the 64-char limit."""
    acct_tag = hashlib.sha256(target_account_id.encode("utf-8")).hexdigest()[:8]
    raw = str(original_key or "").strip()
    if not raw:
        return f"agy-{acct_tag}"
    base = re.sub(r":r[0-9a-f]{8}$", "", raw)
    suffix = f":r{acct_tag}"
    max_base = max(1, 64 - len(suffix))
    if len(base) > max_base:
        digest = hashlib.sha256(base.encode("utf-8")).hexdigest()[:12]
        base = f"{base[:max(1, max_base - 13)]}-{digest}"
    return f"{base}{suffix}"


def sanitize_payload_for_account_switch(
    payload: dict[str, Any],
    *,
    target_account_id: str,
    chatgpt_backend: bool = True,
) -> dict[str, Any]:
    """Sanitize a Responses API payload before replaying it onto a different account.

    Preserves 100% of plain messages, tool calls, and tool outputs while stripping
    account-bound fields (previous_response_id, encrypted reasoning blocks, and
    account-scoped passthrough metadata) that cause 400/404 across accounts.
    """
    out = _strip_account_scoped_keys(deepcopy(payload))
    if not isinstance(out, dict):
        return payload

    out.pop("previous_response_id", None)

    items = out.get("input")
    if isinstance(items, list):
        cleaned_items: list[Any] = []
        for item in items:
            if not isinstance(item, dict):
                cleaned_items.append(item)
                continue
            item_type = str(item.get("type") or "").strip().lower()
            if item_type == "reasoning":
                item.pop("encrypted_content", None)
                item.pop("id", None)
                summary = item.get("summary")
                content = item.get("content")
                has_summary = isinstance(summary, list) and any(
                    isinstance(s, dict) and str(s.get("text") or "").strip()
                    for s in summary
                )
                has_content = isinstance(content, list) and any(
                    isinstance(c, dict) and str(c.get("text") or "").strip()
                    for c in content
                )
                if not has_summary and not has_content:
                    continue
            else:
                item.pop("encrypted_content", None)
            cleaned_items.append(item)
        out["input"] = cleaned_items

    if out.get("prompt_cache_key"):
        out["prompt_cache_key"] = _derive_account_cache_key(out.get("prompt_cache_key"), target_account_id)

    if chatgpt_backend:
        out["store"] = False
        out["stream"] = True

    return out


def normalize_payload_for_chatgpt_backend(payload: dict[str, Any]) -> dict[str, Any]:
    """Ensure Responses API payloads sent to chatgpt.com/backend-api/codex/responses conform."""
    out = dict(payload)
    out["store"] = False
    out["stream"] = True
    return out


def parse_codex_quota_headers(headers: Any, *, now_ts: float | None = None) -> dict[str, Any]:
    """Extract live quota telemetry from OpenAI x-codex-* response headers when present."""
    now = time.time() if now_ts is None else float(now_ts)

    def _get(name: str) -> str | None:
        if headers is None:
            return None
        try:
            val = headers.get(name)
            return str(val).strip() if val is not None and str(val).strip() else None
        except Exception:
            return None

    def _float(name: str) -> float | None:
        raw = _get(name)
        if raw is None:
            return None
        try:
            return float(raw)
        except ValueError:
            return None

    def _reset_ts(at_name: str, after_name: str) -> int | None:
        at_val = _float(at_name)
        if at_val is not None and at_val > 1_000_000_000:
            return int(at_val)
        after_val = _float(after_name)
        if after_val is not None and after_val >= 0:
            return int(now + after_val)
        return None

    p_used = _float("x-codex-primary-used-percent")
    s_used = _float("x-codex-secondary-used-percent")
    p_reset = _reset_ts("x-codex-primary-reset-at", "x-codex-primary-reset-after-seconds")
    s_reset = _reset_ts("x-codex-secondary-reset-at", "x-codex-secondary-reset-after-seconds")
    plan = _get("x-codex-plan-type")

    result: dict[str, Any] = {}
    if p_used is not None:
        clamped = max(0.0, min(100.0, p_used))
        result["primary_used"] = clamped
        result["primary_remaining"] = max(0.0, min(100.0, 100.0 - clamped))
    if s_used is not None:
        clamped_s = max(0.0, min(100.0, s_used))
        result["secondary_used"] = clamped_s
        result["secondary_remaining"] = max(0.0, min(100.0, 100.0 - clamped_s))
    if p_reset is not None:
        result["resets_at"] = p_reset
    if s_reset is not None:
        result["secondary_resets_at"] = s_reset
    if plan:
        result["plan_type"] = plan
    return result


def _parse_first_sse_event(chunk: bytes) -> tuple[str | None, dict[str, Any] | None, bool]:
    """Parse an SSE event block into (event_name, json_data, is_comment_or_empty)."""
    text = chunk.decode("utf-8", errors="replace")
    event_name: str | None = None
    data_lines: list[str] = []
    has_non_comment = False
    for raw_line in text.splitlines():
        line = raw_line.strip("\r")
        if not line or line.startswith(":"):
            continue
        has_non_comment = True
        if line.startswith("event:"):
            event_name = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
    if not has_non_comment:
        return None, None, True
    if not data_lines:
        return event_name, None, False
    data_str = "\n".join(data_lines).strip()
    if not data_str or data_str == "[DONE]":
        return event_name, None, False
    try:
        parsed = json.loads(data_str)
        return event_name, parsed if isinstance(parsed, dict) else None, False
    except ValueError:
        return event_name, None, False


def _is_sse_precommit_preamble(event_name: str | None, data: dict[str, Any] | None, is_comment: bool) -> bool:
    """Return True for SSE blocks (comments, heartbeats, response.created) that should stay buffered."""
    if is_comment:
        return True
    ev_type = ""
    if isinstance(data, dict) and data.get("type"):
        ev_type = str(data.get("type")).strip().lower()
    elif event_name:
        ev_type = event_name.strip().lower()
    return ev_type in _SSE_PRECOMMIT_PREAMBLE_TYPES


def _classify_sse_event_error(event_name: str | None, data: dict[str, Any] | None) -> tuple[str | None, str]:
    """Return (kind, message) if an SSE event represents a pre-commit failover error.

    kind is one of: ``'quota'``, ``'auth'``, ``'transient'``, or ``None``.
    """
    if not isinstance(data, dict):
        return None, ""
    ev_type = str(data.get("type") or event_name or "").strip().lower()
    if ev_type not in ("error", "response.failed"):
        return None, ""

    err_obj: dict[str, Any] = {}
    if isinstance(data.get("error"), dict):
        err_obj = data["error"]
    elif isinstance(data.get("response"), dict) and isinstance(data["response"].get("error"), dict):
        err_obj = data["response"]["error"]

    code = str(err_obj.get("code") or data.get("code") or "")
    err_type = str(err_obj.get("type") or "")
    msg = str(err_obj.get("message") or data.get("message") or "")
    combined = " ".join(part for part in (code, err_type, msg) if part).strip()
    if not combined:
        combined = json.dumps(data, ensure_ascii=False)[:400]

    if is_usage_limit_error(combined) or _QUOTA_ERROR_RE.search(combined):
        return "quota", combined
    if _AUTH_ERROR_RE.search(combined):
        return "auth", combined
    if _OVERLOADED_ERROR_RE.search(combined):
        return "transient", combined
    return None, combined


def _classify_http_error(status: int, body_text: str) -> str | None:
    """Classify an upstream HTTP error status+body into failover category or None."""
    if status == 401:
        return "auth"
    if status == 429 or status == 402:
        return "quota"
    if status in (400, 403) and (is_usage_limit_error(body_text) or _QUOTA_ERROR_RE.search(body_text)):
        return "quota"
    if status in (403,) and _AUTH_ERROR_RE.search(body_text):
        return "auth"
    if status in _RETRYABLE_STATUS_CODES:
        return "transient"
    return None


@dataclass
class RouteContext:
    """Mutable routing state scoped to one logical task / turn route token."""

    token: str
    session_key: str | None = None
    binding_mode: str = "follow_global"
    pinned_account_id: str | None = None
    initial_account_id: str | None = None
    sticky_account_id: str | None = None
    allow_api_key: bool = False
    has_switched: bool = False
    is_shared_codex_route: bool = False
    account_trail: list[str] = field(default_factory=list)
    failover_count: int = 0
    last_switch_from: str | None = None
    last_switch_to: str | None = None
    last_switch_reason: str | None = None
    last_switch_at: float | None = None
    pool_exhausted: bool = False
    last_error_kind: str | None = None
    last_exhausted_accounts: list[str] = field(default_factory=list)
    last_exhausted_resets_at: int | None = None
    last_exhausted_reason: str | None = None
    on_event: Callable[[dict[str, Any]], None] | None = None
    created_at: float = field(default_factory=time.time)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return {
                "route_token": self.token,
                "session_key": self.session_key,
                "binding_mode": self.binding_mode,
                "active_account_id": self.sticky_account_id or self.pinned_account_id,
                "initial_account_id": self.initial_account_id,
                "has_switched": self.has_switched,
                "account_trail": list(self.account_trail),
                "failover_count": self.failover_count,
                "last_switch_from": self.last_switch_from,
                "last_switch_to": self.last_switch_to,
                "last_switch_reason": self.last_switch_reason,
                "last_switch_at": self.last_switch_at,
                "pool_exhausted": self.pool_exhausted,
                "last_error_kind": self.last_error_kind,
                "last_exhausted_accounts": list(self.last_exhausted_accounts),
                "last_exhausted_resets_at": self.last_exhausted_resets_at,
                "last_exhausted_reason": self.last_exhausted_reason,
            }


class _LocalRouterHTTPServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], router: LocalAccountRouter) -> None:
        self.router = router
        super().__init__(server_address, _LocalRouterHandler)


class _LocalRouterHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = _LOCAL_SOCKET_TIMEOUT_SEC

    def log_message(self, format: str, *args: Any) -> None:
        # Keep stdio clean and NEVER log raw /r/<token>/ paths or credentials.
        try:
            rendered = format % args if args else str(format)
        except Exception:
            rendered = str(format)
        logger.debug("LocalAccountRouter: %s", redact_sensitive_text(rendered))

    def _handle_any(self, method: str) -> None:
        router: LocalAccountRouter = self.server.router  # type: ignore[attr-defined]
        router.handle_http_request(self, method)

    def do_GET(self) -> None:
        self._handle_any("GET")

    def do_POST(self) -> None:
        self._handle_any("POST")

    def do_PUT(self) -> None:
        self._handle_any("PUT")

    def do_DELETE(self) -> None:
        self._handle_any("DELETE")

    def do_PATCH(self) -> None:
        self._handle_any("PATCH")


class LocalAccountRouter:
    """Built-in loopback HTTP/SSE reverse proxy with seamless multi-account failover."""

    def __init__(
        self,
        *,
        account_pool: AccountPoolStore,
        get_prefs: Callable[[str | None], dict[str, Any]],
        resolve_codex_home: Callable[[str], Path | None],
        on_account_switched: Callable[[dict[str, Any]], None] | None = None,
        try_reset_credit: Callable[[str | None, list[str]], str | None] | None = None,
        upstream_chatgpt_base: str = DEFAULT_CHATGPT_BACKEND_BASE,
        upstream_openai_base: str = DEFAULT_OPENAI_API_BASE,
        oauth_token_url: str = OPENAI_OAUTH_TOKEN_URL,
        upstream_timeout_sec: float = 300.0,
    ) -> None:
        self._account_pool = account_pool
        self._get_prefs = get_prefs
        self._resolve_codex_home = resolve_codex_home
        self._on_account_switched = on_account_switched
        self._try_reset_credit = try_reset_credit
        self._upstream_chatgpt_base = upstream_chatgpt_base.rstrip("/")
        self._upstream_openai_base = upstream_openai_base.rstrip("/")
        self._oauth_token_url = oauth_token_url
        self._upstream_timeout_sec = float(upstream_timeout_sec)

        self._routes_lock = threading.Lock()
        self._routes: dict[str, RouteContext] = {}
        self._thread_routes: dict[str, RouteContext] = {}
        self._refresh_locks_guard = threading.Lock()
        self._refresh_locks: dict[str, threading.Lock] = {}

        self._server_lock = threading.Lock()
        self._server: _LocalRouterHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._port: int | None = None

    @property
    def port(self) -> int | None:
        return self._port

    def is_running(self) -> bool:
        return self._server is not None and self._port is not None

    def ensure_started(self) -> int:
        with self._server_lock:
            if self._server is not None and self._port is not None:
                return self._port
            srv = _LocalRouterHTTPServer(("127.0.0.1", 0), self)
            port = int(srv.server_address[1])
            thread = threading.Thread(
                target=srv.serve_forever,
                kwargs={"poll_interval": 0.25},
                name="agy-local-account-router",
                daemon=True,
            )
            thread.start()
            self._server = srv
            self._thread = thread
            self._port = port
            logger.info("LocalAccountRouter listening on http://127.0.0.1:%d", port)
            return port

    def shutdown(self) -> None:
        with self._server_lock:
            srv = self._server
            self._server = None
            self._port = None
            self._thread = None
        if srv is not None:
            try:
                srv.shutdown()
            except Exception:
                pass
            try:
                srv.server_close()
            except Exception:
                pass

    def register_route(
        self,
        *,
        session_key: str | None = None,
        binding_mode: str = "follow_global",
        initial_account_id: str | None = None,
        pinned_account_id: str | None = None,
        allow_api_key: bool = False,
        has_switched: bool = False,
        is_shared_codex_route: bool = False,
        token: str | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> RouteContext:
        self.ensure_started()
        tok = token or secrets.token_hex(16)
        eff_pinned = pinned_account_id if binding_mode == "pinned" else None
        sticky = eff_pinned or initial_account_id
        ctx = RouteContext(
            token=tok,
            session_key=session_key,
            binding_mode="pinned" if binding_mode == "pinned" else "follow_global",
            pinned_account_id=eff_pinned,
            initial_account_id=sticky,
            sticky_account_id=sticky,
            allow_api_key=bool(allow_api_key),
            has_switched=bool(has_switched),
            is_shared_codex_route=bool(is_shared_codex_route),
            account_trail=[sticky] if sticky else [],
            on_event=on_event,
        )
        with self._routes_lock:
            self._routes[tok] = ctx
        return ctx

    def bind_thread_route(self, thread_id: str, ctx: RouteContext) -> None:
        """Bind an active Codex thread_id to its isolated per-turn RouteContext."""
        if not thread_id:
            return
        with self._routes_lock:
            self._thread_routes[thread_id] = ctx

    def unbind_thread_route(self, thread_id: str, ctx: RouteContext | None = None) -> None:
        if not thread_id:
            return
        with self._routes_lock:
            if ctx is None or self._thread_routes.get(thread_id) is ctx:
                self._thread_routes.pop(thread_id, None)

    def get_route(self, token: str) -> RouteContext | None:
        with self._routes_lock:
            for key, ctx in self._routes.items():
                if secrets.compare_digest(key, token):
                    return ctx
        return None

    def unregister_route(self, token: str) -> None:
        with self._routes_lock:
            removed = self._routes.pop(token, None)
            if removed is not None:
                stale = [tid for tid, bound in self._thread_routes.items() if bound is removed]
                for tid in stale:
                    self._thread_routes.pop(tid, None)

    def base_url_for(self, token: str, suffix: str = "/backend-api") -> str:
        port = self.ensure_started()
        clean_suffix = suffix if suffix.startswith("/") else f"/{suffix}"
        return f"http://127.0.0.1:{port}/r/{token}{clean_suffix}"

    # ------------------------------------------------------------------
    # Account Selection & Credentials
    # ------------------------------------------------------------------

    def _get_refresh_lock(self, auth_path: Path) -> threading.Lock:
        try:
            key = str(auth_path.resolve()).casefold()
        except OSError:
            key = str(auth_path).casefold()
        with self._refresh_locks_guard:
            lock = self._refresh_locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._refresh_locks[key] = lock
            return lock

    def _account_has_usable_quota(
        self,
        account_id: str,
        prefs: dict[str, Any],
        *,
        threshold: float,
        now_ts: float,
    ) -> tuple[bool, str | None]:
        """Check whether an account is healthy and above preemptive switch threshold."""
        configured = prefs.get("codex_accounts")
        accounts = self._account_pool.normalize_accounts(configured)
        acct = next((a for a in accounts if a["id"] == account_id), None)
        if acct is None or not acct.get("enabled", True):
            return False, "account_disabled"
        self._account_pool.clear_expired_pauses(now_ts=now_ts)
        rt = self._account_pool.get_runtime(account_id)
        if rt.get("paused"):
            return False, str(rt.get("reason") or rt.get("pause_reason") or "paused")
        sec_rem = rt.get("secondary_remaining_percent")
        if isinstance(sec_rem, (int, float)) and sec_rem <= 0:
            sec_reset = rt.get("secondary_resets_at")
            if not isinstance(sec_reset, (int, float)) or float(sec_reset) > now_ts:
                return False, "weekly_quota_exhausted"
        pri_rem = rt.get("primary_remaining_percent")
        if isinstance(pri_rem, (int, float)):
            if pri_rem <= 0:
                return False, "quota_exhausted"
            if threshold > 0 and pri_rem <= float(threshold):
                return False, "preemptive_threshold"
        return True, None

    def _select_next_account(
        self,
        ctx: RouteContext,
        prefs: dict[str, Any],
        *,
        tried: set[str],
        force_switch: bool = False,
    ) -> tuple[str | None, str | None]:
        """Pick the next account to serve this request.

        Returns ``(account_id, switch_reason)``. ``switch_reason`` is None if staying on
        the sticky account, or a short reason string if switching accounts.
        """
        now_ts = time.time()
        self._account_pool.clear_expired_pauses(now_ts=now_ts)
        configured = prefs.get("codex_accounts")
        threshold, _, _ = effective_codex_guard_threshold(prefs)

        with ctx.lock:
            binding_mode = ctx.binding_mode
            pinned_id = ctx.pinned_account_id
            sticky_id = ctx.sticky_account_id

        # 1. Pinned conversation strictly stays on its pinned account.
        if binding_mode == "pinned":
            target = pinned_id or self._account_pool.get_active_account(configured, persist=False)["id"]
            if target in tried:
                return None, "pinned_exhausted"
            return target, None

        rotation_enabled = bool(prefs.get("account_rotation_enabled", True))
        if not rotation_enabled:
            active_id = sticky_id or self._account_pool.get_active_account(configured, persist=False)["id"]
            if active_id in tried:
                return None, "rotation_disabled"
            return active_id, None

        # 2. Sticky affinity: keep current account while healthy to preserve Prompt Cache.
        preemptive_reason: str | None = None
        if not force_switch and sticky_id and sticky_id not in tried:
            ok, reason = self._account_has_usable_quota(sticky_id, prefs, threshold=threshold, now_ts=now_ts)
            if ok:
                return sticky_id, None
            preemptive_reason = reason

        # 3. Check global active account even on force_switch (pick_auto_switch_candidate excludes active!).
        active_id = self._account_pool.get_active_account(configured, persist=False)["id"]
        active_preemptive_tail = False
        if active_id and active_id not in tried and (force_switch or active_id != sticky_id):
            ok, active_reason = self._account_has_usable_quota(active_id, prefs, threshold=threshold, now_ts=now_ts)
            if ok:
                return active_id, preemptive_reason or ("failover" if force_switch else "active_account_sync")
            if active_reason == "preemptive_threshold":
                active_preemptive_tail = True

        # 4. Pick best healthy standby candidate from the pool.
        candidate = self._account_pool.pick_auto_switch_candidate(
            configured,
            exclude_ids=tried,
            min_remaining_percent=threshold,
            allow_tail_fallback=True,
        )
        if candidate and candidate.get("id") and candidate["id"] not in tried:
            return str(candidate["id"]), preemptive_reason or ("failover" if force_switch else "pool_route")

        # 5. Tail fallbacks: if sticky or untried active was skipped only for preemptive threshold (>0%), use it.
        if not force_switch and sticky_id and sticky_id not in tried and preemptive_reason == "preemptive_threshold":
            return sticky_id, None
        if active_preemptive_tail and active_id and active_id not in tried:
            return active_id, preemptive_reason or ("failover" if force_switch else "active_account_sync")

        return None, "pool_exhausted"

    def _pool_has_quota_exhaustion(self, prefs: dict[str, Any]) -> bool:
        """Return True only when all auto-eligible pool accounts are genuinely quota-exhausted."""
        now_ts = time.time()
        self._account_pool.clear_expired_pauses(now_ts=now_ts)
        eligible = self._account_pool.auto_eligible_accounts(prefs.get("codex_accounts"))
        if not eligible:
            return False
        saw_quota = False
        for acc in eligible:
            rt = self._account_pool.get_runtime(acc["id"])
            pri = rt.get("primary_remaining_percent")
            sec = rt.get("secondary_remaining_percent")
            sec_r = rt.get("secondary_resets_at")
            weekly_out = isinstance(sec, (int, float)) and sec <= 0 and (
                not isinstance(sec_r, (int, float)) or float(sec_r) > now_ts
            )
            pri_out = isinstance(pri, (int, float)) and pri <= 0
            reason = str(rt.get("reason") or "")
            paused_for_quota = bool(rt.get("paused")) and reason in QUOTA_PAUSE_REASONS
            if pri_out or weekly_out or paused_for_quota:
                saw_quota = True
                continue
            # An account that is paused for non-quota reason (e.g. manual_pause) with positive quota
            # or is otherwise healthy means the failure is NOT pure quota exhaustion.
            return False
        return saw_quota

    def _is_account_eligible_for_auto_recovery(self, account_id: str, prefs: dict[str, Any]) -> bool:
        configured = prefs.get("codex_accounts")
        accounts = self._account_pool.normalize_accounts(configured)
        active_id = self._account_pool.get_active_account(configured, persist=False)["id"]
        target = next((a for a in accounts if a["id"] == account_id), None)
        return target is not None and is_account_auto_eligible(target, active_id)

    def _load_credentials(self, account_id: str, *, allow_api_key: bool, force_refresh: bool = False) -> dict[str, Any] | None:
        codex_home = self._resolve_codex_home(account_id)
        if codex_home is None:
            return None
        auth = inspect_codex_auth(codex_home)
        if not auth.get("available"):
            return None
        mode = auth.get("mode")
        if mode == "api_key":
            if not allow_api_key:
                return None
            return {
                "mode": "api_key",
                "api_key": auth["api_key"],
                "codex_home": codex_home,
            }
        if mode == "oauth":
            expires_ms = auth.get("expires") or 0
            now_ms = int(time.time() * 1000)
            needs_refresh = force_refresh or (expires_ms > 0 and expires_ms <= now_ms + int(_OAUTH_REFRESH_LEAD_SEC * 1000))
            if needs_refresh and auth.get("refresh"):
                refreshed = self._refresh_oauth_token(account_id, codex_home, auth)
                if refreshed is not None:
                    auth = refreshed
                elif force_refresh:
                    return None
            return {
                "mode": "oauth",
                "access": auth["access"],
                "refresh": auth.get("refresh") or "",
                "account_id": auth.get("accountId") or "",
                "codex_home": codex_home,
            }
        return None

    @staticmethod
    def _atomic_write_secret_json(auth_path: Path, payload: dict[str, Any], *, target_mode: int = 0o600) -> None:
        """Atomically write auth.json with owner-only permissions (0600 on POSIX)."""
        raw = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
        atomic_write_secret_bytes(auth_path, raw, target_mode=target_mode)

    def _refresh_oauth_token(
        self,
        account_id: str,
        codex_home: Path,
        current_auth: dict[str, Any],
    ) -> dict[str, Any] | None:
        auth_path = codex_home / "auth.json"
        lock = self._get_refresh_lock(auth_path)
        with lock:
            fresh = inspect_codex_auth(codex_home)
            now_ms = int(time.time() * 1000)
            if (
                fresh.get("available")
                and fresh.get("mode") == "oauth"
                and fresh.get("access") != current_auth.get("access")
                and (fresh.get("expires") or 0) > now_ms + int(_OAUTH_REFRESH_LEAD_SEC * 1000)
            ):
                return fresh

            pre_access = str(fresh.get("access") or current_auth.get("access") or "")
            pre_identity = (
                str(fresh.get("accountId") or current_auth.get("accountId") or ""),
                str(fresh.get("email") or current_auth.get("email") or "").casefold(),
            )
            pre_mode = 0o600
            try:
                if auth_path.is_file():
                    pre_mode = stat.S_IMODE(auth_path.stat().st_mode)
            except OSError:
                pass

            refresh_token = str(fresh.get("refresh") or current_auth.get("refresh") or "").strip()
            if not refresh_token:
                return None

            form = urllib.parse.urlencode({
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": OPENAI_OAUTH_CLIENT_ID,
            }).encode("utf-8")
            req = urllib.request.Request(
                self._oauth_token_url,
                data=form,
                method="POST",
                headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
            )
            opener = self._build_opener(self._oauth_token_url)
            try:
                with opener.open(req, timeout=20.0) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                data = json.loads(raw)
            except Exception as exc:
                logger.warning("LocalAccountRouter OAuth refresh failed for %s: %s", account_id, redact_sensitive_text(str(exc)))
                return None

            new_access = str(data.get("access_token") or "").strip()
            new_refresh = str(data.get("refresh_token") or refresh_token).strip()
            new_id_token = str(data.get("id_token") or "").strip()
            if not new_access:
                return None

            # Re-verify disk state & identity before writing back so concurrent logouts,
            # mode switches (e.g. API key), or external logins are NEVER clobbered or cross-replayed.
            if not auth_path.is_file():
                logger.info("LocalAccountRouter skipped auth.json writeback for %s: auth.json was removed.", account_id)
                return None
            after = inspect_codex_auth(codex_home)
            if not after.get("available") or after.get("mode") != "oauth":
                logger.info("LocalAccountRouter skipped auth.json writeback for %s: auth mode changed on disk.", account_id)
                return None
            after_identity = (
                str(after.get("accountId") or ""),
                str(after.get("email") or "").casefold(),
            )
            if pre_identity != ("", "") and after_identity != pre_identity:
                logger.info("LocalAccountRouter skipped auth.json writeback for %s: login identity changed on disk.", account_id)
                return None
            now_ms_after = int(time.time() * 1000)
            if (
                after.get("access")
                and after.get("access") != pre_access
                and (after.get("expires") or 0) > now_ms_after + int(_OAUTH_REFRESH_LEAD_SEC * 1000)
            ):
                return after

            try:
                existing: dict[str, Any] = {}
                if auth_path.is_file():
                    loaded = json.loads(auth_path.read_text(encoding="utf-8-sig"))
                    if isinstance(loaded, dict):
                        existing = loaded
                tokens = existing.get("tokens") if isinstance(existing.get("tokens"), dict) else {}
                tokens["access_token"] = new_access
                if new_refresh:
                    tokens["refresh_token"] = new_refresh
                if new_id_token:
                    tokens["id_token"] = new_id_token
                existing["tokens"] = tokens
                existing["last_refresh"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
                self._atomic_write_secret_json(auth_path, existing, target_mode=pre_mode)
            except OSError as exc:
                logger.warning("Failed to persist refreshed OAuth token for %s: %s", account_id, redact_sensitive_text(str(exc)))

            return inspect_codex_auth(codex_home)

    # ------------------------------------------------------------------
    # Upstream URL & HTTP Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_opener(url: str) -> urllib.request.OpenerDirector:
        parsed = urllib.parse.urlparse(url)
        host = (parsed.hostname or "").lower()
        if host in ("127.0.0.1", "localhost", "::1"):
            return urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return urllib.request.build_opener()

    def _resolve_upstream_url(self, subpath: str, cred_mode: str) -> tuple[str, bool]:
        """Map local route subpath to upstream ChatGPT Codex or OpenAI API URL.

        Returns ``(upstream_url, is_chatgpt_backend)``.
        """
        clean = subpath if subpath.startswith("/") else f"/{subpath}"
        if cred_mode == "api_key":
            if clean.startswith("/backend-api/codex/"):
                tail = clean[len("/backend-api/codex"):]
            elif clean.startswith("/backend-api/"):
                tail = clean[len("/backend-api"):]
            elif clean.startswith("/v1/"):
                tail = clean[len("/v1"):]
            else:
                tail = clean
            return f"{self._upstream_openai_base}{tail}", False

        if clean.startswith("/backend-api/"):
            tail = clean[len("/backend-api"):]
        elif clean == "/backend-api":
            tail = ""
        elif clean.startswith("/codex/"):
            tail = clean
        elif clean == "/responses" or clean.startswith("/responses?"):
            tail = f"/codex{clean}"
        else:
            tail = clean
        return f"{self._upstream_chatgpt_base}{tail}", True

    def _record_upstream_quota(
        self,
        account_id: str,
        headers: Any,
        *,
        mark_exhausted: bool = False,
        error_text: str = "",
    ) -> int | None:
        now = time.time()
        parsed = parse_codex_quota_headers(headers, now_ts=now)
        resets_at = parsed.get("resets_at")
        if mark_exhausted:
            hint = parse_usage_limit_reset_hint(error_text, now_ts=now)
            if hint is not None and (resets_at is None or hint > now):
                resets_at = hint
            primary_reset_trusted = resets_at is not None
            _, blocking_reset = self._account_pool.record_router_quota_headers(
                account_id,
                parsed=parsed,
                mark_exhausted=True,
                resets_at=resets_at,
                primary_reset_trusted=primary_reset_trusted,
                now_ts=now,
            )
            return blocking_reset

        if parsed:
            _, obs_reset = self._account_pool.record_router_quota_headers(
                account_id,
                parsed=parsed,
                mark_exhausted=False,
                now_ts=now,
            )
            return obs_reset
        return resets_at

    def _record_route_switch(
        self,
        ctx: RouteContext,
        prefs: dict[str, Any],
        *,
        from_account: str | None,
        to_account: str,
        reason: str | None,
        start_routing_revision: int | None = None,
    ) -> None:
        switched = bool(from_account and from_account != to_account)
        now = time.time()
        with ctx.lock:
            if ctx.initial_account_id is None:
                ctx.initial_account_id = to_account
            ctx.sticky_account_id = to_account
            if not ctx.account_trail or ctx.account_trail[-1] != to_account:
                ctx.account_trail.append(to_account)
            if switched or (ctx.initial_account_id and to_account != ctx.initial_account_id) or len(ctx.account_trail) > 1:
                ctx.has_switched = True
            if switched:
                ctx.failover_count += 1
                ctx.last_switch_from = from_account
                ctx.last_switch_to = to_account
                ctx.last_switch_reason = reason or "failover"
                ctx.last_switch_at = now
            snap = {
                "route_token": ctx.token,
                "session_key": ctx.session_key,
                "binding_mode": ctx.binding_mode,
                "active_account_id": to_account,
                "from_account_id": from_account,
                "to_account_id": to_account,
                "switched": switched,
                "reason": reason,
                "failover_count": ctx.failover_count,
                "account_trail": list(ctx.account_trail),
                "at": now,
            }

        if switched and ctx.binding_mode != "pinned":
            configured = prefs.get("codex_accounts")
            try:
                target_acc = self._account_pool.try_sync_router_active_account(
                    to_account,
                    configured,
                    expected_routing_revision=start_routing_revision,
                    expected_from_account=from_account,
                )
                if target_acc is not None:
                    enriched_target = {
                        **target_acc,
                        "email": _read_auth_identity(target_acc.get("codex_home")).get("email"),
                    }
                    self._account_pool.record_auto_switch_event(
                        "local_router",
                        "switched",
                        reason or "failover",
                        enriched_target,
                    )
            except Exception as exc:
                logger.debug("Router active-account sync skipped: %s", redact_sensitive_text(str(exc)))

        if switched:
            if ctx.on_event is not None:
                try:
                    ctx.on_event(snap)
                except Exception:
                    pass
            if self._on_account_switched is not None:
                try:
                    self._on_account_switched(snap)
                except Exception:
                    pass

    # ------------------------------------------------------------------
    # Request Handling & Pre-Commit Stream Buffering
    # ------------------------------------------------------------------

    @staticmethod
    def _send_json_response(handler: _LocalRouterHandler, status: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        handler.send_response(status)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(raw)))
        handler.send_header("Connection", "close")
        handler.end_headers()
        handler.wfile.write(raw)
        handler.wfile.flush()

    @staticmethod
    def _read_request_body(handler: _LocalRouterHandler) -> bytes | None:
        te = (handler.headers.get("Transfer-Encoding") or "").lower()
        if "chunked" in te:
            buf = bytearray()
            while True:
                line = handler.rfile.readline(65536)
                if not line:
                    break
                size_str = line.split(b";", 1)[0].strip()
                if not size_str:
                    continue
                chunk_len = int(size_str, 16)
                if chunk_len == 0:
                    handler.rfile.readline(65536)
                    break
                if len(buf) + chunk_len > _MAX_REQUEST_BODY_BYTES:
                    return None
                chunk = handler.rfile.read(chunk_len)
                buf.extend(chunk)
                handler.rfile.read(2)  # trailing CRLF
            return bytes(buf)
        raw_len = handler.headers.get("Content-Length")
        if not raw_len:
            return b""
        try:
            length = int(raw_len)
        except ValueError:
            return b""
        if length < 0 or length > _MAX_REQUEST_BODY_BYTES:
            return None
        return handler.rfile.read(length) if length > 0 else b""

    def _prepare_upstream_body(
        self,
        raw_body: bytes,
        content_encoding: str | None,
        *,
        is_responses: bool,
        is_cross_account_switch: bool,
        target_account_id: str,
        chatgpt_backend: bool,
    ) -> tuple[bytes, str | None]:
        """Prepare request body bytes and Content-Encoding for upstream.

        Fast path: if not switching accounts (and route has never switched) and client
        sent zstd-compressed body, forward raw bytes with zero overhead.
        Security invariant: on cross-account replay, NEVER forward raw bytes if decode
        or JSON sanitization fails — raise _CrossAccountSanitizeError instead.
        """
        if not raw_body or not is_responses:
            return raw_body, content_encoding

        if not is_cross_account_switch and content_encoding and content_encoding.strip().lower() in ("zstd", "x-zstd"):
            return raw_body, content_encoding

        try:
            decoded = decode_request_body(raw_body, content_encoding)
            parsed = json.loads(decoded.decode("utf-8"))
        except PayloadTooLargeError:
            raise
        except Exception as exc:
            if is_cross_account_switch:
                raise _CrossAccountSanitizeError(
                    f"Cannot sanitize request payload for cross-account replay: {exc}"
                ) from exc
            logger.debug("Router body decode skipped (%s); forwarding raw body.", redact_sensitive_text(str(exc)))
            return raw_body, content_encoding

        if not isinstance(parsed, dict):
            if is_cross_account_switch:
                raise _CrossAccountSanitizeError("Cannot sanitize non-object JSON payload for cross-account replay.")
            return raw_body, content_encoding

        if is_cross_account_switch:
            parsed = sanitize_payload_for_account_switch(
                parsed,
                target_account_id=target_account_id,
                chatgpt_backend=chatgpt_backend,
            )
            return json.dumps(parsed, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), None

        if chatgpt_backend and (parsed.get("store") is not False or parsed.get("stream") is not True):
            parsed = normalize_payload_for_chatgpt_backend(parsed)
            return json.dumps(parsed, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), None

        return raw_body, content_encoding

    def _build_upstream_headers(
        self,
        incoming_headers: Any,
        creds: dict[str, Any],
        *,
        body_encoding: str | None,
        body_len: int,
        is_responses: bool,
    ) -> dict[str, str]:
        out: dict[str, str] = {}
        for key, value in incoming_headers.items():
            lower = key.lower()
            if lower in _HOP_BY_HOP_HEADERS:
                continue
            if lower == "content-encoding":
                continue
            out[key] = value
        # Request uncompressed upstream bodies so SSE pre-commit inspection stays transparent.
        out["Accept-Encoding"] = "identity"
        if body_encoding:
            out["Content-Encoding"] = body_encoding
        if body_len > 0:
            out["Content-Length"] = str(body_len)
        if creds["mode"] == "oauth":
            out["Authorization"] = f"Bearer {creds['access']}"
            if creds.get("account_id"):
                out["ChatGPT-Account-Id"] = creds["account_id"]
            if is_responses and not any(k.lower() == "accept" for k in out):
                out["Accept"] = "text/event-stream"
        else:
            out["Authorization"] = f"Bearer {creds['api_key']}"
        return out

    @staticmethod
    def _wrap_upstream_stream(upstream_resp: Any, content_encoding: str | None) -> tuple[Any, bool]:
        """Return (readable_stream, decompressed_here) handling streaming gzip/deflate responses."""
        enc = (content_encoding or "").strip().lower()
        if enc == "gzip":
            return gzip.GzipFile(fileobj=upstream_resp, mode="rb"), True
        if enc == "deflate":
            return _StreamingDeflateReader(upstream_resp), True
        return upstream_resp, False

    def _stream_with_precommit_buffer(
        self,
        handler: _LocalRouterHandler,
        upstream_resp: Any,
        *,
        account_id: str,
        is_sse: bool,
    ) -> tuple[bool, str | None, str]:
        """Forward upstream response to downstream with SSE pre-commit error detection.

        Buffers SSE comments/heartbeats and non-content lifecycle preambles
        (response.created / response.in_progress / response.queued) so that a
        subsequent error / response.failed event can still fail over cleanly before
        any headers are sent downstream.
        """
        status = int(getattr(upstream_resp, "status", 200))
        headers = upstream_resp.headers
        resp_ce = headers.get("Content-Encoding")
        self._record_upstream_quota(account_id, headers, mark_exhausted=False)

        if not is_sse:
            body = upstream_resp.read()
            handler.send_response(status)
            for k, v in headers.items():
                if k.lower() in _HOP_BY_HOP_HEADERS or k.lower() == "content-length":
                    continue
                handler.send_header(k, v)
            handler.send_header("Content-Length", str(len(body)))
            handler.send_header("Connection", "close")
            handler.end_headers()
            if body:
                handler.wfile.write(body)
                handler.wfile.flush()
            return True, None, ""

        stream, decompressed = self._wrap_upstream_stream(upstream_resp, resp_ce)
        buffered = bytearray()
        current_block = bytearray()
        buffered_events = 0
        try:
            while len(buffered) < _MAX_SSE_PRECOMMIT_BYTES:
                line = stream.readline()
                if not line:
                    if current_block.strip():
                        ev_name, ev_data, is_comment = _parse_first_sse_event(bytes(current_block))
                        err_kind, err_msg = _classify_sse_event_error(ev_name, ev_data)
                        if err_kind is not None:
                            return False, err_kind, err_msg
                    break
                buffered.extend(line)
                current_block.extend(line)
                if line in (b"\n", b"\r\n"):
                    if current_block.strip():
                        ev_name, ev_data, is_comment = _parse_first_sse_event(bytes(current_block))
                        err_kind, err_msg = _classify_sse_event_error(ev_name, ev_data)
                        if err_kind is not None:
                            return False, err_kind, err_msg
                        current_block.clear()
                        if _is_sse_precommit_preamble(ev_name, ev_data, is_comment):
                            if not is_comment:
                                buffered_events += 1
                                if buffered_events >= _MAX_SSE_PRECOMMIT_EVENTS:
                                    break
                            continue
                        # Substantive content/output/completion event -> commit downstream now!
                        break
                    current_block.clear()

            # Commit headers + buffered initial event(s) downstream.
            handler.send_response(status)
            for k, v in headers.items():
                kl = k.lower()
                if kl in _HOP_BY_HOP_HEADERS or kl == "content-length":
                    continue
                if kl == "content-encoding" and (decompressed or not resp_ce):
                    continue
                handler.send_header(k, v)
            handler.send_header("Cache-Control", "no-cache")
            handler.send_header("Connection", "close")
            handler.end_headers()
            if buffered:
                handler.wfile.write(buffered)
                handler.wfile.flush()

            # Stream remainder directly; observe terminal usage-limit events for future routing.
            event_buf = bytearray()
            try:
                while True:
                    line = stream.readline()
                    if not line:
                        break
                    handler.wfile.write(line)
                    if line in (b"\n", b"\r\n"):
                        handler.wfile.flush()
                        if event_buf:
                            ev_name, ev_data, _ = _parse_first_sse_event(bytes(event_buf))
                            err_kind, err_msg = _classify_sse_event_error(ev_name, ev_data)
                            if err_kind == "quota":
                                self._record_upstream_quota(account_id, headers, mark_exhausted=True, error_text=err_msg)
                            event_buf.clear()
                    elif len(event_buf) < 16384:
                        event_buf.extend(line)
                handler.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            return True, None, ""
        finally:
            if decompressed and stream is not upstream_resp:
                try:
                    stream.close()
                except Exception:
                    pass

    def _resolve_request_route(self, handler: _LocalRouterHandler) -> tuple[RouteContext, str] | None:
        """Validate path/token and dispatch shared Codex requests to their isolated per-turn RouteContext."""
        # Reject WebSocket upgrades cleanly with 426 so Pi / SSE clients drop to HTTP/SSE immediately.
        if (handler.headers.get("Upgrade") or "").strip().lower() == "websocket":
            handler.send_response(426, "Upgrade Required")
            handler.send_header("Content-Length", "0")
            handler.send_header("Connection", "close")
            handler.end_headers()
            return None

        match = _ROUTE_PATH_RE.match(handler.path)
        if not match:
            self._send_json_response(handler, 404, {"error": {"message": "Unknown router path", "code": "not_found"}})
            return None

        token, subpath = match.group(1), (match.group(2) or "/")
        ctx = self.get_route(token)
        if ctx is None:
            self._send_json_response(handler, 403, {"error": {"message": "Invalid route token", "code": "invalid_route"}})
            return None

        if ctx.is_shared_codex_route:
            candidate_ids: list[str] = []
            for hdr_name in ("thread-id", "session-id"):
                val = (handler.headers.get(hdr_name) or "").strip()
                if val and val not in candidate_ids:
                    candidate_ids.append(val)
            raw_meta = (handler.headers.get("x-codex-turn-metadata") or "").strip()
            if raw_meta:
                try:
                    meta_obj = json.loads(raw_meta)
                    if isinstance(meta_obj, dict):
                        for mk in ("thread_id", "session_id"):
                            mv = str(meta_obj.get(mk) or "").strip()
                            if mv and mv not in candidate_ids:
                                candidate_ids.append(mv)
                except ValueError:
                    pass
            matched_ctx: RouteContext | None = None
            with self._routes_lock:
                for cid in candidate_ids:
                    found = self._thread_routes.get(cid)
                    if found is not None:
                        matched_ctx = found
                        break
            ctx = matched_ctx if matched_ctx is not None else RouteContext(
                token=f"ephemeral-{secrets.token_hex(8)}",
                session_key=None,
                binding_mode="follow_global",
                allow_api_key=ctx.allow_api_key,
            )
        return ctx, subpath

    def _try_auto_reset_credit(
        self,
        ctx: RouteContext,
        prefs: dict[str, Any],
        tried_order: list[str],
    ) -> str | None:
        """Attempt auto reset-credit recovery while strictly enforcing pinned & manual-only isolation."""
        if self._try_reset_credit is None:
            return None
        with ctx.lock:
            pinned_mode = ctx.binding_mode == "pinned"
            pinned_target = ctx.pinned_account_id
        credit_candidates = [pinned_target] if (pinned_mode and pinned_target) else list(tried_order)
        try:
            recovered_id = self._try_reset_credit(ctx.session_key, credit_candidates)
        except Exception as exc:
            logger.debug("Router reset-credit hook error: %s", redact_sensitive_text(str(exc)))
            return None
        if not recovered_id:
            return None
        if pinned_mode and pinned_target and recovered_id != pinned_target:
            logger.warning(
                "LocalAccountRouter rejected reset-credit cross-account candidate %s for pinned route %s",
                recovered_id,
                pinned_target,
            )
            return None
        if (not pinned_mode) and not self._is_account_eligible_for_auto_recovery(recovered_id, prefs):
            logger.warning(
                "LocalAccountRouter rejected reset-credit manual-only/disabled candidate %s",
                recovered_id,
            )
            return None
        return recovered_id

    def _attempt_upstream_account(
        self,
        handler: _LocalRouterHandler,
        ctx: RouteContext,
        *,
        method: str,
        upstream_url: str,
        is_responses: bool,
        send_body: bytes,
        send_ce: str | None,
        creds: dict[str, Any],
        account_id: str,
    ) -> tuple[str, int, str, Any]:
        """Execute one upstream account attempt (with 1x OAuth 401 refresh retry + pre-commit SSE buffering).

        Returns ``(outcome, status_code, error_text, headers)`` where ``outcome`` is one of:
        ``"committed"``, ``"forwarded"``, ``"quota"``, ``"auth"``, ``"transient"``, ``"network"``.
        """
        did_auth_retry = False
        while True:
            up_headers = self._build_upstream_headers(
                handler.headers,
                creds,
                body_encoding=send_ce,
                body_len=len(send_body),
                is_responses=is_responses,
            )
            req = urllib.request.Request(
                upstream_url,
                data=send_body if method.upper() in ("POST", "PUT", "PATCH") else None,
                method=method.upper(),
                headers=up_headers,
            )
            opener = self._build_opener(upstream_url)
            try:
                resp = opener.open(req, timeout=self._upstream_timeout_sec)
            except urllib.error.HTTPError as http_err:
                err_status = int(http_err.code)
                err_headers = http_err.headers
                try:
                    err_body_bytes = http_err.read()
                except Exception:
                    err_body_bytes = b""
                err_text = err_body_bytes.decode("utf-8", errors="replace")
                kind = _classify_http_error(err_status, err_text)

                if kind == "auth" and creds["mode"] == "oauth" and not did_auth_retry:
                    did_auth_retry = True
                    refreshed_creds = self._load_credentials(
                        account_id, allow_api_key=ctx.allow_api_key, force_refresh=True
                    )
                    if refreshed_creds is not None:
                        creds = refreshed_creds
                        continue

                if kind in ("quota", "auth", "transient"):
                    return kind, err_status, err_text, err_headers

                # Non-retryable client error (e.g. 400 invalid schema/model): forward directly downstream.
                handler.send_response(err_status)
                ct = (err_headers.get("Content-Type") if err_headers else None) or "application/json"
                handler.send_header("Content-Type", ct)
                handler.send_header("Content-Length", str(len(err_body_bytes)))
                handler.send_header("Connection", "close")
                handler.end_headers()
                if err_body_bytes:
                    handler.wfile.write(err_body_bytes)
                    handler.wfile.flush()
                return "forwarded", err_status, "", err_headers
            except Exception as net_exc:
                return "network", 502, redact_sensitive_text(str(net_exc)), None

            # Upstream returned 2xx. Inspect SSE pre-commit before flushing downstream.
            resp_headers = resp.headers
            try:
                ct = (resp_headers.get("Content-Type") or "").lower()
                is_sse = "text/event-stream" in ct or is_responses
                committed, err_kind, err_msg = self._stream_with_precommit_buffer(
                    handler,
                    resp,
                    account_id=account_id,
                    is_sse=is_sse,
                )
            finally:
                try:
                    resp.close()
                except Exception:
                    pass

            if committed:
                return "committed", 200, "", resp_headers

            # Pre-commit SSE error: safe to retry OAuth once or fail over without downstream ever seeing an error.
            if err_kind == "auth" and creds["mode"] == "oauth" and not did_auth_retry:
                did_auth_retry = True
                refreshed_creds = self._load_credentials(
                    account_id, allow_api_key=ctx.allow_api_key, force_refresh=True
                )
                if refreshed_creds is not None:
                    creds = refreshed_creds
                    continue

            outcome = "quota" if err_kind == "quota" else (err_kind or "transient")
            status = 429 if outcome == "quota" else 502
            return outcome, status, err_msg, resp_headers

    def _finalize_exhausted_or_error(
        self,
        handler: _LocalRouterHandler,
        ctx: RouteContext,
        prefs: dict[str, Any],
        *,
        is_quota_exhausted: bool,
        last_error_kind: str | None,
        last_status: int,
        last_error_text: str,
        tried_order: list[str],
        last_resets_at: int | None,
    ) -> None:
        """Persist terminal failure metadata on RouteContext and send the structured JSON error downstream."""
        safe_msg = redact_sensitive_text(last_error_text)[:300]
        if not is_quota_exhausted:
            err_code = last_error_kind or "upstream_error"
            http_status = last_status if last_status and last_status != 429 else 502
            with ctx.lock:
                ctx.pool_exhausted = False
                ctx.last_error_kind = err_code
                ctx.last_exhausted_accounts = list(tried_order)
                ctx.last_exhausted_resets_at = None
                ctx.last_exhausted_reason = safe_msg or f"Upstream request failed ({err_code})."
            self._send_json_response(
                handler,
                http_status,
                {
                    "error": {
                        "message": safe_msg or f"Upstream request failed across accounts ({err_code}).",
                        "type": err_code,
                        "code": err_code,
                        "agy_pool_exhausted": False,
                        "tried_accounts": list(tried_order),
                    }
                },
            )
            return

        # True full-pool quota exhaustion -> record structured state on RouteContext & return 429 so
        # client.py hands off to the sidebar's configured exhausted policy (ask_user / wait_reset / handback_local).
        configured = prefs.get("codex_accounts")
        pool_earliest_ts, _ = self._account_pool.earliest_reset_timestamp(configured)
        effective_reset = last_resets_at
        if isinstance(pool_earliest_ts, (int, float)) and pool_earliest_ts > time.time():
            effective_reset = int(pool_earliest_ts) if effective_reset is None else min(effective_reset, int(pool_earliest_ts))
        reset_hint = ""
        if effective_reset is not None:
            reset_iso = datetime.fromtimestamp(effective_reset, tz=timezone.utc).isoformat()
            reset_hint = f" Resets at {reset_iso}."
        final_msg = safe_msg or "All eligible Codex accounts reached usage limit."
        with ctx.lock:
            ctx.pool_exhausted = True
            ctx.last_error_kind = "quota"
            ctx.last_exhausted_accounts = list(tried_order)
            ctx.last_exhausted_resets_at = effective_reset
            ctx.last_exhausted_reason = final_msg

        self._send_json_response(
            handler,
            429,
            {
                "error": {
                    "message": f"Codex usage limit reached across all available accounts.{reset_hint} ({final_msg})",
                    "type": "usage_limit_reached",
                    "code": "usage_limit_reached",
                    "agy_pool_exhausted": True,
                    "tried_accounts": list(tried_order),
                    "resets_at": effective_reset,
                }
            },
        )

    def handle_http_request(self, handler: _LocalRouterHandler, method: str) -> None:
        resolved = self._resolve_request_route(handler)
        if resolved is None:
            return
        ctx, subpath = resolved

        try:
            raw_body = self._read_request_body(handler)
        except (TimeoutError, OSError) as exc:
            self._send_json_response(
                handler, 408, {"error": {"message": f"Request read timeout: {redact_sensitive_text(str(exc))}", "code": "request_timeout"}}
            )
            return
        if raw_body is None:
            self._send_json_response(handler, 413, {"error": {"message": "Request body too large", "code": "payload_too_large"}})
            return

        incoming_ce = handler.headers.get("Content-Encoding")
        is_responses = method.upper() == "POST" and "/responses" in subpath.split("?", 1)[0]
        prefs = self._get_prefs(ctx.session_key)
        start_routing_revision = self._account_pool.routing_revision()
        tried: set[str] = set()
        tried_order: list[str] = []
        reset_credit_attempted = False
        saw_quota_exhaustion = False
        had_non_quota_error = False
        last_error_kind: str | None = None
        last_select_reason: str | None = None
        last_status = 0
        last_error_text = ""
        last_resets_at: int | None = None
        with ctx.lock:
            initial_sticky = ctx.sticky_account_id
        force_switch = False

        max_attempts = max(4, len(self._account_pool.normalize_accounts(prefs.get("codex_accounts"))) * 2 + 2)
        for _ in range(max_attempts):
            account_id, switch_reason = self._select_next_account(
                ctx, prefs, tried=tried, force_switch=force_switch,
            )
            last_select_reason = switch_reason

            # Only try auto reset-credit when failure is purely quota exhaustion (never mixed with 503/401/manual_pause).
            is_quota_state = (not had_non_quota_error) and (
                saw_quota_exhaustion
                or (switch_reason in ("pool_exhausted", "pinned_exhausted") and self._pool_has_quota_exhaustion(prefs))
            )
            if account_id is None and is_quota_state and not reset_credit_attempted:
                reset_credit_attempted = True
                recovered_id = self._try_auto_reset_credit(ctx, prefs, tried_order)
                if recovered_id:
                    tried.discard(recovered_id)
                    prefs = self._get_prefs(ctx.session_key)
                    account_id = recovered_id
                    switch_reason = "reset_credit_recovered"

            if account_id is None:
                break

            creds = self._load_credentials(account_id, allow_api_key=ctx.allow_api_key, force_refresh=False)
            if creds is None:
                tried.add(account_id)
                if account_id not in tried_order:
                    tried_order.append(account_id)
                force_switch = True
                had_non_quota_error = True
                last_error_kind = "auth"
                last_status = 401
                last_error_text = f"Account '{account_id}' has no valid credentials."
                continue

            with ctx.lock:
                prev_account = ctx.sticky_account_id
                route_already_switched = ctx.has_switched
            is_cross_account = bool(
                route_already_switched
                or (initial_sticky and account_id != initial_sticky)
                or (prev_account and account_id != prev_account)
                or bool(tried)
            )
            upstream_url, is_chatgpt = self._resolve_upstream_url(subpath, creds["mode"])
            try:
                send_body, send_ce = self._prepare_upstream_body(
                    raw_body,
                    incoming_ce,
                    is_responses=is_responses,
                    is_cross_account_switch=is_cross_account,
                    target_account_id=account_id,
                    chatgpt_backend=is_chatgpt,
                )
            except PayloadTooLargeError as size_exc:
                self._send_json_response(
                    handler,
                    413,
                    {"error": {"message": str(size_exc), "code": "payload_too_large", "agy_pool_exhausted": False}},
                )
                return
            except _CrossAccountSanitizeError as san_exc:
                safe_san = redact_sensitive_text(str(san_exc))[:300]
                with ctx.lock:
                    ctx.pool_exhausted = False
                    ctx.last_error_kind = "sanitize_failed"
                    ctx.last_exhausted_reason = safe_san
                self._send_json_response(
                    handler,
                    422,
                    {
                        "error": {
                            "message": safe_san,
                            "type": "cross_account_sanitize_failed",
                            "code": "cross_account_sanitize_failed",
                            "agy_pool_exhausted": False,
                        }
                    },
                )
                return

            outcome, status, err_text, resp_headers = self._attempt_upstream_account(
                handler,
                ctx,
                method=method,
                upstream_url=upstream_url,
                is_responses=is_responses,
                send_body=send_body,
                send_ce=send_ce,
                creds=creds,
                account_id=account_id,
            )
            if outcome == "committed":
                self._record_route_switch(
                    ctx,
                    prefs,
                    from_account=prev_account,
                    to_account=account_id,
                    reason=switch_reason or ("failover" if tried else None),
                    start_routing_revision=start_routing_revision,
                )
                return
            if outcome == "forwarded":
                return

            if outcome == "quota":
                saw_quota_exhaustion = True
                last_error_kind = "quota"
                resets_at = self._record_upstream_quota(
                    account_id, resp_headers, mark_exhausted=True, error_text=err_text
                )
                if resets_at is not None:
                    last_resets_at = resets_at if last_resets_at is None else min(last_resets_at, resets_at)
                prefs = self._get_prefs(ctx.session_key)
            else:
                had_non_quota_error = True
                last_error_kind = outcome

            tried.add(account_id)
            if account_id not in tried_order:
                tried_order.append(account_id)
            force_switch = True
            last_status = status
            last_error_text = err_text

        is_quota_exhausted = (not had_non_quota_error) and (
            saw_quota_exhaustion
            or (
                last_select_reason in ("pool_exhausted", "pinned_exhausted", "rotation_disabled")
                and self._pool_has_quota_exhaustion(prefs)
            )
        )
        self._finalize_exhausted_or_error(
            handler,
            ctx,
            prefs,
            is_quota_exhausted=is_quota_exhausted,
            last_error_kind=last_error_kind,
            last_status=last_status,
            last_error_text=last_error_text,
            tried_order=tried_order,
            last_resets_at=last_resets_at,
        )
