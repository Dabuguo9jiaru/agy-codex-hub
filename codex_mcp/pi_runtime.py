"""Pi Agent (@earendil-works/pi-coding-agent) discovery, one-click setup, and OAuth bridge."""

from __future__ import annotations

import base64
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time
from typing import Any

from codex_mcp.proc import run_noninteractive


PI_PACKAGE_NAME = "@earendil-works/pi-coding-agent"
PI_PACKAGE_VERSION = "1.10.0"
PI_PACKAGE_SPEC = f"{PI_PACKAGE_NAME}@{PI_PACKAGE_VERSION}"
PI_NPM_REGISTRY = "https://registry.npmjs.org"
MIN_NODE_VERSION = (22, 19, 0)
PI_THINKING_LEVELS = ("off", "minimal", "low", "medium", "high", "xhigh", "max")

_SEMVER_RE = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")
_SAFE_ACCOUNT_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_INPROC_LOCK = threading.Lock()


def map_reasoning_to_pi_thinking(effort: str | None) -> str:
    raw = (effort or "").strip().lower()
    if raw in PI_THINKING_LEVELS:
        return raw
    if raw in ("ultra", "persistent"):
        return "max"
    return "medium"


def parse_semver(text: str | None) -> tuple[int, int, int] | None:
    if not text:
        return None
    m = _SEMVER_RE.search(text)
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _safe_account_slug(account_id: str | None) -> str:
    raw = (account_id or "default").strip()
    if not raw or raw == "default":
        return "default"
    slug = _SAFE_ACCOUNT_RE.sub("_", raw).strip("_")[:40] or "acct"
    if slug != raw:
        return f"{slug}_{sha256(raw.encode('utf-8')).hexdigest()[:8]}"
    return slug


def default_codex_root(home_dir: Path | None = None) -> Path:
    return Path(os.path.abspath(home_dir or Path.home())) / ".codex"


def default_pi_runtime_root(home_dir: Path | None = None) -> Path:
    return default_codex_root(home_dir) / "pi-runtime"


def default_pi_agents_root(home_dir: Path | None = None) -> Path:
    return default_codex_root(home_dir) / "pi-agents"


def default_pi_sessions_root(home_dir: Path | None = None) -> Path:
    return default_codex_root(home_dir) / "pi-sessions"


def default_pi_threads_path(home_dir: Path | None = None) -> Path:
    return default_codex_root(home_dir) / "pi-threads-v1.json"


def pi_agent_dir_for_account(account_id: str | None, home_dir: Path | None = None) -> Path:
    return default_pi_agents_root(home_dir) / _safe_account_slug(account_id)


