"""Local Antigravity Language Server / Daemon Hub loopback RPC client and activity detector."""

from __future__ import annotations

import ctypes
import http.client
import json
import math
import os
from pathlib import Path
import re
import ssl
import sys
from typing import Any, Callable
from urllib.parse import urlparse

from .credentials import normalize_email
from .quota_parser import build_quota_snapshot, parse_timestamp_ms

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_IDLE_STATUSES = frozenset({"IDLE", "COMPLETED", "FINISHED", "ERROR", "FAILED", "CANCELED", "CANCELLED"})
_CANCELLED_RE = re.compile(r"\b(?:cancel(?:l?ed|lation)?|abort(?:ed)?|interrupt(?:ed|ion)?)\b", re.I)
_AUTH_ERR_RE = re.compile(
    r"unauthenticated|unauthorized|permission[_ -]denied|invalid[_ -]grant|credential|\b(?:401|403)\b|"
    r"auth(?:entication|orization)?[_ -](?:failed|required|expired)|\btoken (?:invalid|expired)\b",
    re.I,
)
_QUOTA_EXHAUSTED_RE = re.compile(
    r"resource[_ -]exhausted|\bquota\b.{0,55}\b(?:exhausted|exceeded|depleted|reached|used up)\b|"
    r"\b(?:exhausted|exceeded|depleted|insufficient|out of)\b.{0,25}\bquota\b|"
    r"\b(?:usage|quota) limit\b.{0,25}\b(?:reached|exceeded)\b|"
    r"\b(?:usage limit|quota)\b.{0,25}\bno longer available\b",
    re.I | re.S,
)
_UNSUCCESSFUL_STEP_RE = re.compile(r"error|failed|cancel|abort|running|pending|streaming|in_progress|queued", re.I)
_OTHER_MODEL_RE = re.compile(r"\b(?:claude|opus|sonnet|haiku|anthropic|gpt|openai|o[134]-mini|deepseek)\b", re.I)
_GEMINI_RE = re.compile(r"\bgemini\b", re.I)
_TRANSIENT_RE = re.compile(
    r"\b(?:temporar(?:y|ily)|unavailable|service unavailable|500|502|503|504|bad gateway|"
    r"timeout|timed out|econn\w*|network|overloaded|internal error|service error)\b",
    re.I,
)


def normalize_loopback_origin(raw_origin: Any) -> str | None:
    if not isinstance(raw_origin, str) or not raw_origin.strip():
        return None
    try:
        parsed = urlparse(raw_origin.strip())
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"}:
        return None
    host = (parsed.hostname or "").lower()
    if host not in _LOOPBACK_HOSTS:
        return None
    if parsed.port is None or not (1 <= parsed.port <= 65535):
        return None
    canonical_host = f"[{host}]" if ":" in host else host
    return f"{parsed.scheme}://{canonical_host}:{parsed.port}"


