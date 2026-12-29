"""Isolated browser OAuth login manager for multi-account Codex enrollment."""

from __future__ import annotations

from collections import deque
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
from typing import Any, Callable
import uuid


_LOGIN_URL_RE = re.compile(r"https://[^\s\"'<>`)\]]+")


def get_pending_login_status(client: Any) -> dict[str, Any]:
    with client._browser_login_lock:
        return dict(client._browser_login_state)


def cancel_browser_account_login(client: Any) -> dict[str, Any]:
    proc: subprocess.Popen[str] | None = None
    staging: Path | None = None
    with client._browser_login_lock:
        proc = client._browser_login_proc
        staging = client._browser_login_staging
        client._browser_login_proc = None
        client._browser_login_staging = None
        was_active = bool(client._browser_login_state.get("active"))
        client._browser_login_state = {
            "active": False,
            "status": "cancelled" if was_active else "idle",
            "auth_url": None,
            "started_at": None,
            "completed_account_id": None,
            "completed_account_label": None,
            "updated_existing": False,
            "error": None,
        }
    if proc is not None:
        try:
            proc.terminate()
            proc.wait(timeout=3.0)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
    if staging is not None and staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    return {
        "ok": True,
        "login": client.get_pending_login_status(),
        "pool": client.get_accounts_status(),
    }


def start_browser_account_login(
    client: Any,
    *,
    label: str | None = None,
    timeout_sec: int = 300,
    popen_fn: Callable[..., subprocess.Popen[str]],
    now_fn: Callable[[], float],
    thread_cls: type[threading.Thread],
) -> dict[str, Any]:
    """Launch official `codex login` in an isolated CODEX_HOME so the user signs in via browser OAuth."""
    client.cancel_browser_account_login()
    flow_id = uuid.uuid4().hex[:10]
    staging = client.account_pool.create_login_staging_dir(flow_id)
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() not in {"OPENAI_API_KEY", "CODEX_API_KEY"}
    }
    env["CODEX_HOME"] = str(staging)
    exe = client.codex_exe
    popen_kwargs: dict[str, Any] = {
        "cwd": str(staging),
        "env": env,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "bufsize": 1,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = popen_fn([exe, "login"], **popen_kwargs)
    except OSError as exc:
        shutil.rmtree(staging, ignore_errors=True)
        raise RuntimeError(f"Failed to start official `codex login`: {exc}") from exc

    url_ready = threading.Event()
    started_ts = int(now_fn())
    with client._browser_login_lock:
        client._browser_login_proc = proc
        client._browser_login_staging = staging
        client._browser_login_state = {
            "active": True,
            "status": "waiting",
            "auth_url": None,
            "started_at": started_ts,
            "completed_account_id": None,
            "completed_account_label": None,
            "updated_existing": False,
            "error": None,
        }

    def _watchdog() -> None:
        with client._browser_login_lock:
            if client._browser_login_proc is not proc:
                return
            client._browser_login_state["error"] = "Browser login timed out (5m)."
        try:
            proc.terminate()
        except Exception:
            pass

    timer = threading.Timer(max(15, int(timeout_sec)), _watchdog)
    timer.daemon = True
    timer.start()

    def _watch() -> None:
        output_tail: deque[str] = deque(maxlen=25)
        try:
            if proc.stdout is not None:
                with proc.stdout:
                    for raw_line in proc.stdout:
                        line = raw_line.strip()
                        if line:
                            output_tail.append(line)
                        m = _LOGIN_URL_RE.search(line)
                        if m:
                            found_url = m.group(0).rstrip(".,;:")
                            with client._browser_login_lock:
                                if client._browser_login_proc is proc and not client._browser_login_state.get("auth_url"):
                                    client._browser_login_state["auth_url"] = found_url
                            url_ready.set()
            rc = proc.wait()
        except Exception as exc:
            rc = -1
            output_tail.append(str(exc))
        finally:
            timer.cancel()
            url_ready.set()

        with client._browser_login_lock:
            if client._browser_login_proc is not proc:
                return

        if rc == 0:
            try:
                prefs = client.get_prefs()
                existing = client.account_pool.normalize_accounts(prefs.get("codex_accounts"))
                entry, updated_existing, ident = client.account_pool.finalize_browser_login(
                    staging_dir=staging,
                    configured=existing,
                    label=label,
                )
                if not updated_existing:
                    client.set_prefs({"codex_accounts": [*existing, entry]})
                else:
                    client._clear_tibo_baseline(entry["id"])
                if ident.get("plan_type"):
                    client.account_pool.update_runtime(entry["id"], {"plan_type": ident["plan_type"]})
                # Immediately probe the newly signed-in account's 5h/7d quota (matching AGY OAuth login).
                try:
                    client.refresh_account_quota(entry["id"], best_effort=True)
                except Exception:
                    pass
                with client._browser_login_lock:
                    if client._browser_login_proc is proc:
                        client._browser_login_proc = None
                        client._browser_login_staging = None
                        client._browser_login_state = {
                            "active": False,
                            "status": "completed",
                            "auth_url": None,
                            "started_at": started_ts,
                            "completed_account_id": entry["id"],
                            "completed_account_label": entry["label"],
                            "updated_existing": updated_existing,
                            "error": None,
                        }
                return
            except Exception as exc:
                err_msg = str(exc)
        else:
            with client._browser_login_lock:
                preset_err = client._browser_login_state.get("error")
            err_msg = preset_err or ("\n".join(output_tail) or f"`codex login` exited with status {rc}.")

        shutil.rmtree(staging, ignore_errors=True)
        with client._browser_login_lock:
            if client._browser_login_proc is proc:
                client._browser_login_proc = None
                client._browser_login_staging = None
                client._browser_login_state = {
                    "active": False,
                    "status": "failed",
                    "auth_url": None,
                    "started_at": started_ts,
                    "completed_account_id": None,
                    "completed_account_label": None,
                    "updated_existing": False,
                    "error": err_msg[:300],
                }

    thread_cls(target=_watch, daemon=True, name=f"codex-login-{flow_id}").start()
    url_ready.wait(timeout=3.5)
    return {
        "ok": True,
        "login": client.get_pending_login_status(),
        "pool": client.get_accounts_status(),
    }
