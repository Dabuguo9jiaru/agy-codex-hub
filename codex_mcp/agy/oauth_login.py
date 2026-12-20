"""Local loopback Google OAuth login manager for enrolling AGY accounts without signing out of Desktop.

Uses the SHA-256 verified official Antigravity OAuth client pair discovered from the local
Antigravity binary (via `cloudcode.resolve_oauth_client_pairs`) and an ephemeral `127.0.0.1`
loopback callback server with PKCE (S256) and CSRF state verification. Zero third-party deps.
"""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
import threading
import time
from typing import Any, Callable
import urllib.error
import urllib.parse
import urllib.request

from .cloudcode import OAUTH_TOKEN_URL, resolve_oauth_client_pairs
from .credentials import (
    ANTIGRAVITY_OAUTH_SCOPES,
    decode_jwt_payload,
    infer_oauth_slot,
    normalize_email,
)

GOOGLE_OAUTH_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"
DEFAULT_LOGIN_TIMEOUT_SEC = 300.0
_CALLBACK_PATH = "/oauth-callback"


def _default_post_form(url: str, form: dict[str, str], timeout_sec: float = 20.0) -> tuple[int, dict[str, Any]]:
    body = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        try:
            parsed = json.loads(raw) if raw.strip() else {}
        except ValueError:
            parsed = {"error": raw[:200]}
        return exc.code, parsed if isinstance(parsed, dict) else {}


