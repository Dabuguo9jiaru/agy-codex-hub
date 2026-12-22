"""External scheduled-task detection for Antigravity (AGY) and Codex accounts.

Detects whether the user already has active recurring automations or OS scheduled
tasks that automatically wake their AGY primary account or Codex accounts, so they
can skip configuring redundant daily warmup tasks.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from typing import Any, Callable

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover
    tomllib = None  # type: ignore[assignment]

from .proc import run_noninteractive

_OWN_TASK_PREFIXES = ("AGYCodexHub-DailyWarmup-", "AGYCodexHub-AgyWarmup-")
_CRON_TZ_RE = re.compile(r"^(?:CRON_TZ|TZ)=\S+\s+")
_NUM_RE = re.compile(r"^\d{1,2}$")
_WEEKDAY_ZH = {
    "0": "周日", "7": "周日", "SUN": "周日", "SU": "周日",
    "1": "周一", "MON": "周一", "MO": "周一",
    "2": "周二", "TUE": "周二", "TU": "周二",
    "3": "周三", "WED": "周三", "WE": "周三",
    "4": "周四", "THU": "周四", "TH": "周四",
    "5": "周五", "FRI": "周五", "FR": "周五",
    "6": "周六", "SAT": "周六", "SA": "周六",
}
_ALL_DAYS_SET = {"SU", "MO", "TU", "WE", "TH", "FR", "SA"}
_WEEKDAYS_SET = {"MO", "TU", "WE", "TH", "FR"}
_PAUSED_STATUSES = frozenset({"PAUSED", "DISABLED", "ARCHIVED", "INACTIVE", "STOPPED"})

_OS_CACHE_LOCK = threading.Lock()
_OS_CACHE: tuple[float, list[dict[str, Any]]] | None = None
_OS_CACHE_TTL_SEC = 60.0


def _fmt_hhmm(hour_str: str, min_str: str) -> str | None:
    if _NUM_RE.fullmatch(hour_str) and _NUM_RE.fullmatch(min_str):
        h, m = int(hour_str), int(min_str)
        if 0 <= h <= 23 and 0 <= m <= 59:
            return f"{h:02d}:{m:02d}"
    return None


def parse_cron_schedule(raw_arg: str) -> tuple[str, bool]:
    """Parse a 5-field cron (with optional CRON_TZ prefix) into `(human_label, covers_daily)`."""
    cleaned = _CRON_TZ_RE.sub("", str(raw_arg or "").strip()).strip()
    parts = cleaned.split()
    if len(parts) < 5:
        return (cleaned[:40] or "定时计划", False)
    minute, hour, dom, mon, dow = parts[:5]
    dow_upper = dow.upper()

    is_every_day_dom_mon = dom == "*" and mon == "*"
    if is_every_day_dom_mon:
        if dow == "*" or dow_upper in {"0-6", "1-7", "0,1,2,3,4,5,6", "1,2,3,4,5,6,7", "SUN-SAT", "MON-SUN"}:
            if hour == "*":
                return (f"每小时 :{int(minute):02d}" if _NUM_RE.fullmatch(minute) else "每小时", True)
            if hour.startswith("*/") and _NUM_RE.fullmatch(hour[2:]):
                return (f"每 {int(hour[2:])} 小时", True)
            hhmm = _fmt_hhmm(hour, minute)
            if hhmm:
                return (f"每日 {hhmm}", True)
            if "," in hour and _NUM_RE.fullmatch(minute):
                hrs = [f"{int(h):02d}:{int(minute):02d}" for h in hour.split(",") if _NUM_RE.fullmatch(h)]
                if hrs:
                    return (f"每日 {'/'.join(hrs[:3])}", True)
            return (f"每日 ({minute} {hour})", True)
        if dow_upper in {"1-5", "MON-FRI", "MO-FR", "1,2,3,4,5"}:
            hhmm = _fmt_hhmm(hour, minute)
            return (f"工作日 {hhmm}" if hhmm else f"工作日 ({minute} {hour})", True)
        if dow_upper in _WEEKDAY_ZH:
            hhmm = _fmt_hhmm(hour, minute)
            day_zh = _WEEKDAY_ZH[dow_upper]
            return (f"每{day_zh} {hhmm}" if hhmm else f"每{day_zh}", False)
        dow_tokens = [tok for tok in dow_upper.split(",") if tok]
        if len(dow_tokens) >= 5:
            hhmm = _fmt_hhmm(hour, minute)
            return (f"每周{len(dow_tokens)}天 {hhmm}" if hhmm else f"每周{len(dow_tokens)}天", True)

    hhmm = _fmt_hhmm(hour, minute)
    if mon != "*" and dom != "*" and hhmm:
        return (f"{mon}月{dom}日 {hhmm}", False)
    if dom != "*" and hhmm:
        return (f"每月{dom}日 {hhmm}", False)
    return (" ".join(parts[:5])[:40], False)


def parse_rrule_schedule(raw_rrule: str) -> tuple[str, bool]:
    """Parse an iCalendar RRULE string (used by Codex automations) into `(human_label, covers_daily)`."""
    text = str(raw_rrule or "").strip()
    if text.upper().startswith("RRULE:"):
        text = text[6:]
    fields: dict[str, str] = {}
    for part in text.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            fields[k.strip().upper()] = v.strip().upper()
    freq = fields.get("FREQ", "")
    interval = int(fields["INTERVAL"]) if fields.get("INTERVAL", "").isdigit() else 1
    byhour = fields.get("BYHOUR", "")
    bymin = fields.get("BYMINUTE", "0")
    hhmm = _fmt_hhmm(byhour.split(",")[0], bymin.split(",")[0]) if byhour else None

    if freq == "HOURLY":
        return (f"每 {interval} 小时" if interval > 1 else "每小时", True)
    if freq == "DAILY":
        if interval <= 1:
            return (f"每日 {hhmm}" if hhmm else "每日", True)
        return (f"每 {interval} 天 {hhmm}" if hhmm else f"每 {interval} 天", False)
    if freq == "WEEKLY":
        days = [d for d in fields.get("BYDAY", "").split(",") if d]
        day_set = set(days)
        if not days:
            return (f"每周 {hhmm}" if hhmm else "每周", False)
        if day_set >= _ALL_DAYS_SET or len(day_set) >= 7:
            return (f"每日 {hhmm}" if hhmm else "每日", True)
        if day_set == _WEEKDAYS_SET:
            return (f"工作日 {hhmm}" if hhmm else "工作日", True)
        if len(days) == 1 and days[0] in _WEEKDAY_ZH:
            return (f"每{_WEEKDAY_ZH[days[0]]} {hhmm}" if hhmm else f"每{_WEEKDAY_ZH[days[0]]}", False)
        return (f"每周{len(days)}天 {hhmm}" if hhmm else f"每周{len(days)}天", len(day_set) >= 5)
    return (text[:40] or "定时计划", False)


def _parse_toml_minimal(text: str) -> dict[str, Any]:
    if tomllib is not None:
        try:
            data = tomllib.loads(text)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    out: dict[str, Any] = {}
    for line in text.splitlines():
        m = re.match(r'^\s*([A-Za-z0-9_]+)\s*=\s*"([^"]*)"\s*$', line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def _summarize_detected_tasks(tasks: list[dict[str, Any]], *, source: str) -> dict[str, Any]:
    tasks.sort(
        key=lambda item: (
            0 if (item.get("enabled") is True and item.get("covers_daily")) else
            1 if item.get("enabled") is True else
            2 if item.get("enabled") is None else 3,
            str(item.get("name") or item.get("id") or "").lower(),
        )
    )
    active = [t for t in tasks if t.get("enabled") is True]
    daily_active = [t for t in active if t.get("covers_daily") is True]
    return {
        "checked_at": int(time.time()),
        "source": source,
        "total_count": len(tasks),
        "active_count": len(active),
        "daily_active_count": len(daily_active),
        "warmup_redundant": len(daily_active) > 0,
        "tasks": tasks[:10],
    }


def detect_agy_external_schedules(
    *,
    connect_host_fn: Callable[[], Any] | None = None,
    config_dir: Path | None = None,
) -> dict[str, Any]:
    """Detect user-configured Antigravity scheduled automations (live `GetSidecars` RPC + disk fallback)."""
    tasks: list[dict[str, Any]] = []
    source = "none"

    connector = connect_host_fn
    if connector is None:
        from .agy.host_api import connect_local_host
        connector = connect_local_host

    rpc_ok = False
    try:
        client = connector()
        res = client.rpc("GetSidecars", {}, timeout_sec=3.0)
        sidecars = res.get("sidecars") if isinstance(res, dict) else None
        if isinstance(sidecars, list):
            rpc_ok = True
            source = "live_rpc"
            for sc in sidecars:
                if not isinstance(sc, dict):
                    continue
                cfg = sc.get("config") if isinstance(sc.get("config"), dict) else {}
                if cfg.get("builtin") != "schedule":
                    continue
                sid = str(sc.get("sidecarId") or "").strip()
                if not sid or sid.startswith("agy-codex-hub-warmup"):
                    continue
                args = cfg.get("args") if isinstance(cfg.get("args"), list) else []
                cron_raw = str(args[0]) if args else ""
                label, covers_daily = parse_cron_schedule(cron_raw)
                ucfg = sc.get("userConfig") if isinstance(sc.get("userConfig"), dict) else {}
                enabled = ucfg.get("enabled") is True
                status = str(sc.get("status") or "")
                tasks.append({
                    "id": sid[:80],
                    "name": str(cfg.get("displayName") or sid).strip()[:80],
                    "source": "antigravity_automation",
                    "enabled": enabled,
                    "running": status == "SIDECAR_STATUS_RUNNING",
                    "schedule_label": label,
                    "covers_daily": covers_daily,
                })
    except Exception:
        rpc_ok = False

    if not rpc_ok:
        base_cfg = config_dir if config_dir is not None else (Path.home() / ".gemini" / "config")
        sidecars_dir = base_cfg / "sidecars"
        if sidecars_dir.is_dir():
            source = "config_fallback"
            try:
                entries = sorted(sidecars_dir.iterdir(), key=lambda p: p.name.lower())
            except OSError:
                entries = []
            for entry in entries:
                if not entry.is_dir() or entry.name.startswith("agy-codex-hub-warmup"):
                    continue
                spec_path = entry / "sidecar.json"
                if not spec_path.is_file():
                    continue
                try:
                    spec = json.loads(spec_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if not isinstance(spec, dict) or spec.get("builtin") != "schedule":
                    continue
                args = spec.get("args") if isinstance(spec.get("args"), list) else []
                cron_raw = str(args[0]) if args else ""
                label, covers_daily = parse_cron_schedule(cron_raw)
                tasks.append({
                    "id": entry.name[:80],
                    "name": str(spec.get("display_name") or spec.get("displayName") or entry.name).strip()[:80],
                    "source": "antigravity_automation",
                    "enabled": None,
                    "running": False,
                    "schedule_label": label,
                    "covers_daily": covers_daily,
                })

    return _summarize_detected_tasks(tasks, source=source)


def _scan_external_windows_codex_tasks(
    runner: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
) -> list[dict[str, Any]]:
    global _OS_CACHE
    if os.name != "nt" and runner is None:
        return []
    now = time.monotonic()
    if runner is None:
        with _OS_CACHE_LOCK:
            if _OS_CACHE is not None and (now - _OS_CACHE[0]) <= _OS_CACHE_TTL_SEC:
                return [dict(item) for item in _OS_CACHE[1]]
    found: list[dict[str, Any]] = []
    try:
        if runner is not None:
            proc = runner(["/Query", "/FO", "CSV", "/NH"])
        else:
            proc = run_noninteractive(["schtasks", "/Query", "/FO", "CSV", "/NH"], timeout=6.0)
        if proc.returncode == 0 and proc.stdout:
            seen: set[str] = set()
            for line in proc.stdout.splitlines():
                parts = [p.strip().strip('"') for p in line.split(",")]
                if len(parts) < 3:
                    continue
                raw_name = parts[0].lstrip("\\")
                next_run = parts[1]
                status = parts[2]
                if not raw_name or raw_name in seen:
                    continue
                if any(raw_name.startswith(pref) for pref in _OWN_TASK_PREFIXES):
                    continue
                if "codex" not in raw_name.lower():
                    continue
                seen.add(raw_name)
                is_disabled = status.lower() in {"disabled", "已禁用"}
                found.append({
                    "id": raw_name[:80],
                    "name": raw_name.split("\\")[-1][:80],
                    "source": "windows_task",
                    "enabled": not is_disabled,
                    "running": status.lower() in {"running", "正在运行"},
                    "schedule_label": next_run[:32] if next_run and next_run.upper() != "N/A" else "计划任务",
                    "covers_daily": not is_disabled,
                })
    except (OSError, subprocess.SubprocessError):
        pass
    if runner is None:
        with _OS_CACHE_LOCK:
            _OS_CACHE = (now, [dict(item) for item in found])
    return found


def detect_codex_external_schedules(
    accounts: list[dict[str, Any]] | None = None,
    *,
    include_os_tasks: bool = True,
    schtasks_runner: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    """Detect user-configured Codex native automations (`automations/*/automation.toml`) & external OS tasks."""
    tasks: list[dict[str, Any]] = []
    seen_homes: set[str] = set()
    home_entries: list[tuple[str, str, Path]] = []

    if accounts:
        for acc in accounts:
            if not isinstance(acc, dict) or acc.get("enabled") is False:
                continue
            raw_home = str(acc.get("codex_home") or "").strip()
            if not raw_home:
                home_path = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex")).expanduser()
            else:
                home_path = Path(raw_home).expanduser()
            norm_key = os.path.normcase(str(home_path.resolve(strict=False)))
            if norm_key in seen_homes:
                continue
            seen_homes.add(norm_key)
            home_entries.append((str(acc.get("id") or "default"), str(acc.get("label") or acc.get("id") or "default"), home_path))
    else:
        default_home = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex")).expanduser()
        home_entries.append(("default", "Default", default_home))

    for acc_id, acc_label, codex_home in home_entries:
        auto_root = codex_home / "automations"
        if not auto_root.is_dir():
            continue
        try:
            subdirs = sorted(auto_root.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for sub in subdirs:
            if not sub.is_dir():
                continue
            toml_path = sub / "automation.toml"
            if not toml_path.is_file():
                continue
            try:
                raw_text = toml_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            parsed = _parse_toml_minimal(raw_text)
            if not parsed:
                continue
            item_id = str(parsed.get("id") or sub.name).strip()[:80]
            name = str(parsed.get("name") or item_id).strip()[:80]
            status_raw = str(parsed.get("status") or "").strip().upper()
            enabled = bool(status_raw) and status_raw not in _PAUSED_STATUSES
            rrule = str(parsed.get("rrule") or parsed.get("schedule") or "").strip()
            schedule_label, covers_daily = (
                parse_rrule_schedule(rrule)
                if rrule.upper().startswith("RRULE:") or "FREQ=" in rrule.upper()
                else parse_cron_schedule(rrule)
            )
            tasks.append({
                "id": f"{acc_id}:{item_id}"[:80],
                "name": name,
                "account_id": acc_id,
                "account_label": acc_label[:48],
                "source": "codex_automation",
                "enabled": enabled,
                "running": False,
                "schedule_label": schedule_label,
                "covers_daily": covers_daily,
            })

    if include_os_tasks:
        tasks.extend(_scan_external_windows_codex_tasks(runner=schtasks_runner))

    return _summarize_detected_tasks(tasks, source="local_scan")
