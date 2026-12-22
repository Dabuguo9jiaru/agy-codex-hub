"""Cross-platform Antigravity Desktop 2.40+ slotted credential storage and atomic rollback.

Design references Antigravity 2.40+ slottedTokenStorage and legacy state.vscdb sync
from antigravity-context-viewer (MIT License). Zero third-party Python dependencies.
"""

from __future__ import annotations

import base64
import ctypes
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable

KEYRING_SERVICE = "gemini"
KEYRING_CLASSIC_ACCOUNT = "antigravity"
KEYRING_UNIFIED_ACCOUNT = "antigravity-unified"

UNIFIED_OAUTH_CLIENT_ID_SHA256 = "69dee430c4e956f6b672b99a846566d6a86814999fc3b3b050697c0d65ea80c3"
CLASSIC_OAUTH_CLIENT_ID_SHA256 = "bf00c418024ba6bf606ccdc37120976e41bc429dd1d46ecf16a729aa532626ea"

ANTIGRAVITY_OAUTH_SCOPES = (
    "https://www.googleapis.com/auth/cloud-platform",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/cclog",
    "https://www.googleapis.com/auth/experimentsandconfigs",
    "https://www.googleapis.com/auth/aicode",
)

_KEYRING_ACC_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_SCOPE_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_WRITER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_AUTH_METHOD_RE = re.compile(r"^[A-Za-z0-9._-]{1,32}$")
_EMAIL_RE = re.compile(r"^[\w.+%-]+@[\w.-]+\.[a-z\d-]{2,}$", re.I | re.ASCII)

_STATE_DB_KEYS = (
    "antigravityUnifiedStateSync.oauthToken",
    "antigravityUnifiedStateSync.userStatus",
    "antigravityOnboarding",
)

_CRED_TYPE_GENERIC = 1
_CRED_PERSIST_LOCAL_MACHINE = 2
_ERROR_NOT_FOUND = 1168


