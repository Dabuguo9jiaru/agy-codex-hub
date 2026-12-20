"""Git workspace fingerprinting, scoped delta audit, and review context collection."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
import fnmatch
import hashlib
import os
from pathlib import Path, PurePosixPath
import stat
import subprocess
from typing import Any

from .proc import NON_INTERACTIVE_GIT_ENV, run_noninteractive


_MAX_HASH_BYTES = 2 * 1024 * 1024
_FileFingerprint = tuple[int, int, str | None]
_GitStatusMap = dict[str, tuple[str, _FileFingerprint | None]]


def _run_git(cwd: str, args: list[str], timeout_sec: float = 10.0) -> subprocess.CompletedProcess[str] | None:
    try:
        return run_noninteractive(
            ["git", "-c", "core.askPass=", "-C", cwd, *args],
            timeout=timeout_sec,
            extra_env=NON_INTERACTIVE_GIT_ENV,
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


def _probe_git_root(cwd: str) -> tuple[str | None, bool]:
    """Return (git_root_or_none, probe_ok). Genuine non-git dirs return (None, True)."""
    probe = _run_git(cwd, ["rev-parse", "--show-toplevel"])
    if probe is None:
        return None, False
    if probe.returncode == 0:
        return probe.stdout.rstrip("\n"), True
    if probe.returncode == 128 and "not a git repository" in (probe.stderr or "").lower():
        return None, True
    return None, False


def _git_root(cwd: str) -> str | None:
    root, _ok = _probe_git_root(cwd)
    return root


def normalize_rel_path(raw: str) -> str:
    """Normalize a repo-relative path or directory rule to forward-slash form."""
    cleaned = raw.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    cleaned = cleaned.strip("/")
    return cleaned


def _has_glob(pattern: str) -> bool:
    return any(ch in pattern for ch in ("*", "?", "["))


def _exact_path_key(raw: str, *, strip_whitespace: bool = False) -> str:
    cleaned = (raw.strip() if strip_whitespace else raw).replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    cleaned = cleaned.strip("/")
    if cleaned:
        cleaned = PurePosixPath(cleaned).as_posix()
    return cleaned.lower() if os.name == "nt" else cleaned


def _path_for_comparison(raw: str) -> str:
    return _exact_path_key(raw, strip_whitespace=True)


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


def _get_git_status_codes(root: str, *, renames: dict[str, str] | None = None) -> dict[str, str] | None:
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
            source = next(entries, None)
            if renames is not None and source is not None and "R" in code:
                renames[path] = source
        if code != "??" or path not in result:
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


_TextLines = tuple[str, ...] | None


@dataclass
class _GitBaseline:
    root: str
    head_sha: str | None
    status_map: _GitStatusMap
    worktree: dict[str, _TextLines]
    staged: dict[str, _TextLines]
    index_ids: dict[str, str]
    renames: dict[str, str]
    audit_complete: bool


class _GitAuditError(Exception):
    pass


def _git_output(root: str, args: list[str]) -> str:
    proc = _run_git(root, args)
    if proc is None or proc.returncode != 0:
        raise _GitAuditError(f"git {args[0]} failed")
    return proc.stdout


def _head_sha(root: str) -> str | None:
    proc = _run_git(root, ["rev-parse", "--verify", "--quiet", "HEAD"])
    if proc is None or proc.returncode not in (0, 1):
        raise _GitAuditError("could not resolve HEAD")
    return proc.stdout.strip() if proc.returncode == 0 else None


def _text_lines(content: str) -> _TextLines:
    return None if "\0" in content else tuple(content.splitlines(keepends=True))


def _worktree_lines(root: str, name: str) -> _TextLines:
    path = Path(root) / name
    try:
        if not path.resolve().is_relative_to(Path(root).resolve()) or not stat.S_ISREG(path.lstat().st_mode):
            return None
        return _text_lines(path.read_text(encoding="utf-8", errors="replace"))
    except (FileNotFoundError, NotADirectoryError):
        return ()
    except (OSError, RuntimeError) as exc:
        raise _GitAuditError(f"could not read {name!r}") from exc


def _object_ids(root: str, revision: str | None = None) -> dict[str, str]:
    args = ["ls-files", "--stage", "-z"] if revision is None else ["ls-tree", "-r", "-z", revision]
    objects = {}
    for entry in _git_output(root, args).split("\0"):
        if not entry:
            continue
        metadata, path = entry.split("\t", 1)
        mode, second, third = metadata.split()
        if revision is None and third != "0":  # Unmerged entries have no stage-0 content.
            continue
        objects[path] = (second if revision is None else third) if mode.startswith("100") else ""
    return objects


def _blob_lines(root: str, object_id: str | None) -> _TextLines:
    if object_id is None:
        return ()
    if not object_id:
        return None  # Symlink or submodule content is not a regular text file.
    return _text_lines(_git_output(root, ["cat-file", "blob", object_id]))


def _audit_status(root: str, renames: dict[str, str]) -> _GitStatusMap:
    codes = _get_git_status_codes(root, renames=renames)
    if codes is None:
        raise _GitAuditError("could not read git status")
    return {name: (code, _file_fingerprint(Path(root) / name)) for name, code in codes.items()}


def capture_git_baseline(cwd: str) -> _GitBaseline | None:
    """Snapshot HEAD and the worktree and index contents of already-dirty files."""
    root, probe_ok = _probe_git_root(cwd)
    if not probe_ok:
        return _GitBaseline(cwd, None, {}, {}, {}, {}, {}, False)
    if root is None:
        return None
    baseline = _GitBaseline(root, None, {}, {}, {}, {}, {}, False)
    try:
        baseline.head_sha = _head_sha(root)
        baseline.status_map = _audit_status(root, baseline.renames)
        if baseline.status_map:
            baseline.index_ids = _object_ids(root)
        for path in baseline.status_map:
            baseline.worktree[path] = _worktree_lines(root, path)
            baseline.staged[path] = _blob_lines(root, baseline.index_ids.get(path))
        baseline.audit_complete = True
    except _GitAuditError:
        pass
    return baseline


def _numstat(output: str) -> dict[str, int]:
    counts = {}
    records = iter(output.split("\0"))
    for record in records:
        added, _, remainder = record.partition("\t")
        deleted, separator, path = remainder.partition("\t")
        if not separator:
            continue
        if not path:  # With -z, rename paths occupy the next two records.
            next(records)
            path = next(records)
        counts[path] = int(added) + int(deleted) if added.isdigit() and deleted.isdigit() else 0
    return counts


def _name_status(output: str) -> tuple[dict[str, str], dict[str, str]]:
    statuses, renames = {}, {}
    records = iter(output.split("\0"))
    for code in records:
        if not code:
            continue
        path = next(records)
        if code.startswith(("R", "C")):
            source, path = path, next(records)
            if code.startswith("R"):
                renames[path] = source
        statuses[path] = code
    return statuses, renames


def _line_edits(
    before: _TextLines, after: _TextLines, *, shared_base: bool = False,
) -> Counter[tuple[str, str, int]]:
    edits: Counter[tuple[str, str, int]] = Counter()
    if before is None or after is None or before == after:
        return edits
    prefix = len(os.path.commonprefix([before, after]))
    before, after = before[prefix:], after[prefix:]
    matcher = SequenceMatcher(None, before, after, autojunk=False)
    for operation, start, end, new_start, new_end in matcher.get_opcodes():
        if operation != "equal":
            edits.update(
                ("-", line, prefix + index if shared_base else 0)
                for index, line in enumerate(before[start:end], start)
            )
            edits.update(
                ("+", line, prefix + start if shared_base else 0) for line in after[new_start:new_end]
            )
    return edits


def _baseline_delta(
    baseline: _GitBaseline, after: _GitStatusMap, after_renames: dict[str, str],
) -> tuple[dict[str, str], int, bool, bool]:
    root = baseline.root
    before = baseline.status_map
    changed = _status_delta(before, after)
    removal_candidates = {
        path: code for path, code in changed.items()
        if path not in before or path not in after or before[path][0] != after[path][0]
        or baseline.renames.get(path) != after_renames.get(path)
        or (before[path][1] is not None and after[path][1] is None)
    }
    deleted_or_renamed = _has_removal(root, removal_candidates)
    total = 0
    try:
        after_head = _head_sha(root)
        committed, committed_renames = {}, {}
        commit_counts: dict[str, int] = {}
        head_before_ids: dict[str, str] = {}
        if baseline.head_sha != after_head:
            if after_head is None:
                raise _GitAuditError("HEAD disappeared")
            before_head = baseline.head_sha
            if before_head is None:
                object_format = _git_output(root, ["rev-parse", "--show-object-format"]).strip()
                before_head = hashlib.new(object_format, b"tree 0\0", usedforsecurity=False).hexdigest()
            revisions = ["--find-renames", "-z", before_head, after_head, "--"]
            committed, committed_renames = _name_status(_git_output(root, ["diff", "--name-status", *revisions]))
            for source in committed_renames.values():
                if changed.get(source) == "reverted_or_committed":
                    changed.pop(source)
            changed.update(committed)
            deleted_or_renamed |= _has_removal(root, committed)
            commit_counts = _numstat(_git_output(root, ["diff", "--numstat", *revisions]))
            total = sum(commit_counts.values())
            if baseline.head_sha and (before.keys() & (committed.keys() | committed_renames.values())):
                head_before_ids = _object_ids(root, baseline.head_sha)

        index_ids = _object_ids(root) if before or after else {}
        for path in before.keys() & after.keys():
            if (baseline.index_ids.get(path) != index_ids.get(path)
                    or baseline.renames.get(path) != after_renames.get(path)):
                changed.setdefault(path, after[path][0].strip())

        if changed:
            head_ids = _object_ids(root, after_head) if after_head else {}
            for path in changed:
                source = after_renames.get(path, committed_renames.get(path, path))
                dirty_path = path if path in before else source
                was_dirty = dirty_path in before
                head_id = head_ids.get(source if path in after_renames and path not in committed else path)
                head_lines = _blob_lines(root, head_id)
                work_lines = _worktree_lines(root, path)
                index_lines = _blob_lines(root, index_ids.get(path)) if path in after else head_lines
                if path in committed:
                    if was_dirty:
                        old_head = _blob_lines(root, head_before_ids.get(source))
                        existing_edits = (
                            _line_edits(old_head, baseline.worktree[dirty_path], shared_base=True)
                            | _line_edits(old_head, baseline.staged[dirty_path], shared_base=True)
                        )
                        commit_new_pos = _line_edits(old_head, head_lines, shared_base=True) - existing_edits
                        commit_new = Counter({(op, line, 0): cnt for (op, line, _pos), cnt in commit_new_pos.items()})
                        work_edits = _line_edits(baseline.worktree[dirty_path], work_lines, shared_base=False)
                        index_edits = _line_edits(head_lines, index_lines, shared_base=False)
                        total += (commit_new | work_edits | index_edits).total() - commit_counts.get(path, 0)
                    else:
                        work_edits = _line_edits(head_lines, work_lines, shared_base=True)
                        index_edits = _line_edits(head_lines, index_lines, shared_base=True)
                        total += (work_edits | index_edits).total()
                else:
                    before_work = baseline.worktree[dirty_path] if was_dirty else head_lines
                    before_index = baseline.staged[dirty_path] if was_dirty else head_lines
                    shared_base = before_work == before_index
                    work_edits = _line_edits(before_work, work_lines, shared_base=shared_base)
                    if was_dirty and not shared_base:
                        # Compare staged changes at their exact positions relative to before_index
                        # so pre-existing unstaged lines elsewhere never cancel new staged insertions,
                        # and worktree reversions back to HEAD never cancel index-only replacements.
                        index_pos = _line_edits(before_index, index_lines, shared_base=True)
                        if before_index == head_lines:
                            net_index_pos = index_pos - _line_edits(head_lines, before_work, shared_base=True)
                        else:
                            existing_unstaged = (
                                _line_edits(head_lines, before_work, shared_base=True)
                                - _line_edits(head_lines, before_index, shared_base=True)
                            )
                            if existing_unstaged:
                                unstaged_from_index = _line_edits(before_index, before_work, shared_base=True)
                                budget = Counter()
                                for (op, line, _pos), cnt in existing_unstaged.items():
                                    budget[(op, line)] += cnt
                                cancellable: Counter[tuple[str, str, int]] = Counter()
                                for (op, line, pos), cnt in unstaged_from_index.items():
                                    take = min(cnt, budget[(op, line)])
                                    if take > 0:
                                        cancellable[(op, line, pos)] = take
                                        budget[(op, line)] -= take
                                net_index_pos = index_pos - cancellable
                            else:
                                net_index_pos = index_pos
                        index_edits = Counter({(op, line, 0): cnt for (op, line, _pos), cnt in net_index_pos.items()})
                    else:
                        index_edits = _line_edits(before_index, index_lines, shared_base=shared_base)
                    # Count shared staged/worktree edits once and retain edits exclusive to either.
                    total += (work_edits | index_edits).total()
    except (_GitAuditError, ValueError, StopIteration):
        return changed, total, deleted_or_renamed, False
    return changed, total, deleted_or_renamed, baseline.audit_complete


def _status_delta(
    before: _GitStatusMap | dict[str, str], after: _GitStatusMap,
) -> dict[str, str]:
    changed = {}
    for path, after_status in sorted(after.items()):
        after_code, _ = after_status
        previous = before.get(path)
        if previous != (after_code if isinstance(previous, str) else after_status):
            changed[path] = after_code.strip() or after_code
    for path in sorted(before.keys() - after.keys()):
        changed[path] = "reverted_or_committed"
    return changed


def _has_removal(root: str, changed: dict[str, str]) -> bool:
    return any(
        "D" in status or "R" in status
        or (status == "reverted_or_committed" and not os.path.lexists(Path(root) / path))
        for path, status in changed.items()
    )


def _untracked_text_lines(path: Path) -> int:
    """Count LF-delimited text lines, treating binary and special files as zero."""
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            return 0
        lines = 0
        last_byte = b""
        with path.open("rb") as stream:
            while chunk := stream.read(64 * 1024):
                if b"\0" in chunk:
                    return 0
                lines += chunk.count(b"\n")
                last_byte = chunk[-1:]
        return lines + int(bool(last_byte) and last_byte != b"\n")
    except OSError:
        return 0


def _total_changed_lines(root: str, changed: list[dict[str, str]]) -> int:
    paths = [item["path"] for item in changed if item["status"] != "??"]
    total = sum(
        _untracked_text_lines(Path(root) / item["path"])
        for item in changed
        if item["status"] == "??"
    )
    if not paths:
        return total

    if any("R" in item["status"] for item in changed):
        renames: dict[str, str] = {}
        _get_git_status_codes(root, renames=renames)
        paths = list(dict.fromkeys(paths + [renames[path] for path in paths if path in renames]))

    head = _head_sha(root)
    revisions = (["HEAD"],) if head else (["--cached"], [])
    for revision in revisions:
        output = _git_output(root, [
            "--literal-pathspecs", "diff", "--numstat", "-z", "--find-renames", *revision, "--", *paths,
        ])
        total += sum(_numstat(output).values())
    return total


def compute_git_delta(
    cwd: str,
    before_map: _GitBaseline | _GitStatusMap | dict[str, str] | None,
    *,
    allowed_paths: list[str] | None = None,
    forbidden_paths: list[str] | None = None,
    exact_allowed_files: bool = False,
) -> dict[str, Any]:
    """Compare git status before and after a task to report changed files and diff stats.

    When allowed_paths is provided (for directory-isolated parallel execution), changed_files
    and diff_stat are filtered to allowed_paths (plus any forbidden_paths hits), while other
    workspace changes are reported under out_of_scope_changes for visibility.
    """
    if before_map is None:
        return {"is_git_repo": False, "changed_files": [], "diff_stat": ""}

    root = before_map.root if isinstance(before_map, _GitBaseline) else _git_root(cwd)
    incomplete = {"is_git_repo": True, "changed_files": [], "diff_stat": "", "audit_complete": False}
    if root is None:
        return incomplete
    try:
        after_renames: dict[str, str] = {}
        after_map = _audit_status(root, after_renames)
    except _GitAuditError:
        return incomplete

    if isinstance(before_map, _GitBaseline):
        changed, total_changed_lines, has_deleted_or_renamed, audit_complete = _baseline_delta(
            before_map, after_map, after_renames,
        )
    else:
        changed = _status_delta(before_map, after_map)
        has_deleted_or_renamed = _has_removal(root, changed)
        try:
            total_changed_lines = _total_changed_lines(
                root, [{"path": path, "status": status} for path, status in changed.items()],
            )
            audit_complete = True
        except (_GitAuditError, ValueError, StopIteration):
            total_changed_lines, audit_complete = 0, False

    raw_changed = [{"path": path, "status": status} for path, status in changed.items()]
    has_scope_rules = bool(allowed_paths) or bool(forbidden_paths)
    scope_violations: list[dict[str, str]] = []
    out_of_scope_changes: list[dict[str, str]] = []

    exact_paths = {_exact_path_key(path, strip_whitespace=True) for path in (allowed_paths or [])} if exact_allowed_files else None
    if has_scope_rules:
        changed_files: list[dict[str, str]] = []
        for item in raw_changed:
            rel = item["path"]
            is_forbidden = matches_any_rule(rel, forbidden_paths)
            is_allowed = not allowed_paths or (
                _exact_path_key(rel, strip_whitespace=False) in exact_paths
                if exact_paths is not None else matches_any_rule(rel, allowed_paths)
            )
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
    diff_stat = ""
    if changed_paths:
        try:
            prefix = ["--literal-pathspecs", "diff", "--stat"]
            path_args = ["--", *changed_paths]
            stats = [_git_output(root, [*prefix, *path_args]).strip()]
            if isinstance(before_map, _GitBaseline):
                if not stats[0]:
                    stats.append(_git_output(root, [*prefix, "--cached", *path_args]).strip())
                if before_map.head_sha:
                    stats.append(_git_output(root, [*prefix, before_map.head_sha, "HEAD", *path_args]).strip())
            diff_stat = "\n".join(filter(None, stats))
        except _GitAuditError:
            audit_complete = False

    payload: dict[str, Any] = {
        "is_git_repo": True,
        "changed_files": changed_files,
        "diff_stat": diff_stat,
        "audit_complete": audit_complete,
        "total_changed_files": len(raw_changed),
        "total_changed_lines": total_changed_lines,
        "has_deleted_or_renamed": has_deleted_or_renamed,
    }
    if has_scope_rules:
        payload["allowed_paths"] = [normalize_rel_path(p) for p in (allowed_paths or []) if normalize_rel_path(p)]
        payload["forbidden_paths"] = [normalize_rel_path(p) for p in (forbidden_paths or []) if normalize_rel_path(p)]
        payload["scope_violations"] = scope_violations
        payload["out_of_scope_changes"] = out_of_scope_changes
    return payload


_GENERATED_OR_LOCK_PATTERNS = (
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "cargo.lock",
    "uv.lock",
    "composer.lock",
    "gemfile.lock",
    "*.min.js",
    "*.min.css",
    "*.map",
    "ui/dist/*",
    "dist/*",
    "build/*",
    "*/dist/*",
    "*/build/*",
)
_TEST_OR_DOC_PATTERNS = (
    "tests/*",
    "test/*",
    "docs/*",
    "*.md",
    "*.rst",
    "*.txt",
    "*_test.py",
    "test_*.py",
    "*.spec.ts",
    "*.test.ts",
)


def _split_diff_sections(raw_diff: str) -> list[tuple[str, str]]:
    """Split a unified git diff into (file_path, section_text) tuples."""
    if not raw_diff:
        return []
    sections: list[tuple[str, str]] = []
    current_path = ""
    buf: list[str] = []
    for line in raw_diff.splitlines(keepends=True):
        if line.startswith("diff --git "):
            if buf:
                sections.append((current_path, "".join(buf)))
                buf = []
            parts = line.strip().split()
            b_part = parts[3] if len(parts) >= 4 else ""
            current_path = b_part[2:] if b_part.startswith("b/") else b_part
        buf.append(line)
    if buf:
        sections.append((current_path, "".join(buf)))
    return sections


def _diff_priority_tier(rel_path: str, explicit_paths: list[str]) -> int:
    """Return priority tier: 1=core code/config, 2=tests/docs, 3=lockfile/generated bundle."""
    norm = _path_for_comparison(rel_path)
    base = Path(norm).name.lower()
    if explicit_paths and matches_any_rule(rel_path, explicit_paths):
        return 1
    for pat in _GENERATED_OR_LOCK_PATTERNS:
        if fnmatch.fnmatchcase(norm, pat) or fnmatch.fnmatchcase(base, pat):
            return 3
    for pat in _TEST_OR_DOC_PATTERNS:
        if fnmatch.fnmatchcase(norm, pat) or fnmatch.fnmatchcase(base, pat):
            return 2
    return 1


def _allocate_smart_diff(
    raw_diff: str,
    *,
    max_diff_chars: int,
    explicit_paths: list[str],
) -> tuple[str, bool, dict[str, list[str]]]:
    """Allocate diff budget by file priority so generated/lock files never crowd out core code."""
    meta: dict[str, list[str]] = {
        "included_files": [],
        "truncated_files": [],
        "omitted_generated_files": [],
    }
    if not raw_diff:
        return "", False, meta

    sections = _split_diff_sections(raw_diff)
    if not sections:
        if len(raw_diff) > max_diff_chars:
            return raw_diff[:max_diff_chars] + "\n...[diff truncated; inspect specific files in read-only mode]", True, meta
        return raw_diff, False, meta

    tiered: list[tuple[int, int, str, str]] = []
    for idx, (path, body) in enumerate(sections):
        tier = _diff_priority_tier(path, explicit_paths) if path else 1
        tiered.append((tier, idx, path, body))

    # Fast path: total fits AND no Tier-3 noise needs skipping.
    has_tier3 = any(t == 3 for t, _, _, _ in tiered)
    if len(raw_diff) <= max_diff_chars and not has_tier3:
        meta["included_files"] = [p for _, _, p, _ in tiered if p]
        return raw_diff, False, meta

    out_parts: list[str] = []
    remaining = max_diff_chars
    truncated = False

    prioritized = [item for item in tiered if item[0] < 3]
    prioritized.sort(key=lambda item: (item[0], item[1]))
    generated = [item for item in tiered if item[0] == 3]

    total_priority = len(prioritized)
    for pos, (_tier, _idx, path, body) in enumerate(prioritized):
        if remaining <= 0:
            truncated = True
            if path:
                meta["truncated_files"].append(path)
            continue
        files_left = max(1, total_priority - pos)
        fair_share = max(1500, remaining // files_left)
        cap = remaining if len(body) <= remaining and files_left == 1 else min(remaining, max(fair_share, 2400))
        if len(body) <= cap:
            out_parts.append(body)
            remaining -= len(body)
            if path:
                meta["included_files"].append(path)
        else:
            snippet = body[: max(200, cap - 90)] + f"\n...[truncated {path or 'file'}; inspect read-only]\n"
            out_parts.append(snippet)
            remaining = max(0, remaining - len(snippet))
            truncated = True
            if path:
                meta["included_files"].append(path)
                meta["truncated_files"].append(path)

    for _tier, _idx, path, _body in generated:
        if path:
            meta["omitted_generated_files"].append(path)
            marker = f"# [generated/lockfile diff omitted for budget; see diff_stat]: {path}\n"
            if remaining >= len(marker):
                out_parts.append(marker)
                remaining -= len(marker)
        truncated = True

    return "".join(out_parts), truncated, meta


def collect_review_context(
    cwd: str,
    *,
    base_ref: str | None = None,
    paths: list[str] | None = None,
    max_diff_chars: int = 32000,
    max_untracked_total_chars: int = 8000,
    max_untracked_file_chars: int = 2500,
) -> dict[str, Any]:
    """Collect git status, priority-budgeted diff, and untracked file previews for independent read-only review."""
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
            "diff_budget_meta": {"included_files": [], "truncated_files": [], "omitted_generated_files": []},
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

    diff_text, truncated, diff_budget_meta = _allocate_smart_diff(
        raw_diff,
        max_diff_chars=max_diff_chars,
        explicit_paths=norm_paths,
    )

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
        "diff_budget_meta": diff_budget_meta,
    }


def collect_artifact_context(
    cwd: str,
    *,
    artifact_paths: list[str] | None = None,
    artifact_text: str | None = None,
    max_total_chars: int = 24000,
    max_file_chars: int = 6000,
) -> dict[str, Any]:
    """Collect bounded text previews of non-code or non-git artifacts safely inside cwd."""
    base = Path(cwd).resolve()
    artifacts: list[dict[str, Any]] = []
    remaining = max_total_chars
    truncated = False

    for raw in artifact_paths or []:
        rel = normalize_rel_path(raw)
        if not rel or ".." in Path(rel).parts or Path(raw).is_absolute():
            raise ValueError(f"artifact_paths must contain safe cwd-relative paths, got {raw!r}.")
        full = base / rel
        entry: dict[str, Any] = {"path": rel, "preview": "", "truncated": False}
        try:
            resolved = None if full.is_symlink() else full.resolve()
            if resolved is None or not resolved.is_relative_to(base):
                raise ValueError(f"artifact_paths entry escapes cwd: {raw!r}.")
            if not resolved.is_file():
                entry["preview"] = "[not found or directory]"
            elif remaining > 0:
                raw_bytes = resolved.read_bytes()[: max_file_chars * 2]
                if b"\x00" in raw_bytes:
                    entry["preview"] = "[binary file]"
                else:
                    text = raw_bytes.decode("utf-8", errors="replace")
                    cap = min(max_file_chars, remaining)
                    if len(text) > cap:
                        entry["preview"] = text[:cap] + "\n...[truncated]"
                        entry["truncated"] = True
                        truncated = True
                    else:
                        entry["preview"] = text
                    remaining = max(0, remaining - len(entry["preview"]))
            else:
                entry["preview"] = "[budget exhausted]"
                entry["truncated"] = True
                truncated = True
        except ValueError:
            raise
        except (OSError, RuntimeError):
            entry["preview"] = "[unreadable]"
        artifacts.append(entry)

    inline_text = ""
    if isinstance(artifact_text, str) and artifact_text.strip():
        cap = max(2000, remaining)
        if len(artifact_text) > cap:
            inline_text = artifact_text[:cap] + "\n...[truncated]"
            truncated = True
        else:
            inline_text = artifact_text

    return {
        "cwd": str(base),
        "artifacts": artifacts,
        "inline_text": inline_text,
        "truncated": truncated,
    }
