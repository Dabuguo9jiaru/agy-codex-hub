import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess

JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
CREATE_SUSPENDED = 0x4


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("time_limits", ctypes.c_int64 * 2), ("flags", wintypes.DWORD),
        ("working_sets", ctypes.c_size_t * 2), ("process_limit", wintypes.DWORD),
        ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD),
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [("basic", _BasicLimits), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]


class WinJobObject:
    def __init__(self):
        self.handle = None
        if os.name != "nt":
            return
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateJobObjectW.restype = wintypes.HANDLE
        handle = self.kernel.CreateJobObjectW(None, None)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        self.handle = wintypes.HANDLE(handle)
        limits = _ExtendedLimits()
        limits.basic.flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            error = ctypes.WinError(ctypes.get_last_error())
            self.terminate_and_close()
            raise error

    def assign(self, proc: subprocess.Popen) -> None:
        if self.handle and not self.kernel.AssignProcessToJobObject(self.handle, wintypes.HANDLE(int(proc._handle))):
            raise ctypes.WinError(ctypes.get_last_error())

    def terminate_and_close(self) -> None:
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def resolve_cli_command(executable: str) -> list[str]:
    path = Path(executable).expanduser()
    if not path.is_file():
        found = shutil.which(executable)
        if not found and os.name == "nt":
            found = shutil.which(executable + ".ps1")
        if not found:
            raise FileNotFoundError(f"CLI '{executable}' not found. Install it or configure its full path.")
        path = Path(found)
    path = path.resolve()
    suffix = path.suffix.lower()
    if suffix not in (".ps1", ".cmd", ".bat"):
        if not os.access(path, os.X_OK):
            raise PermissionError(f"CLI is not executable: {path}")
        return [str(path)]

    shim = path.read_text(encoding="utf-8-sig", errors="replace").replace("\\", "/")
    native_entry = re.search(r"""node_modules/[^"'\r\n]+?\.exe(?=["'\s]|$)""", shim, re.IGNORECASE)
    if native_entry:
        exe = (path.parent / native_entry.group()).resolve()
        if not exe.is_file():
            raise FileNotFoundError(f"Missing npm native binary: {exe}")
        return [str(exe)]
    entry = re.search(r"""node_modules/[^"'\r\n]+?\.[cm]?js(?=["'\s]|$)""", shim, re.IGNORECASE)
    if entry:
        js = path.parent / entry.group()
        node = path.parent / "node.exe"
        if not node.is_file():
            node_path = shutil.which("node.exe" if os.name == "nt" else "node")
            if not node_path:
                raise FileNotFoundError(f"Install Node.js to launch {path}")
            node = Path(node_path)
        if not js.is_file():
            raise FileNotFoundError(f"Missing npm entry point: {js}")
        return [str(node.resolve()), str(js.resolve())]
    if suffix == ".ps1":
        powershell = shutil.which("powershell.exe") or shutil.which("pwsh.exe" if os.name == "nt" else "pwsh")
        if not powershell:
            raise FileNotFoundError("PowerShell is required for .ps1 scripts")
        return [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(path)]
    raise ValueError(f"Unsupported batch shim {path}. Configure a native executable or npm JS entry point.")


def cli_environment(config: dict | None) -> dict | None:
    if config is None:
        return None
    names = ("PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "HOME", "USERPROFILE", "TEMP", "TMP", "TMPDIR",
             "APPDATA", "LOCALAPPDATA", "LANG", "LC_ALL", *config["env_names"])
    return {name: os.environ[name] for name in names if name in os.environ}


def launch(argv: list[str], cwd: str | None, config: dict | None, job: WinJobObject, *, env: dict | None = None) -> subprocess.Popen:
    windows = os.name == "nt"
    proc = subprocess.Popen(
        argv, cwd=cwd, env=env if env is not None else cli_environment(config), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, start_new_session=not windows,
        creationflags=(subprocess.CREATE_NO_WINDOW | CREATE_SUSPENDED) if windows else 0,
    )
    if windows:
        # The child must not spawn descendants before the entire tree is owned.
        try:
            job.assign(proc)
            status = ctypes.windll.ntdll.NtResumeProcess(wintypes.HANDLE(int(proc._handle)))
            if status:
                raise OSError(f"NtResumeProcess failed: {status:#x}")
        except OSError:
            with proc:
                proc.kill()
            raise
    return proc


def stop_tree(proc: subprocess.Popen, job: WinJobObject) -> None:
    if os.name == "nt":
        job.terminate_and_close()
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            return