def normalize_email(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    cleaned = raw.strip().lower()
    if not cleaned or len(cleaned) > 254 or not _EMAIL_RE.fullmatch(cleaned):
        return ""
    return cleaned


def sanitize_keyring_account(account: Any) -> str:
    text = str(account or KEYRING_CLASSIC_ACCOUNT).strip()
    return text if _KEYRING_ACC_RE.fullmatch(text) else KEYRING_CLASSIC_ACCOUNT


def normalize_unified_writer_id(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    trimmed = value.strip()
    return trimmed if _WRITER_ID_RE.fullmatch(trimmed) else ""


def generate_unified_writer_id() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii").rstrip("=")


def normalize_auth_method(value: Any, fallback: str = "consumer") -> str:
    if isinstance(value, str):
        trimmed = value.strip()
        if _AUTH_METHOD_RE.fullmatch(trimmed):
            return trimmed
    return fallback


def infer_oauth_slot(
    *,
    oauth_slot: Any = None,
    oauth_client_key: Any = None,
    oauth_client_id: Any = None,
) -> str:
    explicit = str(oauth_slot or "").strip().lower()
    if explicit in {"unified", "classic"}:
        return explicit
    key = str(oauth_client_key or "").strip().lower()
    if key in {"antigravity_unified", "antigravity_enterprise"}:
        return "unified"
    if key in {"antigravity_default", "antigravity_classic"}:
        return "classic"
    cid = str(oauth_client_id or "").strip()
    if cid:
        digest = hashlib.sha256(cid.encode("utf-8")).hexdigest()
        if digest == UNIFIED_OAUTH_CLIENT_ID_SHA256 or cid.startswith("884354919052-"):
            return "unified"
        if digest == CLASSIC_OAUTH_CLIENT_ID_SHA256 or cid.startswith("1071006060591-"):
            return "classic"
    return "classic"


def decode_jwt_payload(token: Any) -> dict[str, Any] | None:
    if not isinstance(token, str) or "." not in token:
        return None
    parts = token.split(".")
    if len(parts) != 3 or not parts[0] or not parts[1]:
        return None
    segment = parts[1] + "=" * ((4 - len(parts[1]) % 4) % 4)
    try:
        decoded = base64.urlsafe_b64decode(segment.encode("ascii"))
        parsed = json.loads(decoded.decode("utf-8"))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def decode_jwt_email(token: Any) -> str:
    payload = decode_jwt_payload(token)
    return normalize_email(payload.get("email")) if payload else ""


def parse_keyring_secret(raw_out: Any) -> Any:
    if isinstance(raw_out, dict):
        return raw_out
    text = str(raw_out or "").strip()
    if not text:
        return None
    if text.startswith("go-keyring-base64:"):
        try:
            text = base64.b64decode(text[len("go-keyring-base64:") :]).decode("utf-8")
        except Exception:
            return None
    try:
        return json.loads(text)
    except ValueError:
        return text


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def atomic_write_json(path: Path, payload: Any) -> None:
    atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _read_json_safe(path: Path, default: Any = None) -> Any:
    try:
        if not path.is_file():
            return default
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


# --- Minimal Protobuf wire helpers for legacy state.vscdb topics ---


def _encode_varint(value: int) -> bytes:
    if value < 0:
        value = value & ((1 << 64) - 1)
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            break
    return bytes(out)


def _decode_varint(buf: bytes, pos: int) -> tuple[int, int]:
    shift = 0
    result = 0
    while pos < len(buf):
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result, pos
        shift += 7
        if shift > 63:
            raise ValueError("Varint overflow")
    raise ValueError("Truncated varint")


def _encode_proto_varint(field_no: int, value: int) -> bytes:
    return _encode_varint((field_no << 3) | 0) + _encode_varint(value)


def _encode_proto_bytes(field_no: int, data: bytes) -> bytes:
    return _encode_varint((field_no << 3) | 2) + _encode_varint(len(data)) + data


def _encode_proto_string(field_no: int, text: str) -> bytes:
    return _encode_proto_bytes(field_no, text.encode("utf-8"))


def _decode_proto_fields(buf: bytes) -> list[tuple[int, int, Any]]:
    fields: list[tuple[int, int, Any]] = []
    pos = 0
    length = len(buf)
    while pos < length:
        tag, pos = _decode_varint(buf, pos)
        field_no = tag >> 3
        wire = tag & 0x07
        if wire == 0:
            val, pos = _decode_varint(buf, pos)
            fields.append((field_no, wire, val))
        elif wire == 2:
            size, pos = _decode_varint(buf, pos)
            if pos + size > length:
                raise ValueError("Truncated length-delimited field")
            fields.append((field_no, wire, buf[pos : pos + size]))
            pos += size
        elif wire == 1:
            pos += 8
        elif wire == 5:
            pos += 4
        else:
            raise ValueError(f"Unsupported protobuf wire type {wire}")
    return fields


def build_unified_oauth_token_topic_base64(
    *,
    access_token: str = "",
    refresh_token: str = "",
    expiry_seconds: int | None = None,
    token_type: str = "Bearer",
    id_token: str = "",
) -> str:
    parts: list[bytes] = []
    if access_token:
        parts.append(_encode_proto_string(1, access_token))
    if token_type:
        parts.append(_encode_proto_string(2, token_type))
    if refresh_token:
        parts.append(_encode_proto_string(3, refresh_token))
    if isinstance(expiry_seconds, (int, float)) and expiry_seconds > 0:
        ts_buf = _encode_proto_varint(1, int(expiry_seconds)) + _encode_proto_varint(2, 0)
        parts.append(_encode_proto_bytes(4, ts_buf))
    if id_token:
        parts.append(_encode_proto_string(5, id_token))
    oauth_info_b64 = base64.b64encode(b"".join(parts)).decode("ascii")
    val_msg = _encode_proto_string(1, oauth_info_b64)
    entry_msg = _encode_proto_string(1, "oauthTokenInfoSentinelKey") + _encode_proto_bytes(2, val_msg)
    return base64.b64encode(_encode_proto_bytes(1, entry_msg)).decode("ascii")


def parse_unified_oauth_token_topic_base64(topic_base64: Any) -> dict[str, Any] | None:
    if not isinstance(topic_base64, str) or not topic_base64.strip():
        return None
    try:
        topic_buf = base64.b64decode(topic_base64.strip())
        for f_no, wire, raw_entry in _decode_proto_fields(topic_buf):
            if f_no != 1 or wire != 2:
                continue
            entry_fields = _decode_proto_fields(raw_entry)
            key_bytes = next((v for fn, w, v in entry_fields if fn == 1 and w == 2), None)
            val_bytes = next((v for fn, w, v in entry_fields if fn == 2 and w == 2), None)
            if key_bytes != b"oauthTokenInfoSentinelKey" or not val_bytes:
                continue
            b64_bytes = next((v for fn, w, v in _decode_proto_fields(val_bytes) if fn == 1 and w == 2), None)
            if not b64_bytes:
                continue
            inner = base64.b64decode(b64_bytes.decode("utf-8"))
            out: dict[str, Any] = {
                "accessToken": "",
                "tokenType": "Bearer",
                "refreshToken": "",
                "expirySeconds": None,
                "idToken": "",
            }
            for fn, w, v in _decode_proto_fields(inner):
                if fn == 1 and w == 2:
                    out["accessToken"] = v.decode("utf-8", errors="replace")
                elif fn == 2 and w == 2:
                    out["tokenType"] = v.decode("utf-8", errors="replace")
                elif fn == 3 and w == 2:
                    out["refreshToken"] = v.decode("utf-8", errors="replace")
                elif fn == 4 and w == 2:
                    ts_sec = next((tv for tfn, tw, tv in _decode_proto_fields(v) if tfn == 1 and tw == 0), None)
                    if ts_sec is not None:
                        out["expirySeconds"] = int(ts_sec)
                elif fn == 5 and w == 2:
                    out["idToken"] = v.decode("utf-8", errors="replace")
            if out["refreshToken"] or out["accessToken"]:
                return out
    except Exception:
        return None
    return None


def build_unified_user_status_topic_base64(*, email: str = "", name: str = "") -> str:
    parts: list[bytes] = []
    display_name = name or (email.split("@")[0] if "@" in email else "User")
    if display_name:
        parts.append(_encode_proto_string(3, display_name))
    if email:
        parts.append(_encode_proto_string(7, email))
    inner_b64 = base64.b64encode(b"".join(parts)).decode("ascii")
    val_msg = _encode_proto_string(1, inner_b64)
    entry_msg = _encode_proto_string(1, "userStatusSentinelKey") + _encode_proto_bytes(2, val_msg)
    return base64.b64encode(_encode_proto_bytes(1, entry_msg)).decode("ascii")


def parse_unified_user_status_topic_base64(topic_base64: Any) -> dict[str, str] | None:
    if not isinstance(topic_base64, str) or not topic_base64.strip():
        return None
    try:
        topic_buf = base64.b64decode(topic_base64.strip())
        for f_no, wire, raw_entry in _decode_proto_fields(topic_buf):
            if f_no != 1 or wire != 2:
                continue
            entry_fields = _decode_proto_fields(raw_entry)
            key_bytes = next((v for fn, w, v in entry_fields if fn == 1 and w == 2), None)
            val_bytes = next((v for fn, w, v in entry_fields if fn == 2 and w == 2), None)
            if key_bytes != b"userStatusSentinelKey" or not val_bytes:
                continue
            b64_bytes = next((v for fn, w, v in _decode_proto_fields(val_bytes) if fn == 1 and w == 2), None)
            if not b64_bytes:
                continue
            inner = base64.b64decode(b64_bytes.decode("utf-8"))
            u_fields = _decode_proto_fields(inner)
            name_bytes = next((v for fn, w, v in u_fields if fn == 3 and w == 2), None)
            email_bytes = next((v for fn, w, v in u_fields if fn == 7 and w == 2), None)
            return {
                "name": name_bytes.decode("utf-8", errors="replace") if name_bytes else "",
                "email": normalize_email(email_bytes.decode("utf-8", errors="replace")) if email_bytes else "",
            }
    except Exception:
        return None
    return None


def read_state_db_items(db_path: Path, keys: tuple[str, ...] | list[str]) -> dict[str, str]:
    if not db_path.is_file() or not keys:
        return {}
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
        placeholders = ",".join("?" for _ in keys)
        rows = conn.execute(
            f"SELECT key, value FROM ItemTable WHERE key IN ({placeholders})",
            tuple(keys),
        ).fetchall()
        return {str(k): str(v) for k, v in rows if v is not None}
    except sqlite3.Error:
        return {}
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass


def write_state_db_items(db_path: Path, entries: dict[str, str]) -> dict[str, Any]:
    if not db_path.is_file():
        return {"ok": False, "error": "state_db_not_found"}
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(str(db_path), timeout=4.0)
        with conn:
            for key, value in entries.items():
                conn.execute(
                    "INSERT OR REPLACE INTO ItemTable (key, value) VALUES (?, ?)",
                    (str(key), str(value)),
                )
        return {"ok": True}
    except sqlite3.Error as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass


# --- Direct Win32 Credential Manager via ctypes.windll.advapi32 ---


class _Win32CredBackend:
    def __init__(self) -> None:
        from ctypes import wintypes

        class FILETIME(ctypes.Structure):
            _fields_ = [
                ("dwLowDateTime", wintypes.DWORD),
                ("dwHighDateTime", wintypes.DWORD),
            ]

        class CREDENTIALW(ctypes.Structure):
            _fields_ = [
                ("Flags", wintypes.DWORD),
                ("Type", wintypes.DWORD),
                ("TargetName", wintypes.LPWSTR),
                ("Comment", wintypes.LPWSTR),
                ("LastWritten", FILETIME),
                ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                ("Persist", wintypes.DWORD),
                ("AttributeCount", wintypes.DWORD),
                ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR),
                ("UserName", wintypes.LPWSTR),
            ]

        self._wintypes = wintypes
        self._cred_struct = CREDENTIALW
        self._advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

        self._advapi32.CredReadW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.POINTER(ctypes.POINTER(CREDENTIALW)),
        ]
        self._advapi32.CredReadW.restype = wintypes.BOOL

        self._advapi32.CredWriteW.argtypes = [
            ctypes.POINTER(CREDENTIALW),
            wintypes.DWORD,
        ]
        self._advapi32.CredWriteW.restype = wintypes.BOOL

        self._advapi32.CredDeleteW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
        ]
        self._advapi32.CredDeleteW.restype = wintypes.BOOL

        self._advapi32.CredFree.argtypes = [ctypes.c_void_p]
        self._advapi32.CredFree.restype = None

    def read_utf8(self, target: str) -> str | None:
        cred_ptr = ctypes.POINTER(self._cred_struct)()
        ok = self._advapi32.CredReadW(target, _CRED_TYPE_GENERIC, 0, ctypes.byref(cred_ptr))
        if not ok:
            return None
        try:
            cred = cred_ptr.contents
            size = int(cred.CredentialBlobSize)
            if size <= 0 or not cred.CredentialBlob:
                return ""
            raw = ctypes.string_at(cred.CredentialBlob, size)
            return raw.decode("utf-8", errors="replace")
        finally:
            self._advapi32.CredFree(cred_ptr)

    def write_utf8(self, target: str, user: str, secret: str) -> tuple[bool, str | None]:
        data = secret.encode("utf-8")
        buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        cred = self._cred_struct()
        cred.Type = _CRED_TYPE_GENERIC
        cred.TargetName = target
        cred.UserName = user
        cred.Persist = _CRED_PERSIST_LOCAL_MACHINE
        cred.CredentialBlobSize = len(data)
        cred.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))
        ok = self._advapi32.CredWriteW(ctypes.byref(cred), 0)
        if ok:
            return True, None
        return False, f"CredWriteW failed (win32 error {ctypes.get_last_error()})"

    def delete(self, target: str) -> tuple[bool, str | None]:
        ok = self._advapi32.CredDeleteW(target, _CRED_TYPE_GENERIC, 0)
        if ok:
            return True, None
        err = ctypes.get_last_error()
        if err == _ERROR_NOT_FOUND:
            return True, None
        return False, f"CredDeleteW failed (win32 error {err})"


