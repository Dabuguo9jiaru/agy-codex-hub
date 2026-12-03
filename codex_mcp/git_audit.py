"""Git workspace fingerprinting, scoped delta audit, and review context collection."""

from __future__ import annotations

import fnmatch
import hashlib
import os
from pathlib import Path
import stat
import subprocess
from typing import Any


_MAX_HASH_BYTES = 2 * 1024 * 1024
_FileFingerprint = tuple[int, int, str | None]
_GitStatusMap = dict[str, tuple[str, _FileFingerprint | None]]


def _run_git(cwd: str, args: list[str], timeout_sec: float = 10.0) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            ["git", "-C", cwd, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _file_fingerprint(path: Path) -> _FileFingerprint | None:
    try:
        info = path.lstat()
    except OSError:
        return None
    if stat.S_ISDIR(info.st_mode):
        return None

    digest = None
    if stat.S_ISREG(info.st_mode) and info.st_size <= _MAX_HASH_BYTES:
        try:
            with path.open("rb") as stream:
                content = stream.read(_MAX_HASH_BYTES + 1)
            if len(content) <= _MAX_HASH_BYTES:
                digest = hashlib.sha1(content, usedforsecurity=False).hexdigest()
        except OSError:
            pass
    return info.st_mtime_ns, info.st_size, digest


def _git_root(cwd: str) -> str | None:
    probe = _run_git(cwd, ["rev-parse", "--show-toplevel"])
    return probe.stdout.rstrip("\n") if probe and probe.returncode == 0 else None


def normalize_rel_path(raw: str) -> str:
    """Normalize a repo-relative path or directory rule to forward-slash form."""
    cleaned = raw.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    cleaned = cleaned.strip("/")
    return cleaned


def _has_glob(pattern: str) -> bool:
    return any(ch in pattern for ch in ("*", "?", "["))


def _path_for_comparison(raw: str) -> str:
    path = normalize_rel_path(raw)
    return path.lower() if os.name == "nt" else path


def match_path_rule(rel_path: str, rule: str) -> bool:
    """Match a repo-relative path against a directory prefix, exact path, or glob rule."""
    norm_path = _path_for_comparison(rel_path)
    norm_rule = _path_for_comparison(rule)
    if not norm_rule:
        return True
    if not _has_glob(norm_rule):
        return norm_path == norm_rule or norm_path.startswith(norm_rule + "/")
    if norm_rule.endswith("/**"):
        prefix = norm_rule[:-3].rstrip("/")
        if not prefix:
            return True
        return norm_path == prefix or norm_path.startswith(prefix + "/")
    return fnmatch.fnmatchcase(norm_path, norm_rule)


def matches_any_rule(rel_path: str, rules: list[str] | None) -> bool:
    if not rules:
        return False
    return any(match_path_rule(rel_path, rule) for rule in rules)


def _literal_prefix(rule: str) -> str:
    norm = _path_for_comparison(rule)
    parts: list[str] = []
    for seg in norm.split("/"):
        if not seg or _has_glob(seg):
            break
        parts.append(seg)
    return "/".join(parts)


def paths_overlap(paths_a: list[str] | None, paths_b: list[str] | None) -> bool:
    """Return True if two allowed_paths scopes could touch the same file."""
    norm_a = [normalize_rel_path(p) for p in (paths_a or []) if normalize_rel_path(p)]
    norm_b = [normalize_rel_path(p) for p in (paths_b or []) if normalize_rel_path(p)]
    if not norm_a or not norm_b:
        return True
    for a in norm_a:
        pref_a = _literal_prefix(a)
        for b in norm_b:
            pref_b = _literal_prefix(b)
            if not pref_a or not pref_b:
                return True
            if pref_a == pref_b or pref_a.startswith(pref_b + "/") or pref_b.startswith(pref_a + "/"):
                return True
    return False


def _get_git_status_codes(root: str) -> dict[str, str] | None:
    status_proc = _run_git(root, ["status", "--porcelain", "-uall", "-z"])
    if status_proc is None or status_proc.returncode != 0:
        return None

    result: dict[str, str] = {}
    entries = iter(status_proc.stdout.split("\0"))
    for line in entries:
        if len(line) < 4:
            continue
        code = line[:2]
        path = line[3:]
        if "R" in code or "C" in code:
            next(entries, None)
        result[path] = code
    return result


def get_git_status_map(cwd: str) -> _GitStatusMap | None:
    """Snapshot repo-relative dirty paths with their status and file fingerprint."""
    root = _git_root(cwd)
    status = _get_git_status_codes(root) if root is not None else None
    if root is None or status is None:
        return None
    root_path = Path(root)
    return {path: (code, _file_fingerprint(root_path / path)) for path, code in status.items()}


def compute_git_delta(
    cwd: str,
    before_map: _GitStatusMap | dict[str, str] | None,
    *,
    allowed_paths: list[str] | None = None,
    forbidden_paths: list[str] | None = None,
) -> dict[str, Any]:
    """Compare git status before and after a task to report changed files and diff stats.

    When allowed_paths is provided (for directory-isolated parallel execution), changed_files
    and diff_stat are filtered to allowed_paths (plus any forbidden_paths hits), while other
    workspace changes are reported under out_of_scope_changes for visibility.
    """
    if before_map is None:
        return {"is_git_repo": False, "changed_files": [], "diff_stat": ""}

    after_map = get_git_status_map(cwd)
    if after_map is None:
        return {"is_git_repo": False, "changed_files": [], "diff_stat": ""}

    raw_changed: list[dict[str, str]] = []
    for path, after_status in sorted(after_map.items()):
        after_code, _ = after_status
        previous = before_map.get(path)
        if previous != (after_code if isinstance(previous, str) else after_status):
            raw_changed.append({"path": path, "status": after_code.strip() or after_code})

    for path in sorted(before_map):
        if path not in after_map:
            raw_changed.append({"path": path, "status": "reverted_or_committed"})

    has_scope_rules = bool(allowed_paths) or bool(forbidden_paths)
    scope_violations: list[dict[str, str]] = []
    out_of_scope_changes: list[dict[str, str]] = []

    if has_scope_rules:
        changed_files: list[dict[str, str]] = []
        for item in raw_changed:
            rel = item["path"]
            is_forbidden = matches_any_rule(rel, forbidden_paths)
            is_allowed = (not allowed_paths) or matches_any_rule(rel, allowed_paths)
            if is_forbidden:
                scope_violations.append({**item, "reason": "matched forbidden_paths"})
                changed_files.append(item)
            elif is_allowed:
                changed_files.append(item)
            else:
                out_of_scope_changes.append(item)
    else:
        changed_files = raw_changed

    changed_paths = [item["path"] for item in changed_files if item["status"] != "??"]
    root = _git_root(cwd) if changed_paths else None
    diff_proc = _run_git(root, ["--literal-pathspecs", "diff", "--stat", "--", *changed_paths]) if root else None
    diff_stat = diff_proc.stdout.strip() if diff_proc and diff_proc.returncode == 0 else ""

    payload: dict[str, Any] = {
        "is_git_repo": True,
        "changed_files": changed_files,
        "diff_stat": diff_stat,
    }
    if has_scope_rules:
        payload["allowed_paths"] = [normalize_rel_path(p) for p in (allowed_paths or []) if normalize_rel_path(p)]
        payload["forbidden_paths"] = [normalize_rel_path(p) for p in (forbidden_paths or []) if normalize_rel_path(p)]
        payload["scope_violations"] = scope_violations
        payload["out_of_scope_changes"] = out_of_scope_changes
    return payload


def collect_review_context(
    cwd: str,
    *,
    base_ref: str | None = None,
    paths: list[str] | None = None,
    max_diff_chars: int = 24000,
    max_untracked_total_chars: int = 8000,
    max_untracked_file_chars: int = 2500,
) -> dict[str, Any]:
    """Collect git status, diff, and untracked file previews for independent read-only review."""
    root = _git_root(cwd)
    if root is None:
        return {
            "is_git_repo": False,
            "git_root": None,
            "status_lines": [],
            "diff_stat": "",
            "diff_text": "",
            "untracked_files": [],
            "truncated": False,
        }

    status_codes = _get_git_status_codes(root) or {}
    norm_paths = [normalize_rel_path(p) for p in (paths or []) if normalize_rel_path(p)]

    status_lines: list[str] = []
    untracked_paths: list[str] = []
    for rel_path, raw_code in sorted(status_codes.items()):
        if norm_paths and not matches_any_rule(rel_path, norm_paths):
            continue
        code = raw_code.strip() or raw_code
        status_lines.append(f"{code} {rel_path}")
        if code == "??":
            untracked_paths.append(rel_path)

    ref = (base_ref or "").strip()
    diff_modes = [["--end-of-options", ref]] if ref else [["--cached"], []]
    pathspec = ["--", *norm_paths]
    stats = []
    diffs = []
    for mode in diff_modes:
        diff_proc = _run_git(root, ["diff", *mode, *pathspec], timeout_sec=15.0)
        if diff_proc and diff_proc.returncode == 0:
            if diff_proc.stdout:
                diffs.append(diff_proc.stdout)
        elif ref:
            detail = diff_proc.stderr.strip() if diff_proc else ""
            raise ValueError(f"Unable to collect review diff for base_ref {ref!r}. {detail}".rstrip())

        stat_proc = _run_git(root, ["diff", "--stat", *mode, *pathspec])
        if stat_proc and stat_proc.returncode == 0 and stat_proc.stdout.strip():
            stats.append(stat_proc.stdout.strip())
    diff_stat = "\n".join(stats)
    if len(diffs) == 2:
        raw_diff = f"# Staged Diff\n{diffs[0]}\n# Unstaged Diff\n{diffs[1]}"
    else:
        raw_diff = "".join(diffs)
    truncated = False
    if len(raw_diff) > max_diff_chars:
        diff_text = raw_diff[:max_diff_chars] + "\n...[diff truncated; inspect specific files in read-only mode]"
        truncated = True
    else:
        diff_text = raw_diff

    untracked_files: list[dict[str, Any]] = []
    remaining_chars = max_untracked_total_chars
    root_path = Path(root).resolve()
    for rel_path in untracked_paths:
        full_path = root_path / rel_path
        entry: dict[str, Any] = {"path": rel_path, "preview": "", "truncated": False}
        try:
            resolved_path = None if full_path.is_symlink() else full_path.resolve()
            if resolved_path is None or not resolved_path.is_relative_to(root_path):
                entry["preview"] = "[symlink skipped]"
            elif resolved_path.is_file() and remaining_chars > 0:
                raw_bytes = resolved_path.read_bytes()[: max_untracked_file_chars * 2]
                if b"\x00" in raw_bytes:
                    entry["preview"] = "[binary file]"
                else:
                    text = raw_bytes.decode("utf-8", errors="replace")
                    cap = min(max_untracked_file_chars, remaining_chars)
                    if len(text) > cap:
                        entry["preview"] = text[:cap] + "\n...[truncated]"
                        entry["truncated"] = True
                        truncated = True
                    else:
                        entry["preview"] = text
                    remaining_chars = max(0, remaining_chars - len(entry["preview"]))
        except (OSError, RuntimeError):
            entry["preview"] = "[unreadable]"
        untracked_files.append(entry)

    return {
        "is_git_repo": True,
        "git_root": root,
        "status_lines": status_lines,
        "diff_stat": diff_stat,
        "diff_text": diff_text,
        "untracked_files": untracked_files,
        "truncated": truncated,
    }
