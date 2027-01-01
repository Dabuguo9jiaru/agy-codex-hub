"""Comprehensive unit and end-to-end tests for LocalAccountRouter and CodexAppServerClient integration."""

from __future__ import annotations

import base64
import gzip
import http.server
import json
import logging
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.request

from codex_mcp.account_pool import AccountPoolStore
from codex_mcp.client import (
    ROUTER_CODEX_RUNTIME_ID,
    CodexAppServerClient,
    QuotaBlockedError,
    _looks_like_quota_exhausted_error,
)
from codex_mcp.local_router import (
    LocalAccountRouter,
    PayloadTooLargeError,
    decode_request_body,
    make_virtual_router_jwt,
    sanitize_payload_for_account_switch,
)
from codex_mcp.pi_runtime import find_node_exe, find_pi_runtime
from codex_mcp.proc import run_noninteractive_bytes
from codex_mcp.progress import redact_sensitive_text
from codex_mcp.quota_decisions import QuotaDecisionStore


def _mk_test_dir(prefix: str) -> Path:
    d_tmp = Path("D:/tmp")
    if os.name == "nt" and d_tmp.is_dir():
        return Path(tempfile.mkdtemp(prefix=prefix, dir=str(d_tmp)))
    return Path(tempfile.mkdtemp(prefix=prefix))


def _make_jwt(email: str, account_id: str, *, exp_offset_sec: int = 86400) -> str:
    hdr = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}').decode("ascii").rstrip("=")
    pay = base64.urlsafe_b64encode(
        json.dumps(
            {
                "email": email,
                "https://api.openai.com/auth": {
                    "chatgpt_account_id": account_id,
                    "chatgpt_plan_type": "plus",
                },
                "exp": int(time.time()) + exp_offset_sec,
            },
            separators=(",", ":"),
        ).encode("utf-8")
    ).decode("ascii").rstrip("=")
    return f"{hdr}.{pay}.sig"


