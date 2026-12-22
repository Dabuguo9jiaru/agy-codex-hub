"""Read local Antigravity conversation metadata without modifying app data."""

from __future__ import annotations

import codecs
from collections.abc import Iterable
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from threading import Lock
from typing import Any


_UUID = re.compile(r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}", re.I)
_QUOTED = r'"(?:[^"\\]|\\.)*"'
_ANNOTATION_FIELDS = re.compile(
    rf'\btitle\s*:\s*(?P<title>{_QUOTED})|\barchived\s*:\s*(?P<archived>true)\b'
    rf'|\blast_user_view_time\s*:\s*\{{\s*seconds\s*:\s*(?P<view_sec>\d+)(?:\s+nanos\s*:\s*(?P<view_nanos>\d+))?'
    rf'|{_QUOTED}|"(?:[^"\\]|\\.)*\\?\Z|\#[^\n]*',
)
_C_ESCAPE = re.compile(rb"\\(?:[abfnrtv?'\"\\]|[0-7]{1,3}|x[0-9a-fA-F]{1,2})")
_ANNOTATION_LIMIT = 16 * 1024

_cache_lock = Lock()
_cache_key: tuple | None = None
_summary_cache: dict[str, tuple[str | None, str | None] | None] = {}
_archive_cache: dict[str, bool] = {}
_view_cache_lock = Lock()
_view_file_cache: dict[str, tuple[int, int, int, int, bool]] = {}


def is_conversation_id(value: object) -> bool:
    return isinstance(value, str) and _UUID.fullmatch(value) is not None


def _app_data_dir() -> Path:
    return Path(os.environ.get("AGY_APP_DATA_DIR") or Path.home() / ".gemini" / "antigravity")


def _stat(path: Path) -> os.stat_result | None:
    try:
        return path.stat()
    except FileNotFoundError:
        return None


def _path_exists(path: Path) -> bool:
    if _stat(path) is not None:
        return True
    try:
        path.lstat()
        return True
    except FileNotFoundError:
        return False


def _database_signature(path: Path) -> tuple:
    # WAL commits can change query results before the main file is checkpointed.
    wal = _stat(path.with_name(path.name + "-wal"))
    db = path.stat()
    return (path, db.st_mtime_ns, db.st_size, (wal.st_mtime_ns, wal.st_size) if wal else None)


def _uses_immutable_ro(path: Path, wal_stat: os.stat_result | None) -> bool:
    """Avoid SQLite creating -shm/-wal files when opening a quiescent WAL database read-only."""
    if wal_stat is not None or _stat(path.with_name(path.name + "-shm")) is not None:
        return False
    try:
        with path.open("rb") as stream:
            header = stream.read(20)
        return len(header) >= 20 and header[18:20] == b"\x02\x02"
    except OSError:
        return False


def _database_metadata(
    path: Path, ids: set[str], *, inspect: bool,
) -> tuple[dict[str, tuple[str | None, str | None] | None], dict[str, bool]]:
    global _cache_key
    with _cache_lock:
        signature = None
        try:
            path = path.absolute()
            signature = _database_signature(path)
            if signature != _cache_key:
                _cache_key = signature
                _summary_cache.clear()
                _archive_cache.clear()
            missing_summaries = ids - _summary_cache.keys()
            missing_archives = ids - _archive_cache.keys() if inspect else set()
            # Check current readability before using a cached absence to authorize pruning.
            check_readable = inspect and any(
                cid in _summary_cache and _summary_cache[cid] is None and _archive_cache.get(cid) is False
                for cid in ids
            )
            if missing_summaries or missing_archives or check_readable:
                uri = (
                    f"{path.as_uri()}?mode=ro&immutable=1"
                    if _uses_immutable_ro(path, _stat(path.with_name(path.name + "-wal")))
                    else f"{path.as_uri()}?mode=ro"
                )
                with closing(sqlite3.connect(uri, uri=True, timeout=0.2)) as db:
                    db.execute("BEGIN")
                    if check_readable:
                        db.execute("PRAGMA schema_version").fetchone()
                    for cid in missing_summaries:
                        _summary_cache[cid] = db.execute(
                            "SELECT title, preview FROM conversation_summaries WHERE conversation_id = ? COLLATE NOCASE",
                            (cid,),
                        ).fetchone()
                    for cid in missing_archives:
                        row = db.execute(
                            "SELECT 1 FROM conversations_fts WHERE conversation_id = ? COLLATE NOCASE "
                            "AND chunk_index = -1 AND archived IN (1, '1', 'true') LIMIT 1",
                            (cid,),
                        ).fetchone()
                        _archive_cache[cid] = row is not None
                if signature != _database_signature(path):
                    _cache_key = None
                    return {}, {}
        except (sqlite3.Error, OSError):
            # Positive evidence can still be used after a partial read.
            if signature is None:
                _cache_key = None
                return {}, {}
            return (
                {cid: _summary_cache[cid] for cid in ids if _summary_cache.get(cid) is not None},
                {cid: True for cid in ids if _archive_cache.get(cid) is True},
            )
        return (
            {cid: _summary_cache[cid] for cid in ids},
            {cid: _archive_cache[cid] for cid in ids} if inspect else {},
        )


