"""Inspect and manage the Anti-Defensive Coding section in Codex AGENTS.md files."""

from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
from typing import Any


RULE_ID = "anti-defensive"
RULE_VERSION = "v1"
BUDGET_BYTES = 32768
RULE_TITLE_ZH = "反过度防御与精简实现（Anti-Defensive Coding）"
RULE_TITLE_EN = "Anti-Defensive Coding & Minimal Implementation"
RULE_POINTS_ZH = [
    "仅在系统边界校验，内部信任契约：只在外部入口（用户输入、HTTP/API、CLI 参数、外部文件、环境变量、持久化读写）做严格校验与解析；已通过边界校验或由类型/契约保证的内部模块与私有函数，禁止堆砌重复判空、冗余类型守卫与层层防御性校验。",
    "快速失败，禁止静默兜底与宽泛捕获：仅在能明确处理、恢复或补充上下文重抛时使用 `try/catch` / `try/except`，禁止宽泛捕获（如业务逻辑中的 `except Exception`）、空 `catch`、静默降级或编造默认返回值掩盖异常状态；非预期内部错误应直接暴露。",
    "直接替换而非包壳：修改或重构功能时直接更新并清理旧路径，除非明确要求，禁止保留废弃分支、向后兼容垫片、冗余特性开关或双路径 `if/else` 兜底。",
    "复杂度与证据成比例：严禁为“理论上可能发生但当前架构不可达”的假设状态写防御代码；禁止为单次或极简逻辑抽象一次性包装函数、工厂类或多余中间层，优先直接、惯用写法并复用现有库。",
    "交付前反膨胀自检：输出前审视本次 diff，删去所有“以防万一（just-in-case）”添加的防御分支、兜底默认值与未请求封装。",
]
RULE_POINTS_EN = [
    "Validate external inputs and trust internal contracts.",
    "Fail fast. Avoid silent fallbacks and broad exception handlers.",
    "Replace obsolete code directly and remove unused compatibility paths.",
    "Keep complexity proportional to evidence and reuse existing libraries.",
    "Review the diff and remove speculative checks, defaults, and wrappers.",
]
RULE_MARKDOWN = f"## {RULE_TITLE_ZH}\n" + "\n".join(f"- {point}" for point in RULE_POINTS_ZH)
START_MARKER = f"<!-- agy-codex-hub:{RULE_ID}:{RULE_VERSION}:start -->"
END_MARKER = f"<!-- agy-codex-hub:{RULE_ID}:{RULE_VERSION}:end -->"
_BLOCK = f"{START_MARKER}\n{RULE_MARKDOWN}\n{END_MARKER}"
_MARKER = re.compile(r"<!-- agy-codex-hub:anti-defensive:([A-Za-z0-9._-]+):(start|end) -->")
_MANUAL = re.compile(r"^##\s+(?:\d+\.\s*)?(?:反过度防御与精简实现|Anti-Defensive Coding\b)", re.I)
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_WRITABLE = {
    "status": (),
    "apply": ("missing", "managed_outdated"),
    "adopt_manual": ("manual_present",),
    "remove": ("managed_current", "managed_outdated"),
}
_SUMMARY = {
    "managed_current": "applied", "managed_outdated": "outdated", "manual_present": "manual",
    "missing": "missing", "conflict": "conflict", "skipped": "error", "error": "error",
}
_LOCK = threading.Lock()


@dataclass(frozen=True)
class _Section:
    status: str
    start: int = 0
    stop: int = 0
    version: str | None = None
    equivalent: bool = False


def _outside_fences(lines: list[str]) -> Iterator[tuple[int, str]]:
    fence = ""
    for i, line in enumerate(lines):
        match = _FENCE.match(line.rstrip("\r\n"))
        if fence:
            if match and match[1].startswith(fence) and not match[2].strip():
                fence = ""
        elif match and (match[1][0] == "~" or "`" not in match[2]):
            fence = match[1]
        else:
            yield i, line


