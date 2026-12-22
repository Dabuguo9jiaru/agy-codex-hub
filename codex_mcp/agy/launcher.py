"""Cross-platform Antigravity Desktop executable detection, host PID lookup, and detached relaunch."""

from __future__ import annotations

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time
from typing import Any, Callable, Iterator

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


def parse_windows_argv(cmdline: str) -> list[str]:
    """Parse a Windows command line string into argv tokens using Win32 CommandLineToArgvW when available."""
    if not cmdline or not cmdline.strip():
        return []
    if sys.platform == "win32":
        try:
            shell32 = ctypes.windll.shell32
            kernel32 = ctypes.windll.kernel32
            shell32.CommandLineToArgvW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
            shell32.CommandLineToArgvW.restype = ctypes.POINTER(wintypes.LPWSTR)
            kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
            kernel32.LocalFree.restype = wintypes.HLOCAL
            argc = ctypes.c_int(0)
            argv_ptr = shell32.CommandLineToArgvW(cmdline, ctypes.byref(argc))
            if argv_ptr:
                try:
                    return [argv_ptr[i] for i in range(argc.value)]
                finally:
                    kernel32.LocalFree(argv_ptr)
        except Exception:
            pass
    # Exact MSVC CommandLineToArgvW fallback for non-Windows hosts / tests.
    args: list[str] = []
    i = 0
    n = len(cmdline)
    while i < n:
        while i < n and cmdline[i] in " \t":
            i += 1
        if i >= n:
            break
        buf: list[str] = []
        in_quotes = False
        while i < n:
            ch = cmdline[i]
            if ch in " \t" and not in_quotes:
                break
            if ch == "\\":
                slashes = 0
                while i < n and cmdline[i] == "\\":
                    slashes += 1
                    i += 1
                if i < n and cmdline[i] == '"':
                    buf.append("\\" * (slashes // 2))
                    if slashes % 2 == 1:
                        buf.append('"')
                    else:
                        in_quotes = not in_quotes
                    i += 1
                else:
                    buf.append("\\" * slashes)
            elif ch == '"':
                if in_quotes and i + 1 < n and cmdline[i + 1] == '"':
                    buf.append('"')
                    i += 2
                else:
                    in_quotes = not in_quotes
                    i += 1
            else:
                buf.append(ch)
                i += 1
        args.append("".join(buf))
    return args


def _exe_stem(exe_path_or_name: str) -> str:
    cleaned = str(exe_path_or_name or "").replace("\\", "/").rstrip("/")
    base = cleaned.rsplit("/", 1)[-1]
    lower = base.lower()
    if lower.endswith(".exe"):
        lower = lower[:-4]
    return lower


def _option_values(args: list[str], name: str) -> list[str]:
    vals: list[str] = []
    prefix = f"{name}="
    i = 0
    while i < len(args):
        arg = str(args[i])
        if arg == name:
            if i + 1 < len(args):
                vals.append(str(args[i + 1]))
                i += 2
                continue
            vals.append("")
        elif arg.startswith(prefix):
            vals.append(arg[len(prefix):])
        i += 1
    return vals


def is_supervised_desktop_language_server(exe_path_or_name: str, args: list[str]) -> bool:
    """Match only Antigravity Desktop's official supervised hub language_server process."""
    stem = _exe_stem(exe_path_or_name)
    if stem != "language_server" and not stem.startswith("language_server_"):
        return False
    str_args = [str(a) for a in args]
    if "--standalone" not in str_args:
        return False
    for arg in str_args:
        if arg in ("--headless", "--persistent_mode") or arg.startswith(("--headless=", "--persistent_mode=")):
            return False
    subclients = _option_values(str_args, "--subclient_type")
    if not subclients or any(v != "hub" for v in subclients):
        return False
    app_dirs = _option_values(str_args, "--app_data_dir")
    if not app_dirs or any(v != "antigravity" for v in app_dirs):
        return False
    return True


def _win_creation_ticks(pid: int) -> int | None:
    if sys.platform != "win32":
        return None
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(0x1000, False, int(pid))
    if not handle:
        return None
    try:
        ct, et, kt, ut = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        if not kernel32.GetProcessTimes(handle, ctypes.byref(ct), ctypes.byref(et), ctypes.byref(kt), ctypes.byref(ut)):
            return None
        return (ct.dwHighDateTime << 32) | ct.dwLowDateTime
    finally:
        kernel32.CloseHandle(handle)


@contextmanager
def _win_process(pid: int, access: int = 0x1001) -> Iterator[tuple[int, int, str] | None]:
    """Open a Windows process handle and yield (handle, creation_ticks, exe_path) atomically."""
    if sys.platform != "win32":
        yield None
        return
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(access, False, int(pid))
    if not handle:
        yield None
        return
    try:
        ct, et, kt, ut = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        if not kernel32.GetProcessTimes(handle, ctypes.byref(ct), ctypes.byref(et), ctypes.byref(kt), ctypes.byref(ut)):
            yield None
            return
        start_ticks = (ct.dwHighDateTime << 32) | ct.dwLowDateTime
        buf = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buf))
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            yield None
            return
        yield (int(handle), int(start_ticks), buf.value)
    finally:
        kernel32.CloseHandle(handle)


