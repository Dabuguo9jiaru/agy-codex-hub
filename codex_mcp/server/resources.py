"""Thread-safe mtime/size/inode-cached MCP App HTML resource and hot-reload chunk store."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
import threading
from typing import Any


CARD_URI = "ui://codex/card.html"
SIDEBAR_URI = "ui://codex/sidebar.html"
DASHBOARD_URI = "ui://codex/dashboard.html"
MIME_MCP_APP = "text/html;profile=mcp-app"

_UI_SCRIPT_RE = re.compile(r"<script\b[^>]*>([\s\S]*?)</script>", re.IGNORECASE)
_UI_BUNDLE_CHUNK_CHARS = 180_000


@dataclass(frozen=True, slots=True)
class _CachedResource:
    sig: tuple[int, int, int]
    html: str
    js_code: str | None = None
    build_hash: str | None = None
    total_chunks: int | None = None


_CACHE_LOCK = threading.Lock()
_RESOURCE_CACHE: dict[str, _CachedResource] = {}
_CACHE_PARSE_COUNT = 0


def clear_ui_resource_cache() -> None:
    global _CACHE_PARSE_COUNT
    with _CACHE_LOCK:
        _RESOURCE_CACHE.clear()
        _CACHE_PARSE_COUNT = 0


def get_ui_cache_parse_count() -> int:
    with _CACHE_LOCK:
        return _CACHE_PARSE_COUNT


def _resolve_target(uri: str, ui_dist_dir: Path) -> Path:
    uri_map = {
        CARD_URI: ui_dist_dir / "card.html",
        SIDEBAR_URI: ui_dist_dir / "sidebar.html",
        DASHBOARD_URI: ui_dist_dir / "dashboard.html",
    }
    target = uri_map.get(uri)
    if target is None:
        raise LookupError(f"Unknown UI resource: {uri}")
    if not target.is_file():
        raise FileNotFoundError(
            f"UI bundle not found at {target}. Run `npm run build` in {ui_dist_dir.parent}."
        )
    return target


def _load_cached_entry(uri: str, ui_dist_dir: Path, *, with_script: bool) -> _CachedResource:
    global _CACHE_PARSE_COUNT
    target = _resolve_target(uri, ui_dist_dir)
    info = target.stat()
    sig = (info.st_mtime_ns, info.st_size, getattr(info, "st_ino", 0))
    cache_key = str(target.resolve())

    with _CACHE_LOCK:
        cached = _RESOURCE_CACHE.get(cache_key)
        if cached is not None and cached.sig == sig and (not with_script or cached.js_code is not None):
            return cached

        html = cached.html if (cached is not None and cached.sig == sig) else target.read_text(encoding="utf-8")
        if with_script:
            match = _UI_SCRIPT_RE.search(html)
            if not match:
                raise RuntimeError(f"UI bundle {uri!r} contains no <script> block.")
            js_code = match.group(1).strip()
            build_hash = hashlib.sha256(js_code.encode("utf-8")).hexdigest()[:12]
            total_chunks = max(1, (len(js_code) + _UI_BUNDLE_CHUNK_CHARS - 1) // _UI_BUNDLE_CHUNK_CHARS)
            entry = _CachedResource(
                sig=sig,
                html=html,
                js_code=js_code,
                build_hash=build_hash,
                total_chunks=total_chunks,
            )
            _CACHE_PARSE_COUNT += 1
        else:
            entry = _CachedResource(sig=sig, html=html)
        _RESOURCE_CACHE[cache_key] = entry
        return entry


def read_ui_resource(uri: str, *, ui_dist_dir: Path) -> str:
    return _load_cached_entry(uri, ui_dist_dir, with_script=False).html


def read_ui_bundle_chunk(bundle_name: str, chunk_index: int = 0, *, ui_dist_dir: Path) -> dict[str, Any]:
    uri = SIDEBAR_URI if bundle_name == "sidebar" else DASHBOARD_URI if bundle_name == "dashboard" else ""
    if not uri:
        raise ValueError(f"Unknown ui_bundle: {bundle_name!r}")
    entry = _load_cached_entry(uri, ui_dist_dir, with_script=True)
    js_code = entry.js_code or ""
    total_chunks = entry.total_chunks or 1
    if chunk_index < 0 or chunk_index >= total_chunks:
        raise ValueError(f"chunk_index {chunk_index} out of range 0..{total_chunks - 1}")
    start = chunk_index * _UI_BUNDLE_CHUNK_CHARS
    return {
        "ok": True,
        "ui_bundle": bundle_name,
        "build_hash": entry.build_hash or "",
        "chunk_index": chunk_index,
        "total_chunks": total_chunks,
        "chunk": js_code[start : start + _UI_BUNDLE_CHUNK_CHARS],
    }