def _parse(lines: list[str]) -> _Section:
    markers = []
    manual_start = None
    manual_stop = len(lines)
    bullets = []
    for i, line in _outside_fences(lines):
        for match in _MARKER.finditer(line):
            if line.strip() != match[0]:
                return _Section("conflict")
            markers.append((i, match[1], match[2]))
        if manual_start is None:
            if _MANUAL.match(line):
                manual_start = i
        elif i < manual_stop:
            if re.match(r"^#{1,2}\s+", line):
                manual_stop = i
            elif re.match(r"^\s*-\s+", line):
                bullets.append(" ".join(line.strip()[1:].split()))

    if markers:
        if len(markers) != 2:
            return _Section("conflict")
        (start, version, first), (end, other, last) = markers
        if first != "start" or last != "end" or version != other or start >= end:
            return _Section("conflict")
        body = "\n".join(line.rstrip() for line in lines[start + 1:end]).strip()
        current = version == RULE_VERSION and body == RULE_MARKDOWN
        return _Section("managed_current" if current else "managed_outdated", start, end + 1, version)
    if manual_start is not None:
        return _Section("manual_present", manual_start, manual_stop, equivalent=bullets == RULE_POINTS_ZH)
    return _Section("missing")


def _edit(text: str, lines: list[str], section: _Section, action: str, exists: bool) -> str:
    nl = "\r\n" if "\r\n" in text else "\n"
    # Keep the file's final newline convention across append/remove cycles.
    ending = nl if text.endswith("\n") else ""
    block = _BLOCK.replace("\n", nl)
    if section.status == "missing":
        if not exists:
            return f"# 全局行为红线（Codex）{nl}{nl}{block}{nl}"
        prefix = text.rstrip("\r\n")
        return prefix + (nl * 2 if prefix else "") + block + ending

    before = "".join(lines[:section.start])
    after = "".join(lines[section.stop:])
    if action == "remove":
        before, after = before.rstrip("\r\n"), after.lstrip("\r\n")
        if not before:
            return after
        return before + (nl * 2 + after if after else ending)
    if action == "adopt_manual":
        return before + block + (nl * 2 + after if after else ending)
    start = _MARKER.sub(START_MARKER, lines[section.start])
    end = _MARKER.sub(END_MARKER, lines[section.stop - 1])
    return before + start + RULE_MARKDOWN.replace("\n", nl) + nl + end + after


def resolve_targets(
    accounts: list[dict[str, Any]], active_account_id: str, scope: str = "all",
    env_codex_home: str | None = None, home_dir: Path | None = None,
) -> list[dict[str, Any]]:
    if scope not in ("all", "active"):
        raise ValueError("Invalid global rules scope.")
    default = Path(os.path.abspath(home_dir or Path.home())) / ".codex"
    env = os.environ.get("CODEX_HOME", "").strip() if env_codex_home is None else env_codex_home
    # Normalize lexically. Resolving links here would hide unsafe targets from lstat.
    groups: dict[Path, list[dict[str, Any]]] = {}
    for account in accounts:
        if scope == "active" and account["id"] != active_account_id:
            continue
        home = Path(os.path.abspath(account["codex_home"] or env or default))
        groups.setdefault(home, []).append(account)
    if scope == "all" and env and Path(os.path.abspath(env)) != default:
        groups.setdefault(default, [])

    return [
        {
            "path": str(home / "AGENTS.md"), "codex_home": str(home), "is_default_home": home == default,
            "account_ids": [a["id"] for a in rows], "account_labels": [a["label"] for a in rows],
            "has_disabled_only": bool(rows) and not any(a["enabled"] for a in rows),
        }
        for home, rows in groups.items()
    ]


def _check_path(path: Path) -> bool:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise OSError(f"Refusing symlink or reparse point: {path}")
    return True


@contextmanager
def _locked(path: Path) -> Iterator[None]:
    canonical = os.path.normcase(str(path.resolve()))
    digest = sha256(os.fsencode(canonical)).hexdigest()[:16]
    lock_path = Path(tempfile.gettempdir()) / f"codex-global-rules-{digest}.lock"
    with _LOCK, lock_path.open("a+b") as lock:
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