def _clean_title(value: object) -> str:
    return " ".join(value.split())[:80].rstrip() if isinstance(value, str) else ""


def _unescape_title(quoted: str) -> str:
    try:
        return json.loads(quoted).encode("utf-8", errors="replace").decode("utf-8")
    except ValueError:
        raw = quoted[1:-1].encode("utf-8")
        raw = _C_ESCAPE.sub(lambda match: b"?" if match[0] == rb"\?" else codecs.escape_decode(match[0])[0], raw)
        return raw.decode("utf-8", errors="replace")


def _read_annotation(path: Path) -> tuple[str, bool, bool] | None:
    try:
        with path.open("rb", buffering=0) as annotation:
            raw = annotation.read(_ANNOTATION_LIMIT + 1)
    except FileNotFoundError:
        return None

    truncated = len(raw) > _ANNOTATION_LIMIT
    data = raw[:_ANNOTATION_LIMIT]
    title = ""
    archived = False
    text = data.decode("utf-8", errors="replace")
    for field in _ANNOTATION_FIELDS.finditer(text):
        if not title and field["title"]:
            title = _clean_title(_unescape_title(field["title"]))
        if field["archived"] and (not truncated or field.end() < len(text)):
            archived = True
    return title, archived, truncated


def _conversation_metadata(session_keys: Iterable[str], *, inspect: bool) -> dict[str, dict[str, Any]]:
    states = {key: {"state": "unknown", "title": None} for key in session_keys}
    valid_ids = {key: key.lower() for key in states if is_conversation_id(key)}
    if not valid_ids:
        return states

    try:
        root = _app_data_dir()
    except (OSError, RuntimeError):
        return states
    summaries, archives = _database_metadata(root / "conversation_summaries.db", set(valid_ids.values()), inspect=inspect)

    for key, cid in valid_ids.items():
        spellings = (cid,) if key == cid else (cid, key)
        annotation_ok = True
        title, annotated_archived = "", False
        for spelling in spellings:
            try:
                annotation = _read_annotation(root / "annotations" / f"{spelling}.pbtxt")
                if annotation is not None:
                    title, annotated_archived, truncated = annotation
                    if truncated and not annotated_archived:
                        annotation_ok = False
                    break
            except OSError:
                annotation_ok = False
        summary = summaries.get(cid)
        if not title and summary is not None:
            title = _clean_title(summary[0]) or _clean_title(summary[1])

        state = "unknown"
        if inspect:
            if annotated_archived or archives.get(cid):
                state = "archived"
            elif summary is not None:
                state = "active"
            else:
                conversations = root / "conversations"
                try:
                    if any(_stat(conversations / f"{spelling}.pb") is not None for spelling in spellings):
                        state = "active"
                    elif annotation_ok and cid in summaries and archives.get(cid) is False:
                        directory = _stat(conversations)
                        brain_exists = any(_path_exists(root / "brain" / spelling) for spelling in spellings)
                        if directory and stat.S_ISDIR(directory.st_mode) and not brain_exists:
                            state = "deleted"
                except OSError:
                    pass
        states[key] = {"state": state, "title": title or None}
    return states


def resolve_session_titles(session_keys: Iterable[str]) -> dict[str, str]:
    """Resolve display titles for the requested conversation IDs."""
    return {
        key: metadata["title"]
        for key, metadata in _conversation_metadata(session_keys, inspect=False).items()
        if metadata["title"] is not None
    }


def inspect_conversation_states(session_keys: Iterable[str]) -> dict[str, dict[str, Any]]:
    """Return a title and lifecycle state for each requested session key."""
    return _conversation_metadata(session_keys, inspect=True)


def _read_annotation_view_time(path: Path) -> tuple[int, int, bool] | None:
    """Return ``(seconds, nanos, archived)`` from an annotation pbtxt, ignoring quoted text and comments."""
    try:
        with path.open("rb", buffering=0) as fh:
            raw = fh.read(_ANNOTATION_LIMIT + 1)
    except OSError:
        return None
    truncated = len(raw) > _ANNOTATION_LIMIT
    text = raw[:_ANNOTATION_LIMIT].decode("utf-8", errors="replace")
    sec = 0
    nanos = 0
    archived = False
    for field in _ANNOTATION_FIELDS.finditer(text):
        if field["archived"] and (not truncated or field.end() < len(text)):
            archived = True
        if field["view_sec"]:
            sec = int(field["view_sec"])
            nanos = int(field["view_nanos"] or 0)
    return (sec, nanos, archived)