_WIN32_BACKEND: _Win32CredBackend | None = None


def _get_win32_backend() -> _Win32CredBackend:
    global _WIN32_BACKEND
    if _WIN32_BACKEND is None:
        _WIN32_BACKEND = _Win32CredBackend()
    return _WIN32_BACKEND


def _has_usable_token(cred_obj: Any) -> bool:
    if not isinstance(cred_obj, dict):
        return False
    token = cred_obj.get("token")
    if isinstance(token, dict):
        return bool(token.get("access_token") or token.get("refresh_token"))
    return bool(cred_obj.get("access_token") or cred_obj.get("refresh_token"))


def inspect_cred_email(cred_obj: Any) -> tuple[str, str]:
    """Return ('valid'|'absent'|'invalid', email) with strict 3-part JWT verification."""
    if not isinstance(cred_obj, dict):
        return ("absent", "")
    raw_id_token = cred_obj.get("id_token")
    raw_meta = cred_obj.get("id_token_email")
    meta_email = normalize_email(raw_meta)
    has_meta = isinstance(raw_meta, str) and bool(raw_meta.strip())

    if raw_id_token is not None and raw_id_token != "":
        if not isinstance(raw_id_token, str):
            return ("invalid", "")
        stripped = raw_id_token.strip()
        if not stripped:
            return ("valid", meta_email) if meta_email else ("absent", "")
        payload = decode_jwt_payload(stripped)
        if not isinstance(payload, dict):
            return ("invalid", "")
        if "email_verified" in payload:
            ev = payload.get("email_verified")
            if ev is False or (isinstance(ev, str) and ev.strip().lower() == "false") or (
                not isinstance(ev, bool) and not (isinstance(ev, str) and ev.strip().lower() == "true")
            ):
                return ("invalid", "")
        jwt_email = normalize_email(payload.get("email"))
        if not jwt_email:
            return ("invalid", "")
        if has_meta and meta_email != jwt_email:
            return ("invalid", "")
        return ("valid", jwt_email)

    if meta_email:
        return ("valid", meta_email)
    return ("absent", "")


def _extract_cred_email(cred_obj: Any) -> str:
    state, email = inspect_cred_email(cred_obj)
    return email if state == "valid" else ""


def _annotate_slot(cred_obj: Any, slot: str) -> Any:
    if isinstance(cred_obj, dict):
        return {**cred_obj, "_oauthSlot": slot}
    return cred_obj