def _default_get_json(url: str, headers: dict[str, str], timeout_sec: float = 15.0) -> tuple[int, dict[str, Any]]:
    req = urllib.request.Request(url, headers={"Accept": "application/json", **headers}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        try:
            parsed = json.loads(raw) if raw.strip() else {}
        except ValueError:
            parsed = {"error": raw[:200]}
        return exc.code, parsed if isinstance(parsed, dict) else {}


def _render_callback_html(*, ok: bool, title: str, detail: str) -> bytes:
    accent = "#16a34a" if ok else "#dc2626"
    badge = "✓" if ok else "✕"
    page = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>{html.escape(title)}</title>
  <style>
    body {{
      margin: 0; min-height: 100vh; display: grid; place-items: center;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #0f172a; color: #e2e8f0;
    }}
    .card {{
      max-width: 440px; width: calc(100% - 32px); padding: 28px 24px;
      border-radius: 14px; background: #1e293b; border: 1px solid #334155;
      box-shadow: 0 18px 40px rgba(0, 0, 0, 0.35); text-align: center;
    }}
    .badge {{
      width: 48px; height: 48px; margin: 0 auto 14px; border-radius: 999px;
      display: grid; place-items: center; font-size: 24px; font-weight: 700;
      background: {accent}22; color: {accent}; border: 1px solid {accent}66;
    }}
    h1 {{ margin: 0 0 8px; font-size: 18px; font-weight: 600; }}
    p {{ margin: 0; font-size: 13px; line-height: 1.6; color: #94a3b8; }}
  </style>
</head>
<body>
  <div class="card">
    <div class="badge">{badge}</div>
    <h1>{html.escape(title)}</h1>
    <p>{html.escape(detail)}</p>
  </div>
</body>
</html>
"""
    return page.encode("utf-8")


class _LoopbackOAuthServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class AgyOAuthLoginManager:
    """Manages at most one active local loopback OAuth login session for AGY accounts."""

    def __init__(
        self,
        *,
        on_enroll: Callable[..., dict[str, Any]],
        prefer_unified_fn: Callable[[], bool] | None = None,
        client_pairs_fn: Callable[..., list[dict[str, str]]] | None = None,
        http_post_fn: Callable[[str, dict[str, str], float], tuple[int, dict[str, Any]]] | None = None,
        http_get_fn: Callable[[str, dict[str, str], float], tuple[int, dict[str, Any]]] | None = None,
        now_ms_fn: Callable[[], int] | None = None,
        timeout_sec: float = DEFAULT_LOGIN_TIMEOUT_SEC,
    ) -> None:
        self._on_enroll = on_enroll
        self._prefer_unified = prefer_unified_fn or (lambda: True)
        self._resolve_pairs = client_pairs_fn or resolve_oauth_client_pairs
        self._http_post = http_post_fn or _default_post_form
        self._http_get = http_get_fn or _default_get_json
        self._now_ms = now_ms_fn or (lambda: int(time.time() * 1000))
        self._timeout_sec = max(15.0, float(timeout_sec))

        self._lock = threading.RLock()
        self._session_id: int = 0
        self._status: str = "idle"  # idle | pending | completed | failed | cancelled | expired
        self._reason: str | None = None
        self._auth_url: str | None = None
        self._email: str | None = None
        self._existed: bool = False
        self._expires_at_ms: int | None = None

        self._state: str | None = None
        self._code_verifier: str | None = None
        self._redirect_uri: str | None = None
        self._client_pair: dict[str, str] | None = None
        self._server: _LoopbackOAuthServer | None = None
        self._server_thread: threading.Thread | None = None
        self._timer: threading.Timer | None = None

    def _snapshot_locked(self) -> dict[str, Any]:
        return {
            "schemaVersion": 1,
            "status": self._status,
            "reason": self._reason,
            "authUrl": self._auth_url if self._status == "pending" else None,
            "email": self._email if self._status == "completed" else None,
            "existed": bool(self._existed) if self._status == "completed" else False,
            "expiresAtMs": self._expires_at_ms if self._status == "pending" else None,
        }

    def _teardown_server_locked(self, *, async_shutdown: bool = False) -> None:
        timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()
        server, self._server = self._server, None
        self._server_thread = None
        if server is not None:
            def _close_srv(srv: _LoopbackOAuthServer) -> None:
                try:
                    srv.shutdown()
                except Exception:
                    pass
                try:
                    srv.server_close()
                except Exception:
                    pass

            if async_shutdown:
                threading.Thread(target=_close_srv, args=(server,), daemon=True, name="agy-oauth-close").start()
            else:
                _close_srv(server)

    def _check_expiry_locked(self) -> None:
        if self._status == "pending" and self._expires_at_ms is not None and self._now_ms() >= self._expires_at_ms:
            self._session_id += 1
            self._status = "expired"
            self._reason = "oauth_timeout"
            self._auth_url = None
            self._expires_at_ms = None
            self._teardown_server_locked(async_shutdown=True)

    def status(self) -> dict[str, Any]:
        with self._lock:
            self._check_expiry_locked()
            return self._snapshot_locked()

    def cancel(self) -> dict[str, Any]:
        with self._lock:
            self._check_expiry_locked()
            if self._status != "pending":
                return self._snapshot_locked()
            self._session_id += 1
            self._teardown_server_locked(async_shutdown=False)
            self._status = "cancelled"
            self._reason = None
            self._auth_url = None
            self._email = None
            self._existed = False
            self._expires_at_ms = None
            self._state = None
            self._code_verifier = None
            self._redirect_uri = None
            self._client_pair = None
            return self._snapshot_locked()

    def close(self) -> None:
        with self._lock:
            self._session_id += 1
            self._teardown_server_locked(async_shutdown=False)
            if self._status == "pending":
                self._status = "cancelled"
                self._auth_url = None
                self._expires_at_ms = None

    def start(self) -> dict[str, Any]:
        with self._lock:
            self._check_expiry_locked()
            if self._status == "pending" and self._server is not None and self._auth_url:
                return self._snapshot_locked()

            self._teardown_server_locked(async_shutdown=False)
            prefer_unified = bool(self._prefer_unified())
            preferred_slot = "unified" if prefer_unified else "classic"
            pairs = self._resolve_pairs(oauth_slot=preferred_slot)
            if not pairs:
                self._status = "failed"
                self._reason = "oauth_client_unavailable"
                self._auth_url = None
                self._email = None
                self._existed = False
                self._expires_at_ms = None
                return self._snapshot_locked()

            pair = dict(pairs[0])
            state = secrets.token_urlsafe(24)
            code_verifier = secrets.token_urlsafe(48)
            code_challenge = (
                base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode("ascii")).digest())
                .decode("ascii")
                .rstrip("=")
            )

            manager = self

            class _CallbackHandler(BaseHTTPRequestHandler):
                def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
                    return

                def do_GET(self) -> None:  # noqa: N802
                    parsed = urllib.parse.urlsplit(self.path)
                    if parsed.path != _CALLBACK_PATH:
                        self.send_response(404)
                        self.send_header("Content-Type", "text/plain; charset=utf-8")
                        self.end_headers()
                        self.wfile.write(b"Not found")
                        return
                    qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)
                    code = (qs.get("code") or [""])[0].strip()
                    cb_state = (qs.get("state") or [""])[0].strip()
                    cb_error = (qs.get("error") or [""])[0].strip()
                    ok, title, detail = manager._handle_callback(
                        code=code,
                        state=cb_state,
                        error=cb_error,
                    )
                    payload = _render_callback_html(ok=ok, title=title, detail=detail)
                    self.send_response(200 if ok else 400)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)

            try:
                server = _LoopbackOAuthServer(("127.0.0.1", 0), _CallbackHandler)
            except OSError:
                self._status = "failed"
                self._reason = "oauth_server_bind_failed"
                self._auth_url = None
                self._email = None
                self._existed = False
                self._expires_at_ms = None
                return self._snapshot_locked()

            port = int(server.server_address[1])
            redirect_uri = f"http://127.0.0.1:{port}{_CALLBACK_PATH}"
            auth_params = urllib.parse.urlencode({
                "client_id": pair["clientId"],
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": " ".join(ANTIGRAVITY_OAUTH_SCOPES),
                "access_type": "offline",
                "prompt": "consent select_account",
                "state": state,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
            })
            auth_url = f"{GOOGLE_OAUTH_AUTH_URL}?{auth_params}"

            self._session_id += 1
            session_id = self._session_id
            self._status = "pending"
            self._reason = None
            self._auth_url = auth_url
            self._email = None
            self._existed = False
            self._expires_at_ms = self._now_ms() + int(self._timeout_sec * 1000)
            self._state = state
            self._code_verifier = code_verifier
            self._redirect_uri = redirect_uri
            self._client_pair = pair
            self._server = server

            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True, name="agy-oauth-http")
            self._server_thread = thread
            thread.start()

            timer = threading.Timer(self._timeout_sec, self._on_timeout, args=(session_id,))
            timer.daemon = True
            self._timer = timer
            timer.start()

            return self._snapshot_locked()

    def _on_timeout(self, session_id: int) -> None:
        with self._lock:
            if self._status == "pending" and self._session_id == session_id:
                self._session_id += 1
                self._status = "expired"
                self._reason = "oauth_timeout"
                self._auth_url = None
                self._expires_at_ms = None
                self._teardown_server_locked(async_shutdown=True)

    def _fail_if_current_locked(self, session_id: int, reason: str) -> None:
        self._check_expiry_locked()
        if self._status == "pending" and self._session_id == session_id:
            self._status = "failed"
            self._reason = reason
            self._auth_url = None
            self._expires_at_ms = None
            self._teardown_server_locked(async_shutdown=True)

    def _handle_callback(self, *, code: str, state: str, error: str) -> tuple[bool, str, str]:
        with self._lock:
            self._check_expiry_locked()
            if self._status != "pending":
                return False, "授权会话已结束", "请返回 Antigravity 重新发起添加账号。"
            cb_session_id = self._session_id
            expected_state = self._state or ""
            if not expected_state or not state or not secrets.compare_digest(expected_state, state):
                return False, "授权校验失败", "State 参数不匹配，请关闭此页并重试。"
            if error:
                reason = "oauth_access_denied" if error == "access_denied" else "oauth_callback_error"
                self._fail_if_current_locked(cb_session_id, reason)
                return False, "Google 授权未完成", f"已取消或被拒绝（{error}），请返回 Antigravity。"
            if not code:
                self._fail_if_current_locked(cb_session_id, "oauth_callback_error")
                return False, "授权失败", "未收到授权码，请关闭此页并重试。"

            pair = dict(self._client_pair or {})
            verifier = self._code_verifier or ""
            redirect_uri = self._redirect_uri or ""

        # Perform token exchange outside lock so status polling/cancel is never blocked.
        try:
            status_code, tok_data = self._http_post(
                OAUTH_TOKEN_URL,
                {
                    "client_id": pair.get("clientId", ""),
                    "client_secret": pair.get("clientSecret", ""),
                    "code": code,
                    "code_verifier": verifier,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                },
                20.0,
            )
        except Exception:
            with self._lock:
                self._fail_if_current_locked(cb_session_id, "oauth_exchange_failed")
            return False, "令牌交换失败", "无法连接 Google OAuth 令牌端点，请检查网络或代理后重试。"

        access_token = str(tok_data.get("access_token") or "").strip()
        refresh_token = str(tok_data.get("refresh_token") or "").strip()
        id_token = str(tok_data.get("id_token") or "").strip()
        expires_in = tok_data.get("expires_in")
        if status_code != 200 or not access_token:
            with self._lock:
                self._fail_if_current_locked(cb_session_id, "oauth_exchange_failed")
            return False, "令牌交换失败", "Google 未返回有效访问令牌，请关闭此页并重试。"
        if not refresh_token:
            with self._lock:
                self._fail_if_current_locked(cb_session_id, "missing_target_refresh_token")
            return False, "未获取到刷新令牌", "Google 未返回长期刷新令牌（refresh_token），请重试并允许授权。"

        jwt_payload = decode_jwt_payload(id_token) or {}
        email = normalize_email(jwt_payload.get("email"))
        name = str(jwt_payload.get("name") or "").strip()
        if not email:
            try:
                u_status, u_data = self._http_get(
                    GOOGLE_USERINFO_URL,
                    {"Authorization": f"Bearer {access_token}"},
                    15.0,
                )
                if u_status == 200 and isinstance(u_data, dict):
                    email = normalize_email(u_data.get("email"))
                    if not name:
                        name = str(u_data.get("name") or "").strip()
            except Exception:
                pass

        if not email:
            with self._lock:
                self._fail_if_current_locked(cb_session_id, "oauth_userinfo_failed")
            return False, "无法识别账号邮箱", "未能从授权结果读取 Google 邮箱地址，请重试。"

        expires_sec = int(expires_in) if isinstance(expires_in, (int, float)) and expires_in > 0 else 3600
        expires_at_iso = (
            (datetime.now(timezone.utc) + timedelta(seconds=expires_sec))
            .isoformat()
            .replace("+00:00", "Z")
        )
        slot = infer_oauth_slot(
            oauth_slot=pair.get("oauthSlot"),
            oauth_client_key=pair.get("key"),
            oauth_client_id=pair.get("clientId"),
        )

        # Atomically verify the exact same session is still pending before enrolling credentials.
        with self._lock:
            self._check_expiry_locked()
            if self._status != "pending" or self._session_id != cb_session_id:
                return False, "授权会话已取消或已过期", "此次授权已被取消或替代，未保存账号凭据。"
            enroll_res = self._on_enroll(
                email=email,
                name=name,
                access_token=access_token,
                refresh_token=refresh_token,
                expires_at=expires_at_iso,
                id_token=id_token,
                oauth_slot=slot,
                oauth_client_key=pair.get("key"),
                oauth_client_id=pair.get("clientId"),
            )
            if not enroll_res.get("ok"):
                self._fail_if_current_locked(cb_session_id, str(enroll_res.get("reason") or "oauth_enroll_failed"))
                return False, "本地保存失败", "已获取授权，但写入本地 AGY 账号库失败，请检查权限后重试。"
            self._status = "completed"
            self._reason = None
            self._auth_url = None
            self._email = email
            self._existed = bool(enroll_res.get("existed"))
            self._expires_at_ms = None
            self._teardown_server_locked(async_shutdown=True)
        return (
            True,
            "AGY 账号导入成功",
            f"已安全收录 {email}，你现在可以关闭此标签页并返回 Antigravity。",
        )