def _replace(path: Path, original: bytes | None, updated: bytes, default: bool) -> None:
    with _locked(path):
        if not _check_path(path.parent) and default:
            path.parent.mkdir(exist_ok=True)
        tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
        temp_path = Path(tmp.name)
        try:
            with tmp:
                tmp.write(updated)
            _check_path(path.parent)
            current = path.read_bytes() if _check_path(path) else None
            if current != original:
                raise OSError("AGENTS.md changed concurrently. Refresh and retry.")
            os.replace(temp_path, path)
        except OSError:
            temp_path.unlink(missing_ok=True)
            raise


def _process(target: dict[str, Any], action: str) -> None:
    path = Path(target["path"])
    warnings = []
    target.update(
        exists=False, before_status="error", status="error", changed=False, size_bytes=0,
        over_budget=False, managed_version=None, manual_equivalent=False,
        override_file_present=False, warnings=warnings, error=None,
    )
    try:
        if not _check_path(path.parent) and not target["is_default_home"]:
            target.update(before_status="skipped", status="skipped")
            warnings.append("missing_custom_home")
            return
        target["exists"] = _check_path(path)
        override = path.with_name("AGENTS.override.md")
        try:
            if override.exists() and override.read_bytes().strip():
                target["override_file_present"] = True
                warnings.append("override_shadowing")
        except OSError:
            pass

        raw = path.read_bytes() if target["exists"] else None
        target["size_bytes"] = len(raw or b"")
        text = (raw or b"").decode("utf-8-sig")
        lines = text.splitlines(keepends=True)
        section = _parse(lines)
        target["before_status"] = section.status
        if section.status in _WRITABLE[action]:
            edited = _edit(text, lines, section, action, target["exists"])
            section = _parse(edited.splitlines(keepends=True))
            if action != "remove" and section.status != "managed_current":
                raise ValueError("Cannot place the managed block outside an unclosed code fence.")
            updated = edited.encode("utf-8")
            _replace(path, raw, updated, target["is_default_home"])
            if raw and raw.startswith(b"\xef\xbb\xbf"):
                warnings.append("bom_stripped")
            target.update(exists=True, changed=True, size_bytes=len(updated))
        target.update(status=section.status, managed_version=section.version, manual_equivalent=section.equivalent)
    except (OSError, ValueError) as exc:
        target["error"] = str(exc)
    if target["size_bytes"] > BUDGET_BYTES:
        target["over_budget"] = True
        warnings.append("over_32kib_budget")


def manage_global_rules(
    accounts: list[dict[str, Any]], active_account_id: str, *, action: str = "status", scope: str = "all",
    env_codex_home: str | None = None, home_dir: Path | None = None,
) -> dict[str, Any]:
    if action not in _WRITABLE:
        raise ValueError("Invalid global rules action.")
    targets = resolve_targets(accounts, active_account_id, scope, env_codex_home, home_dir)
    for target in targets:
        _process(target, action)

    statuses = Counter(t["status"] for t in targets)
    changed = sum(t["changed"] for t in targets)
    total = len(targets)
    counts = {"total": total, **{s: statuses[s] for s in _SUMMARY}, "changed": changed}
    summary = "missing" if not targets else (_SUMMARY[targets[0]["status"]] if len(statuses) == 1 else "partial")
    blocked = statuses["error"] + statuses["skipped"] + statuses["conflict"]
    if blocked == total:
        outcome = "failed"
    elif blocked:
        outcome = "partial"
    elif action != "status" and not changed:
        outcome = "unchanged"
    else:
        outcome = "ok"
    return {
        "ok": outcome in ("ok", "unchanged"), "action": action, "scope": scope, "outcome": outcome,
        "rule_id": RULE_ID, "rule_version": RULE_VERSION,
        "rule_title_zh": RULE_TITLE_ZH, "rule_title_en": RULE_TITLE_EN,
        "rule_points_zh": RULE_POINTS_ZH, "rule_points_en": RULE_POINTS_EN,
        "rule_markdown": RULE_MARKDOWN, "budget_bytes": BUDGET_BYTES,
        "summary_status": summary, "counts": counts,
        "can_apply": bool(statuses["missing"] or statuses["managed_outdated"]),
        "can_adopt_manual": bool(statuses["manual_present"]),
        "can_remove": bool(statuses["managed_current"] or statuses["managed_outdated"]),
        "targets": targets,
        "message": f"Global rules {action}: {changed} changed, {blocked} blocked, {total} total.",
    }