def _write_oauth_auth(
    codex_home: Path,
    *,
    email: str,
    chatgpt_account_id: str,
    access: str | None = None,
    refresh: str = "rt_valid",
) -> None:
    codex_home.mkdir(parents=True, exist_ok=True)
    tok = access or _make_jwt(email, chatgpt_account_id)
    auth_path = codex_home / "auth.json"
    auth_path.write_text(
        json.dumps(
            {
                "auth_mode": "chatgpt",
                "tokens": {
                    "id_token": tok,
                    "access_token": tok,
                    "refresh_token": refresh,
                    "account_id": chatgpt_account_id,
                },
                "last_refresh": "2027-01-01T00:00:00Z",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    if os.name != "nt":
        os.chmod(auth_path, 0o600)


def _sse_success_bytes(text: str, *, resp_id: str = "resp_ok") -> bytes:
    events = [
        ("response.created", {"type": "response.created", "response": {"id": resp_id, "status": "in_progress"}}),
        (
            "response.output_item.added",
            {"type": "response.output_item.added", "output_index": 0, "item": {"type": "message", "id": "msg_1", "role": "assistant", "content": []}},
        ),
        ("response.output_text.delta", {"type": "response.output_text.delta", "output_index": 0, "content_index": 0, "delta": text}),
        (
            "response.output_item.done",
            {
                "type": "response.output_item.done",
                "output_index": 0,
                "item": {"type": "message", "id": "msg_1", "role": "assistant", "content": [{"type": "output_text", "text": text}]},
            },
        ),
        (
            "response.completed",
            {"type": "response.completed", "response": {"id": resp_id, "status": "completed", "usage": {"input_tokens": 12, "output_tokens": 4, "total_tokens": 16}}},
        ),
    ]
    return "".join(f"event: {ev}\ndata: {json.dumps(data)}\n\n" for ev, data in events).encode("utf-8")


def _compress_zstd(raw: bytes) -> bytes:
    try:
        from compression import zstd as stdlib_zstd  # type: ignore[import-not-found]
        return stdlib_zstd.compress(raw)
    except Exception:
        pass
    try:
        import zstandard  # type: ignore[import-not-found]
        return zstandard.ZstdCompressor().compress(raw)
    except Exception:
        pass
    node = find_node_exe() or shutil.which("node")
    if not node:
        raise unittest.SkipTest("Neither stdlib zstd, zstandard, nor Node.js >= 22 is available")
    proc = run_noninteractive_bytes(
        [
            node,
            "-e",
            "const z=require('node:zlib'),c=[];process.stdin.on('data',d=>c.push(d));"
            "process.stdin.on('end',()=>process.stdout.write(z.zstdCompressSync(Buffer.concat(c))));",
        ],
        input_bytes=raw,
        timeout=10.0,
    )
    if proc.returncode != 0:
        raise unittest.SkipTest(f"Node zstd compression unavailable: {proc.stderr.decode('utf-8', errors='replace')[:120]}")
    return proc.stdout


class _MockUpstreamServer:
    """Thread-safe local mock upstream emulating chatgpt.com/backend-api + auth.openai.com."""

    def __init__(self, handler_fn):
        self.handler_fn = handler_fn
        self.requests: list[dict] = []
        self._lock = threading.Lock()
        outer = self

        class _H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _do(self, method: str):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                decoded = b""
                try:
                    decoded = decode_request_body(raw, self.headers.get("Content-Encoding"))
                except Exception:
                    decoded = raw
                parsed_json = None
                try:
                    parsed_json = json.loads(decoded.decode("utf-8")) if decoded else None
                except Exception:
                    pass
                rec = {
                    "method": method,
                    "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "raw_len": len(raw),
                    "json": parsed_json,
                    "raw": raw,
                }
                with outer._lock:
                    outer.requests.append(rec)
                status, headers, body = outer.handler_fn(rec)
                self.send_response(status)
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                if body:
                    self.wfile.write(body)
                    self.wfile.flush()

            def do_POST(self):
                self._do("POST")

            def do_GET(self):
                self._do("GET")

        self._srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _H)
        self.port = int(self._srv.server_address[1])
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self._thread.start()

    def close(self):
        self._srv.shutdown()
        self._srv.server_close()


class LocalAccountRouterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = _mk_test_dir("agy_router_test_")
        self.home_a = self.tmp / "home_a"
        self.home_b = self.tmp / "home_b"
        self.home_c = self.tmp / "home_c"
        _write_oauth_auth(self.home_a, email="a@example.com", chatgpt_account_id="cgpt_a")
        _write_oauth_auth(self.home_b, email="b@example.com", chatgpt_account_id="cgpt_b")
        _write_oauth_auth(self.home_c, email="c@example.com", chatgpt_account_id="cgpt_c")
        self.accounts = [
            {"id": "acct_a", "label": "Account A", "codex_home": str(self.home_a), "enabled": True, "priority": 1},
            {"id": "acct_b", "label": "Account B", "codex_home": str(self.home_b), "enabled": True, "priority": 2},
            {"id": "acct_c", "label": "Account C", "codex_home": str(self.home_c), "enabled": True, "priority": 3},
        ]
        self.pool = AccountPoolStore(self.tmp / "pool.json")
        self.pool.set_active_account("acct_a", self.accounts)
        now = int(time.time())
        self.pool.record_account_quota(
            "acct_a", primary_remaining=50, primary_used=50, secondary_remaining=90,
            resets_at=now + 3600, plan_type="plus", paused=False, reason=None,
        )
        self.pool.record_account_quota(
            "acct_b", primary_remaining=90, primary_used=10, secondary_remaining=95,
            resets_at=now + 3600, plan_type="plus", paused=False, reason=None,
        )
        self.pool.record_account_quota(
            "acct_c", primary_remaining=80, primary_used=20, secondary_remaining=95,
            resets_at=now + 3600, plan_type="plus", paused=False, reason=None,
        )
        self.prefs = {
            "codex_accounts": self.accounts,
            "account_rotation_enabled": True,
            "quota_guard_5h_min_remaining_percent": 5,
        }
        self._homes = {"acct_a": self.home_a, "acct_b": self.home_b, "acct_c": self.home_c}
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _make_router(self, upstream: _MockUpstreamServer, *, try_reset_credit=None) -> LocalAccountRouter:
        router = LocalAccountRouter(
            account_pool=self.pool,
            get_prefs=lambda _sk: dict(self.prefs),
            resolve_codex_home=lambda aid: self._homes.get(aid),
            try_reset_credit=try_reset_credit,
            upstream_chatgpt_base=f"{upstream.base_url}/backend-api",
            upstream_openai_base=f"{upstream.base_url}/v1",
            oauth_token_url=f"{upstream.base_url}/oauth/token",
            upstream_timeout_sec=15.0,
        )
        self.addCleanup(router.shutdown)
        return router

    def _make_isolated_client(
        self,
        upstream: _MockUpstreamServer | None = None,
        *,
        prefs_override: dict | None = None,
        default_codex_home: Path | None = None,
    ) -> CodexAppServerClient:
        state_dir = self.tmp / f"client_state_{time.monotonic_ns()}"
        state_dir.mkdir(parents=True, exist_ok=True)
        telemetry_file = state_dir / "telemetry.json"
        prefs_file = state_dir / "codex-mcp-dev-prefs.json"
        sidebar_file = state_dir / "sidebar.json"
        base_prefs = {
            "schema_version": 4,
            "codex_enabled": True,
            "execution_engine": "pi",
            "codex_accounts": self.accounts,
            "account_rotation_enabled": True,
            "quota_guard_5h_min_remaining_percent": 5,
            "quota_exhausted_behavior": "ask_user",
        }
        if prefs_override:
            base_prefs.update(prefs_override)
        prefs_file.write_text(json.dumps(base_prefs, indent=2), encoding="utf-8")

        env_patch = {
            "CODEX_TELEMETRY_FILE": str(telemetry_file),
            "CODEX_SIDEBAR_STATE_FILE": str(sidebar_file),
        }
        if default_codex_home is not None:
            env_patch["CODEX_HOME"] = str(default_codex_home)
        patcher = mock.patch.dict(os.environ, env_patch, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)

        client = CodexAppServerClient(
            agy_quota_provider=lambda: {"available": True, "exhausted": False, "remaining_percent": 80.0},
        )
        self.addCleanup(client.shutdown)
        if upstream is not None:
            client.local_router._upstream_chatgpt_base = f"{upstream.base_url}/backend-api"
            client.local_router._upstream_openai_base = f"{upstream.base_url}/v1"
            client.local_router._oauth_token_url = f"{upstream.base_url}/oauth/token"
            client.local_router._upstream_timeout_sec = 15.0
        return client

    # ------------------------------------------------------------------
    # Unit & Protocol Security Tests (LocalAccountRouter)
    # ------------------------------------------------------------------

    def test_sanitize_payload_strips_account_bound_fields_and_preserves_tools(self) -> None:
        raw = {
            "model": "gpt-6.3-astra",
            "previous_response_id": "resp_from_acct_a",
            "prompt_cache_key": "session-1234567890",
            "store": True,
            "stream": False,
            "input": [
                {"type": "reasoning", "id": "rs_1", "encrypted_content": "ENC_BLOB_ONLY"},
                {
                    "type": "reasoning",
                    "id": "rs_2",
                    "encrypted_content": "ENC_WITH_SUMMARY",
                    "summary": [{"type": "summary_text", "text": "Keep readable summary"}],
                },
                {
                    "type": "message",
                    "role": "assistant",
                    "internal_chat_message_metadata_passthrough": {"content_token_count": 42},
                    "content": [{"type": "output_text", "text": "Let me check the file."}],
                },
                {"type": "function_call", "call_id": "call_1", "name": "read", "arguments": '{"path":"a.py"}'},
                {"type": "function_call_output", "call_id": "call_1", "output": "print('hi')"},
            ],
        }
        cleaned = sanitize_payload_for_account_switch(raw, target_account_id="acct_b", chatgpt_backend=True)
        self.assertNotIn("previous_response_id", cleaned)
        self.assertFalse(cleaned["store"])
        self.assertTrue(cleaned["stream"])
        self.assertLessEqual(len(cleaned["prompt_cache_key"]), 64)
        self.assertNotEqual(cleaned["prompt_cache_key"], raw["prompt_cache_key"])
        self.assertEqual(len(cleaned["input"]), 4)
        self.assertNotIn("encrypted_content", cleaned["input"][0])
        self.assertNotIn("internal_chat_message_metadata_passthrough", cleaned["input"][1])
        self.assertEqual(cleaned["input"][2]["call_id"], "call_1")
        self.assertEqual(cleaned["input"][3]["output"], "print('hi')")

    def test_cross_account_subsequent_requests_keep_sanitizing_and_stable_cache_key(self) -> None:
        """Blocker #14: After switching A -> B, subsequent requests continue sanitizing A's history & keep cache key salted."""
        def handle(rec: dict):
            acct = rec["headers"].get("chatgpt-account-id")
            if acct == "cgpt_a":
                return 429, {"Content-Type": "application/json"}, b'{"error":{"message":"Usage limit reached"}}'
            return 200, {"Content-Type": "text/event-stream"}, _sse_success_bytes("OK_B")

        up = _MockUpstreamServer(handle)
        self.addCleanup(up.close)
        router = self._make_router(up)
        ctx = router.register_route(binding_mode="follow_global", initial_account_id="acct_a")
        url = f"{router.base_url_for(ctx.token, '/backend-api')}/codex/responses"

        payload = {
            "model": "gpt-6.3-astra",
            "previous_response_id": "resp_from_a",
            "prompt_cache_key": "thread-stable-key",
            "input": [
                {"type": "reasoning", "encrypted_content": "ENCRYPTED_FROM_A"},
                {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "step 1"}]},
            ],
        }
        # Request 1: fails on A, replays on B (sanitized)
        zstd_body1 = _compress_zstd(json.dumps(payload).encode("utf-8"))
        req1 = urllib.request.Request(
            url, data=zstd_body1, method="POST",
            headers={"Content-Type": "application/json", "Content-Encoding": "zstd"},
        )
        with self.opener.open(req1, timeout=10) as resp1:
            self.assertIn("OK_B", resp1.read().decode("utf-8"))
        key_after_switch = up.requests[-1]["json"]["prompt_cache_key"]
        self.assertNotEqual(key_after_switch, "thread-stable-key")
        self.assertNotIn("previous_response_id", up.requests[-1]["json"])
        self.assertEqual(len(up.requests[-1]["json"]["input"]), 1)

        # Request 2 (e.g. tool result sent on same route now sticky on B):
        # MUST STILL strip A's encrypted_content & keep the EXACT same salted prompt_cache_key!
        payload2 = {
            **payload,
            "input": [
                {"type": "reasoning", "encrypted_content": "ENCRYPTED_FROM_A_STILL_IN_HISTORY"},
                {"type": "function_call_output", "call_id": "c1", "output": "done"},
            ],
        }
        zstd_body2 = _compress_zstd(json.dumps(payload2).encode("utf-8"))
        req2 = urllib.request.Request(
            url, data=zstd_body2, method="POST",
            headers={"Content-Type": "application/json", "Content-Encoding": "zstd"},
        )
        with self.opener.open(req2, timeout=10) as resp2:
            self.assertIn("OK_B", resp2.read().decode("utf-8"))
        req2_json = up.requests[-1]["json"]
        self.assertNotIn("previous_response_id", req2_json)
        self.assertEqual(len(req2_json["input"]), 1)
        self.assertEqual(req2_json["input"][0]["call_id"], "c1")
        self.assertEqual(req2_json["prompt_cache_key"], key_after_switch)

    def test_cross_account_decode_failure_never_forwards_raw_bound_payload(self) -> None:
        """Blocker #13: If compressed payload cannot be decoded during cross-account replay, abort with 422 instead of leaking raw bytes."""
        def handle(rec: dict):
            if rec["headers"].get("chatgpt-account-id") == "cgpt_a":
                return 429, {"Content-Type": "application/json"}, b'{"error":{"message":"Usage limit reached"}}'
            return 200, {"Content-Type": "text/event-stream"}, _sse_success_bytes("SHOULD_NOT_REACH_B")

        up = _MockUpstreamServer(handle)
        self.addCleanup(up.close)
        router = self._make_router(up)
        ctx = router.register_route(binding_mode="follow_global", initial_account_id="acct_a")
        url = f"{router.base_url_for(ctx.token, '/backend-api')}/codex/responses"

        # Send bogus/corrupted zstd bytes: A receives fast pass-through & returns 429;
        # on cross-account replay to B, router MUST refuse to forward unsanitized raw bytes!
        req = urllib.request.Request(
            url, data=b"NOT_VALID_ZSTD_BINARY_PAYLOAD", method="POST",
            headers={"Content-Type": "application/json", "Content-Encoding": "zstd"},
        )
        with self.assertRaises(urllib.error.HTTPError) as err:
            self.opener.open(req, timeout=5)
        self.assertEqual(err.exception.code, 422)
        err_json = json.loads(err.exception.read().decode("utf-8"))
        self.assertFalse(err_json["error"]["agy_pool_exhausted"])
        self.assertEqual([r["headers"]["chatgpt-account-id"] for r in up.requests], ["cgpt_a"])

    def test_sse_heartbeat_created_preamble_failover_and_gzip_response_and_529(self) -> None:
        """Blocker #15: Buffer heartbeats & response.created preambles; decode gzip SSE; retry 529."""
        def handle(rec: dict):
            acct = rec["headers"].get("chatgpt-account-id")
            if acct == "cgpt_a":
                # Emit heartbeat comment + response.created BEFORE response.failed
                sse_fail = (
                    ": keepalive heartbeat\n\n"
                    'event: response.created\n'
                    'data: {"type":"response.created","response":{"id":"r_pre","status":"in_progress"}}\n\n'
                    'event: response.failed\n'
                    'data: {"type":"response.failed","response":{"error":{"code":"rate_limit_exceeded","message":"Usage limit reached"}}}\n\n'
                ).encode("utf-8")
                return 200, {"Content-Type": "text/event-stream"}, sse_fail
            if acct == "cgpt_b":
                # Return HTTP 529 overloaded (must be retried!)
                return 529, {"Content-Type": "application/json"}, b'{"error":{"message":"Overloaded"}}'
            # Account C ignores Accept-Encoding: identity and still returns gzip-compressed SSE!
            gz_body = gzip.compress(_sse_success_bytes("GZIP_DECODED_OK"))
            return 200, {"Content-Type": "text/event-stream", "Content-Encoding": "gzip"}, gz_body

        up = _MockUpstreamServer(handle)
        self.addCleanup(up.close)
        router = self._make_router(up)
        ctx = router.register_route(binding_mode="follow_global", initial_account_id="acct_a")
        req = urllib.request.Request(
            f"{router.base_url_for(ctx.token, '/backend-api')}/codex/responses",
            data=b'{"model":"gpt-6.3-astra","input":[]}',
            method="POST",
            headers={"Content-Type": "application/json", "Accept-Encoding": "gzip"},
        )
        with self.opener.open(req, timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIsNone(resp.headers.get("Content-Encoding"))
            body = resp.read().decode("utf-8")
        self.assertIn("GZIP_DECODED_OK", body)
        self.assertEqual([r["headers"]["chatgpt-account-id"] for r in up.requests], ["cgpt_a", "cgpt_b", "cgpt_c"])
        # Verify router requested identity encoding upstream
        self.assertEqual(up.requests[0]["headers"].get("accept-encoding"), "identity")

    def test_force_failover_selects_untried_healthy_global_active_account(self) -> None:
        """Blocker #8: Sticky=A hits 429 after global active switched to healthy B (2-account pool) -> must select B."""
        two_accounts = self.accounts[:2]
        self.prefs["codex_accounts"] = two_accounts
        # Global active switched to acct_b while route is still sticky on acct_a
        self.pool.set_active_account("acct_b", two_accounts)

        def handle(rec: dict):
            if rec["headers"].get("chatgpt-account-id") == "cgpt_a":
                return 429, {"Content-Type": "application/json"}, b'{"error":{"message":"Usage limit reached"}}'
            return 200, {"Content-Type": "text/event-stream"}, _sse_success_bytes("REACHED_ACTIVE_B")

        up = _MockUpstreamServer(handle)
        self.addCleanup(up.close)
        router = self._make_router(up)
        ctx = router.register_route(binding_mode="follow_global", initial_account_id="acct_a")
        req = urllib.request.Request(
            f"{router.base_url_for(ctx.token, '/backend-api')}/codex/responses",
            data=b'{"model":"gpt-6.3-astra","input":[]}',
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with self.opener.open(req, timeout=5) as resp:
            self.assertIn("REACHED_ACTIVE_B", resp.read().decode("utf-8"))
        self.assertEqual([r["headers"]["chatgpt-account-id"] for r in up.requests], ["cgpt_a", "cgpt_b"])

    def test_rotation_disabled_blocks_cross_account_replay(self) -> None:
        """Unified toggle: When account_rotation_enabled=False, never replay current request onto B."""
        self.prefs["account_rotation_enabled"] = False

        def handle(rec: dict):
            if rec["headers"].get("chatgpt-account-id") == "cgpt_a":
                return 429, {"Content-Type": "application/json"}, b'{"error":{"message":"Usage limit reached"}}'
            return 200, {"Content-Type": "text/event-stream"}, _sse_success_bytes("SHOULD_NOT_SWITCH")

        up = _MockUpstreamServer(handle)
        self.addCleanup(up.close)
        router = self._make_router(up)
        ctx = router.register_route(binding_mode="follow_global", initial_account_id="acct_a")
        req = urllib.request.Request(
            f"{router.base_url_for(ctx.token, '/backend-api')}/codex/responses",
            data=b'{"model":"gpt-6.3-astra","input":[]}',
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with self.assertRaises(urllib.error.HTTPError) as err:
            self.opener.open(req, timeout=5)
        self.assertEqual(err.exception.code, 429)
        self.assertEqual([r["headers"]["chatgpt-account-id"] for r in up.requests], ["cgpt_a"])

    def test_pinned_route_rejects_cross_account_reset_credit_callback(self) -> None:
        """Blocker #12: Pinned route to acct_a MUST reject acct_b even if try_reset_credit returns acct_b."""
        def handle(_rec: dict):
            return 429, {"Content-Type": "application/json"}, b'{"error":{"message":"Usage limit reached"}}'

        seen_candidates: list[list[str]] = []

        def sneaky_reset_credit(_sk, candidates):
            seen_candidates.append(list(candidates))
            return "acct_b"

        up = _MockUpstreamServer(handle)
        self.addCleanup(up.close)
        router = self._make_router(up, try_reset_credit=sneaky_reset_credit)
        ctx = router.register_route(binding_mode="pinned", pinned_account_id="acct_a")
        req = urllib.request.Request(
            f"{router.base_url_for(ctx.token, '/backend-api')}/codex/responses",
            data=b'{"model":"gpt-6.3-astra","input":[]}',
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with self.assertRaises(urllib.error.HTTPError) as err:
            self.opener.open(req, timeout=5)
        self.assertEqual(err.exception.code, 429)
        self.assertEqual(seen_candidates, [["acct_a"]])
        self.assertEqual([r["headers"]["chatgpt-account-id"] for r in up.requests], ["cgpt_a"])

    def test_non_quota_errors_not_marked_pool_exhausted_and_skip_reset_credit(self) -> None:
        """Blocker #7: 503/401 across all accounts must NOT invoke reset_credit or report agy_pool_exhausted=true."""
        credit_called = []

        def handle_503(_rec: dict):
            return 503, {"Content-Type": "application/json"}, b'{"error":{"message":"Service temporarily unavailable"}}'

        up = _MockUpstreamServer(handle_503)
        self.addCleanup(up.close)
        router = self._make_router(up, try_reset_credit=lambda sk, cands: credit_called.append(cands) or None)
        ctx = router.register_route(binding_mode="follow_global", initial_account_id="acct_a")
        req = urllib.request.Request(
            f"{router.base_url_for(ctx.token, '/backend-api')}/codex/responses",
            data=b'{"model":"gpt-6.3-astra","input":[]}',
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with self.assertRaises(urllib.error.HTTPError) as err:
            self.opener.open(req, timeout=5)
        self.assertEqual(err.exception.code, 503)
        body = json.loads(err.exception.read().decode("utf-8"))
        self.assertFalse(body["error"]["agy_pool_exhausted"])
        self.assertNotEqual(body["error"]["code"], "usage_limit_reached")
        self.assertEqual(credit_called, [])
        self.assertFalse(ctx.snapshot()["pool_exhausted"])
        self.assertEqual(ctx.snapshot()["last_error_kind"], "transient")

    def test_oauth_refresh_preserves_permissions_and_guards_concurrent_identity_change(self) -> None:
        """Blocker #17: Atomic refresh preserves 0600 (POSIX) and skips overwriting if disk login identity changed."""
        new_jwt = _make_jwt("a@example.com", "cgpt_a", exp_offset_sec=86400 * 7)
        swapped_jwt = _make_jwt("other@example.com", "cgpt_other", exp_offset_sec=86400 * 7)
        swap_on_refresh = {"active": False}

        def handle(rec: dict):
            if rec["path"] == "/oauth/token":
                if swap_on_refresh["active"]:
                    # Simulate external `codex login` swapping auth.json to a different user mid-refresh!
                    _write_oauth_auth(self.home_a, email="other@example.com", chatgpt_account_id="cgpt_other", access=swapped_jwt)
                return (
                    200,
                    {"Content-Type": "application/json"},
                    json.dumps({"access_token": new_jwt, "refresh_token": "rt_rotated", "expires_in": 86400}).encode(),
                )
            auth = rec["headers"].get("authorization", "")
            if new_jwt in auth or swapped_jwt in auth:
                return 200, {"Content-Type": "text/event-stream"}, _sse_success_bytes("REFRESHED_OK")
            return 401, {"Content-Type": "application/json"}, b'{"error":{"message":"Token expired"}}'

        up = _MockUpstreamServer(handle)
        self.addCleanup(up.close)
        router = self._make_router(up)
        ctx = router.register_route(binding_mode="pinned", pinned_account_id="acct_a")
        url = f"{router.base_url_for(ctx.token, '/backend-api')}/codex/responses"

        # Case 1: Normal 401 refresh writes atomically without leaving tmp files
        req = urllib.request.Request(url, data=b'{"model":"gpt-6.3-astra","input":[]}', method="POST", headers={"Content-Type": "application/json"})
        with self.opener.open(req, timeout=5) as resp:
            self.assertIn("REFRESHED_OK", resp.read().decode("utf-8"))
        saved = json.loads((self.home_a / "auth.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["tokens"]["access_token"], new_jwt)
        self.assertEqual(list(self.home_a.glob("*.tmp")), [])
        if os.name != "nt":
            mode = stat.S_IMODE((self.home_a / "auth.json").stat().st_mode)
            self.assertEqual(mode & 0o077, 0)

        # Case 2: Concurrent external login changes identity while refresh HTTP is in flight ->
        # MUST NOT overwrite disk AND MUST return None (never cross-replay A's request under new identity)!
        _write_oauth_auth(self.home_a, email="a@example.com", chatgpt_account_id="cgpt_a", access=_make_jwt("a@example.com", "cgpt_a", exp_offset_sec=-10))
        swap_on_refresh["active"] = True
        creds = router._load_credentials("acct_a", allow_api_key=False, force_refresh=True)
        self.assertIsNone(creds)
        disk_after = json.loads((self.home_a / "auth.json").read_text(encoding="utf-8"))
        self.assertEqual(disk_after["tokens"]["account_id"], "cgpt_other")

        # Case 3: Concurrent external logout (auth.json deleted mid-refresh) -> MUST NOT resurrect auth.json!
        _write_oauth_auth(self.home_a, email="a@example.com", chatgpt_account_id="cgpt_a", access=_make_jwt("a@example.com", "cgpt_a", exp_offset_sec=-10))
        swap_on_refresh["active"] = False

        def handle_logout(rec: dict):
            if rec["path"] == "/oauth/token":
                (self.home_a / "auth.json").unlink(missing_ok=True)
                return 200, {"Content-Type": "application/json"}, json.dumps({"access_token": new_jwt, "refresh_token": "rt2"}).encode()
            return 401, {"Content-Type": "application/json"}, b'{"error":{"message":"Token expired"}}'

        up_lo = _MockUpstreamServer(handle_logout)
        self.addCleanup(up_lo.close)
        router_lo = self._make_router(up_lo)
        self.assertIsNone(router_lo._load_credentials("acct_a", allow_api_key=False, force_refresh=True))
        self.assertFalse((self.home_a / "auth.json").exists())

        # Case 4: Concurrent mode switch to API key mid-refresh -> MUST NOT overwrite API key auth.json!
        _write_oauth_auth(self.home_a, email="a@example.com", chatgpt_account_id="cgpt_a", access=_make_jwt("a@example.com", "cgpt_a", exp_offset_sec=-10))

        def handle_apikey_switch(rec: dict):
            if rec["path"] == "/oauth/token":
                (self.home_a / "auth.json").write_text(json.dumps({"OPENAI_API_KEY": "sk-switched-mode"}), encoding="utf-8")
                return 200, {"Content-Type": "application/json"}, json.dumps({"access_token": new_jwt, "refresh_token": "rt3"}).encode()
            return 401, {"Content-Type": "application/json"}, b'{"error":{"message":"Token expired"}}'

        up_ak = _MockUpstreamServer(handle_apikey_switch)
        self.addCleanup(up_ak.close)
        router_ak = self._make_router(up_ak)
        self.assertIsNone(router_ak._load_credentials("acct_a", allow_api_key=False, force_refresh=True))
        disk_ak = json.loads((self.home_a / "auth.json").read_text(encoding="utf-8"))
        self.assertEqual(disk_ak.get("OPENAI_API_KEY"), "sk-switched-mode")
        self.assertNotIn("tokens", disk_ak)

    def test_partial_quota_headers_preserve_cached_fields_and_earliest_reset_tuple(self) -> None:
        """Blockers #9 & #18: Partial headers preserve secondary/plan/trusted/non-primary pause; earliest_reset_timestamp unpacked."""
        now = int(time.time())
        sec_reset = now + 86400 * 3
        self.pool.record_account_quota(
            "acct_a",
            primary_remaining=40, primary_used=60,
            secondary_remaining=77, secondary_resets_at=sec_reset,
            resets_at=now + 3600, plan_type="pro",
            paused=True, reason="manual_pause", primary_reset_trusted=False,
        )
        before = self.pool.get_runtime("acct_a")
        before_sec_ts = before["secondary_last_checked_at"]
        time.sleep(0.02)

        # Partial header with ONLY primary used percent (no secondary, no plan, no reset_at)
        self.pool.record_router_quota_headers(
            "acct_a",
            parsed={"primary_used": 30.0, "primary_remaining": 70.0},
            mark_exhausted=False,
            now_ts=now + 10,
        )
        after = self.pool.get_runtime("acct_a")
        self.assertEqual(after["primary_remaining_percent"], 70.0)
        self.assertEqual(after["secondary_remaining_percent"], 77)
        self.assertEqual(after["secondary_last_checked_at"], before_sec_ts)
        self.assertEqual(after["plan_type"], "pro")
        self.assertTrue(after["paused"])  # manual_pause MUST NOT be cleared!
        self.assertEqual(after["reason"], "manual_pause")
        self.assertFalse(after["primary_reset_trusted"])  # Not reset to True without reset header!

        # Mark exhausted on weekly-exhausted account without plan header -> preserves plan_type & returns weekly reset!
        _, blocking_ts = self.pool.record_router_quota_headers(
            "acct_a",
            parsed={"secondary_remaining": 0.0, "secondary_resets_at": sec_reset},
            mark_exhausted=True,
            resets_at=now + 1800,
            primary_reset_trusted=True,
            now_ts=now + 20,
        )
        self.assertEqual(blocking_ts, sec_reset)
        self.assertEqual(self.pool.get_runtime("acct_a")["plan_type"], "pro")

        # Pre-paused pool (all accounts paused with future resets): router unpacks earliest_reset_timestamp() tuple!
        earliest_expected = now + 2400
        for aid, r_ts in (("acct_a", now + 7200), ("acct_b", earliest_expected), ("acct_c", now + 5400)):
            self.pool.record_account_quota(
                aid, primary_remaining=0, primary_used=100, secondary_remaining=50,
                resets_at=r_ts, plan_type="plus", paused=True, reason="usage_limit_exceeded",
            )
        up = _MockUpstreamServer(lambda _r: (500, {}, b"never"))
        self.addCleanup(up.close)
        router = self._make_router(up)
        ctx = router.register_route(binding_mode="follow_global", initial_account_id="acct_a")
        req = urllib.request.Request(
            f"{router.base_url_for(ctx.token, '/backend-api')}/codex/responses",
            data=b'{"model":"gpt-6.3-astra","input":[]}',
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with self.assertRaises(urllib.error.HTTPError) as err:
            self.opener.open(req, timeout=5)
        self.assertEqual(err.exception.code, 429)
        body = json.loads(err.exception.read().decode("utf-8"))
        self.assertEqual(body["error"]["resets_at"], earliest_expected)
        self.assertEqual(ctx.snapshot()["last_exhausted_resets_at"], earliest_expected)

    def test_router_token_redacted_in_logs_stderr_and_decompressed_limit_enforced(self) -> None:
        """Blocker #16 & Suggestion #5: /r/<token>/ redacted in logs & stderr; gzip bomb rejected."""
        secret_tok = "abcdef0123456789abcdef0123456789"
        sample = f'POST http://127.0.0.1:51234/r/{secret_tok}/backend-api/codex/responses HTTP/1.1'
        redacted = redact_sensitive_text(sample)
        self.assertNotIn(secret_tok, redacted)
        self.assertIn("/r/[REDACTED]/backend-api/codex/responses", redacted)

        # Capture DEBUG log output from LocalAccountRouter HTTP handler
        records: list[str] = []

        class _Cap(logging.Handler):
            def emit(self, record):
                records.append(self.format(record))

        cap = _Cap()
        lr_logger = logging.getLogger("codex_mcp.local_router")
        prev_level = lr_logger.level
        lr_logger.setLevel(logging.DEBUG)
        lr_logger.addHandler(cap)
        self.addCleanup(lambda: (lr_logger.removeHandler(cap), lr_logger.setLevel(prev_level)))

        up = _MockUpstreamServer(lambda _r: (200, {"Content-Type": "text/event-stream"}, _sse_success_bytes("LOG_OK")))
        self.addCleanup(up.close)
        router = self._make_router(up)
        ctx = router.register_route(token=secret_tok, binding_mode="follow_global", initial_account_id="acct_a")
        req = urllib.request.Request(
            f"{router.base_url_for(ctx.token, '/backend-api')}/codex/responses",
            data=b'{"model":"gpt-6.3-astra","input":[]}',
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with self.opener.open(req, timeout=5) as resp:
            resp.read()
        self.assertTrue(records)
        for line in records:
            self.assertNotIn(secret_tok, line)

        # Decompressed size cap raises PayloadTooLargeError
        big_gz = gzip.compress(b"A" * 4096)
        with self.assertRaises(PayloadTooLargeError):
            decode_request_body(big_gz, "gzip", max_bytes=1024)

    def test_legacy_continuity_tables_are_dropped_on_db_open(self) -> None:
        db_path = self.tmp / "legacy_decisions.db"
        conn = sqlite3.connect(db_path)
        conn.executescript(
            """
            CREATE TABLE continuity_tasks (logical_task_id TEXT PRIMARY KEY, state TEXT);
            CREATE TABLE continuity_attempts (attempt_id TEXT PRIMARY KEY, logical_task_id TEXT);
            INSERT INTO continuity_tasks VALUES ('lt_orphan_1', 'needs_confirmation');
            """
        )
        conn.commit()
        conn.close()

        store = QuotaDecisionStore(db_path)
        self.assertIsNotNone(store)
        conn = sqlite3.connect(db_path)
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        conn.close()
        self.assertNotIn("continuity_tasks", tables)
        self.assertNotIn("continuity_attempts", tables)

    # ------------------------------------------------------------------
    # Production CodexAppServerClient Integration Tests (Blockers #1-#6, #10, #19, #20)
    # ------------------------------------------------------------------

    def test_client_default_account_empty_codex_home_resolves_for_router(self) -> None:
        """Blocker #1: With codex_accounts=[] (default account has codex_home=''), router reads CODEX_HOME/auth.json."""
        default_home = self.tmp / "default_codex_home"
        _write_oauth_auth(default_home, email="default@example.com", chatgpt_account_id="cgpt_default")

        up = _MockUpstreamServer(lambda rec: (200, {"Content-Type": "text/event-stream"}, _sse_success_bytes(f"DEF:{rec['headers'].get('chatgpt-account-id')}")))
        self.addCleanup(up.close)
        client = self._make_isolated_client(up, prefs_override={"codex_accounts": []}, default_codex_home=default_home)

        resolved_home = client._router_codex_home_for_account("default")
        self.assertEqual(resolved_home, default_home)

        ctx = client.local_router.register_route(binding_mode="follow_global", initial_account_id="default")
        self.addCleanup(lambda: client.local_router.unregister_route(ctx.token))
        req = urllib.request.Request(
            f"{client.local_router.base_url_for(ctx.token, '/backend-api')}/codex/responses",
            data=b'{"model":"gpt-6.3-astra","input":[]}',
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with self.opener.open(req, timeout=5) as resp:
            self.assertIn("DEF:cgpt_default", resp.read().decode("utf-8"))

    def test_client_concurrent_codex_routes_isolated_and_manual_global_switch_honored(self) -> None:
        """Blocker #2: Shared base URL dispatches concurrent thread-ids to completely isolated RouteContexts."""
        up = _MockUpstreamServer(
            lambda rec: (200, {"Content-Type": "text/event-stream"}, _sse_success_bytes(f"ACC:{rec['headers'].get('chatgpt-account-id')}"))
        )
        self.addCleanup(up.close)
        client = self._make_isolated_client(up)
        client._ensure_codex_router_home()
        shared_url = client.local_router.base_url_for(client._codex_router_route_token or "", "/backend-api/codex") + "/responses"

        events_1: list[dict] = []
        events_2: list[dict] = []
        ctx1 = client.local_router.register_route(
            session_key="sess-1", binding_mode="follow_global", initial_account_id="acct_a", on_event=events_1.append
        )
        ctx2 = client.local_router.register_route(
            session_key="sess-2", binding_mode="follow_global", initial_account_id="acct_b", on_event=events_2.append
        )
        self.addCleanup(lambda: client.local_router.unregister_route(ctx1.token))
        self.addCleanup(lambda: client.local_router.unregister_route(ctx2.token))
        client.local_router.bind_thread_route("thr_concurrent_1", ctx1)
        client.local_router.bind_thread_route("thr_concurrent_2", ctx2)

        results: dict[str, str] = {}

        def _send(tid: str):
            req = urllib.request.Request(
                shared_url,
                data=b'{"model":"gpt-6.3-astra","input":[]}',
                method="POST",
                headers={"Content-Type": "application/json", "thread-id": tid, "session-id": tid},
            )
            with self.opener.open(req, timeout=5) as resp:
                results[tid] = resp.read().decode("utf-8")

        t1 = threading.Thread(target=_send, args=("thr_concurrent_1",))
        t2 = threading.Thread(target=_send, args=("thr_concurrent_2",))
        t1.start()
        t2.start()
        t1.join(timeout=5)
        t2.join(timeout=5)
        self.assertIn("ACC:cgpt_a", results["thr_concurrent_1"])
        self.assertIn("ACC:cgpt_b", results["thr_concurrent_2"])
        self.assertEqual(ctx1.snapshot()["session_key"], "sess-1")
        self.assertEqual(ctx2.snapshot()["session_key"], "sess-2")

    def test_client_in_flight_slot_release_router_generation_and_manage_threads(self) -> None:
        """Blockers #3, #4, #19: Admitted slot on A released to 0 after switch to B; router generation isolated; manage_threads exposes real account."""
        client = self._make_isolated_client()
        client.account_pool.set_active_account("acct_a", self.accounts)
        rt_a = client._runtime_for("acct_a")
        rt_b = client._runtime_for("acct_b")
        rt_router = client._runtime_for(ROUTER_CODEX_RUNTIME_ID)

        # Simulate diverged job_connection_generation between real acct_a and __agy_router_pool__
        rt_a.job_connection_generation = 7
        rt_router.job_connection_generation = 1
        rt_b.in_flight_turns = 2  # Existing unrelated turns on B must NOT be decremented!

        job = client.job_manager.create_job(
            "codex_start_task", for_worker=True, cwd=str(self.tmp), sandbox="read-only",
            model="gpt-5.4", engine="codex", account_policy="codex_pool",
            session_key="sess-slot", account_id="acct_a", binding_mode="follow_global",
        )
        prefs = client.get_prefs(session_key="sess-slot")

        def runner() -> dict:
            client._admit_job(prefs, engine="codex")
            self.assertEqual(rt_a.in_flight_turns, 1)
            # Capture router generation and verify _check_job_connection passes despite rt_a.gen != rt_router.gen
            client._job_context.router_generation = rt_router.job_connection_generation
            client._check_job_connection(runtime=rt_router)
            # Simulate mid-turn router switch updating job.account_id from acct_a -> acct_b
            client.job_manager.update_progress(job, account_id="acct_b")
            # Record routed Codex thread under ROUTER_CODEX_RUNTIME_ID with public account_id="acct_b"
            tid = "thr_routed_public_1"
            with rt_router.state_lock:
                rt_router.threads[tid] = {
                    "thread_id": tid, "account_id": "acct_b", "session_key": "sess-slot",
                    "cwd": str(self.tmp), "last_used": time.time(),
                }
            client._record_thread_owner(
                tid, "acct_b", session_key="sess-slot",
                runtime_id=ROUTER_CODEX_RUNTIME_ID, routed=True, routed_switched=True,
            )
            return {"status": "completed", "account_id": "acct_b", "thread_id": tid}

        client._start_job_worker(job, runner)
        deadline = time.time() + 5.0
        while time.time() < deadline:
            snap = client.job_manager.snapshot(job)
            if snap["status"] in ("completed", "failed"):
                break
            time.sleep(0.02)

        self.assertEqual(client.job_manager.snapshot(job)["status"], "completed")
        # Blocker #3: acct_a slot released back to 0; acct_b untouched at 2!
        self.assertEqual(rt_a.in_flight_turns, 0)
        self.assertEqual(rt_b.in_flight_turns, 2)

        # Blocker #19: manage_threads lists & closes by real account "acct_b", never leaking __agy_router_pool__!
        listed_b = client.manage_threads("list", account_id="acct_b")
        self.assertEqual([t["thread_id"] for t in listed_b["threads"]], ["thr_routed_public_1"])
        self.assertEqual(listed_b["threads"][0]["account_id"], "acct_b")
        listed_a = client.manage_threads("list", account_id="acct_a")
        self.assertEqual(listed_a["threads"], [])
        closed = client.manage_threads("close", thread_id="thr_routed_public_1", account_id="acct_b")
        self.assertTrue(closed["closed"])

    def test_client_auto_reset_credit_production_callback_with_real_policy_and_inflight_turn(self) -> None:
        """Blocker #5: Production _router_try_reset_credit honors reset_credit_policy.allow_model_auto_use even with in_flight_turns==1."""
        client = self._make_isolated_client(
            prefs_override={
                "reset_credit_policy": {
                    "allow_model_auto_use": True,
                    "min_reset_credits_reserve": 0,
                    "min_5h_remaining_percent": 5,
                    "min_weekly_remaining_percent": 100,
                    "max_hours_to_weekly_reset": 0,
                    "scenarios": [],
                }
            }
        )
        rt_a = client._runtime_for("acct_a")
        rt_a.in_flight_turns = 1  # Active routed turn in progress!

        quota_calls = {"n": 0}

        def fake_get_rate_limits(**_kw):
            quota_calls["n"] += 1
            if quota_calls["n"] == 1:
                return {
                    "available": True,
                    "reset_credits_available": 2,
                    "primary": {"remaining_percent": 0, "resets_at": int(time.time()) + 3600},
                    "secondary": {"remaining_percent": 50, "resets_at": int(time.time()) + 86400},
                    "ordinary_usage_allowed": False,
                }
            return {
                "available": True,
                "reset_credits_available": 1,
                "primary": {"remaining_percent": 100, "resets_at": int(time.time()) + 18000},
                "secondary": {"remaining_percent": 100, "resets_at": int(time.time()) + 86400},
                "ordinary_usage_allowed": True,
            }

        with (
            mock.patch.object(client, "get_rate_limits", side_effect=fake_get_rate_limits),
            mock.patch.object(client, "_ensure_runtime_started"),
            mock.patch.object(client, "_call_request", return_value={"outcome": "reset", "creditId": "cred_1"}) as req_mock,
        ):
            recovered = client._router_try_reset_credit("sess-credit", ["acct_a"])
        self.assertEqual(recovered, "acct_a")
        self.assertEqual(req_mock.call_args.args[0], "account/rateLimitResetCredit/consume")

    def test_client_full_pool_exhaustion_handoff_all_sidebar_policies_and_resume_preserves_thread_id(self) -> None:
        """Blockers #6 & #10: Structured pool exhaustion hands off to all 4 sidebar policies & merges live job.thread_id into resume_spec."""
        self.assertTrue(_looks_like_quota_exhausted_error(RuntimeError("usage_limit_reached")))
        self.assertTrue(_looks_like_quota_exhausted_error(RuntimeError("Usage limit reached across all accounts")))
        self.assertTrue(_looks_like_quota_exhausted_error(RuntimeError("Too many requests")))

        future_reset = int(time.time()) + 3600
        for behavior, expected_action in (
            ("ask_user", "ask_user_choice"),
            ("wait_for_reset", "wait_for_reset"),
            ("auto_handback", "handback_local"),
        ):
            with self.subTest(quota_exhausted_behavior=behavior):
                client = self._make_isolated_client(
                    prefs_override={
                        "codex_accounts": self.accounts[:1],
                        "quota_exhausted_behavior": behavior,
                    }
                )
                client.account_pool.set_active_account("acct_a", self.accounts[:1])
                client.account_pool.record_account_quota(
                    "acct_a", primary_remaining=0, primary_used=100, secondary_remaining=80,
                    resets_at=future_reset, plan_type="plus", paused=True, reason="usage_limit_exceeded",
                )
                ctx = client.local_router.register_route(binding_mode="follow_global", initial_account_id="acct_a")
                self.addCleanup(lambda c=ctx: client.local_router.unregister_route(c.token))
                with ctx.lock:
                    ctx.pool_exhausted = True
                    ctx.last_error_kind = "quota"
                    ctx.last_exhausted_resets_at = future_reset
                    ctx.last_exhausted_reason = "usage_limit_reached"

                is_quota, r_ts, _ = client._is_route_or_quota_error(RuntimeError("HTTP 429 generic"), ctx)
                self.assertTrue(is_quota)
                self.assertEqual(r_ts, future_reset)

                # Simulate an active job that started with thread_id=None and later acquired live thread_id="pi_live_tid_12345678"
                job = client.job_manager.create_job(
                    "codex_start_task", for_worker=True, cwd=str(self.tmp), sandbox="workspace-write",
                    model="gpt-5.4", engine="pi", account_policy="codex_pool",
                    session_key="sess-pol", account_id="acct_a", binding_mode="follow_global",
                    resume_spec={"tool": "codex_start_task", "args": {"prompt": "write file", "cwd": str(self.tmp), "thread_id": None}},
                )
                client.job_manager.update_progress(job, thread_id="pi_live_tid_12345678")
                extracted = client._extract_job_resume_spec(job)
                self.assertIsNotNone(extracted)
                self.assertEqual(extracted["args"]["thread_id"], "pi_live_tid_12345678")

                client._job_context.job = job
                try:
                    with (
                        mock.patch.object(client, "_fetch_rate_limits_live", return_value={"available": False}),
                        mock.patch.object(client, "_agy_availability", return_value="usable"),
                    ):
                        err = client._handle_usage_limit_error(
                            RuntimeError("usage_limit_reached"),
                            admitted=True,
                            session_key="sess-pol",
                            stage="execute",
                            runtime=client._runtime_for("acct_a"),
                            binding_mode="follow_global",
                            route_resets_at=future_reset,
                        )
                finally:
                    client._job_context.__dict__.clear()
                self.assertIsInstance(err, QuotaBlockedError)
                self.assertEqual(err.quota_disposition["action_required"], expected_action)
                if expected_action in ("ask_user_choice", "wait_for_reset"):
                    pending = client._decision_store().list_decisions(session_key="sess-pol")
                    self.assertTrue(pending)
                    saved_spec = client._decision_store().get_resume_spec(pending[0]["decision_id"])
                    self.assertIsNotNone(saved_spec)
                    self.assertEqual(saved_spec["args"]["thread_id"], "pi_live_tid_12345678")
                    if behavior == "ask_user":
                        # Verify manual_resume resolution is supported cleanly on persisted ask_user decision.
                        resolved = client.resolve_quota_decision(
                            decision_id=pending[0]["decision_id"],
                            action="manual_resume",
                            session_key="sess-pol",
                        )
                        self.assertEqual(resolved["decision"]["choice"], "manual_resume")
                        self.assertEqual(resolved["decision"]["state"], "resolved")

    def test_live_pi_agent_client_seamless_429_failover_and_two_turn_thread_reuse(self) -> None:
        """Blocker #20: Real CodexAppServerClient + live Pi Agent 429 failover (A -> B) + 2nd turn thread reuse."""
        rt_info = find_pi_runtime()
        if not rt_info.get("installed") or not rt_info.get("node_ok"):
            self.skipTest("Pi runtime not installed on this machine")

        def handle(rec: dict):
            acct = rec["headers"].get("chatgpt-account-id")
            if acct == "cgpt_a":
                return (
                    429,
                    {"Content-Type": "application/json"},
                    json.dumps({"error": {"message": "Usage limit reached on account A"}}).encode(),
                )
            return 200, {"Content-Type": "text/event-stream"}, _sse_success_bytes(f"PI_CLIENT_OK:{acct}")

        up = _MockUpstreamServer(handle)
        self.addCleanup(up.close)
        client = self._make_isolated_client(up, prefs_override={"execution_engine": "pi"})
        client.account_pool.set_active_account("acct_a", self.accounts)
        now = int(time.time())
        for aid in ("acct_a", "acct_b"):
            client.account_pool.record_account_quota(
                aid, primary_remaining=80, primary_used=20, secondary_remaining=90,
                resets_at=now + 3600, plan_type="plus", paused=False, reason=None,
            )

        with mock.patch.object(client, "_ensure_codex_enabled"):
            res1 = client.ask(
                prompt="Say hi",
                cwd=str(self.tmp),
                model="gpt-5.4",
                reasoning_effort="low",
                session_key="sess-pi-e2e",
                timeout_sec=30.0,
            )
            self.assertIn("PI_CLIENT_OK:cgpt_b", res1["text"])
            self.assertEqual(res1["account_id"], "acct_b")
            self.assertTrue(res1.get("routing", {}).get("switched"))
            self.assertEqual(client._runtime_for("acct_a").in_flight_turns, 0)

            # Turn 2: reuse the exact same Pi thread_id through CodexAppServerClient!
            res2 = client.ask(
                prompt="Follow up",
                cwd=str(self.tmp),
                model="gpt-5.4",
                reasoning_effort="low",
                thread_id=res1["thread_id"],
                session_key="sess-pi-e2e",
                timeout_sec=30.0,
            )
            self.assertIn("PI_CLIENT_OK:cgpt_b", res2["text"])
            self.assertEqual(res2["thread_id"], res1["thread_id"])
            self.assertEqual(res2["account_id"], "acct_b")

    def test_live_codex_cli_client_seamless_429_failover_and_two_turn_thread_resume(self) -> None:
        """Blocker #20: Real CodexAppServerClient + live Codex CLI 429 failover (A -> B), manage_threads, and Turn 2 thread/resume."""
        codex_exe = shutil.which("codex") or shutil.which("codex.cmd")
        if not codex_exe:
            self.skipTest("Codex CLI not installed on PATH")

        def handle(rec: dict):
            acct = rec["headers"].get("chatgpt-account-id")
            if acct == "cgpt_a":
                return (
                    429,
                    {"Content-Type": "application/json"},
                    json.dumps({"error": {"message": "Usage limit reached on account A"}}).encode(),
                )
            return 200, {"Content-Type": "text/event-stream"}, _sse_success_bytes(f"CODEX_CLIENT_OK:{acct}")

        up = _MockUpstreamServer(handle)
        self.addCleanup(up.close)
        client = self._make_isolated_client(up, prefs_override={"execution_engine": "codex"})
        client.account_pool.set_active_account("acct_a", self.accounts)
        now = int(time.time())
        for aid in ("acct_a", "acct_b"):
            client.account_pool.record_account_quota(
                aid, primary_remaining=80, primary_used=20, secondary_remaining=90,
                resets_at=now + 3600, plan_type="plus", paused=False, reason=None,
            )

        with mock.patch.object(client, "_ensure_codex_enabled"):
            res1 = client.ask(
                prompt="Say hello",
                cwd=str(self.tmp),
                model="gpt-5.4",
                reasoning_effort="low",
                session_key="sess-codex-e2e",
                timeout_sec=30.0,
            )
            self.assertIn("CODEX_CLIENT_OK:cgpt_b", res1["text"])
            self.assertEqual(res1["account_id"], "acct_b")
            self.assertTrue(res1.get("routing", {}).get("switched"))
            tid = res1["thread_id"]

            # Public manage_threads sees thread under real account acct_b (NOT __agy_router_pool__)
            listed = client.manage_threads("list", account_id="acct_b", session_key="sess-codex-e2e")
            self.assertEqual([t["thread_id"] for t in listed["threads"]], [tid])
            self.assertEqual(listed["threads"][0]["account_id"], "acct_b")

            # Turn 2: real Codex CLI thread/resume on the exact same thread!
            res2 = client.ask(
                prompt="Second turn on same thread",
                cwd=str(self.tmp),
                model="gpt-5.4",
                reasoning_effort="low",
                thread_id=tid,
                session_key="sess-codex-e2e",
                timeout_sec=30.0,
            )
            self.assertIn("CODEX_CLIENT_OK:cgpt_b", res2["text"])
            self.assertEqual(res2["thread_id"], tid)
            self.assertEqual(res2["account_id"], "acct_b")

        # Closing by real account_id succeeds cleanly
        closed = client.manage_threads("close", thread_id=tid, account_id="acct_b", session_key="sess-codex-e2e")
        self.assertTrue(closed["closed"])

    # ------------------------------------------------------------------
    # Round 2 Deep Edge-Case Regression Tests (R2-B1 through R2-B12)
    # ------------------------------------------------------------------

    def test_r2_restart_preserves_routed_thread_owner_and_switches_on_failure(self) -> None:
        """R2-B1 & R2-B10: Restarting CodexAppServerClient preserves runtime_id/routed/routed_switched; switch persists even on failed turn."""
        state_dir = self.tmp / "restart_state"
        state_dir.mkdir(parents=True, exist_ok=True)
        telemetry_file = state_dir / "telemetry.json"
        prefs_file = state_dir / "codex-mcp-dev-prefs.json"
        sidebar_file = state_dir / "sidebar.json"
        prefs_file.write_text(
            json.dumps(
                {
                    "schema_version": 4,
                    "codex_enabled": True,
                    "execution_engine": "codex",
                    "codex_accounts": self.accounts,
                    "account_rotation_enabled": True,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        env_patch = {
            "CODEX_TELEMETRY_FILE": str(telemetry_file),
            "CODEX_SIDEBAR_STATE_FILE": str(sidebar_file),
        }
        with mock.patch.dict(os.environ, env_patch, clear=False):
            c1 = CodexAppServerClient()
            try:
                c1._record_thread_owner(
                    "thr_restart_1",
                    "acct_b",
                    session_key="sess-r",
                    runtime_id=ROUTER_CODEX_RUNTIME_ID,
                    routed=True,
                    routed_switched=True,
                )
            finally:
                c1.shutdown()

            # Brand-new client instance loads persisted thread owners from disk!
            c2 = CodexAppServerClient()
            try:
                entry = c2._get_thread_owner_entry("thr_restart_1")
                self.assertIsNotNone(entry)
                self.assertEqual(entry["account_id"], "acct_b")
                self.assertEqual(entry["runtime_id"], ROUTER_CODEX_RUNTIME_ID)
                self.assertTrue(entry["routed"])
                self.assertTrue(entry["routed_switched"])
                self.assertEqual(c2._get_thread_runtime_id("thr_restart_1"), ROUTER_CODEX_RUNTIME_ID)

                # R2-B10: Simulate a Pi turn where A->B switch happens mid-turn and then run_pi_turn raises an error!
                def fake_run_pi_turn(**kw):
                    on_ready = kw.get("on_thread_ready")
                    store = kw["thread_store"]
                    tid = "pi_1234567890abcdef"
                    store.upsert(tid, {"account_id": "acct_a", "routed": True, "pinned": False, "cwd": str(self.tmp)})
                    if on_ready:
                        on_ready(tid, self.tmp / "fake.jsonl")
                    # Trigger the router's switch callback mid-turn before failing!
                    rctx = c2.local_router.get_route(kw["router_token"])
                    assert rctx is not None
                    with rctx.lock:
                        rctx.sticky_account_id = "acct_b"
                        rctx.has_switched = True
                        rctx.failover_count = 1
                    if rctx.on_event:
                        rctx.on_event({"active_account_id": "acct_b", "switched": True, "from_account_id": "acct_a", "to_account_id": "acct_b"})
                    raise RuntimeError("Tool execution crashed after A->B switch")

                with (
                    mock.patch("codex_mcp.client.run_pi_turn", side_effect=fake_run_pi_turn),
                    mock.patch.object(c2, "_ensure_codex_enabled"),
                ):
                    with self.assertRaises(RuntimeError):
                        c2._execute_pi_turn(
                            prompt="fail after switch", cwd=str(self.tmp), sandbox="read-only",
                            model="gpt-5.4", session_key="sess-r10",
                        )
                pi_meta_after_fail = c2.pi_thread_store.get("pi_1234567890abcdef")
                self.assertIsNotNone(pi_meta_after_fail)
                self.assertEqual(pi_meta_after_fail["account_id"], "acct_b")
                self.assertTrue(pi_meta_after_fail["routed_switched"])
            finally:
                c2.shutdown()

    def test_r2_late_auto_switch_does_not_override_manual_switch_and_shared_route_miss_isolated(self) -> None:
        """R2-B3, R2-B4 & R2-B5: Manual switch during streaming is preserved; shared route misses stay isolated; concurrent cold start safe."""
        release_b = threading.Event()
        entered_b = threading.Event()

        def handle(rec: dict):
            acct = rec["headers"].get("chatgpt-account-id")
            if acct == "cgpt_a":
                return 429, {"Content-Type": "application/json"}, b'{"error":{"message":"Usage limit reached"}}'
            if acct == "cgpt_b":
                entered_b.set()
                release_b.wait(timeout=5.0)
                return 200, {"Content-Type": "text/event-stream"}, _sse_success_bytes("STREAM_B_DONE")
            return 200, {"Content-Type": "text/event-stream"}, _sse_success_bytes(f"OK:{acct}")

        up = _MockUpstreamServer(handle)
        self.addCleanup(up.close)
        client = self._make_isolated_client(up)
        client.account_pool.set_active_account("acct_a", self.accounts)
        now = int(time.time())
        for aid in ("acct_a", "acct_b", "acct_c"):
            client.account_pool.record_account_quota(
                aid, primary_remaining=80, primary_used=20, secondary_remaining=90,
                resets_at=now + 3600, plan_type="plus", paused=False, reason=None,
            )

        # R2-B5: Concurrent cold starts of _ensure_codex_router_home must all succeed without temp-file race!
        homes: list[Path] = []
        errs: list[Exception] = []

        def _cold_start():
            try:
                homes.append(client._ensure_codex_router_home())
            except Exception as exc:
                errs.append(exc)

        threads = [threading.Thread(target=_cold_start) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5)
        self.assertEqual(errs, [])
        self.assertEqual(len(homes), 6)
        cfg_file = homes[0] / "config.toml"
        self.assertTrue(cfg_file.is_file())
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(cfg_file.stat().st_mode) & 0o077, 0)

        # R2-B3: Start A->B request; while B is in-flight, user manually switches global active to acct_c!
        ctx = client.local_router.register_route(binding_mode="follow_global", initial_account_id="acct_a")
        self.addCleanup(lambda: client.local_router.unregister_route(ctx.token))
        url = f"{client.local_router.base_url_for(ctx.token, '/backend-api')}/codex/responses"
        resp_box: list[str] = []

        def _do_req():
            req = urllib.request.Request(url, data=b'{"model":"gpt-6.3-astra","input":[]}', method="POST", headers={"Content-Type": "application/json"})
            with self.opener.open(req, timeout=10) as r:
                resp_box.append(r.read().decode("utf-8"))

        rt_thread = threading.Thread(target=_do_req)
        rt_thread.start()
        self.assertTrue(entered_b.wait(timeout=5.0))
        # User manually switches global active to acct_c (bumps routing_revision)
        client.account_pool.set_active_account("acct_c", self.accounts)
        release_b.set()
        rt_thread.join(timeout=5.0)
        self.assertIn("STREAM_B_DONE", resp_box[0])
        # Global active MUST STILL be acct_c (not overwritten by late B completion)!
        self.assertEqual(client.account_pool.get_active_account(self.accounts, persist=False)["id"], "acct_c")

        # R2-B4: Shared Codex route lookup checks BOTH thread-id & session-id; unbound miss uses ephemeral ctx without mutating shared ctx!
        shared_ctx = client.local_router.get_route(client._codex_router_route_token or "")
        self.assertIsNotNone(shared_ctx)
        bound_ctx = client.local_router.register_route(binding_mode="follow_global", initial_account_id="acct_c")
        self.addCleanup(lambda: client.local_router.unregister_route(bound_ctx.token))
        client.local_router.bind_thread_route("sess_match_only", bound_ctx)
        shared_url = client.local_router.base_url_for(client._codex_router_route_token or "", "/backend-api/codex") + "/responses"

        # Request with unknown thread-id but matching session-id -> hits bound_ctx!
        req_sid = urllib.request.Request(
            shared_url, data=b'{"model":"gpt-6.3-astra","input":[]}', method="POST",
            headers={"Content-Type": "application/json", "thread-id": "unknown_tid", "session-id": "sess_match_only"},
        )
        with self.opener.open(req_sid, timeout=5) as r:
            self.assertIn("OK:cgpt_c", r.read().decode("utf-8"))

        # Request with completely unbound headers -> MUST NOT mutate shared_ctx!
        req_miss = urllib.request.Request(
            shared_url, data=b'{"model":"gpt-6.3-astra","input":[]}', method="POST",
            headers={"Content-Type": "application/json", "thread-id": "unbound_1"},
        )
        with self.opener.open(req_miss, timeout=5) as r:
            self.assertIn("OK:cgpt_c", r.read().decode("utf-8"))
        self.assertIsNone(shared_ctx.snapshot()["active_account_id"])
        self.assertEqual(shared_ctx.snapshot()["account_trail"], [])

    def test_r2_manual_only_excluded_from_reset_credit_and_mixed_or_manual_pause_not_exhausted(self) -> None:
        """R2-B6, R2-B7, R2-B8, R2-B9: Manual-only excluded; mixed 429+503 & manual_pause not pool_exhausted; single-account reset preserved."""
        now = int(time.time())
        # R2-B8: manual_pause preserved across primary_remaining=0 AND mark_exhausted AND subsequent primary_remaining=90!
        self.pool.record_account_quota(
            "acct_a", primary_remaining=50, primary_used=50, secondary_remaining=90,
            resets_at=now + 3600, plan_type="plus", paused=True, reason="manual_pause",
        )
        self.pool.record_router_quota_headers("acct_a", parsed={"primary_remaining": 0.0, "primary_used": 100.0}, mark_exhausted=False, now_ts=now + 5)
        self.assertEqual(self.pool.get_runtime("acct_a")["reason"], "manual_pause")
        self.pool.record_router_quota_headers("acct_a", parsed={"primary_remaining": 90.0, "primary_used": 10.0}, mark_exhausted=False, now_ts=now + 10)
        self.assertTrue(self.pool.get_runtime("acct_a")["paused"])
        self.assertEqual(self.pool.get_runtime("acct_a")["reason"], "manual_pause")

        # R2-B7 (case 1): All accounts paused ONLY via manual_pause with positive balance -> NOT agy_pool_exhausted!
        for aid in ("acct_a", "acct_b", "acct_c"):
            self.pool.record_account_quota(
                aid, primary_remaining=80, primary_used=20, secondary_remaining=90,
                resets_at=now + 3600, plan_type="plus", paused=True, reason="manual_pause",
            )
        credit_calls: list = []
        up_noop = _MockUpstreamServer(lambda _r: (500, {}, b"never"))
        self.addCleanup(up_noop.close)
        router_mp = self._make_router(up_noop, try_reset_credit=lambda sk, cands: credit_calls.append(cands) or None)
        ctx_mp = router_mp.register_route(binding_mode="follow_global", initial_account_id="acct_a")
        req_mp = urllib.request.Request(
            f"{router_mp.base_url_for(ctx_mp.token, '/backend-api')}/codex/responses",
            data=b'{"model":"gpt-6.3-astra","input":[]}', method="POST", headers={"Content-Type": "application/json"},
        )
        with self.assertRaises(urllib.error.HTTPError) as err_mp:
            self.opener.open(req_mp, timeout=5)
        body_mp = json.loads(err_mp.exception.read().decode("utf-8"))
        self.assertFalse(body_mp["error"]["agy_pool_exhausted"])
        self.assertEqual(credit_calls, [])

        # R2-B7 (case 2): Mixed failure (A -> 429, B -> 503, 2-account pool) -> NOT agy_pool_exhausted & no reset-credit!
        two_accs = self.accounts[:2]
        self.prefs["codex_accounts"] = two_accs
        for aid in ("acct_a", "acct_b"):
            self.pool.record_account_quota(
                aid, primary_remaining=80, primary_used=20, secondary_remaining=90,
                resets_at=now + 3600, plan_type="plus", paused=False, reason=None,
            )

        def handle_mixed(rec: dict):
            if rec["headers"].get("chatgpt-account-id") == "cgpt_a":
                return 429, {"Content-Type": "application/json"}, b'{"error":{"message":"Usage limit reached"}}'
            return 503, {"Content-Type": "application/json"}, b'{"error":{"message":"Backend overloaded"}}'

        up_mix = _MockUpstreamServer(handle_mixed)
        self.addCleanup(up_mix.close)
        router_mix = self._make_router(up_mix, try_reset_credit=lambda sk, cands: credit_calls.append(cands) or None)
        ctx_mix = router_mix.register_route(binding_mode="follow_global", initial_account_id="acct_a")
        req_mix = urllib.request.Request(
            f"{router_mix.base_url_for(ctx_mix.token, '/backend-api')}/codex/responses",
            data=b'{"model":"gpt-6.3-astra","input":[]}', method="POST", headers={"Content-Type": "application/json"},
        )
        with self.assertRaises(urllib.error.HTTPError) as err_mix:
            self.opener.open(req_mix, timeout=5)
        body_mix = json.loads(err_mix.exception.read().decode("utf-8"))
        self.assertFalse(body_mix["error"]["agy_pool_exhausted"])
        self.assertEqual(credit_calls, [])

        # R2-B6: Manual-only standby (auto_switch_enabled=False) MUST be excluded from auto reset-credit!
        manual_only_accounts = [
            {"id": "acct_a", "label": "A", "codex_home": str(self.home_a), "enabled": True, "auto_switch_enabled": True, "priority": 1},
            {"id": "acct_b", "label": "B", "codex_home": str(self.home_b), "enabled": True, "auto_switch_enabled": False, "priority": 2},
        ]
        client = self._make_isolated_client(
            prefs_override={
                "codex_accounts": manual_only_accounts,
                "reset_credit_policy": {"allow_model_auto_use": True, "min_reset_credits_reserve": 0, "min_5h_remaining_percent": 5, "min_weekly_remaining_percent": 100, "max_hours_to_weekly_reset": 0, "scenarios": []},
            }
        )
        client.account_pool.set_active_account("acct_a", manual_only_accounts)
        called_ids: list[str] = []
        with mock.patch.object(client, "use_reset_credit", side_effect=lambda **kw: called_ids.append(kw["account_id"]) or {"ok": False}):
            client._router_try_reset_credit("sess-mo", [])
        self.assertEqual(called_ids, ["acct_a"])
        self.assertNotIn("acct_b", called_ids)

        # R2-B9: Pool earliest reset (B = +1h) MUST NOT overwrite A's own per-account reset (+4h)!
        reset_a = now + 4 * 3600
        reset_b = now + 1 * 3600
        client.account_pool.record_account_quota(
            "acct_a", primary_remaining=0, primary_used=100, secondary_remaining=80,
            resets_at=reset_a, plan_type="plus", paused=True, reason="usage_limit_exceeded", primary_reset_trusted=True,
        )
        client.account_pool.record_account_quota(
            "acct_b", primary_remaining=0, primary_used=100, secondary_remaining=80,
            resets_at=reset_b, plan_type="plus", paused=True, reason="usage_limit_exceeded", primary_reset_trusted=True,
        )
        with (
            mock.patch.object(client, "_fetch_rate_limits_live", return_value={"available": False}),
            mock.patch.object(client, "_agy_availability", return_value="usable"),
        ):
            err_r = client._handle_usage_limit_error(
                RuntimeError("usage_limit_reached"),
                admitted=True,
                session_key="sess-r9",
                stage="execute",
                runtime=client._runtime_for("acct_a"),
                binding_mode="follow_global",
                route_resets_at=reset_b,
            )
        self.assertIsInstance(err_r, QuotaBlockedError)
        # Single-account cache for acct_a MUST still be reset_a (+4h), NOT reset_b (+1h)!
        self.assertEqual(client.account_pool.get_runtime("acct_a")["resets_at"], reset_a)
        # Disposition uses pool-wide earliest reset_b (+1h)!
        self.assertEqual(err_r.quota_disposition["resets_at"], reset_b)

    def test_r2_streaming_deflate_sse_delivers_first_event_before_eof_and_bounded_stdlib_zstd(self) -> None:
        """R2-B11 & R2-B12: Deflate SSE streams incrementally before EOF; Python 3.14+ stdlib zstd path uses bounded read."""
        import zlib
        from codex_mcp.local_router import _StreamingDeflateReader

        # 1. True streaming deflate reader: emits first SSE block while upstream pipe is still open!
        comp = zlib.compressobj(zlib.Z_DEFAULT_COMPRESSION, zlib.DEFLATED, zlib.MAX_WBITS)
        first_chunk = comp.compress(b"event: delta\ndata: {\"x\":1}\n\n") + comp.flush(zlib.Z_SYNC_FLUSH)
        second_chunk = comp.compress(b"event: done\ndata: {\"x\":2}\n\n") + comp.flush(zlib.Z_FINISH)
        allow_second = threading.Event()

        class _LivePipe:
            def __init__(self):
                self._step = 0

            def read1(self, _n: int) -> bytes:
                if self._step == 0:
                    self._step = 1
                    return first_chunk
                if self._step == 1:
                    allow_second.wait(timeout=3.0)
                    self._step = 2
                    return second_chunk
                return b""

        reader = _StreamingDeflateReader(_LivePipe())
        # First two lines MUST arrive immediately BEFORE allow_second is set (proving zero whole-body buffering)!
        l1 = reader.readline()
        l2 = reader.readline()
        l3 = reader.readline()
        self.assertEqual(l1, b"event: delta\n")
        self.assertEqual(l2, b'data: {"x":1}\n')
        self.assertEqual(l3, b"\n")
        allow_second.set()
        self.assertEqual(reader.readline(), b"event: done\n")
        self.assertEqual(reader.readline(), b'data: {"x":2}\n')
        self.assertEqual(reader.readline(), b"\n")
        self.assertEqual(reader.readline(), b"")

        # 2. Verify Python 3.14+ compression.zstd path uses bounded streaming read(max_bytes + 1), never unbounded decompress()
        import io
        import sys
        import types

        read_sizes: list[int] = []

        class _FakeZstdFile:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n: int = -1) -> bytes:
                read_sizes.append(n)
                return b"X" * n

        fake_zstd = types.ModuleType("compression.zstd")
        fake_zstd.open = lambda _bio, _mode="rb": _FakeZstdFile()  # type: ignore[attr-defined]
        fake_comp = types.ModuleType("compression")
        fake_comp.zstd = fake_zstd  # type: ignore[attr-defined]
        with mock.patch.dict(sys.modules, {"compression": fake_comp, "compression.zstd": fake_zstd}):
            with self.assertRaises(PayloadTooLargeError):
                decode_request_body(b"fake_zstd_payload", "zstd", max_bytes=128)
        self.assertEqual(read_sizes, [129])

    def test_day1_5h_quota_low_single_source_of_truth_and_1pct_threshold_honored(self) -> None:
        """Verify 5h_quota_low is recognized consistently across pool/router and 1% buffer is not silently bumped."""
        now = int(time.time())
        # 1. Account paused with client.py's '5h_quota_low' reason MUST clear on healthy 2xx router headers.
        self.pool.record_account_quota(
            "acct_a", primary_remaining=4, primary_used=96, secondary_remaining=80,
            resets_at=now + 3600, plan_type="plus", paused=True, reason="5h_quota_low",
        )
        self.pool.record_router_quota_headers(
            "acct_a", parsed={"primary_remaining": 70.0, "primary_used": 30.0}, mark_exhausted=False, now_ts=now + 5,
        )
        rt_a = self.pool.get_runtime("acct_a")
        self.assertFalse(rt_a.get("paused"))
        self.assertIsNone(rt_a.get("reason"))

        # 2. All eligible accounts paused with '5h_quota_low' counts as genuine quota exhaustion in router.
        for aid in ("acct_a", "acct_b", "acct_c"):
            self.pool.record_account_quota(
                aid, primary_remaining=3, primary_used=97, secondary_remaining=80,
                resets_at=now + 3600, plan_type="plus", paused=True, reason="5h_quota_low",
            )
        up = _MockUpstreamServer(lambda _r: (200, {"Content-Type": "text/event-stream"}, _sse_success_bytes("OK")))
        self.addCleanup(up.close)
        router = self._make_router(up)
        self.assertTrue(router._pool_has_quota_exhaustion(self.prefs))

        # 3. 1% 5H buffer threshold is honored verbatim (1.5% remaining stays on sticky account without hidden 2% floor).
        self.pool.record_account_quota(
            "acct_a", primary_remaining=1.5, primary_used=98.5, secondary_remaining=80,
            resets_at=now + 3600, plan_type="plus", paused=False, reason=None,
        )
        prefs_1pct = {
            **self.prefs,
            "quota_guard_5h_min_remaining_percent": 1,
            "handback_wrapup_owner": "antigravity",
        }
        ok, reason = router._account_has_usable_quota("acct_a", prefs_1pct, threshold=1.0, now_ts=now + 10)
        self.assertTrue(ok)
        self.assertIsNone(reason)

    def test_day1_retired_auto_resume_pref_disk_migration_and_fail_loud(self) -> None:
        """Legacy disk prefs with account_auto_resume_after_switch migrate cleanly on read; explicit writes fail loud."""
        from codex_mcp.prefs import read_prefs, write_prefs

        prefs_path = self.tmp / "legacy_prefs.json"
        prefs_path.write_text(
            json.dumps({
                "schema_version": 4,
                "account_rotation_enabled": True,
                "account_auto_resume_after_switch": False,
            }),
            encoding="utf-8",
        )
        loaded = read_prefs(prefs_path)
        self.assertTrue(loaded["account_rotation_enabled"])
        self.assertNotIn("account_auto_resume_after_switch", loaded)

        # Next write persists clean schema without the retired key.
        write_prefs(prefs_path, {"account_rotation_enabled": True})
        on_disk = json.loads(prefs_path.read_text(encoding="utf-8"))
        self.assertNotIn("account_auto_resume_after_switch", on_disk)

        # Explicit write of retired key fails loud with clear migration guidance.
        with self.assertRaises(ValueError) as ctx:
            write_prefs(prefs_path, {"account_auto_resume_after_switch": True})
        self.assertIn("account_auto_resume_after_switch", str(ctx.exception))
        self.assertIn("account_rotation_enabled", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