def has_user_view_time(conversation_id: str) -> bool:
    """Return True if Antigravity recorded a foreground ``last_user_view_time`` for this conversation."""
    if not is_conversation_id(conversation_id):
        return False
    try:
        root = _app_data_dir()
    except (OSError, RuntimeError):
        return False
    cid = conversation_id.lower()
    spellings = (cid,) if cid == conversation_id else (cid, conversation_id)
    for spelling in spellings:
        parsed = _read_annotation_view_time(root / "annotations" / f"{spelling}.pbtxt")
        if parsed is not None:
            return parsed[0] > 0
    return False


def is_scheduled_automation_conversation(conversation_id: str) -> bool:
    """Return True when a conversation is a background scheduled automation with no foreground view."""
    if not is_conversation_id(conversation_id):
        return False
    if has_user_view_time(conversation_id):
        return False
    try:
        root = _app_data_dir()
        db_path = root / "conversation_summaries.db"
        if _stat(db_path) is None:
            return False
        db_abs = db_path.absolute()
        uri = (
            f"{db_abs.as_uri()}?mode=ro&immutable=1"
            if _uses_immutable_ro(db_abs, _stat(db_abs.with_name(db_abs.name + "-wal")))
            else f"{db_abs.as_uri()}?mode=ro"
        )
        with closing(sqlite3.connect(uri, uri=True, timeout=0.15)) as db:
            row = db.execute(
                "SELECT raw_summary FROM conversation_summaries WHERE conversation_id = ? COLLATE NOCASE LIMIT 1",
                (conversation_id.lower(),),
            ).fetchone()
    except (sqlite3.Error, OSError, RuntimeError):
        return False
    if not row or not isinstance(row[0], (bytes, bytearray)):
        return False
    blob = bytes(row[0])
    if b"CRON_TZ=" in blob:
        return True
    if b"new-conversation" in blob and (b"agentapi" in blob or b"schedule" in blob):
        return True
    return False


def detect_latest_viewed_conversation() -> dict[str, Any] | None:
    """Identify the most recently viewed non-archived Antigravity conversation from all local annotations.

    Uses a per-file ``(mtime_ns, size)`` cache so unchanged annotation files are never re-read,
    while ranking across *every* non-archived annotation (never truncated by mtime count).
    """
    try:
        ann_dir = (_app_data_dir() / "annotations").absolute()
    except (OSError, RuntimeError):
        return None

    scanned: list[tuple[str, str, int, int, Path]] = []
    try:
        with os.scandir(ann_dir) as it:
            for entry in it:
                name = entry.name
                if not name.endswith(".pbtxt"):
                    continue
                stem = name[:-6]
                if not is_conversation_id(stem):
                    continue
                try:
                    st = entry.stat()
                except OSError:
                    continue
                scanned.append((entry.path, stem, st.st_mtime_ns, st.st_size, Path(entry.path)))
    except OSError:
        return None

    dir_prefix = str(ann_dir) + os.sep
    if not scanned:
        with _view_cache_lock:
            stale = [k for k in _view_file_cache if k.startswith(dir_prefix)]
            for k in stale:
                _view_file_cache.pop(k, None)
        return None

    best_rank: tuple[int, int, int] | None = None
    best_payload: dict[str, Any] | None = None
    live_keys: set[str] = set()

    with _view_cache_lock:
        for path_str, stem, mtime_ns, size, path_obj in scanned:
            live_keys.add(path_str)
            cached = _view_file_cache.get(path_str)
            if cached is not None and cached[0] == mtime_ns and cached[1] == size:
                sec, nanos, archived = cached[2], cached[3], cached[4]
            else:
                parsed = _read_annotation_view_time(path_obj)
                if parsed is None:
                    continue
                sec, nanos, archived = parsed
                _view_file_cache[path_str] = (mtime_ns, size, sec, nanos, archived)
            if archived or sec <= 0:
                continue
            rank = (sec, nanos, mtime_ns)
            if best_rank is None or rank > best_rank:
                best_rank = rank
                best_payload = {
                    "session_key": stem,
                    "viewed_at_ms": sec * 1000 + nanos // 1_000_000,
                    "mtime_us": mtime_ns // 1000,
                }
        # Prune deleted entries for this annotations directory so cache stays bounded.
        stale = [k for k in _view_file_cache if k.startswith(dir_prefix) and k not in live_keys]
        for k in stale:
            _view_file_cache.pop(k, None)

    return best_payload