def is_pid_alive(pid: Any) -> bool:
    try:
        pid_int = int(pid)
    except (TypeError, ValueError):
        return False
    if pid_int <= 0:
        return False
    if sys.platform == "win32":
        try:
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, pid_int)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return False
            try:
                exit_code = ctypes.c_ulong(0)
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return False
                return exit_code.value == 259  # STILL_ACTIVE
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid_int, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def discover_live_daemon_hubs(
    *,
    home_dir: Path | str | None = None,
    daemon_dir: Path | str | None = None,
    pid_alive_fn: Callable[[int], bool] | None = None,
) -> list[dict[str, Any]]:
    base_dir = (
        Path(daemon_dir)
        if daemon_dir is not None
        else (Path(home_dir) if home_dir is not None else Path.home()) / ".gemini" / "antigravity" / "daemon"
    )
    check_alive = pid_alive_fn or is_pid_alive
    if not base_dir.is_dir():
        return []
    found: list[dict[str, Any]] = []
    try:
        entries = list(base_dir.iterdir())
    except OSError:
        return []
    for entry in entries:
        name = entry.name.lower()
        is_hub = name.startswith("hub_") and name.endswith(".json")
        is_ls = name.startswith("ls_") and name.endswith(".json")
        if not (is_hub or is_ls):
            continue
        try:
            st = entry.stat()
            raw = json.loads(entry.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(raw, dict):
            continue
        pid = raw.get("pid")
        csrf = str(raw.get("csrfToken") or "").strip()
        if not csrf or not check_alive(pid):
            continue
        https_port = raw.get("httpsPort")
        http_port = raw.get("httpPort")
        https_origin = (
            normalize_loopback_origin(f"https://127.0.0.1:{int(https_port)}")
            if isinstance(https_port, int) and 1 <= https_port <= 65535
            else None
        )
        http_origin = (
            normalize_loopback_origin(f"http://127.0.0.1:{int(http_port)}")
            if isinstance(http_port, int) and 1 <= http_port <= 65535
            else None
        )
        primary = https_origin or http_origin
        if not primary:
            continue
        found.append({
            "origin": primary,
            "httpsOrigin": https_origin,
            "httpOrigin": http_origin,
            "csrfToken": csrf,
            "pid": int(pid),
            "kind": "hub" if is_hub else "ls",
            "mtimeMs": st.st_mtime * 1000.0,
        })
    found.sort(key=lambda item: (item["mtimeMs"], 1 if item["kind"] == "hub" else 0), reverse=True)
    return found


def resolve_sidecar_env_connection(env: dict[str, str] | None = None) -> dict[str, Any] | None:
    source = env if env is not None else os.environ
    raw_addr = str(source.get("ANTIGRAVITY_LS_ADDRESS") or "").strip()
    csrf = str(source.get("ANTIGRAVITY_CSRF_TOKEN") or "").strip()
    if not raw_addr or not csrf or raw_addr == "test.invalid":
        return None
    if raw_addr.lower().startswith(("http://", "https://")):
        candidates = [normalize_loopback_origin(raw_addr)]
    else:
        candidates = [
            normalize_loopback_origin(f"http://{raw_addr}"),
            normalize_loopback_origin(f"https://{raw_addr}"),
        ]
    origins = [origin.replace("://localhost:", "://127.0.0.1:") for origin in candidates if origin]
    return {"origins": origins, "csrfToken": csrf} if origins else None


def _loopback_post_json(
    origin: str,
    path: str,
    body: dict[str, Any],
    csrf_token: str,
    timeout_sec: float = 8.0,
    *,
    extra_headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    parsed = urlparse(origin)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port
    payload = json.dumps(body).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Connect-Protocol-Version": "1",
        "x-codeium-csrf-token": csrf_token,
        "Content-Length": str(len(payload)),
    }
    if extra_headers:
        headers.update(extra_headers)
    conn: http.client.HTTPConnection
    if parsed.scheme == "https":
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        conn = http.client.HTTPSConnection(host, port, timeout=timeout_sec, context=ctx)
    else:
        conn = http.client.HTTPConnection(host, port, timeout=timeout_sec)
    try:
        conn.request("POST", path, body=payload, headers=headers)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        if resp.status >= 400:
            raise RuntimeError(f"HTTP {resp.status}: {raw[:200]}")
        data = json.loads(raw) if raw.strip() else {}
        return data if isinstance(data, dict) else {}
    finally:
        conn.close()


class LocalHostClient:
    """Loopback RPC client bound to a live Antigravity Language Server / Daemon Hub."""

    def __init__(
        self,
        origin: str,
        csrf_token: str,
        *,
        fallback_origin: str | None = None,
        post_fn: Callable[..., dict[str, Any]] | None = None,
    ) -> None:
        self.origin = origin
        self.fallback_origin = fallback_origin
        self.csrf_token = csrf_token
        self._post = post_fn or _loopback_post_json

    def rpc(self, method: str, body: dict[str, Any] | None = None, *, timeout_sec: float = 8.0) -> dict[str, Any]:
        path = f"/exa.language_server_pb.LanguageServerService/{method}"
        payload = body if isinstance(body, dict) else {}
        try:
            return self._post(self.origin, path, payload, self.csrf_token, timeout_sec)
        except Exception:
            if self.fallback_origin and self.fallback_origin != self.origin:
                res = self._post(self.fallback_origin, path, payload, self.csrf_token, timeout_sec)
                self.origin = self.fallback_origin
                self.fallback_origin = None
                return res
            raise

    def call_product_service(
        self,
        service_path: str,
        body: dict[str, Any] | None = None,
        *,
        timeout_sec: float = 8.0,
        retry_fallback: bool = True,
    ) -> dict[str, Any]:
        """Invoke a Connect HTTP+JSON product.v1.* service (e.g., ConversationService)."""
        payload = body if isinstance(body, dict) else {}
        headers = {"x-antigravity-csrf-token": self.csrf_token}
        origins = [self.origin]
        if retry_fallback and self.fallback_origin and self.fallback_origin != self.origin:
            origins.append(self.fallback_origin)
        last_err: Exception | None = None
        for orig in origins:
            try:
                if self._post is _loopback_post_json:
                    res = _loopback_post_json(
                        orig, service_path, payload, self.csrf_token, timeout_sec, extra_headers=headers
                    )
                else:
                    res = self._post(orig, service_path, payload, self.csrf_token, timeout_sec)
                if orig != self.origin:
                    self.origin = orig
                    self.fallback_origin = None
                return res
            except Exception as exc:
                last_err = exc
        raise last_err or RuntimeError("product_service_call_failed")


def get_conversation(
    client: LocalHostClient, conversation_id: str, *, timeout_sec: float = 5.0
) -> dict[str, Any] | None:
    try:
        res = client.call_product_service(
            "/product.v1.ConversationService/GetConversation",
            {"conversationId": conversation_id},
            timeout_sec=timeout_sec,
        )
        conv = res.get("conversation", res)
    except Exception:
        return None
    if not isinstance(conv, dict):
        return None
    meta = conv.get("metadata") if isinstance(conv.get("metadata"), dict) else {}
    ann = conv.get("annotations") if isinstance(conv.get("annotations"), dict) else {}
    state = conv.get("state") if isinstance(conv.get("state"), dict) else {}

    def _str_field(*candidates: Any) -> str | None:
        for val in candidates:
            if isinstance(val, str) and val.strip():
                return val.strip()
        return None

    result = {
        "id": _str_field(conv.get("id")),
        "projectId": _str_field(meta.get("projectId"), conv.get("projectId")),
        "environmentId": _str_field(meta.get("environmentId"), conv.get("environmentId")),
        "title": _str_field(ann.get("title"), conv.get("title")),
        "summary": _str_field(state.get("summary"), conv.get("summary")),
        "runState": _str_field(state.get("runState"), conv.get("runState")),
        "updateTime": _str_field(state.get("updateTime"), conv.get("updateTime")),
    }
    return result if result["id"] else None


def _is_invalid_argument_error(exc: Exception) -> bool:
    """True strictly for explicit HTTP 400 validation responses from _loopback_post_json.

    Never matches HTTP 5xx, non-standard HTTP wrappers, timeouts, socket disconnects, or
    bare non-HTTP errors so non-idempotent CreateConversation is never retried ambiguously.
    """
    msg = str(exc or "").strip()
    return bool(re.match(r"^HTTP\s+400(?:\b|:)", msg))


def create_conversation_with_prompt(
    prompt: str,
    *,
    title: str | None = None,
    model: str | None = None,
    fallback_model: str | None = None,
    tags: list[str] | None = None,
    project_id: str | None = None,
    environment_id: str | None = None,
    archive_after_create: bool = False,
    client: LocalHostClient | None = None,
    env: dict[str, str] | None = None,
    home_dir: Path | str | None = None,
    daemon_dir: Path | str | None = None,
    pid_alive_fn: Callable[[int], bool] | None = None,
    post_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Create a new local Antigravity conversation with an initial prompt via ConversationService."""
    text = str(prompt or "").strip()
    if not text:
        raise ValueError("prompt must be non-empty.")
    source_env = env if env is not None else os.environ
    effective_project = (project_id or str(source_env.get("ANTIGRAVITY_PROJECT_ID") or "")).strip()
    body: dict[str, Any] = {"prompt": [{"text": text}]}
    if title and title.strip():
        body["title"] = title.strip()[:120]
    if model and model.strip():
        body["model"] = model.strip()[:64]
    clean_fallback = fallback_model.strip()[:64] if isinstance(fallback_model, str) and fallback_model.strip() else None
    if tags:
        clean_tags = [str(t).strip() for t in tags if isinstance(t, str) and t.strip()]
        if clean_tags:
            body["tags"] = clean_tags[:8]
    if effective_project:
        body["projectId"] = effective_project
        if environment_id and environment_id.strip():
            body["environmentId"] = environment_id.strip()

    if client is None:
        try:
            client = connect_local_host(
                home_dir=home_dir,
                daemon_dir=daemon_dir,
                env=env,
                pid_alive_fn=pid_alive_fn,
                post_fn=post_fn,
            )
        except Exception as exc:
            return {
                "launched": False,
                "conversation_id": None,
                "prompt": text,
                "fallback_reason": f"host_unavailable: {exc}",
            }

    def _invoke_create(payload: dict[str, Any]) -> dict[str, Any]:
        if isinstance(client, LocalHostClient):
            return client.call_product_service(
                "/product.v1.ConversationService/CreateConversation", payload, timeout_sec=8.0, retry_fallback=False
            )
        return client.call_product_service(
            "/product.v1.ConversationService/CreateConversation", payload, timeout_sec=8.0
        )

    try:
        try:
            res = _invoke_create(body)
        except Exception as first_exc:
            if clean_fallback and clean_fallback != body.get("model") and _is_invalid_argument_error(first_exc):
                res = _invoke_create({**body, "model": clean_fallback})
            else:
                raise
        conv = res.get("conversation") if isinstance(res.get("conversation"), dict) else res
        conv_id = str(conv.get("id") or "").strip() if isinstance(conv, dict) else ""
        archived = False
        if archive_after_create and conv_id:
            try:
                client.call_product_service(
                    "/product.v1.ConversationService/UpdateConversation",
                    {"conversationId": conv_id, "annotations": {"archived": True}},
                    timeout_sec=5.0,
                )
                archived = True
            except Exception:
                archived = False
        return {
            "launched": True,
            "conversation_id": conv_id or None,
            "archived": archived,
            "prompt": text,
            "fallback_reason": None,
        }
    except Exception as exc:
        return {
            "launched": False,
            "conversation_id": None,
            "archived": False,
            "prompt": text,
            "fallback_reason": f"conversation_service_error: {exc}",
        }


def connect_local_host(
    *,
    home_dir: Path | str | None = None,
    daemon_dir: Path | str | None = None,
    env: dict[str, str] | None = None,
    pid_alive_fn: Callable[[int], bool] | None = None,
    post_fn: Callable[..., dict[str, Any]] | None = None,
    allow_env: bool = True,
) -> LocalHostClient:
    """Connect to the newest live local Antigravity Language Server / Daemon Hub."""
    last_err: Exception | None = None
    if allow_env:
        env_conn = resolve_sidecar_env_connection(env)
        if env_conn:
            for origin in env_conn["origins"]:
                client = LocalHostClient(origin, env_conn["csrfToken"], post_fn=post_fn)
                try:
                    client.rpc("GetUserStatus", {}, timeout_sec=4.0)
                    return client
                except Exception as exc:
                    last_err = exc

    hubs = discover_live_daemon_hubs(home_dir=home_dir, daemon_dir=daemon_dir, pid_alive_fn=pid_alive_fn)
    for hub in hubs:
        client = LocalHostClient(
            hub["origin"],
            hub["csrfToken"],
            fallback_origin=hub.get("httpOrigin"),
            post_fn=post_fn,
        )
        try:
            client.rpc("GetUserStatus", {}, timeout_sec=4.0)
            return client
        except Exception as exc:
            last_err = exc

    raise RuntimeError(f"language_server_unavailable: {last_err}" if last_err else "language_server_unavailable")


def fetch_host_user_status(client: LocalHostClient) -> dict[str, Any]:
    raw = client.rpc("GetUserStatus", {}, timeout_sec=6.0)
    u_root = raw.get("userStatus") if isinstance(raw.get("userStatus"), dict) else raw
    email = normalize_email(u_root.get("email") if isinstance(u_root, dict) else raw.get("email"))
    return {"email": email or None, "userStatus": u_root if isinstance(u_root, dict) else {}, "raw": raw}


def fetch_host_quota_snapshot(client: LocalHostClient, *, now_ms: int | None = None) -> dict[str, Any]:
    user_status_raw = client.rpc("GetUserStatus", {}, timeout_sec=8.0)
    u_root = user_status_raw.get("userStatus") if isinstance(user_status_raw.get("userStatus"), dict) else user_status_raw
    email = normalize_email(u_root.get("email") if isinstance(u_root, dict) else user_status_raw.get("email"))
    quota_summary_raw: dict[str, Any] | None = None
    try:
        quota_summary_raw = client.rpc("RetrieveUserQuotaSummary", {}, timeout_sec=8.0)
    except Exception:
        quota_summary_raw = None
    snapshot = build_quota_snapshot(
        user_status_res=user_status_raw,
        quota_summary_res=quota_summary_raw,
        now_ms=now_ms,
    )
    name = str(u_root.get("name") or "").strip() if isinstance(u_root, dict) else ""
    return {
        "ok": True,
        "email": email or None,
        "name": name or None,
        "tierId": snapshot.get("planTierId"),
        "tierName": snapshot.get("planTierName"),
        "snapshot": snapshot,
        "userStatus": u_root if isinstance(u_root, dict) else {},
    }


# --- Trajectory Activity & Quota Block Detection (ported from quota-block-detector.cjs) ---


def classify_model_pool(evidence: Any) -> str | None:
    normalized = str(evidence or "").replace("_", " ")
    is_other = bool(_OTHER_MODEL_RE.search(normalized))
    is_gemini = bool(_GEMINI_RE.search(normalized))
    if is_other and not is_gemini:
        return "secondary"
    if is_gemini and not is_other:
        return "gemini"
    return None


def _modified_at_ms(trajectory: dict[str, Any]) -> float:
    best = -math.inf
    for key in ("lastModifiedMs", "lastModifiedTime", "updatedAt", "lastStepTime"):
        ts = parse_timestamp_ms(trajectory.get(key))
        if ts is not None and ts > best:
            best = float(ts)
    return best


def _is_recent(trajectory: dict[str, Any], now_ms: float, failure_window_ms: float) -> bool:
    at = _modified_at_ms(trajectory)
    return now_ms - failure_window_ms <= at <= now_ms


def probe_language_server(
    client: LocalHostClient,
    *,
    now_ms: float,
    failure_window_ms: float,
    summaries_only: bool = False,
    include_active: bool = False,
    identity_only: bool = False,
) -> dict[str, Any]:
    active_email: str | None = None
    if include_active or identity_only:
        status = client.rpc("GetUserStatus", {}, timeout_sec=6.0)
        u_root = status.get("userStatus") if isinstance(status.get("userStatus"), dict) else status
        active_email = normalize_email(u_root.get("email") if isinstance(u_root, dict) else status.get("email")) or None
    if identity_only:
        return {"activeEmail": active_email}
    result = client.rpc("GetAllCascadeTrajectories", {}, timeout_sec=8.0)
    summaries = result.get("trajectorySummaries")
    if not isinstance(summaries, dict):
        raise RuntimeError("Invalid trajectory summaries.")
    trajectories: list[dict[str, Any]] = []
    for tid, summary in summaries.items():
        if not isinstance(summary, dict):
            continue
        mod_ms = _modified_at_ms(summary)
        traj: dict[str, Any] = {
            "id": tid,
            "status": summary.get("status"),
            "lastModifiedMs": mod_ms if math.isfinite(mod_ms) else None,
            "model": summary.get("model") or summary.get("modelId") or summary.get("modelName"),
        }
        if not summaries_only and math.isfinite(mod_ms) and mod_ms >= now_ms - failure_window_ms:
            step_count = int(summary.get("stepCount") or 0)
            step_offset = max(0, step_count - 80)
            page = client.rpc(
                "GetCascadeTrajectorySteps",
                {"cascadeId": tid, "stepOffset": step_offset, "trajectoryVerbosity": 1},
                timeout_sec=8.0,
            )
            steps = page.get("steps")
            if not isinstance(steps, list):
                raise RuntimeError("Invalid trajectory steps.")
            traj["stepOffset"] = step_offset
            traj["steps"] = steps
        trajectories.append(traj)
    return {"trajectories": trajectories, "activeEmail": active_email}


def trajectory_activity(trajectories: Any) -> dict[str, bool]:
    if not isinstance(trajectories, list):
        raise RuntimeError("Invalid trajectory probe.")
    statuses: list[str] = []
    for item in trajectories:
        raw = item.get("status") if isinstance(item, dict) else ""
        cleaned = raw.strip().upper().removeprefix("CASCADE_RUN_STATUS_") if isinstance(raw, str) else ""
        statuses.append(cleaned)
    return {
        "anyRunning": "RUNNING" in statuses,
        "idleVerified": all(st in _IDLE_STATUSES for st in statuses),
    }


def terminal_error(
    trajectory: dict[str, Any],
    now_ms: float,
    failure_window_ms: float,
    *,
    include_secondary: bool = False,
) -> dict[str, Any] | None:
    if _CANCELLED_RE.search(str(trajectory.get("status") or "").replace("_", " ")):
        return None
    steps = trajectory.get("steps") or []
    step_offset = int(trajectory.get("stepOffset") or 0)
    user_input = next((s["userInput"] for s in reversed(steps) if isinstance(s, dict) and s.get("userInput")), None)
    if step_offset <= 0 and not user_input:
        return None
    for idx in range(len(steps) - 1, -1, -1):
        step = steps[idx]
        if not isinstance(step, dict):
            continue
        if step.get("userInput"):
            return None
        meta = step.get("metadata") if isinstance(step.get("metadata"), dict) else {}
        status = " ".join(str(p) for p in (step.get("status"), meta.get("status")) if p).replace("_", " ")
        if step.get("plannerResponse") and not step.get("errorMessage") and not _UNSUCCESSFUL_STEP_RE.search(status):
            return None
        err_wrap = step.get("errorMessage") if isinstance(step.get("errorMessage"), dict) else {}
        err = err_wrap.get("error")
        if not err:
            continue
        at_ms = None
        for ts_cand in (meta.get("completedAt"), meta.get("createdAt"), meta.get("timestamp"), step.get("timestamp")):
            parsed_ts = parse_timestamp_ms(ts_cand)
            if parsed_ts is not None:
                at_ms = parsed_ts
                break
        if at_ms is None or at_ms < now_ms - failure_window_ms or at_ms > now_ms:
            return None
        if isinstance(err, str):
            text = err
            err_code = None
        elif isinstance(err, dict):
            text = " ".join(
                str(err.get(k))
                for k in ("modelErrorMessage", "shortError", "fullError", "code", "status")
                if err.get(k) is not None
            )
            err_code = err.get("code")
        else:
            continue
        norm_text = text.replace("_", " ")
        if _CANCELLED_RE.search(f"{status} {norm_text}") or _AUTH_ERR_RE.search(text) or err_code in {401, 403}:
            return None
        evidence_parts: list[str] = []
        if isinstance(err, dict):
            for k in ("model", "modelName", "modelId"):
                if isinstance(err.get(k), str):
                    evidence_parts.append(err[k])
            err_mi = err.get("modelInfo") if isinstance(err.get("modelInfo"), dict) else {}
            for k in ("modelId", "model"):
                if isinstance(err_mi.get(k), str):
                    evidence_parts.append(err_mi[k])
        for container in (step, meta):
            for k in ("model", "modelId", "modelName"):
                if isinstance(container.get(k), str):
                    evidence_parts.append(container[k])
        for sub_key in ("requestedModel", "generatorModel", "modelInfo"):
            sub = meta.get(sub_key) if isinstance(meta.get(sub_key), dict) else {}
            for k in ("model", "modelId"):
                if isinstance(sub.get(k), str):
                    evidence_parts.append(sub[k])
        if isinstance(trajectory.get("model"), str):
            evidence_parts.append(trajectory["model"])
        model = next((part.strip() for part in evidence_parts if part.strip()), None)
        evidence_parts.append(text)
        pool = classify_model_pool(" ".join(evidence_parts).replace("_", " "))
        if pool is None or (pool == "secondary" and not include_secondary):
            return None
        explicit = bool(_QUOTA_EXHAUSTED_RE.search(text))
        if not explicit and _TRANSIENT_RE.search(norm_text):
            return None
        src_info = meta.get("sourceTrajectoryStepInfo") if isinstance(meta.get("sourceTrajectoryStepInfo"), dict) else {}
        raw_step_idx = src_info.get("stepIndex") if src_info.get("stepIndex") is not None else step.get("stepIndex")
        try:
            step_index = int(raw_step_idx) if raw_step_idx is not None and raw_step_idx != "" else step_offset + idx
        except (TypeError, ValueError):
            step_index = step_offset + idx
        if isinstance(user_input, dict):
            prompt = user_input.get("text") or user_input.get("query") or user_input.get("userResponse")
            if not prompt and isinstance(user_input.get("items"), list):
                prompt = " ".join(
                    item["text"] for item in user_input["items"]
                    if isinstance(item, dict) and isinstance(item.get("text"), str)
                )
        else:
            prompt = user_input
        return {
            "eventKey": f"{trajectory['id']}:{step_index}",
            "explicit": explicit,
            "pool": pool,
            "cascadeId": trajectory["id"],
            "stepIndex": step_index,
            "lastUserPrompt": (prompt.strip()[:400] or None) if isinstance(prompt, str) else None,
            "model": model,
        }
    return None


def detect_quota_block(
    trajectories: list[dict[str, Any]],
    *,
    now_ms: float,
    failure_window_ms: float,
    host_quota_exhausted: Callable[[], bool],
    include_secondary: bool = False,
) -> dict[str, Any]:
    activity = trajectory_activity(trajectories)
    recent_trajs = [t for t in trajectories if isinstance(t, dict) and t.get("id") and _is_recent(t, now_ms, failure_window_ms)]
    recent_trajs.sort(key=lambda t: (-_modified_at_ms(t), str(t.get("id"))))
    errors = [
        err
        for t in recent_trajs
        if (err := terminal_error(t, now_ms, failure_window_ms, include_secondary=include_secondary)) is not None
    ]
    explicit = next((err for err in errors if err["explicit"]), None)
    matched = explicit
    if matched is None and activity["idleVerified"] and errors and host_quota_exhausted():
        matched = errors[0]
    result: dict[str, Any] = {**activity, "eventKey": matched["eventKey"] if matched else None}
    if matched:
        for key in ("cascadeId", "stepIndex", "lastUserPrompt", "model"):
            result[key] = matched[key]
    if include_secondary:
        result["pool"] = matched["pool"] if matched else None
    return result