def _reject_symlink(path: Path) -> bool:
    """Return True if path exists and is not a symlink/reparse point; raise on link."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(info.st_mode) or (getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)):
        raise OSError(f"Refusing symlink or reparse point: {path}")
    return True


def _reject_symlinks_under(root: Path, target: Path) -> None:
    """Check root and every intermediate path component up to target before resolve/IO."""
    root_abs = Path(os.path.abspath(root))
    target_abs = Path(os.path.abspath(target))
    try:
        rel = target_abs.relative_to(root_abs)
    except ValueError as exc:
        raise OSError(f"Path {target_abs} escapes managed root {root_abs}") from exc
    cur = root_abs
    _reject_symlink(cur)
    for part in rel.parts:
        cur = cur / part
        _reject_symlink(cur)


@contextmanager
def _file_lock(key: str) -> Iterator[None]:
    digest = sha256(key.encode("utf-8", errors="replace")).hexdigest()[:16]
    lock_path = Path(tempfile.gettempdir()) / f"agy-codex-pi-{digest}.lock"
    with _INPROC_LOCK, lock_path.open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def _restrict_owner_only(path: Path) -> str | None:
    """Restrict file permissions to current user. Returns optional warning string."""
    if os.name != "nt":
        try:
            os.chmod(path, 0o600)
        except OSError as exc:
            return f"chmod_failed: {exc}"
        return None
    user = os.environ.get("USERNAME", "").strip()
    domain = os.environ.get("USERDOMAIN", "").strip()
    principal = f"{domain}\\{user}" if domain and user else user
    if not principal:
        return "acl_skipped_no_user"
    try:
        proc = run_noninteractive(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{principal}:F"],
            timeout=8,
        )
        if proc.returncode != 0:
            return f"acl_warning: {(proc.stderr or proc.stdout or '').strip()[:120]}"
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"acl_warning: {exc}"
    return None


def _atomic_write_json(
    path: Path,
    payload: dict[str, Any],
    *,
    owner_only: bool = False,
    managed_root: Path | None = None,
) -> str | None:
    if managed_root is not None:
        _reject_symlinks_under(managed_root, path)
    else:
        _reject_symlink(path.parent)
        _reject_symlink(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if managed_root is not None:
        _reject_symlinks_under(managed_root, path)
    else:
        _reject_symlink(path.parent)
    data = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix=".tmp")
    tmp_path = Path(tmp.name)
    try:
        tmp.close()
        if owner_only:
            acl_err = _restrict_owner_only(tmp_path)
            if acl_err:
                raise OSError(f"Failed to enforce owner-only permissions on sensitive file: {acl_err}")
        tmp_path.write_bytes(data)
        if managed_root is not None:
            _reject_symlinks_under(managed_root, path)
        else:
            _reject_symlink(path)
        os.replace(tmp_path, path)
    except OSError:
        tmp_path.unlink(missing_ok=True)
        raise
    return None


def find_node_exe() -> str | None:
    override = os.environ.get("PI_NODE_EXE", "").strip()
    if override and Path(override).is_file():
        return override
    found = shutil.which("node")
    if found:
        return found
    if os.name == "nt":
        for cand in (
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs" / "node.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "nodejs" / "node.exe",
        ):
            if cand.is_file():
                return str(cand)
    return None


def get_node_version(node_exe: str | None) -> tuple[str | None, tuple[int, int, int] | None]:
    if not node_exe:
        return None, None
    try:
        proc = run_noninteractive([node_exe, "-v"], timeout=5)
        if proc.returncode == 0:
            ver_str = (proc.stdout or "").strip()
            return ver_str or None, parse_semver(ver_str)
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None, None


def find_npm_exe() -> str | None:
    if os.name == "nt":
        found = shutil.which("npm.cmd") or shutil.which("npm")
        if found and found.lower().endswith(".ps1"):
            cmd_sibling = Path(found).with_suffix(".cmd")
            if cmd_sibling.is_file():
                return str(cmd_sibling)
        if found:
            return found
        pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs" / "npm.cmd"
        return str(pf) if pf.is_file() else None
    return shutil.which("npm")


def _is_wsl_bash(path_str: str) -> bool:
    norm = path_str.replace("\\", "/").lower()
    return (
        norm.endswith("/system32/bash.exe")
        or norm.endswith("/syswow64/bash.exe")
        or "/windowsapps/" in norm
    )


def find_git_bash() -> str | None:
    if os.name != "nt":
        return shutil.which("bash")
    override = os.environ.get("PI_GIT_BASH", "").strip()
    if override and Path(override).is_file() and not _is_wsl_bash(override):
        return override
    git_exe = shutil.which("git")
    candidates: list[Path] = []
    if git_exe:
        git_path = Path(git_exe).resolve()
        # Typical layouts: <Git>\cmd\git.exe or <Git>\bin\git.exe
        git_root = git_path.parent.parent
        candidates.extend([git_root / "bin" / "bash.exe", git_root / "usr" / "bin" / "bash.exe"])
    candidates.extend([
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "bin" / "bash.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "usr" / "bin" / "bash.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Git" / "bin" / "bash.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Git" / "bin" / "bash.exe",
    ])
    for cand in candidates:
        if cand.is_file() and not _is_wsl_bash(str(cand)):
            return str(cand)
    which_bash = shutil.which("bash")
    if which_bash and not _is_wsl_bash(which_bash):
        return which_bash
    return None


def _read_pkg_version(pkg_dir: Path) -> str | None:
    pkg_json = pkg_dir / "package.json"
    if not pkg_json.is_file():
        return None
    try:
        data = json.loads(pkg_json.read_text(encoding="utf-8"))
        ver = data.get("version")
        return str(ver).strip() if isinstance(ver, str) and ver.strip() else None
    except (OSError, ValueError):
        return None


def _find_cli_js_in_pkg(pkg_dir: Path) -> Path | None:
    for rel in ("dist/bundle/cli.js", "dist/cli.js"):
        cand = pkg_dir / rel
        if cand.is_file():
            return cand
    return None


def _resolve_global_pi_cli_js() -> tuple[str | None, str | None, str | None]:
    """Return (cli_js, exe_path, version) for globally installed Pi CLI if present."""
    search_roots: list[Path] = []
    if os.name == "nt":
        appdata = os.environ.get("APPDATA", "").strip()
        if appdata:
            search_roots.append(Path(appdata) / "npm" / "node_modules")
    which_pi = shutil.which("pi.cmd") or shutil.which("pi")
    if which_pi:
        p = Path(which_pi).resolve()
        search_roots.append(p.parent / "node_modules")
        search_roots.append(p.parent.parent / "lib" / "node_modules")
    for root in search_roots:
        for scope_pkg in (
            root / "@earendil-works" / "pi-coding-agent",
            root / "@mariozechner" / "pi-coding-agent",
        ):
            cli_js = _find_cli_js_in_pkg(scope_pkg)
            if cli_js:
                return str(cli_js), which_pi, _read_pkg_version(scope_pkg)
    return None, which_pi, None


def find_pi_runtime(home_dir: Path | None = None) -> dict[str, Any]:
    node_exe = find_node_exe()
    node_ver_str, node_ver_tuple = get_node_version(node_exe)
    node_ok = bool(node_ver_tuple and node_ver_tuple >= MIN_NODE_VERSION)
    npm_exe = find_npm_exe()
    git_bash = find_git_bash()
    runtime_dir = default_pi_runtime_root(home_dir)

    env_override = os.environ.get("PI_AGENT_EXE", "").strip()
    if env_override and Path(env_override).is_file():
        is_js = env_override.lower().endswith((".js", ".mjs", ".cjs"))
        return {
            "installed": True,
            "source": "env",
            "version": None,
            "cli_js": env_override if is_js else None,
            "exe_path": None if is_js else env_override,
            "runtime_dir": str(runtime_dir),
            "node_exe": node_exe,
            "node_version": node_ver_str,
            "node_ok": node_ok,
            "npm_exe": npm_exe,
            "git_bash": git_bash,
        }

    managed_pkg = runtime_dir / "node_modules" / "@earendil-works" / "pi-coding-agent"
    managed_cli = _find_cli_js_in_pkg(managed_pkg)
    if managed_cli is not None:
        return {
            "installed": True,
            "source": "managed",
            "version": _read_pkg_version(managed_pkg),
            "cli_js": str(managed_cli),
            "exe_path": None,
            "runtime_dir": str(runtime_dir),
            "node_exe": node_exe,
            "node_version": node_ver_str,
            "node_ok": node_ok,
            "npm_exe": npm_exe,
            "git_bash": git_bash,
        }

    global_cli, global_exe, global_ver = _resolve_global_pi_cli_js()
    if global_cli or global_exe:
        return {
            "installed": True,
            "source": "global",
            "version": global_ver,
            "cli_js": global_cli,
            "exe_path": global_exe,
            "runtime_dir": str(runtime_dir),
            "node_exe": node_exe,
            "node_version": node_ver_str,
            "node_ok": node_ok,
            "npm_exe": npm_exe,
            "git_bash": git_bash,
        }

    return {
        "installed": False,
        "source": "none",
        "version": None,
        "cli_js": None,
        "exe_path": None,
        "runtime_dir": str(runtime_dir),
        "node_exe": node_exe,
        "node_version": node_ver_str,
        "node_ok": node_ok,
        "npm_exe": npm_exe,
        "git_bash": git_bash,
    }


def build_pi_launch_cmd(runtime: dict[str, Any]) -> list[str]:
    cli_js = runtime.get("cli_js")
    node_exe = runtime.get("node_exe")
    exe_path = runtime.get("exe_path")
    if cli_js:
        if not node_exe:
            raise RuntimeError("Node.js (>=22.19.0) is required to run Pi Agent.")
        return [str(node_exe), str(cli_js)]
    if exe_path:
        return [str(exe_path)]
    raise RuntimeError("Pi Agent is not installed. Run one-click Pi Agent setup first.")


def _decode_jwt_payload(token: str | None) -> dict[str, Any]:
    if not isinstance(token, str) or not token.strip():
        return {}
    parts = token.strip().split(".")
    if len(parts) != 3:
        return {}
    try:
        padded = parts[1] + "=" * ((4 - len(parts[1]) % 4) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def inspect_codex_auth(codex_home: Path) -> dict[str, Any]:
    auth_path = codex_home / "auth.json"
    if not auth_path.is_file():
        return {"available": False, "mode": "missing", "path": str(auth_path)}
    try:
        data = json.loads(auth_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        return {"available": False, "mode": "error", "path": str(auth_path), "error": str(exc)}
    if not isinstance(data, dict):
        return {"available": False, "mode": "error", "path": str(auth_path), "error": "Invalid auth.json format"}

    tokens = data.get("tokens")
    if isinstance(tokens, dict):
        access = str(tokens.get("access_token") or "").strip()
        refresh = str(tokens.get("refresh_token") or "").strip()
        oauth_account_id = str(tokens.get("account_id") or "").strip()
        if access:
            access_claims = _decode_jwt_payload(access)
            id_claims = _decode_jwt_payload(tokens.get("id_token"))
            exp_sec = access_claims.get("exp")
            expires_ms = (
                int(exp_sec * 1000)
                if isinstance(exp_sec, (int, float)) and exp_sec > 0
                else int((time.time() + 3600) * 1000)
            )
            email = None
            for claim in (id_claims, access_claims):
                cand = claim.get("email")
                if isinstance(cand, str) and "@" in cand:
                    email = cand.strip()
                    break
                auth_obj = claim.get("https://api.openai.com/profile")
                if isinstance(auth_obj, dict) and isinstance(auth_obj.get("email"), str):
                    email = auth_obj["email"].strip()
                    break
            if not oauth_account_id:
                auth_ns = access_claims.get("https://api.openai.com/auth")
                if isinstance(auth_ns, dict) and isinstance(auth_ns.get("chatgpt_account_id"), str):
                    oauth_account_id = auth_ns["chatgpt_account_id"].strip()
            return {
                "available": True,
                "mode": "oauth",
                "provider": "openai-codex",
                "path": str(auth_path),
                "access": access,
                "refresh": refresh,
                "expires": expires_ms,
                "accountId": oauth_account_id,
                "email": email,
            }

    api_key = str(data.get("OPENAI_API_KEY") or "").strip()
    if api_key:
        return {
            "available": True,
            "mode": "api_key",
            "provider": "openai",
            "path": str(auth_path),
            "api_key": api_key,
            "email": None,
        }
    return {"available": False, "mode": "missing", "path": str(auth_path)}


def ensure_pi_settings(agent_dir: Path, git_bash: str | None, *, managed_root: Path | None = None) -> str | None:
    """Ensure Pi settings.json has valid shellPath on Windows without clobbering user keys."""
    settings_path = agent_dir / "settings.json"
    if managed_root is not None:
        _reject_symlinks_under(managed_root, settings_path)
    else:
        _reject_symlink(settings_path)
    existing: dict[str, Any] = {}
    if settings_path.is_file():
        try:
            loaded = json.loads(settings_path.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                existing = loaded
        except (OSError, ValueError):
            existing = {}

    desired_shell = git_bash if (os.name == "nt" and git_bash and Path(git_bash).is_file()) else None
    current_shell = existing.get("shellPath")
    needs_write = False
    if desired_shell and (not isinstance(current_shell, str) or not Path(current_shell).is_file() or _is_wsl_bash(current_shell)):
        existing["shellPath"] = desired_shell
        needs_write = True
    if not settings_path.is_file() or needs_write:
        _atomic_write_json(settings_path, existing, owner_only=False, managed_root=managed_root)
    return existing.get("shellPath") if isinstance(existing.get("shellPath"), str) else None


def sync_codex_auth_to_pi(
    codex_home: Path,
    account_id: str | None = "default",
    *,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """One-way sync active Codex account auth into per-account isolated PI_CODING_AGENT_DIR."""
    agents_root = default_pi_agents_root(home_dir)
    agent_dir = pi_agent_dir_for_account(account_id, home_dir=home_dir)
    git_bash = find_git_bash()
    codex_auth = inspect_codex_auth(codex_home)
    if not codex_auth.get("available"):
        return {
            "ok": False,
            "synced": False,
            "auth_ready": False,
            "auth_source": "missing",
            "provider": "openai-codex",
            "agent_dir": str(agent_dir),
            "email": None,
            "account_id": _safe_account_slug(account_id),
            "error": codex_auth.get("error") or "No active Codex OAuth or API key found in auth.json.",
        }

    with _file_lock(f"pi-agent-auth:{agent_dir}"):
        _reject_symlink(default_codex_root(home_dir))
        _reject_symlinks_under(agents_root, agent_dir)
        shell_path = ensure_pi_settings(agent_dir, git_bash, managed_root=agents_root)
        auth_path = agent_dir / "auth.json"
        _reject_symlinks_under(agents_root, auth_path)
        existing: dict[str, Any] = {}
        if auth_path.is_file():
            try:
                loaded = json.loads(auth_path.read_text(encoding="utf-8-sig"))
                if isinstance(loaded, dict):
                    existing = loaded
            except (OSError, ValueError):
                existing = {}

        provider = codex_auth["provider"]
        if codex_auth["mode"] == "oauth":
            entry: dict[str, Any] = {
                "type": "oauth",
                "access": codex_auth["access"],
                "refresh": codex_auth["refresh"],
                "expires": codex_auth["expires"],
            }
            if codex_auth.get("accountId"):
                entry["accountId"] = codex_auth["accountId"]
            existing["openai-codex"] = entry
        else:
            existing["openai"] = {"type": "api_key", "key": codex_auth["api_key"]}

        acl_warn = _atomic_write_json(auth_path, existing, owner_only=True, managed_root=agents_root)

    return {
        "ok": True,
        "synced": True,
        "auth_ready": True,
        "auth_source": "codex_bridge",
        "provider": provider,
        "agent_dir": str(agent_dir),
        "auth_path": str(agent_dir / "auth.json"),
        "email": codex_auth.get("email"),
        "account_id": _safe_account_slug(account_id),
        "expires_at_ms": codex_auth.get("expires"),
        "shell_path": shell_path,
        "warning": acl_warn,
        "error": None,
    }


def merge_no_proxy_env(env: dict[str, str]) -> None:
    """Ensure loopback hosts bypass system HTTP/HTTPS proxies for local router calls."""
    required = ("127.0.0.1", "localhost", "::1")
    for key in ("NO_PROXY", "no_proxy"):
        existing = [item.strip() for item in str(env.get(key) or "").split(",") if item.strip()]
        seen = {item.lower() for item in existing}
        for host in required:
            if host not in seen:
                existing.append(host)
                seen.add(host)
        env[key] = ",".join(existing)


def ensure_pi_router_agent_dir(
    route_token: str,
    router_base_url: str,
    *,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """Create a managed PI_CODING_AGENT_DIR pointing openai-codex/openai at LocalAccountRouter."""
    from .local_router import make_virtual_router_jwt

    agents_root = default_pi_agents_root(home_dir)
    safe_token = re.sub(r"[^a-zA-Z0-9._-]+", "_", str(route_token or "router")).strip("._-") or "router"
    agent_dir = agents_root / f"router-{safe_token[:48]}"
    git_bash = find_git_bash()

    with _file_lock(f"pi-router-agent:{agent_dir}"):
        _reject_symlink(default_codex_root(home_dir))
        _reject_symlinks_under(agents_root, agent_dir)
        shell_path = ensure_pi_settings(agent_dir, git_bash, managed_root=agents_root)

        jwt = make_virtual_router_jwt()
        auth_payload = {
            "openai-codex": {
                "type": "oauth",
                "access": jwt,
                "refresh": "rt_agy_local_router",
                "expires": int((time.time() + 86400 * 365) * 1000),
                "accountId": "acct_agy_local_router",
            },
            "openai": {
                "type": "api_key",
                "key": "agy-local-router",
            },
        }
        models_payload = {
            "providers": {
                "openai-codex": {
                    "baseUrl": router_base_url,
                },
                "openai": {
                    "baseUrl": router_base_url,
                },
            }
        }
        _atomic_write_json(agent_dir / "auth.json", auth_payload, owner_only=True, managed_root=agents_root)
        _atomic_write_json(agent_dir / "models.json", models_payload, owner_only=False, managed_root=agents_root)

    return {
        "ok": True,
        "provider": "openai-codex",
        "agent_dir": str(agent_dir),
        "shell_path": shell_path,
        "router_base_url": router_base_url,
    }


def cleanup_pi_router_agent_dir(agent_dir: Path, *, home_dir: Path | None = None) -> None:
    """Best-effort cleanup of an ephemeral per-turn Pi router agent directory."""
    try:
        agents_root = default_pi_agents_root(home_dir).resolve()
        target = agent_dir.resolve()
        if target.parent == agents_root and target.name.startswith("router-") and not agent_dir.is_symlink():
            shutil.rmtree(target, ignore_errors=True)
    except OSError:
        pass


def inspect_pi_auth_state(
    codex_home: Path,
    account_id: str | None = "default",
    *,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    agent_dir = pi_agent_dir_for_account(account_id, home_dir=home_dir)
    auth_path = agent_dir / "auth.json"
    codex_auth = inspect_codex_auth(codex_home)
    pi_synced = False
    pi_provider = codex_auth.get("provider") or "openai-codex"
    pi_expires_ms: int | None = None
    if auth_path.is_file():
        try:
            loaded = json.loads(auth_path.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                oc = loaded.get("openai-codex")
                oa = loaded.get("openai")
                if isinstance(oc, dict) and oc.get("type") == "oauth" and str(oc.get("access") or "").strip():
                    pi_synced = True
                    pi_provider = "openai-codex"
                    exp = oc.get("expires")
                    if isinstance(exp, (int, float)):
                        pi_expires_ms = int(exp)
                elif isinstance(oa, dict) and oa.get("type") == "api_key" and str(oa.get("key") or "").strip():
                    pi_synced = True
                    pi_provider = "openai"
        except (OSError, ValueError):
            pass

    return {
        "agent_dir": str(agent_dir),
        "auth_path": str(auth_path),
        "pi_auth_synced": pi_synced,
        "codex_auth_available": bool(codex_auth.get("available")),
        "auth_ready": bool(codex_auth.get("available")),
        "auth_source": "codex_bridge" if codex_auth.get("available") else "missing",
        "provider": pi_provider,
        "email": codex_auth.get("email"),
        "account_id": _safe_account_slug(account_id),
        "expires_at_ms": pi_expires_ms or codex_auth.get("expires"),
    }


def get_pi_status(
    codex_home: Path,
    account_id: str | None = "default",
    *,
    execution_engine: str = "codex",
    home_dir: Path | None = None,
) -> dict[str, Any]:
    runtime = find_pi_runtime(home_dir=home_dir)
    auth = inspect_pi_auth_state(codex_home, account_id, home_dir=home_dir)
    warnings: list[str] = []
    if not runtime["node_exe"]:
        warnings.append("node_missing")
    elif not runtime["node_ok"]:
        warnings.append("node_outdated")
    if os.name == "nt" and not runtime["git_bash"]:
        warnings.append("git_bash_missing")
    if not auth["codex_auth_available"] and not auth["pi_auth_synced"]:
        warnings.append("codex_auth_missing")

    version_ok = (
        runtime["source"] != "managed"
        or parse_semver(runtime.get("version")) == parse_semver(PI_PACKAGE_VERSION)
    )
    ready = bool(runtime["installed"] and version_ok and (runtime["node_ok"] or runtime["exe_path"]) and auth["auth_ready"])
    return {
        "ok": True,
        "action": "status",
        "package_name": PI_PACKAGE_NAME,
        "pinned_version": PI_PACKAGE_VERSION,
        "min_node_version": ".".join(str(x) for x in MIN_NODE_VERSION),
        "execution_engine": execution_engine if execution_engine in ("codex", "pi") else "codex",
        "installed": runtime["installed"],
        "source": runtime["source"],
        "version": runtime["version"],
        "cli_js": runtime["cli_js"],
        "exe_path": runtime["exe_path"],
        "runtime_dir": runtime["runtime_dir"],
        "node_exe": runtime["node_exe"],
        "node_version": runtime["node_version"],
        "node_ok": runtime["node_ok"],
        "npm_exe": runtime["npm_exe"],
        "git_bash": runtime["git_bash"],
        "git_bash_ok": bool(runtime["git_bash"]) if os.name == "nt" else True,
        "auth": auth,
        "ready": ready,
        "can_setup": bool(runtime["node_ok"] and runtime["npm_exe"]),
        "can_remove_managed": runtime["source"] == "managed",
        "warnings": warnings,
    }


def verify_pi_cli_version(runtime: dict[str, Any]) -> tuple[bool, str]:
    try:
        cmd = [*build_pi_launch_cmd(runtime), "--version"]
        proc = run_noninteractive(cmd, timeout=15)
        out = (proc.stdout or proc.stderr or "").strip()
        if proc.returncode == 0:
            return True, out or (runtime.get("version") or PI_PACKAGE_VERSION)
        return False, out or f"exit={proc.returncode}"
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)


def setup_pi_runtime(
    codex_home: Path,
    account_id: str | None = "default",
    *,
    force_reinstall: bool = False,
    home_dir: Path | None = None,
    timeout_sec: float = 180.0,
) -> dict[str, Any]:
    steps: list[dict[str, Any]] = []
    runtime = find_pi_runtime(home_dir=home_dir)
    if not runtime["node_exe"] or not runtime["node_ok"]:
        msg = f"Node.js >= {'.'.join(map(str, MIN_NODE_VERSION))} is required (detected: {runtime['node_version'] or 'none'})."
        steps.append({"id": "check_node", "status": "failed", "detail": msg})
        return {"ok": False, "action": "setup", "steps": steps, "error": msg, "status": get_pi_status(codex_home, account_id, home_dir=home_dir)}
    steps.append({"id": "check_node", "status": "ok", "detail": f"Node {runtime['node_version']}"})

    if not runtime["npm_exe"]:
        msg = "npm executable not found on PATH."
        steps.append({"id": "check_npm", "status": "failed", "detail": msg})
        return {"ok": False, "action": "setup", "steps": steps, "error": msg, "status": get_pi_status(codex_home, account_id, home_dir=home_dir)}

    runtime_dir = default_pi_runtime_root(home_dir)
    with _file_lock(f"pi-runtime-install:{runtime_dir}"):
        _reject_symlink(runtime_dir)
        runtime_dir.mkdir(parents=True, exist_ok=True)
        need_install = force_reinstall or not (
            runtime["installed"] and runtime["source"] == "managed" and runtime["version"] == PI_PACKAGE_VERSION
        )
        if not force_reinstall and runtime["installed"] and runtime["source"] in ("global", "env"):
            need_install = False
            steps.append({"id": "install_pi", "status": "skipped", "detail": f"Using {runtime['source']} Pi ({runtime['version'] or 'detected'})"})
        elif need_install:
            cmd = [
                str(runtime["npm_exe"]),
                "install",
                "--ignore-scripts",
                "--no-audit",
                "--no-fund",
                f"--registry={PI_NPM_REGISTRY}",
                "--prefix",
                str(runtime_dir),
                PI_PACKAGE_SPEC,
            ]
            try:
                proc = run_noninteractive(cmd, timeout=timeout_sec)
            except (OSError, subprocess.TimeoutExpired) as exc:
                msg = f"npm install failed: {exc}"
                steps.append({"id": "install_pi", "status": "failed", "detail": msg})
                return {"ok": False, "action": "setup", "steps": steps, "error": msg, "status": get_pi_status(codex_home, account_id, home_dir=home_dir)}
            if proc.returncode != 0:
                err_tail = (proc.stderr or proc.stdout or "").strip()[-400:]
                msg = f"npm install exited {proc.returncode}: {err_tail}"
                steps.append({"id": "install_pi", "status": "failed", "detail": msg})
                return {"ok": False, "action": "setup", "steps": steps, "error": msg, "status": get_pi_status(codex_home, account_id, home_dir=home_dir)}
            steps.append({"id": "install_pi", "status": "ok", "detail": f"Installed {PI_PACKAGE_SPEC}"})
        else:
            steps.append({"id": "install_pi", "status": "ok", "detail": f"Already installed ({PI_PACKAGE_SPEC})"})

        runtime = find_pi_runtime(home_dir=home_dir)
        ver_ok, ver_detail = verify_pi_cli_version(runtime)
        if ver_ok and runtime.get("source") == "managed":
            reported_ver = parse_semver(ver_detail) or parse_semver(runtime.get("version"))
            if reported_ver != parse_semver(PI_PACKAGE_VERSION):
                ver_ok = False
                ver_detail = f"Expected Pi {PI_PACKAGE_VERSION}, got {ver_detail!r}"
        if not ver_ok:
            msg = f"Pi CLI verification failed: {ver_detail}"
            steps.append({"id": "verify_cli", "status": "failed", "detail": msg})
            return {"ok": False, "action": "setup", "steps": steps, "error": msg, "status": get_pi_status(codex_home, account_id, home_dir=home_dir)}
        steps.append({"id": "verify_cli", "status": "ok", "detail": ver_detail})

    bash_detail = runtime["git_bash"] or ("System bash" if os.name != "nt" else "Git Bash not found (read-only/edit tools still work)")
    steps.append({"id": "configure_shell", "status": "ok" if (runtime["git_bash"] or os.name != "nt") else "warning", "detail": bash_detail})

    auth_res = sync_codex_auth_to_pi(codex_home, account_id, home_dir=home_dir)
    if auth_res["ok"]:
        steps.append({"id": "sync_auth", "status": "ok", "detail": auth_res.get("email") or auth_res["provider"]})
    else:
        steps.append({"id": "sync_auth", "status": "warning", "detail": auth_res.get("error") or "Auth sync skipped"})

    final_status = get_pi_status(codex_home, account_id, home_dir=home_dir)
    return {
        "ok": bool(final_status["installed"] and ver_ok),
        "action": "setup",
        "steps": steps,
        "auth_synced": bool(auth_res["ok"]),
        "status": final_status,
        "error": None if final_status["installed"] else "Pi Agent setup incomplete.",
        "message": (
            f"Pi Agent {final_status.get('version') or PI_PACKAGE_VERSION} ready"
            if final_status["ready"]
            else "Pi Agent installed; sign in to Codex to sync auth."
        ),
    }


def remove_managed_pi_runtime(
    codex_home: Path,
    account_id: str | None = "default",
    *,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    runtime_dir = default_pi_runtime_root(home_dir)
    removed = False
    with _file_lock(f"pi-runtime-install:{runtime_dir}"):
        if _reject_symlink(runtime_dir) and runtime_dir.is_dir():
            shutil.rmtree(runtime_dir)
            removed = True
    return {
        "ok": True,
        "action": "remove_managed",
        "removed": removed,
        "status": get_pi_status(codex_home, account_id, home_dir=home_dir),
        "message": "Removed managed Pi Agent runtime." if removed else "No managed Pi Agent runtime to remove.",
    }
