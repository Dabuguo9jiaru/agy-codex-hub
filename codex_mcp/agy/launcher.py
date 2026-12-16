"""Cross-platform Antigravity Desktop executable detection, host PID lookup, and detached relaunch."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time
from typing import Any, Callable

_HOST_PID_CACHE: tuple[float, int | None] = (0.0, None)


def resolve_desktop_executable(
    *,
    platform: str | None = None,
    home_dir: Path | str | None = None,
    env: dict[str, str] | None = None,
    exec_path: Path | str | None = None,
    exists_fn: Callable[[Path], bool] | None = None,
) -> str:
    plat = platform or sys.platform
    home = Path(home_dir) if home_dir is not None else Path.home()
    source_env = env if env is not None else os.environ
    is_file = exists_fn or (lambda p: p.is_file())

    if exec_path:
        p = Path(exec_path)
        if is_file(p):
            return str(p)

    if plat == "win32":
        local_app = Path(source_env.get("LOCALAPPDATA") or (home / "AppData" / "Local"))
        pf = Path(source_env.get("ProgramFiles") or r"C:\Program Files")
        candidates = [
            local_app / "Programs" / "Antigravity" / "Antigravity.exe",
            local_app / "Programs" / "antigravity" / "Antigravity.exe",
            pf / "Antigravity" / "Antigravity.exe",
        ]
        for cand in candidates:
            if is_file(cand):
                return str(cand)
        return str(candidates[0])

    if plat == "darwin":
        candidates = [
            Path("/Applications/Antigravity.app/Contents/MacOS/Antigravity"),
            home / "Applications" / "Antigravity.app" / "Contents" / "MacOS" / "Antigravity",
        ]
        for cand in candidates:
            if is_file(cand):
                return str(cand)
        return str(candidates[0])

    linux_candidates = [
        Path("/usr/bin/antigravity"),
        Path("/usr/local/bin/antigravity"),
        Path("/opt/Antigravity/antigravity"),
        home / ".local" / "bin" / "antigravity",
    ]
    for cand in linux_candidates:
        if is_file(cand):
            return str(cand)
    return "antigravity"


def resolve_desktop_host_pid(
    known_executable: str | None = None,
    *,
    platform: str | None = None,
    run_cmd: Callable[..., Any] | None = None,
    use_cache: bool = True,
) -> int | None:
    """Return the main Electron host process PID (excluding --type= renderer/GPU/Helper subprocesses)."""
    global _HOST_PID_CACHE
    plat = platform or sys.platform
    now = time.monotonic()
    if use_cache and plat == sys.platform and run_cmd is None and (now - _HOST_PID_CACHE[0] < 5.0):
        return _HOST_PID_CACHE[1]

    runner = run_cmd or subprocess.run
    pid: int | None = None
    try:
        if plat == "win32":
            image_name = Path(known_executable).name if known_executable else "Antigravity.exe"
            if not image_name.lower().endswith(".exe"):
                image_name = "Antigravity.exe"
            ps_cmd = (
                f"$p = Get-CimInstance Win32_Process -Filter \"Name='{image_name}'\" "
                "| Where-Object { $_.CommandLine -notmatch '(?:^|\\s)--type=' } "
                "| Sort-Object CreationDate | Select-Object -First 1 -ExpandProperty ProcessId; "
                "if ($p) { Write-Output $p }"
            )
            res = runner(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
                capture_output=True, text=True, timeout=3, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if res.returncode == 0:
                raw = (res.stdout or "").strip().splitlines()
                if raw and raw[0].strip().isdigit():
                    pid = int(raw[0].strip())
        elif plat == "darwin":
            res = runner(["ps", "-axo", "pid=,args="], capture_output=True, text=True, timeout=3, check=False)
            if res.returncode == 0:
                for line in (res.stdout or "").splitlines():
                    parts = line.strip().split(None, 1)
                    if len(parts) != 2 or not parts[0].isdigit():
                        continue
                    cmd = parts[1]
                    if "/Contents/MacOS/Antigravity" in cmd and "Helper" not in cmd and "--type=" not in cmd:
                        pid = int(parts[0])
                        break
        else:
            res = runner(["ps", "-eo", "pid=,args="], capture_output=True, text=True, timeout=3, check=False)
            if res.returncode == 0:
                for line in (res.stdout or "").splitlines():
                    parts = line.strip().split(None, 1)
                    if len(parts) != 2 or not parts[0].isdigit():
                        continue
                    cmd = parts[1]
                    if "antigravity" in cmd.lower() and "--type=" not in cmd:
                        pid = int(parts[0])
                        break
    except Exception:
        pid = None

    if use_cache and plat == sys.platform and run_cmd is None:
        _HOST_PID_CACHE = (now, pid)
    return pid


_WIN_RELAUNCH_WORKER_PY = r'''
import json
import os
import subprocess
import sys
import time
from pathlib import Path

job_path = Path(sys.argv[1])
if not job_path.is_file():
    sys.exit(1)
job = json.loads(job_path.read_text(encoding="utf-8"))
exe = str(job.get("execPath") or "").strip()
port_file = Path(job["portFile"]) if job.get("portFile") else None
delay_ms = max(0, int(job.get("delayMs") or 600))
image_name = Path(exe).name if exe else "Antigravity.exe"

def list_pids():
    try:
        r = subprocess.run(
            ["tasklist.exe", "/FI", f"IMAGENAME eq {image_name}", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=6, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if r.returncode != 0:
            return []
        pids = []
        for line in (r.stdout or "").splitlines():
            parts = [p.strip().strip('"') for p in line.split(",")]
            if len(parts) >= 2 and parts[0].lower() == image_name.lower() and parts[1].isdigit():
                pid = int(parts[1])
                if pid > 0 and pid != os.getpid():
                    pids.append(pid)
        return pids
    except Exception:
        return []

time.sleep(delay_ms / 1000.0)
pids = list_pids()
if pids:
    args = []
    for p in pids:
        args.extend(["/PID", str(p)])
    subprocess.run(["taskkill.exe", *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        if not list_pids():
            break
        time.sleep(0.25)
    remaining = list_pids()
    if remaining:
        for p in remaining:
            subprocess.run(["taskkill.exe", "/F", "/PID", str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if not list_pids():
                break
            time.sleep(0.2)

time.sleep(0.4)
if port_file and port_file.exists():
    try:
        port_file.unlink()
    except OSError:
        pass

if exe and Path(exe).is_file():
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(
        [exe],
        cwd=str(Path(exe).parent),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=flags,
    )

try:
    job_path.unlink()
except OSError:
    pass
'''


def relaunch_desktop_host(
    *,
    state_dir: Path | str,
    exec_path: str | None = None,
    platform: str | None = None,
    home_dir: Path | str | None = None,
    delay_ms: int = 600,
    popen_fn: Callable[..., Any] | None = None,
    test_dry_run: bool = False,
) -> dict[str, Any]:
    """Schedule a detached cross-platform restart of Antigravity Desktop."""
    plat = platform or sys.platform
    home = Path(home_dir) if home_dir is not None else Path.home()
    resolved_exe = exec_path or resolve_desktop_executable(platform=plat, home_dir=home)

    if test_dry_run:
        return {"ok": True, "relaunching": True, "dryRun": True, "platform": plat, "execPath": resolved_exe}

    spawner = popen_fn or subprocess.Popen
    if plat == "win32":
        app_data = Path(os.environ.get("APPDATA") or (home / "AppData" / "Roaming"))
        port_file = app_data / "Antigravity" / "DevToolsActivePort"
        launcher_dir = Path(state_dir) / "launchers"
        launcher_dir.mkdir(parents=True, exist_ok=True)
        worker_py = launcher_dir / "agy-relaunch-worker.py"
        job_json = launcher_dir / "agy-relaunch-job.json"
        worker_py.write_text(_WIN_RELAUNCH_WORKER_PY.lstrip(), encoding="utf-8")
        job_json.write_text(
            json.dumps({
                "execPath": resolved_exe,
                "portFile": str(port_file),
                "delayMs": max(0, int(delay_ms)),
                "createdAt": int(time.time() * 1000),
            }, indent=2),
            encoding="utf-8",
        )
        # Prefer pythonw.exe if available to avoid any console window; fallback to sys.executable + CREATE_NO_WINDOW.
        py_exe = Path(sys.executable)
        pythonw = py_exe.with_name("pythonw.exe")
        runner_exe = str(pythonw) if pythonw.is_file() else str(py_exe)
        flags = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
        try:
            spawner(
                [runner_exe, str(worker_py), str(job_json)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                creationflags=flags,
            )
        except OSError:
            # Retry without CREATE_BREAKAWAY_FROM_JOB if restricted by a parent Windows Job object.
            fallback_flags = (
                getattr(subprocess, "DETACHED_PROCESS", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
            spawner(
                [runner_exe, str(worker_py), str(job_json)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                creationflags=fallback_flags,
            )
        return {"ok": True, "relaunching": True, "platform": plat, "execPath": resolved_exe}

    if plat == "darwin":
        direct_bin = str(Path(resolved_exe) / "Contents" / "MacOS" / "Antigravity") if resolved_exe.endswith(".app") else resolved_exe
        port_file = home / "Library" / "Application Support" / "Antigravity" / "DevToolsActivePort"
        delay_sec = max(0.2, delay_ms / 1000.0)
        app_bundle = direct_bin.split(".app")[0] + ".app" if ".app" in direct_bin else ""
        quit_step = (
            f'osascript -e {shlex.quote(f"""tell application (POSIX file "{app_bundle}") to quit""")} >/dev/null 2>&1 || true'
            if app_bundle
            else "true"
        )
        cmd = "; ".join([
            f"sleep {delay_sec:.2f}",
            f"TARGET_BIN={shlex.quote(direct_bin)}",
            'find_pids() { ps -axo pid=,comm= 2>/dev/null | awk -v bin="$TARGET_BIN" -v self="$$" \'{ pid=$1; $1=""; sub(/^[ \\t]+/, ""); if (pid != self && $0 == bin) print pid }\'; }',
            quit_step,
            'PIDS=$(find_pids); [ -n "$PIDS" ] && kill -TERM $PIDS >/dev/null 2>&1 || true',
            'for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do [ -z "$(find_pids)" ] && break; sleep 0.4; done',
            f"rm -f {shlex.quote(str(port_file))}",
            'nohup "$TARGET_BIN" >/dev/null 2>&1 </dev/null &',
        ])
        spawner(["/bin/sh", "-c", cmd], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return {"ok": True, "relaunching": True, "platform": plat, "execPath": direct_bin}

    # Linux
    port_file = Path(os.environ.get("XDG_CONFIG_HOME") or (home / ".config")) / "Antigravity" / "DevToolsActivePort"
    delay_sec = max(0.2, delay_ms / 1000.0)
    cmd = "; ".join([
        f"sleep {delay_sec:.2f}",
        f"TARGET_BIN={shlex.quote(resolved_exe)}",
        'RESOLVED_BIN=$(readlink -f "$TARGET_BIN" 2>/dev/null || printf "%s" "$TARGET_BIN")',
        'find_pids() { for p in /proc/[0-9]*; do pid=${p#/proc/}; [ "$pid" = "$$" ] && continue; exe=$(readlink -f "$p/exe" 2>/dev/null || true); if [ -n "$exe" ] && { [ "$exe" = "$TARGET_BIN" ] || [ "$exe" = "$RESOLVED_BIN" ]; }; then printf "%s\\n" "$pid"; fi; done; }',
        'PIDS=$(find_pids); [ -n "$PIDS" ] && kill -TERM $PIDS >/dev/null 2>&1 || true',
        'for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do [ -z "$(find_pids)" ] && break; sleep 0.4; done',
        f"rm -f {shlex.quote(str(port_file))}",
        'nohup "$TARGET_BIN" >/dev/null 2>&1 </dev/null &',
    ])
    spawner(["/bin/sh", "-c", cmd], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return {"ok": True, "relaunching": True, "platform": plat, "execPath": resolved_exe}