def _same_exe(a: str, b: str, *, plat: str | None = None) -> bool:
    p = plat or sys.platform
    if p == "win32":
        return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))
    return str(a) == str(b)


def _check_process(identity: dict[str, Any], *, terminate: bool = False) -> bool:
    """Verify exact (pid, start, exe) identity on a single handle; optionally terminate."""
    pid = int(identity.get("pid") or 0)
    expected_start = identity.get("start")
    expected_exe = str(identity.get("exe") or "")
    if pid <= 0 or expected_start is None or not expected_exe:
        return False
    if sys.platform == "win32":
        access = 0x1001 | 0x00100000 if terminate else 0x1000  # QUERY_LIMITED | TERMINATE | SYNCHRONIZE
        with _win_process(pid, access) as info:
            if info is None:
                return False
            handle, actual_start, actual_exe = info
            if actual_start != expected_start or not _same_exe(actual_exe, expected_exe, plat="win32"):
                return False
            if terminate:
                kernel32 = ctypes.windll.kernel32
                if not kernel32.TerminateProcess(handle, 1):
                    return False
                kernel32.WaitForSingleObject(handle, 5000)
            return True
    return False


def _collect_process_table(plat: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        if plat == "win32":
            ps = (
                "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
                "Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,ExecutablePath,CommandLine,"
                "@{Name='StartTicks';Expression={if($_.CreationDate){$_.CreationDate.ToFileTimeUtc()}else{$null}}} "
                "| ConvertTo-Json -Compress"
            )
            res = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=6, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if res.returncode != 0 or not (res.stdout or "").strip():
                return []
            parsed = json.loads(res.stdout)
            if isinstance(parsed, dict):
                parsed = [parsed]
            for item in parsed or ():
                if not isinstance(item, dict) or not item.get("ProcessId"):
                    continue
                pid = int(item["ProcessId"])
                ppid = int(item.get("ParentProcessId") or 0)
                cmdline = str(item.get("CommandLine") or "")
                argv = parse_windows_argv(cmdline)
                exe = str(item.get("ExecutablePath") or (argv[0] if argv else ""))
                cim_ticks = item.get("StartTicks")
                start: int | None = None
                if exe:
                    with _win_process(pid, 0x1000) as info:
                        if info is not None:
                            _, win_ticks, win_exe = info
                            if _same_exe(win_exe, exe, plat="win32") and (
                                cim_ticks is None or abs(int(cim_ticks) - win_ticks) <= 20_000_000
                            ):
                                start = win_ticks
                                exe = win_exe
                if start is None:
                    continue
                rows.append({"pid": pid, "ppid": ppid, "start": start, "exe": exe, "args": argv[1:] if argv else []})
        elif plat.startswith("linux"):
            for entry in Path("/proc").iterdir():
                if not entry.name.isdigit():
                    continue
                pid = int(entry.name)
                try:
                    stat_txt = (entry / "stat").read_text(encoding="utf-8", errors="replace")
                    rparen = stat_txt.rfind(")")
                    if rparen < 0:
                        continue
                    fields = stat_txt[rparen + 2:].split()
                    ppid = int(fields[1])
                    start = int(fields[19])
                    raw_cmd = (entry / "cmdline").read_bytes()
                    argv = [p.decode("utf-8", errors="replace") for p in raw_cmd.split(b"\x00") if p]
                    try:
                        exe = os.readlink(entry / "exe")
                    except OSError:
                        exe = argv[0] if argv else ""
                    rows.append({"pid": pid, "ppid": ppid, "start": start, "exe": exe, "args": argv[1:] if argv else []})
                except (OSError, ValueError, IndexError):
                    continue
    except Exception:
        return []
    return rows


def _is_main_antigravity_row(row: dict[str, Any]) -> bool:
    if _exe_stem(str(row.get("exe") or "")) != "antigravity":
        return False
    args = [str(a) for a in (row.get("args") or ())]
    return not any(a.startswith("--type=") for a in args)


def _is_electron_helper_row(row: dict[str, Any], host_row: dict[str, Any], plat: str) -> bool:
    args = [str(a) for a in (row.get("args") or ())]
    if not any(a.startswith("--type=") for a in args):
        return False
    exe = str(row.get("exe") or "")
    host_exe = str(host_row.get("exe") or "")
    if _same_exe(exe, host_exe, plat=plat):
        return True
    stem = _exe_stem(exe)
    return stem.startswith("antigravity helper") or stem.startswith("antigravity ide helper")


def capture_supervised_language_servers(
    *,
    host_pid: int | None = None,
    self_pid: int | None = None,
    known_executable: str | None = None,
    platform: str | None = None,
    process_table: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Locate the main Antigravity Electron host and its verified supervised language_server children."""
    plat = platform or sys.platform
    rows = process_table if process_table is not None else _collect_process_table(plat)
    if not rows:
        return None
    by_pid: dict[int, dict[str, Any]] = {}
    for row in rows:
        try:
            by_pid[int(row["pid"])] = row
        except (KeyError, TypeError, ValueError):
            continue

    def _start_ordered(parent_row: dict[str, Any], child_row: dict[str, Any]) -> bool:
        p_start, c_start = parent_row.get("start"), child_row.get("start")
        if p_start is None or c_start is None:
            return False
        try:
            return p_start <= c_start
        except TypeError:
            return False

    # 1. Prefer walking the current MCP server's own ancestor chain to avoid multi-window/stale-cache ambiguity.
    resolved_host: dict[str, Any] | None = None
    cur_pid = int(self_pid if self_pid is not None else os.getpid())
    visited: set[int] = set()
    cur_row = by_pid.get(cur_pid)
    for _ in range(16):
        if cur_row is None:
            break
        pid_val = int(cur_row["pid"])
        if pid_val in visited:
            break
        visited.add(pid_val)
        if _is_main_antigravity_row(cur_row):
            resolved_host = cur_row
            break
        parent_row = by_pid.get(int(cur_row.get("ppid") or 0))
        if parent_row is None or not _start_ordered(parent_row, cur_row):
            break
        cur_row = parent_row

    # 2. Fallback to supplied host_pid or uncached live host probe only if self is outside Antigravity.
    if resolved_host is None:
        target_host_pid = host_pid if (isinstance(host_pid, int) and host_pid > 0) else resolve_desktop_host_pid(
            known_executable, platform=plat, use_cache=False
        )
        if isinstance(target_host_pid, int) and target_host_pid > 0:
            cand = by_pid.get(target_host_pid)
            if cand is not None and _is_main_antigravity_row(cand):
                resolved_host = cand

    if resolved_host is None:
        return None

    host_id = int(resolved_host["pid"])
    services: list[dict[str, Any]] = []
    for row in rows:
        cand_pid = int(row["pid"])
        if cand_pid == host_id:
            continue
        if not is_supervised_desktop_language_server(str(row.get("exe") or ""), list(row.get("args") or ())):
            continue
        # Verify strict ancestry: child -> (zero or more Electron helpers with --type=) -> resolved_host
        cur = row
        seen_chain: set[int] = {cand_pid}
        owned = False
        for _ in range(12):
            ppid = int(cur.get("ppid") or 0)
            if ppid <= 0 or ppid in seen_chain:
                break
            parent = by_pid.get(ppid)
            if parent is None or not _start_ordered(parent, cur):
                break
            if ppid == host_id:
                owned = True
                break
            if not _is_electron_helper_row(parent, resolved_host, plat):
                break
            seen_chain.add(ppid)
            cur = parent
        if owned:
            services.append({"pid": cand_pid, "start": row["start"], "exe": str(row.get("exe") or "")})

    if not services:
        return None
    services.sort(key=lambda s: s["pid"])
    return {
        "hostPid": host_id,
        "hostExe": str(resolved_host.get("exe") or ""),
        "hostStart": resolved_host["start"],
        "platform": plat,
        "services": services,
    }


_WIN_RELOAD_WORKER_PY = r'''
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time

job_path = Path(sys.argv[1])
if not job_path.is_file():
    sys.exit(1)
job = json.loads(job_path.read_text(encoding="utf-8"))
tx_id = str(job.get("txId") or "")
ready_path = Path(job["readyPath"])
status_path = Path(job["statusPath"])
snap = job.get("hostSnapshot") or {}
host_pid = int(snap.get("hostPid") or 0)
host_start = snap.get("hostStart")
host_exe = str(snap.get("hostExe") or "")
services = snap.get("services") or []
exec_path = str(job.get("execPath") or host_exe or "").strip()
port_file = Path(job["portFile"]) if job.get("portFile") else None
delay_ms = max(0, int(job.get("delayMs") or 450))
wait_timeout_sec = max(1.0, float(job.get("waitTimeoutSec") or 8.0))
fallback = bool(job.get("fallbackToFullRestart", True))

def atomic_write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)

def open_verify(pid, expected_start, expected_exe, terminate=False):
    kernel32 = ctypes.windll.kernel32
    access = (0x1001 | 0x00100000) if terminate else 0x1000
    handle = kernel32.OpenProcess(access, False, int(pid))
    if not handle:
        return False
    try:
        ct, et, kt, ut = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        if not kernel32.GetProcessTimes(handle, ctypes.byref(ct), ctypes.byref(et), ctypes.byref(kt), ctypes.byref(ut)):
            return False
        start_ticks = (ct.dwHighDateTime << 32) | ct.dwLowDateTime
        buf = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buf))
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return False
        if start_ticks != expected_start:
            return False
        if os.path.normcase(os.path.normpath(buf.value)) != os.path.normcase(os.path.normpath(expected_exe)):
            return False
        if terminate:
            if not kernel32.TerminateProcess(handle, 1):
                return False
            kernel32.WaitForSingleObject(handle, 5000)
        return True
    finally:
        kernel32.CloseHandle(handle)

def parse_argv(cmdline):
    if not cmdline or not cmdline.strip():
        return []
    shell32 = ctypes.windll.shell32
    kernel32 = ctypes.windll.kernel32
    shell32.CommandLineToArgvW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    shell32.CommandLineToArgvW.restype = ctypes.POINTER(wintypes.LPWSTR)
    kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
    kernel32.LocalFree.restype = wintypes.HLOCAL
    argc = ctypes.c_int(0)
    ptr = shell32.CommandLineToArgvW(cmdline, ctypes.byref(argc))
    if not ptr:
        return []
    try:
        return [ptr[i] for i in range(argc.value)]
    finally:
        kernel32.LocalFree(ptr)

def is_ls(exe, args):
    base = str(exe or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
    if base.endswith(".exe"):
        base = base[:-4]
    if base != "language_server" and not base.startswith("language_server_"):
        return False
    if "--standalone" not in args:
        return False
    for a in args:
        if a in ("--headless", "--persistent_mode") or a.startswith(("--headless=", "--persistent_mode=")):
            return False
    def opt(name):
        vals, pref = [], name + "="
        i = 0
        while i < len(args):
            if args[i] == name and i + 1 < len(args):
                vals.append(args[i + 1]); i += 2; continue
            if args[i].startswith(pref):
                vals.append(args[i][len(pref):])
            i += 1
        return vals
    sc = opt("--subclient_type")
    ad = opt("--app_data_dir")
    return bool(sc) and all(v == "hub" for v in sc) and bool(ad) and all(v == "antigravity" for v in ad)

def find_new_services(excluded_pids, timeout_sec):
    try:
        ps = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,ExecutablePath,CommandLine | ConvertTo-Json -Compress"
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=max(1.0, min(5.0, float(timeout_sec))), check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode != 0 or not (res.stdout or "").strip():
            return []
        data = json.loads(res.stdout)
        if isinstance(data, dict):
            data = [data]
    except Exception:
        return []
    by_pid = {int(r["ProcessId"]): r for r in data if isinstance(r, dict) and r.get("ProcessId")}
    norm_host = os.path.normcase(os.path.normpath(host_exe)) if host_exe else ""
    found = []
    for pid, row in by_pid.items():
        if pid == host_pid or pid in excluded_pids:
            continue
        argv = parse_argv(str(row.get("CommandLine") or ""))
        exe = str(row.get("ExecutablePath") or (argv[0] if argv else ""))
        if not is_ls(exe, argv[1:]):
            continue
        cur = row
        seen = {pid}
        for _ in range(12):
            ppid = int(cur.get("ParentProcessId") or 0)
            if ppid <= 0 or ppid in seen:
                break
            if ppid == host_pid:
                found.append(pid)
                break
            parent = by_pid.get(ppid)
            if not parent:
                break
            pargv = parse_argv(str(parent.get("CommandLine") or ""))
            pexe = str(parent.get("ExecutablePath") or (pargv[0] if pargv else ""))
            pstem = pexe.replace("\\", "/").rsplit("/", 1)[-1].lower()
            if pstem.endswith(".exe"):
                pstem = pstem[:-4]
            same_host = bool(norm_host and pexe and os.path.normcase(os.path.normpath(pexe)) == norm_host)
            is_helper = same_host or pstem.startswith("antigravity helper") or pstem.startswith("antigravity ide helper")
            if not (is_helper and any(a.startswith("--type=") for a in pargv[1:])):
                break
            seen.add(ppid)
            cur = parent
    return sorted(found)

def write_status(outcome, actual_mode, new_pids=None, reason=None):
    atomic_write_json(status_path, {
        "txId": tx_id,
        "outcome": outcome,
        "actualSwitchMode": actual_mode,
        "oldServicePids": [int(s["pid"]) for s in services],
        "newServicePids": list(new_pids or []),
        "replacedAtMs": int(time.time() * 1000),
        "reason": reason,
    })

def fallback_restart():
    write_status("fallback_full_restart", "full_restart", [], "reload_timeout")
    if host_pid > 0 and host_start is not None and host_exe:
        open_verify(host_pid, host_start, host_exe, terminate=True)
    time.sleep(0.5)
    if port_file and port_file.exists():
        try:
            port_file.unlink()
        except OSError:
            pass
    if exec_path and Path(exec_path).is_file():
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen(
            [exec_path], cwd=str(Path(exec_path).parent),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True, creationflags=flags,
        )

atomic_write_json(ready_path, {"txId": tx_id, "readyAtMs": int(time.time() * 1000), "pid": os.getpid()})
time.sleep(delay_ms / 1000.0)

try:
    if not open_verify(host_pid, host_start, host_exe, terminate=False):
        if fallback:
            fallback_restart()
        else:
            write_status("failed", "service_reload", [], "host_mismatch")
        sys.exit(0)
    original_pids = {int(s["pid"]) for s in services if s.get("pid")}
    killed = set()
    for svc in services:
        if open_verify(int(svc["pid"]), svc["start"], str(svc["exe"]), terminate=True):
            killed.add(int(svc["pid"]))
    if not killed:
        if fallback:
            fallback_restart()
        else:
            write_status("failed", "service_reload", [], "service_mismatch")
        sys.exit(0)
    deadline = time.monotonic() + wait_timeout_sec
    while time.monotonic() < deadline:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(0.4, remaining))
        if not open_verify(host_pid, host_start, host_exe, terminate=False):
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        new_pids = find_new_services(original_pids | killed, remaining)
        if new_pids:
            write_status("reloaded", "service_reload", new_pids, None)
            sys.exit(0)
    if fallback:
        fallback_restart()
    else:
        write_status("failed", "service_reload", [], "reload_timeout")
finally:
    for p in (job_path, ready_path):
        try:
            p.unlink()
        except OSError:
            pass
'''


def read_reload_status(state_dir: Path | str, tx_id: str | None = None) -> dict[str, Any] | None:
    """Read the last detached reload worker outcome, optionally scoped to an exact tx_id."""
    path = Path(state_dir) / "launchers" / "last-reload-status.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if tx_id is not None and data.get("txId") != tx_id:
        return None
    return data


def reload_desktop_service(
    *,
    state_dir: Path | str,
    host_snapshot: dict[str, Any],
    tx_id: str,
    exec_path: str | None = None,
    platform: str | None = None,
    home_dir: Path | str | None = None,
    delay_ms: int = 450,
    wait_timeout_sec: float = 8.0,
    fallback_to_full_restart: bool = True,
    popen_fn: Callable[..., Any] | None = None,
    test_dry_run: bool = False,
) -> dict[str, Any]:
    """Schedule a detached seamless language_server reload with ready handshake and fallback."""
    plat = platform or sys.platform
    home = Path(home_dir) if home_dir is not None else Path.home()
    resolved_exe = exec_path or str(host_snapshot.get("hostExe") or "") or resolve_desktop_executable(platform=plat, home_dir=home)
    launcher_dir = Path(state_dir) / "launchers"
    launcher_dir.mkdir(parents=True, exist_ok=True)
    job_json = launcher_dir / f"agy-reload-job-{tx_id}.json"
    ready_json = launcher_dir / f"agy-reload-ready-{tx_id}.json"
    status_json = launcher_dir / "last-reload-status.json"
    app_data = Path(os.environ.get("APPDATA") or (home / "AppData" / "Roaming"))
    port_file = app_data / "Antigravity" / "DevToolsActivePort"
    worker_py = launcher_dir / "agy-reload-worker.py"
    worker_py.write_text(_WIN_RELOAD_WORKER_PY.lstrip(), encoding="utf-8")
    job_payload = {
        "txId": tx_id,
        "hostSnapshot": host_snapshot,
        "execPath": resolved_exe,
        "portFile": str(port_file),
        "readyPath": str(ready_json),
        "statusPath": str(status_json),
        "delayMs": max(0, int(delay_ms)),
        "waitTimeoutSec": max(1.0, float(wait_timeout_sec)),
        "fallbackToFullRestart": bool(fallback_to_full_restart),
        "createdAt": int(time.time() * 1000),
    }
    job_json.write_text(json.dumps(job_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    if test_dry_run:
        return {"ok": True, "reloading": True, "dryRun": True, "txId": tx_id, "platform": plat, "execPath": resolved_exe}

    spawner = popen_fn or subprocess.Popen
    if plat == "win32":
        py_exe = Path(sys.executable)
        pythonw = py_exe.with_name("pythonw.exe")
        runner_exe = str(pythonw) if pythonw.is_file() else str(py_exe)
        flags = 0x00000008 | 0x00000200 | 0x01000000 | 0x08000000  # DETACHED | NEW_GROUP | BREAKAWAY | NO_WINDOW
        try:
            proc = spawner(
                [runner_exe, str(worker_py), str(job_json)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                creationflags=flags,
            )
        except OSError:
            job_json.unlink(missing_ok=True)
            return {"ok": False, "reason": "breakaway_unavailable", "fallbackToFullRestart": True}
    else:
        # Non-Windows hosts do not yet have a handle-verified replacement/fallback worker; fail safe to full restart.
        job_json.unlink(missing_ok=True)
        return {"ok": False, "reason": "unsupported_platform", "fallbackToFullRestart": True}

    if popen_fn is None:
        deadline = time.monotonic() + 1.5
        while not ready_json.is_file():
            if time.monotonic() >= deadline:
                if proc is not None and proc.poll() is None:
                    try:
                        proc.terminate()
                    except OSError:
                        pass
                job_json.unlink(missing_ok=True)
                return {"ok": False, "reason": "worker_stage_failed"}
            time.sleep(0.05)

    return {"ok": True, "reloading": True, "txId": tx_id, "platform": plat, "execPath": resolved_exe}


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