def _parse_expiry_seconds(expires_at: Any, now_sec: float | None = None) -> int:
    fallback = int((now_sec if now_sec is not None else time.time()) + 3600)
    if isinstance(expires_at, (int, float)) and expires_at > 0:
        return int(expires_at / 1000) if expires_at > 1e11 else int(expires_at)
    if isinstance(expires_at, str) and expires_at.strip():
        raw = expires_at.strip()
        try:
            dt = datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith("Z") else raw)
            return int(dt.timestamp())
        except ValueError:
            pass
    return fallback


class SystemCredentialStore:
    """Reads/writes Antigravity Desktop 2.40+ slotted credentials with atomic snapshot rollback."""

    def __init__(
        self,
        *,
        home_dir: Path | str | None = None,
        app_data_dir: Path | str | None = None,
        platform: str | None = None,
        disable_os_keyring: bool = False,
        keyring_backend: Any = None,
        run_cmd: Callable[..., Any] | None = None,
    ) -> None:
        self.platform = platform or sys.platform
        self.disable_os_keyring = bool(disable_os_keyring)
        self._keyring_backend = keyring_backend
        self._run_cmd = run_cmd or subprocess.run

        explicit_home = home_dir is not None
        self.home_dir = Path(home_dir) if home_dir is not None else Path.home()
        if app_data_dir is not None:
            self.app_data_dir = Path(app_data_dir)
        elif self.platform == "win32":
            env_appdata = "" if explicit_home else os.environ.get("APPDATA", "").strip()
            self.app_data_dir = Path(env_appdata) if env_appdata else (self.home_dir / "AppData" / "Roaming")
        elif self.platform == "darwin":
            self.app_data_dir = self.home_dir / "Library" / "Application Support"
        else:
            env_xdg = "" if explicit_home else os.environ.get("XDG_CONFIG_HOME", "").strip()
            self.app_data_dir = Path(env_xdg) if env_xdg else (self.home_dir / ".config")

        self.app_data_antigravity_dir = self.app_data_dir / "Antigravity"
        self.app_storage_path = self.app_data_antigravity_dir / "app_storage.json"
        self.desktop_db_candidates = [
            self.app_data_antigravity_dir / "User" / "globalStorage" / "state.vscdb",
            self.app_data_antigravity_dir / "globalStorage" / "state.vscdb",
            self.app_data_antigravity_dir / "state.vscdb",
        ]
        self.ide_db_candidates = [
            self.app_data_dir / "Antigravity IDE" / "User" / "globalStorage" / "state.vscdb",
            self.app_data_dir / "Antigravity IDE" / "globalStorage" / "state.vscdb",
            self.app_data_dir / "Antigravity IDE" / "state.vscdb",
        ]
        self.credential_user_scope_candidates = [
            self.app_data_antigravity_dir / "credential-user-scope",
            self.home_dir / ".gemini" / "antigravity" / "credential-user-scope",
        ]
        self.primary_unified_flag_path = self.home_dir / ".gemini" / "antigravity-unified-session"
        self.google_accounts_path = self.home_dir / ".gemini" / "google_accounts.json"
        self.oauth_creds_path = self.home_dir / ".gemini" / "oauth_creds.json"
        self.jetski_token_path = self.home_dir / ".gemini" / "jetski-standalone-oauth-token"
        self.jetski_unified_token_path = self.home_dir / ".gemini" / "jetski-standalone-oauth-token-unified"
        self.cli_token_path = self.home_dir / ".gemini" / "antigravity-cli" / "antigravity-oauth-token"

    def _resolve_existing_db(self, candidates: list[Path]) -> tuple[Path, bool]:
        for cand in candidates:
            if cand.is_file():
                return cand, True
        return candidates[0], False

    def read_credential_user_scope(self) -> tuple[str, Path | None]:
        for cand in self.credential_user_scope_candidates:
            try:
                if not cand.is_file():
                    continue
                raw = cand.read_text(encoding="utf-8").strip()
                if raw and _SCOPE_RE.fullmatch(raw):
                    return raw, cand
            except OSError:
                pass
        return "", None

    def get_unified_flag_candidates(self) -> list[Path]:
        scope, _ = self.read_credential_user_scope()
        items = [
            self.primary_unified_flag_path,
            self.home_dir / ".gemini" / "jetski-standalone-oauth-token-unified-session",
            self.home_dir / ".gemini" / "antigravity" / "antigravity-unified-session",
        ]
        if scope:
            items.append(self.home_dir / ".gemini" / f"antigravity-{scope}-unified-session")
            items.append(self.home_dir / ".gemini" / "antigravity" / f"antigravity-{scope}-unified-session")
        seen: set[Path] = set()
        unique: list[Path] = []
        for item in items:
            if item not in seen:
                seen.add(item)
                unique.append(item)
        return unique

    def read_unified_session_flags(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for flag_path in self.get_unified_flag_candidates():
            try:
                if flag_path.is_file():
                    out.append({"path": str(flag_path), "exists": True, "content": flag_path.read_text(encoding="utf-8")})
                    continue
            except OSError:
                pass
            out.append({"path": str(flag_path), "exists": False, "content": None})
        return out

    def is_unified_session_active(self) -> bool:
        return any(item["exists"] for item in self.read_unified_session_flags())

    def set_unified_session_flag(self, active: bool) -> dict[str, Any]:
        candidates = self.get_unified_flag_candidates()
        if active:
            self.primary_unified_flag_path.parent.mkdir(parents=True, exist_ok=True)
            if not self.primary_unified_flag_path.exists():
                self.primary_unified_flag_path.write_text("", encoding="utf-8")
            return {"ok": True, "active": True, "path": str(self.primary_unified_flag_path)}
        for flag_path in candidates:
            try:
                if flag_path.exists():
                    flag_path.unlink()
            except OSError:
                pass
        return {"ok": True, "active": False}

    def sync_app_storage_last_login_email(self, email: str) -> dict[str, Any]:
        if not email or not self.app_storage_path.is_file():
            return {"ok": True, "skipped": True}
        try:
            parsed = json.loads(self.app_storage_path.read_text(encoding="utf-8"))
            if not isinstance(parsed, dict) or "agy.onboarding.lastLoginUsername" not in parsed:
                return {"ok": True, "skipped": True}
            if parsed["agy.onboarding.lastLoginUsername"] == email:
                return {"ok": True, "unchanged": True}
            parsed["agy.onboarding.lastLoginUsername"] = email
            atomic_write_json(self.app_storage_path, parsed)
            return {"ok": True, "updated": True}
        except (OSError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}

    def get_paths(self) -> dict[str, Any]:
        desktop_db, desktop_exists = self._resolve_existing_db(self.desktop_db_candidates)
        ide_db, ide_exists = self._resolve_existing_db(self.ide_db_candidates)
        scope, scope_path = self.read_credential_user_scope()
        return {
            "desktopDbPath": desktop_db,
            "desktopDbExists": desktop_exists,
            "ideDbPath": ide_db,
            "ideDbExists": ide_exists,
            "appStoragePath": self.app_storage_path,
            "appStorageExists": self.app_storage_path.is_file(),
            "credentialUserScope": scope or None,
            "credentialUserScopePath": scope_path,
            "googleAccountsPath": self.google_accounts_path,
            "oauthCredsPath": self.oauth_creds_path,
            "jetskiTokenPath": self.jetski_token_path,
            "jetskiUnifiedTokenPath": self.jetski_unified_token_path,
            "cliTokenPath": self.cli_token_path,
        }

    # --- OS Keyring Read/Write/Delete ---

    def read_os_credential_slot(self, account: str = KEYRING_CLASSIC_ACCOUNT) -> Any:
        if self.disable_os_keyring:
            return None
        safe_acc = sanitize_keyring_account(account)
        if self._keyring_backend is not None:
            raw = self._keyring_backend.read(safe_acc)
            return None if raw is None else parse_keyring_secret(raw)
        if self.platform == "win32":
            raw = _get_win32_backend().read_utf8(f"{KEYRING_SERVICE}:{safe_acc}")
            return None if raw is None else parse_keyring_secret(raw)
        if self.platform == "darwin":
            try:
                res = self._run_cmd(
                    ["/usr/bin/security", "find-generic-password", "-s", KEYRING_SERVICE, "-a", safe_acc, "-w"],
                    capture_output=True, text=True, timeout=4, check=False,
                )
                if res.returncode == 0 and res.stdout:
                    return parse_keyring_secret(res.stdout)
            except OSError:
                pass
            return None
        if self.platform == "linux":
            try:
                res = self._run_cmd(
                    ["secret-tool", "lookup", "service", KEYRING_SERVICE, "username", safe_acc],
                    capture_output=True, text=True, timeout=4, check=False,
                )
                if res.returncode == 0 and res.stdout:
                    return parse_keyring_secret(res.stdout)
                if res.returncode == 1:
                    return None
            except OSError:
                pass
            return self._read_linux_secretstorage(safe_acc)
        return None

    def write_os_credential_slot(self, payload_obj: Any, account: str = KEYRING_CLASSIC_ACCOUNT) -> dict[str, Any]:
        if self.disable_os_keyring:
            return {"ok": False, "skipped": True}
        safe_acc = sanitize_keyring_account(account)
        json_str = payload_obj if isinstance(payload_obj, str) else json.dumps(payload_obj, separators=(",", ":"))
        if self._keyring_backend is not None:
            res = self._keyring_backend.write(safe_acc, json_str)
            return res if isinstance(res, dict) else {"ok": bool(res), "account": safe_acc}
        if self.platform == "win32":
            ok, err = _get_win32_backend().write_utf8(f"{KEYRING_SERVICE}:{safe_acc}", safe_acc, json_str)
            return {"ok": True, "account": safe_acc} if ok else {"ok": False, "error": err}
        if self.platform == "darwin":
            encoded = "go-keyring-base64:" + base64.b64encode(json_str.encode("utf-8")).decode("ascii")
            try:
                res = self._run_cmd(
                    ["/usr/bin/security", "add-generic-password", "-U", "-s", KEYRING_SERVICE, "-a", safe_acc, "-w", encoded],
                    capture_output=True, text=True, timeout=5, check=False,
                )
                if res.returncode == 0:
                    return {"ok": True, "account": safe_acc}
                return {"ok": False, "error": (res.stderr or f"security exit {res.returncode}").strip()}
            except OSError as exc:
                return {"ok": False, "error": str(exc)}
        if self.platform == "linux":
            label = f"Password for '{safe_acc}' on '{KEYRING_SERVICE}'"
            try:
                res = self._run_cmd(
                    ["secret-tool", "store", f"--label={label}", "service", KEYRING_SERVICE, "username", safe_acc],
                    input=json_str, capture_output=True, text=True, timeout=5, check=False,
                )
                if res.returncode == 0:
                    return {"ok": True, "account": safe_acc}
            except OSError:
                pass
            return self._write_linux_secretstorage(safe_acc, label, json_str)
        return {"ok": False, "skipped": True}

    def delete_os_credential_slot(self, account: str = KEYRING_UNIFIED_ACCOUNT) -> dict[str, Any]:
        if self.disable_os_keyring:
            return {"ok": False, "skipped": True}
        safe_acc = sanitize_keyring_account(account)
        if self._keyring_backend is not None:
            res = self._keyring_backend.delete(safe_acc)
            return res if isinstance(res, dict) else {"ok": bool(res), "account": safe_acc}
        if self.platform == "win32":
            ok, err = _get_win32_backend().delete(f"{KEYRING_SERVICE}:{safe_acc}")
            return {"ok": True, "account": safe_acc} if ok else {"ok": False, "error": err}
        if self.platform == "darwin":
            try:
                self._run_cmd(
                    ["/usr/bin/security", "delete-generic-password", "-s", KEYRING_SERVICE, "-a", safe_acc],
                    capture_output=True, text=True, timeout=4, check=False,
                )
                return {"ok": True, "account": safe_acc}
            except OSError:
                return {"ok": True, "account": safe_acc, "notFound": True}
        if self.platform == "linux":
            try:
                res = self._run_cmd(
                    ["secret-tool", "clear", "service", KEYRING_SERVICE, "username", safe_acc],
                    capture_output=True, text=True, timeout=4, check=False,
                )
                if res.returncode in {0, 1}:
                    return {"ok": True, "account": safe_acc}
            except OSError:
                pass
            return self._delete_linux_secretstorage(safe_acc)
        return {"ok": False, "skipped": True}

    def _read_linux_secretstorage(self, safe_acc: str) -> Any:
        try:
            import secretstorage  # type: ignore[import-not-found]
        except ImportError:
            return None
        bus = None
        try:
            bus = secretstorage.dbus_init()
            col = secretstorage.get_default_collection(bus)
            if col.is_locked():
                col.unlock()
            items = list(secretstorage.search_items(bus, {"service": KEYRING_SERVICE, "username": safe_acc}))
            if not items:
                return None
            item = items[0]
            if item.is_locked():
                item.unlock()
            raw = item.get_secret()
            return parse_keyring_secret(raw.decode("utf-8") if isinstance(raw, bytes) else str(raw))
        except Exception:
            return None
        finally:
            if bus is not None:
                try:
                    bus.close()
                except Exception:
                    pass

    def _write_linux_secretstorage(self, safe_acc: str, label: str, json_str: str) -> dict[str, Any]:
        try:
            import secretstorage  # type: ignore[import-not-found]
        except ImportError:
            return {"ok": False, "error": "Linux Secret Service unavailable (install libsecret-tools or secretstorage)"}
        bus = None
        try:
            bus = secretstorage.dbus_init()
            col = secretstorage.get_default_collection(bus)
            if col.is_locked():
                col.unlock()
            col.create_item(label, {"service": KEYRING_SERVICE, "username": safe_acc}, json_str.encode("utf-8"), replace=True)
            return {"ok": True, "account": safe_acc}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            if bus is not None:
                try:
                    bus.close()
                except Exception:
                    pass

    def _delete_linux_secretstorage(self, safe_acc: str) -> dict[str, Any]:
        try:
            import secretstorage  # type: ignore[import-not-found]
        except ImportError:
            return {"ok": True, "account": safe_acc, "skipped": True}
        bus = None
        try:
            bus = secretstorage.dbus_init()
            col = secretstorage.get_default_collection(bus)
            if col.is_locked():
                col.unlock()
            for item in secretstorage.search_items(bus, {"service": KEYRING_SERVICE, "username": safe_acc}):
                item.delete()
            return {"ok": True, "account": safe_acc}
        except Exception:
            return {"ok": True, "account": safe_acc, "skipped": True}
        finally:
            if bus is not None:
                try:
                    bus.close()
                except Exception:
                    pass

    def read_active_credential(self, *, expected_email: str = "") -> dict[str, Any] | None:
        norm_expected = normalize_email(expected_email)
        unified_active = self.is_unified_session_active()
        primary_slot = "unified" if unified_active else "classic"
        secondary_slot = "classic" if unified_active else "unified"
        primary_acc = KEYRING_UNIFIED_ACCOUNT if primary_slot == "unified" else KEYRING_CLASSIC_ACCOUNT
        secondary_acc = KEYRING_UNIFIED_ACCOUNT if secondary_slot == "unified" else KEYRING_CLASSIC_ACCOUNT
        primary_file = self.jetski_unified_token_path if primary_slot == "unified" else self.jetski_token_path
        secondary_file = self.jetski_token_path if primary_slot == "unified" else self.jetski_unified_token_path
        scope, _ = self.read_credential_user_scope()

        def read_one(base_acc: str, file_path: Path, slot_name: str) -> Any:
            cred = self.read_os_credential_slot(base_acc)
            if not _has_usable_token(cred) and not cred and scope and not self.disable_os_keyring:
                scoped = self.read_os_credential_slot(f"{base_acc}-{scope}")
                if _has_usable_token(scoped):
                    cred = scoped
            if not _has_usable_token(cred) and not cred and file_path.is_file():
                file_cred = _read_json_safe(file_path)
                if _has_usable_token(file_cred):
                    cred = file_cred
            return _annotate_slot(cred, slot_name)

        primary_cred = read_one(primary_acc, primary_file, primary_slot)
        primary_state, primary_email = inspect_cred_email(primary_cred)
        primary_usable = _has_usable_token(primary_cred) and primary_state != "invalid"
        if primary_usable and (not norm_expected or primary_state == "absent" or primary_email == norm_expected):
            return primary_cred
        secondary_cred = read_one(secondary_acc, secondary_file, secondary_slot)
        secondary_state, secondary_email = inspect_cred_email(secondary_cred)
        secondary_usable = _has_usable_token(secondary_cred) and secondary_state != "invalid"
        if norm_expected and secondary_usable and secondary_email == norm_expected:
            return secondary_cred
        if norm_expected:
            return None
        if primary_usable:
            return primary_cred
        if secondary_usable:
            return secondary_cred
        return None

    def capture_snapshot(self) -> dict[str, Any]:
        desktop_db, desktop_exists = self._resolve_existing_db(self.desktop_db_candidates)
        ide_db, ide_exists = self._resolve_existing_db(self.ide_db_candidates)
        scope, _ = self.read_credential_user_scope()
        classic_cred = self.read_os_credential_slot(KEYRING_CLASSIC_ACCOUNT)
        unified_cred = self.read_os_credential_slot(KEYRING_UNIFIED_ACCOUNT)
        scoped_slots: dict[str, Any] = {}
        if scope and not self.disable_os_keyring:
            for base_acc in (KEYRING_CLASSIC_ACCOUNT, KEYRING_UNIFIED_ACCOUNT):
                scoped_name = f"{base_acc}-{scope}"
                val = self.read_os_credential_slot(scoped_name)
                if val is not None:
                    scoped_slots[scoped_name] = val

        def _read_text(p: Path) -> str | None:
            try:
                return p.read_text(encoding="utf-8") if p.is_file() else None
            except OSError:
                return None

        unified_flags = self.read_unified_session_flags()
        return {
            "capturedAtMs": int(time.time() * 1000),
            "platform": self.platform,
            "hadSlotSnapshot": True,
            "classicCred": classic_cred,
            "unifiedCred": unified_cred,
            "scopedSlots": scoped_slots,
            "unifiedFlags": unified_flags,
            "unifiedSessionActive": any(item["exists"] for item in unified_flags),
            "credentialUserScope": scope or None,
            "appStorageRaw": _read_text(self.app_storage_path),
            "desktopDbPath": str(desktop_db) if desktop_exists else None,
            "ideDbPath": str(ide_db) if ide_exists else None,
            "desktopDbRows": read_state_db_items(desktop_db, _STATE_DB_KEYS) if desktop_exists else {},
            "ideDbRows": read_state_db_items(ide_db, _STATE_DB_KEYS) if ide_exists else {},
            "googleAccountsRaw": _read_text(self.google_accounts_path),
            "oauthCredsRaw": _read_text(self.oauth_creds_path),
            "jetskiTokenRaw": _read_text(self.jetski_token_path),
            "jetskiUnifiedTokenRaw": _read_text(self.jetski_unified_token_path),
            "cliTokenRaw": _read_text(self.cli_token_path),
        }

    def apply_credential(
        self,
        *,
        email: str,
        name: str = "",
        access_token: str = "",
        refresh_token: str = "",
        expires_at: Any = None,
        id_token: str = "",
        oauth_slot: Any = None,
        oauth_client_key: Any = None,
        oauth_client_id: Any = None,
        writer_id: Any = None,
        auth_method: Any = None,
    ) -> dict[str, Any]:
        expiry_seconds = _parse_expiry_seconds(expires_at)
        iso_expiry = datetime.fromtimestamp(expiry_seconds, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        target_slot = infer_oauth_slot(
            oauth_slot=oauth_slot,
            oauth_client_key=oauth_client_key,
            oauth_client_id=oauth_client_id,
        )
        target_account = KEYRING_UNIFIED_ACCOUNT if target_slot == "unified" else KEYRING_CLASSIC_ACCOUNT
        secondary_account = KEYRING_CLASSIC_ACCOUNT if target_slot == "unified" else KEYRING_UNIFIED_ACCOUNT
        resolved_auth_method = normalize_auth_method(auth_method, "consumer")
        unified_fields: dict[str, Any] = {}
        if target_slot == "unified":
            unified_fields = {
                "unified": True,
                "writer_id": normalize_unified_writer_id(writer_id) or generate_unified_writer_id(),
            }

        system_payload: dict[str, Any] = {
            "token": {
                "access_token": access_token,
                "token_type": "Bearer",
                "refresh_token": refresh_token,
                "expiry": iso_expiry,
            },
            "auth_method": resolved_auth_method,
            **unified_fields,
        }
        if email:
            system_payload["id_token_email"] = email
        if id_token:
            system_payload["id_token"] = id_token

        # Windows Credential Manager generic blob limit is 2560 bytes.
        if (
            self.platform == "win32"
            and id_token
            and len(json.dumps(system_payload, separators=(",", ":")).encode("utf-8")) > 2500
        ):
            system_payload.pop("id_token", None)

        steps: dict[str, Any] = {"targetSlot": target_slot}
        if not self.disable_os_keyring and self.platform in {"win32", "darwin", "linux"}:
            stage = {
                "win32": "windows_credmgr",
                "darwin": "macos_keychain",
                "linux": "linux_keyring",
            }[self.platform]
            steps["osCred"] = self.write_os_credential_slot(system_payload, target_account)
            if not steps["osCred"].get("ok"):
                return {"ok": False, "stage": stage, "error": steps["osCred"].get("error"), "stepResults": steps}
            steps["secondaryOsCredCleanup"] = self.delete_os_credential_slot(secondary_account)
            scope, _ = self.read_credential_user_scope()
            if scope:
                self.delete_os_credential_slot(f"{secondary_account}-{scope}")

        steps["unifiedFlag"] = self.set_unified_session_flag(target_slot == "unified")
        steps["appStorageSync"] = self.sync_app_storage_last_login_email(email)

        oauth_topic_b64 = build_unified_oauth_token_topic_base64(
            access_token=access_token,
            refresh_token=refresh_token,
            expiry_seconds=expiry_seconds,
            id_token=id_token,
        )
        user_topic_b64 = build_unified_user_status_topic_base64(email=email, name=name)
        db_entries = {
            "antigravityUnifiedStateSync.oauthToken": oauth_topic_b64,
            "antigravityUnifiedStateSync.userStatus": user_topic_b64,
            "antigravityOnboarding": "true",
        }
        desktop_db, desktop_exists = self._resolve_existing_db(self.desktop_db_candidates)
        if desktop_exists:
            wr_desktop = write_state_db_items(desktop_db, db_entries)
            steps["desktopDb"] = {**wr_desktop, "path": str(desktop_db)}
            if not wr_desktop.get("ok"):
                return {"ok": False, "stage": "desktop_state_db", "error": wr_desktop.get("error"), "stepResults": steps}
        else:
            is_hub_keyring_only = bool(steps.get("osCred", {}).get("ok") or self.app_storage_path.is_file())
            steps["desktopDb"] = {
                "ok": True,
                "skipped": True,
                "reason": "hub_keyring_only" if is_hub_keyring_only else "state_db_not_found",
            }
        ide_db, ide_exists = self._resolve_existing_db(self.ide_db_candidates)
        if ide_exists:
            steps["ideDb"] = {**write_state_db_items(ide_db, db_entries), "path": str(ide_db)}
        else:
            steps["ideDb"] = {"ok": True, "skipped": True, "reason": "state_db_not_found"}

        try:
            self.google_accounts_path.parent.mkdir(parents=True, exist_ok=True)
            prev_ga = _read_json_safe(self.google_accounts_path, {"active": "", "old": []})
            if not isinstance(prev_ga, dict):
                prev_ga = {"active": "", "old": []}
            old_list = [str(item) for item in (prev_ga.get("old") or []) if item]
            prev_active = str(prev_ga.get("active") or "")
            if prev_active and prev_active.lower() != email.lower() and prev_active not in old_list:
                old_list.append(prev_active)
            atomic_write_json(self.google_accounts_path, {"active": email, "old": old_list})

            oauth_creds: dict[str, Any] = {
                "access_token": access_token,
                "refresh_token": refresh_token,
                "token_type": "Bearer",
                "expiry_date": expiry_seconds * 1000,
                "scope": " ".join(ANTIGRAVITY_OAUTH_SCOPES),
            }
            if id_token:
                oauth_creds["id_token"] = id_token
            atomic_write_json(self.oauth_creds_path, oauth_creds)

            if self.cli_token_path.parent.is_dir():
                atomic_write_json(self.cli_token_path, system_payload)
            if target_slot == "unified":
                if self.jetski_unified_token_path.exists() or self.jetski_token_path.exists():
                    atomic_write_json(self.jetski_unified_token_path, system_payload)
                if self.jetski_token_path.exists():
                    try:
                        self.jetski_token_path.unlink()
                    except OSError:
                        pass
            else:
                if self.jetski_token_path.exists() or self.jetski_unified_token_path.exists():
                    atomic_write_json(self.jetski_token_path, system_payload)
                if self.jetski_unified_token_path.exists():
                    try:
                        self.jetski_unified_token_path.unlink()
                    except OSError:
                        pass
            steps["cliFiles"] = {"ok": True}
        except OSError as exc:
            steps["cliFiles"] = {"ok": False, "error": str(exc)}

        return {"ok": True, "targetSlot": target_slot, "stepResults": steps}

    def restore_snapshot(self, snap: dict[str, Any] | None) -> dict[str, Any]:
        if not isinstance(snap, dict):
            return {"ok": False, "error": "invalid_snapshot"}
        try:
            if not self.disable_os_keyring:
                had_slots = bool(snap.get("hadSlotSnapshot"))
                if snap.get("classicCred") is not None:
                    self.write_os_credential_slot(snap["classicCred"], KEYRING_CLASSIC_ACCOUNT)
                elif had_slots:
                    self.delete_os_credential_slot(KEYRING_CLASSIC_ACCOUNT)
                if snap.get("unifiedCred") is not None:
                    self.write_os_credential_slot(snap["unifiedCred"], KEYRING_UNIFIED_ACCOUNT)
                elif had_slots:
                    self.delete_os_credential_slot(KEYRING_UNIFIED_ACCOUNT)
                scoped = snap.get("scopedSlots")
                if isinstance(scoped, dict):
                    for acc_name, val in scoped.items():
                        if val is not None:
                            self.write_os_credential_slot(val, acc_name)

            for item in snap.get("unifiedFlags") or []:
                flag_path_str = item.get("path") if isinstance(item, dict) else None
                if not flag_path_str:
                    continue
                flag_path = Path(flag_path_str)
                if item.get("exists"):
                    flag_path.parent.mkdir(parents=True, exist_ok=True)
                    flag_path.write_text(str(item.get("content") or ""), encoding="utf-8")
                elif flag_path.exists():
                    try:
                        flag_path.unlink()
                    except OSError:
                        pass

            if snap.get("appStorageRaw") is not None and self.app_storage_path.parent.is_dir():
                atomic_write_text(self.app_storage_path, str(snap["appStorageRaw"]))

            for path_key, rows_key, candidates in (
                ("desktopDbPath", "desktopDbRows", self.desktop_db_candidates),
                ("ideDbPath", "ideDbRows", self.ide_db_candidates),
            ):
                rows = snap.get(rows_key)
                if isinstance(rows, dict) and rows:
                    target_db = Path(snap[path_key]) if snap.get(path_key) else self._resolve_existing_db(candidates)[0]
                    if target_db.is_file():
                        write_state_db_items(target_db, rows)

            for raw_key, target_path in (
                ("googleAccountsRaw", self.google_accounts_path),
                ("oauthCredsRaw", self.oauth_creds_path),
                ("jetskiTokenRaw", self.jetski_token_path),
                ("jetskiUnifiedTokenRaw", self.jetski_unified_token_path),
                ("cliTokenRaw", self.cli_token_path),
            ):
                if raw_key not in snap:
                    continue
                raw_val = snap.get(raw_key)
                if raw_val is not None and target_path.parent.is_dir():
                    atomic_write_text(target_path, str(raw_val))
                elif raw_val is None and target_path.exists():
                    try:
                        target_path.unlink()
                    except OSError:
                        pass
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}


def extract_credential_from_snapshot(snap: dict[str, Any] | None, expected_email: str) -> dict[str, Any] | None:
    """Safely extract a refreshable credential for `expected_email` from a captured snapshot."""
    target = normalize_email(expected_email)
    if not isinstance(snap, dict) or not target:
        return None
    ordered_slots = (
        [("unified", snap.get("unifiedCred")), ("classic", snap.get("classicCred"))]
        if snap.get("unifiedSessionActive")
        else [("classic", snap.get("classicCred")), ("unified", snap.get("unifiedCred"))]
    )
    for slot_name, cred in ordered_slots:
        if not isinstance(cred, dict):
            continue
        token = cred.get("token") if isinstance(cred.get("token"), dict) else cred
        refresh = str(token.get("refresh_token") or "").strip()
        if not refresh:
            continue
        cred_state, cred_email = inspect_cred_email(cred)
        if cred_state == "invalid":
            continue
        if cred_email and cred_email != target:
            continue
        return {
            "email": cred_email or target,
            "accessToken": str(token.get("access_token") or ""),
            "refreshToken": refresh,
            "expiresAt": token.get("expiry") or token.get("expiry_date") or None,
            "idToken": str(cred.get("id_token") or ""),
            "oauthSlot": "unified" if cred.get("unified") is True or slot_name == "unified" else "classic",
            "writerId": normalize_unified_writer_id(cred.get("writer_id")),
            "authMethod": normalize_auth_method(cred.get("auth_method"), ""),
            "source": f"os_keyring_{slot_name}",
        }
    rows = snap.get("desktopDbRows")
    if isinstance(rows, dict):
        tok = parse_unified_oauth_token_topic_base64(rows.get("antigravityUnifiedStateSync.oauthToken"))
        user = parse_unified_user_status_topic_base64(rows.get("antigravityUnifiedStateSync.userStatus"))
        db_state, db_email = inspect_cred_email({
            "id_token": tok.get("idToken") if tok else "",
            "id_token_email": user.get("email") if user else "",
        })
        if tok and tok.get("refreshToken") and db_state != "invalid" and (not db_email or db_email == target):
            exp_sec = tok.get("expirySeconds")
            iso_exp = (
                datetime.fromtimestamp(exp_sec, tz=timezone.utc).isoformat().replace("+00:00", "Z")
                if isinstance(exp_sec, int) and exp_sec > 0
                else None
            )
            return {
                "email": db_email or target,
                "accessToken": str(tok.get("accessToken") or ""),
                "refreshToken": str(tok.get("refreshToken") or ""),
                "expiresAt": iso_exp,
                "idToken": str(tok.get("idToken") or ""),
                "oauthSlot": "classic",
                "writerId": "",
                "authMethod": "consumer",
                "source": "desktop_state_db",
            }
    return None
