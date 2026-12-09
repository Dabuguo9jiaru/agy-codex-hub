"""Monitor Thibault Sottiaux (@thsottiaux / Tibo) X posts for Codex rate-limit reset announcements.

Zero external dependencies (stdlib only). Supports X syndication timeline, RSS/Atom bridges,
and optional custom feed URLs via `CODEX_TIBO_FEED_URLS`, with disk-backed SWR caching and
per-post dismissal persistence.
"""

from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import html
import json
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET


TIBO_HANDLE = "thsottiaux"
TIBO_DISPLAY_NAME = "Tibo (@thsottiaux)"
TIBO_PROFILE_URL = f"https://x.com/{TIBO_HANDLE}"
DEFAULT_CACHE_TTL_SEC = 3 * 3600
DEFAULT_LOOKBACK_HOURS = 24
DEFAULT_CADENCE_DAYS = 7.0
MAX_DISMISSED_IDS = 50
MAX_RESET_HISTORY = 20

RESET_EXPLANATION_ZH = (
    "Tibo (@thsottiaux) 是 OpenAI Codex 负责人，常在高负载、服务波动或大版本发布后在 X 宣布全量重置额度或发放免费重置卡。"
    "监控默认扫描近 24 小时推文并每 3 小时自动抓取一次；官方手动「重置卡」仅在 5h 或周额度限流耗尽时才会扣卡生效。"
)
RESET_EXPLANATION_EN = (
    "Tibo (@thsottiaux) leads OpenAI Codex and frequently announces global rate-limit resets or bonus reset credits on X. "
    "This monitor checks posts from the last 24 hours automatically every 3 hours; official banked reset credits only redeem when a window is exhausted."
)

DEFAULT_FEED_URLS: tuple[str, ...] = (
    f"https://r.jina.ai/https://x.com/{TIBO_HANDLE}",
    f"https://nitter.poast.org/{TIBO_HANDLE}/rss",
    f"https://xcancel.com/{TIBO_HANDLE}/rss",
    f"https://nitter.net/{TIBO_HANDLE}/rss",
    f"https://syndication.twitter.com/srv/timeline-profile/screen-name/{TIBO_HANDLE}",
)

_ACTION_RE = re.compile(
    r"\b(reset(?:s|ting)?|refill(?:ed|ing)?|refresh(?:ed|ing)?|banked|bonus|credits?|"
    r"clear(?:ed|ing)?|lift(?:ed|ing)?|wiped|topped\s+up|unblock(?:ed|ing)?)\b|"
    r"(重置|刷新额度|恢复额度|重置卡|送卡)",
    re.IGNORECASE,
)
_TARGET_RE = re.compile(
    r"\b(rate[\s-]?limits?|ratelimits?|limits?|usage|quotas?|codex|weekly|5[\s-]?h(?:our)?s?|"
    r"windows?|plus|pro)\b|(限额|额度|周额度|5小时)",
    re.IGNORECASE,
)
_EXPLICIT_PHRASE_RE = re.compile(
    r"\b(tibo\s+reset|banked\s+resets?|reset\s+credits?|rate[\s-]?limit\s+resets?|"
    r"resetting\s+(?:all\s+|codex\s+|your\s+)?limits?|limits?\s+(?:have\s+been\s+|are\s+)?reset|"
    r"usage\s+reset|quota\s+reset)\b",
    re.IGNORECASE,
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_NEXT_DATA_RE = re.compile(
    r'<script[^>]+id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)
_STATUS_ID_RE = re.compile(r"/status/(\d+)")


def _clean_text(raw: str) -> str:
    no_tags = _HTML_TAG_RE.sub(" ", raw or "")
    unescaped = html.unescape(no_tags)
    return " ".join(unescaped.split()).strip()


def _parse_timestamp(raw: Any) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return int(raw) if raw > 0 else None
    text = str(raw).strip()
    if not text:
        return None
    # Twitter created_at format: "Tue Dec 08 18:10:00 +0000 2026"
    for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S%z"):
        try:
            return int(datetime.strptime(text, fmt).timestamp())
        except ValueError:
            pass
    try:
        iso = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if iso.tzinfo is None:
            iso = iso.replace(tzinfo=timezone.utc)
        return int(iso.timestamp())
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    except (TypeError, ValueError):
        return None


def classify_reset_post(text: str) -> list[str]:
    """Return matched reset-announcement keywords if text looks like a Codex reset post."""
    cleaned = _clean_text(text)
    if not cleaned:
        return []
    explicit = [m.group(0).lower() for m in _EXPLICIT_PHRASE_RE.finditer(cleaned)]
    actions = [m.group(0).lower() for m in _ACTION_RE.finditer(cleaned)]
    targets = [m.group(0).lower() for m in _TARGET_RE.finditer(cleaned)]
    if explicit:
        seen = dict.fromkeys(explicit + actions[:2] + targets[:2])
        return list(seen)
    if actions and targets:
        seen = dict.fromkeys(actions[:3] + targets[:3])
        return list(seen)
    return []


def _normalize_post(
    *,
    post_id: str,
    text: str,
    url: str | None = None,
    published_at: int | None = None,
) -> dict[str, Any] | None:
    cleaned = _clean_text(text)
    pid = str(post_id or "").strip()
    if not pid and url:
        m = _STATUS_ID_RE.search(url)
        if m:
            pid = m.group(1)
    if not pid or not cleaned:
        return None
    final_url = url.strip() if isinstance(url, str) and url.strip() else f"{TIBO_PROFILE_URL}/status/{pid}"
    # Prefer canonical x.com link when mirror links point to nitter/xcancel.
    m = _STATUS_ID_RE.search(final_url)
    if m and "x.com/" not in final_url and "twitter.com/" not in final_url:
        final_url = f"{TIBO_PROFILE_URL}/status/{m.group(1)}"
    pub_iso = datetime.fromtimestamp(published_at, tz=timezone.utc).isoformat() if published_at else None
    return {
        "id": pid,
        "url": final_url,
        "text": cleaned,
        "published_at": published_at,
        "published_iso": pub_iso,
    }


def parse_syndication_html(body: str) -> list[dict[str, Any]]:
    """Extract posts from X syndication timeline HTML (`__NEXT_DATA__`)."""
    match = _NEXT_DATA_RE.search(body or "")
    if not match:
        return []
    try:
        data = json.loads(match.group(1))
    except ValueError:
        return []
    entries = (
        data.get("props", {})
        .get("pageProps", {})
        .get("timeline", {})
        .get("entries", [])
    )
    if not isinstance(entries, list):
        return []
    posts: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        tweet = (entry.get("content") or {}).get("tweet")
        if not isinstance(tweet, dict):
            continue
        pid = tweet.get("id_str") or tweet.get("conversation_id_str") or ""
        text = tweet.get("full_text") or tweet.get("text") or ""
        created = _parse_timestamp(tweet.get("created_at"))
        permalink = tweet.get("permalink")
        url = f"https://x.com{permalink}" if isinstance(permalink, str) and permalink.startswith("/") else None
        post = _normalize_post(post_id=str(pid), text=str(text), url=url, published_at=created)
        if post:
            posts.append(post)
    return posts


def parse_rss_or_atom(body: str) -> list[dict[str, Any]]:
    """Extract posts from RSS 2.0 or Atom XML feeds."""
    if not body or "<" not in body:
        return []
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return []
    posts: list[dict[str, Any]] = []

    def _local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1].lower()

    for elem in root.iter():
        tag = _local(elem.tag)
        if tag not in {"item", "entry"}:
            continue
        title = ""
        desc = ""
        link = ""
        guid = ""
        pub = None
        for child in elem:
            ctag = _local(child.tag)
            ctext = (child.text or "").strip()
            if ctag == "title" and not title:
                title = ctext
            elif ctag in {"description", "summary", "content", "encoded"} and not desc:
                desc = ctext
            elif ctag == "link":
                href = child.attrib.get("href")
                link = (href or ctext or link).strip()
            elif ctag in {"guid", "id"} and not guid:
                guid = ctext
            elif ctag in {"pubdate", "published", "updated"} and pub is None:
                pub = _parse_timestamp(ctext)
        text = desc if len(_clean_text(desc)) >= len(_clean_text(title)) else title
        pid = guid
        m = _STATUS_ID_RE.search(link or guid)
        if m:
            pid = m.group(1)
        post = _normalize_post(post_id=pid, text=text, url=link or None, published_at=pub)
        if post:
            posts.append(post)
    return posts


def parse_json_feed(body: str) -> list[dict[str, Any]]:
    """Extract posts from simple JSON feeds (list or `{items|tweets|posts: [...]}`)."""
    try:
        data = json.loads(body)
    except ValueError:
        return []
    rows = data if isinstance(data, list) else (
        data.get("items") or data.get("tweets") or data.get("posts") if isinstance(data, dict) else None
    )
    if not isinstance(rows, list):
        return []
    posts: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        pid = row.get("id") or row.get("id_str") or ""
        text = row.get("text") or row.get("full_text") or row.get("content_text") or row.get("title") or ""
        url = row.get("url") or row.get("link")
        pub = _parse_timestamp(row.get("published_at") or row.get("date_published") or row.get("created_at"))
        post = _normalize_post(post_id=str(pid), text=str(text), url=url, published_at=pub)
        if post:
            posts.append(post)
    return posts


def _parse_relative_age(text: str, now_ts: float | None = None) -> int | None:
    """Parse short relative timestamps like '2h', '45m', '1d', 'Dec 8' from Markdown timelines."""
    now = time.time() if now_ts is None else now_ts
    m = re.search(r"\b(\d{1,2})\s*(s|m|h|d)\b", text or "", re.IGNORECASE)
    if m:
        val = int(m.group(1))
        unit = m.group(2).lower()
        mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
        return int(now - val * mult)
    m_date = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{1,2})(?:,\s*(\d{4}))?\b", text or "")
    if m_date:
        now_dt = datetime.fromtimestamp(now, tz=timezone.utc)
        year = int(m_date.group(3)) if m_date.group(3) else now_dt.year
        try:
            dt = datetime.strptime(f"{m_date.group(1)} {m_date.group(2)} {year}", "%b %d %Y").replace(tzinfo=timezone.utc)
            if dt > now_dt and not m_date.group(3):
                dt = dt.replace(year=year - 1)
            return int(dt.timestamp())
        except ValueError:
            pass
    return None


def parse_markdown_timeline(body: str) -> list[dict[str, Any]]:
    """Extract posts from r.jina.ai Markdown rendering of https://x.com/thsottiaux."""
    if not body or "/status/" not in body:
        return []
    link_re = re.compile(
        r"\[([^\]]{0,40})\]\((https?://(?:x|twitter)\.com/[^/\s)]+/status/(\d+)[^)]*)\)",
        re.IGNORECASE,
    )
    matches = list(link_re.finditer(body))
    if not matches:
        return []
    posts: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, m in enumerate(matches):
        pid = m.group(3)
        if pid in seen_ids:
            continue
        seen_ids.add(pid)
        label = m.group(1).strip()
        url = f"{TIBO_PROFILE_URL}/status/{pid}"
        end_pos = matches[idx + 1].start() if idx + 1 < len(matches) else min(len(body), m.end() + 600)
        snippet = body[m.end() : min(end_pos, m.end() + 500)]
        # Strip markdown links/images for clean text classification.
        snippet_clean = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", snippet)
        snippet_clean = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", snippet_clean)
        snippet_clean = _clean_text(snippet_clean)
        if not snippet_clean:
            continue
        pub = _parse_relative_age(label) or _parse_timestamp(label)
        post = _normalize_post(post_id=pid, text=snippet_clean[:400], url=url, published_at=pub)
        if post:
            posts.append(post)
    return posts


def parse_feed_payload(body: str) -> list[dict[str, Any]]:
    stripped = (body or "").lstrip()
    if not stripped:
        return []
    if stripped.startswith("{") or stripped.startswith("["):
        return parse_json_feed(stripped)
    if "__NEXT_DATA__" in stripped:
        posts = parse_syndication_html(stripped)
        if posts:
            return posts
    rss = parse_rss_or_atom(stripped)
    if rss:
        return rss
    return parse_markdown_timeline(stripped)


def _default_http_get(url: str, timeout_sec: float = 8.0) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; AntigravityCodexMCP/2.4; +https://github.com/Dabuguo9jiaru/antigravity-codex-mcp)",
            "Accept": "application/rss+xml, application/xml, application/json, text/html;q=0.9, */*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        raw = resp.read(512 * 1024)
        encoding = resp.headers.get_content_charset() or "utf-8"
        return raw.decode(encoding, errors="replace")


class TiboResetMonitor:
    """Thread-safe SWR monitor for @thsottiaux Codex rate-limit reset posts."""

    def __init__(
        self,
        cache_path: Path,
        *,
        fetcher: Callable[[str, float], str] | None = None,
        ttl_sec: int = DEFAULT_CACHE_TTL_SEC,
        lookback_hours: int | None = None,
    ) -> None:
        self._cache_path = cache_path
        self._fetcher = fetcher or _default_http_get
        self._ttl_sec = max(60, int(ttl_sec))
        self._lookback_hours = lookback_hours
        self._lock = threading.Lock()
        self._state: dict[str, Any] = self._load_disk_cache()

    def _effective_lookback_hours(self) -> float:
        if self._lookback_hours is not None:
            return max(1.0, float(self._lookback_hours))
        raw = os.environ.get("CODEX_TIBO_LOOKBACK_HOURS", "").strip()
        if raw:
            try:
                val = float(raw)
                if val >= 1.0:
                    return val
            except ValueError:
                pass
        return float(DEFAULT_LOOKBACK_HOURS)

    @staticmethod
    def _resolve_feed_urls() -> list[str]:
        raw = os.environ.get("CODEX_TIBO_FEED_URLS", "").strip()
        if raw:
            custom = [u.strip() for u in raw.split(",") if u.strip()]
            if custom:
                return custom
        return list(DEFAULT_FEED_URLS)

    def _load_disk_cache(self) -> dict[str, Any]:
        default = {
            "checked_at": None,
            "ok": False,
            "source": None,
            "error": None,
            "posts": [],
            "dismissed_ids": [],
            "last_known_reset": None,
            "reset_history_timestamps": [],
        }
        try:
            if not self._cache_path.is_file():
                return default
            data = json.loads(self._cache_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return default
            raw_hist = data.get("reset_history_timestamps") or []
            hist = sorted({int(x) for x in raw_hist if isinstance(x, (int, float)) and x > 0})[-MAX_RESET_HISTORY:]
            last_known = data.get("last_known_reset") if isinstance(data.get("last_known_reset"), dict) else None
            return {
                "checked_at": data.get("checked_at"),
                "ok": bool(data.get("ok")),
                "source": data.get("source"),
                "error": data.get("error"),
                "posts": data.get("posts") if isinstance(data.get("posts"), list) else [],
                "dismissed_ids": [str(x) for x in (data.get("dismissed_ids") or [])][-MAX_DISMISSED_IDS:],
                "last_known_reset": last_known,
                "reset_history_timestamps": hist,
            }
        except (OSError, ValueError):
            return default

    def _save_disk_cache(self, state: dict[str, Any]) -> None:
        try:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            self._cache_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    def _refresh_live(self) -> dict[str, Any]:
        urls = self._resolve_feed_urls()
        errors: list[str] = []
        posts: list[dict[str, Any]] = []
        used_source: str | None = None
        for url in urls:
            try:
                body = self._fetcher(url, 8.0)
                parsed = parse_feed_payload(body)
                if parsed:
                    posts = parsed[:20]
                    used_source = url
                    break
                errors.append(f"{url}: no posts parsed")
            except (OSError, urllib.error.URLError, ValueError, RuntimeError) as exc:
                errors.append(f"{url}: {exc}")

        now_ts = int(time.time())
        with self._lock:
            dismissed = list(self._state.get("dismissed_ids") or [])
            prev_last = self._state.get("last_known_reset")
            prev_hist = list(self._state.get("reset_history_timestamps") or [])
            if used_source is not None:
                hist_set = {int(x) for x in prev_hist if isinstance(x, (int, float)) and x > 0}
                best_reset = prev_last if isinstance(prev_last, dict) else None
                for p in posts:
                    if classify_reset_post(str(p.get("text") or "")):
                        pub = p.get("published_at")
                        if isinstance(pub, (int, float)) and pub > 0:
                            hist_set.add(int(pub))
                            if best_reset is None or int(pub) >= int(best_reset.get("published_at") or 0):
                                best_reset = dict(p)
                        elif best_reset is None:
                            best_reset = dict(p)
                self._state = {
                    "checked_at": now_ts,
                    "ok": True,
                    "source": used_source,
                    "error": None,
                    "posts": posts,
                    "dismissed_ids": dismissed,
                    "last_known_reset": best_reset,
                    "reset_history_timestamps": sorted(hist_set)[-MAX_RESET_HISTORY:],
                }
            else:
                # Preserve previously fetched posts & reset history on transient network failure.
                self._state = {
                    "checked_at": now_ts,
                    "ok": False,
                    "source": self._state.get("source"),
                    "error": "; ".join(errors[:2]) or "Unable to reach @thsottiaux feed sources",
                    "posts": list(self._state.get("posts") or []),
                    "dismissed_ids": dismissed,
                    "last_known_reset": prev_last,
                    "reset_history_timestamps": prev_hist[-MAX_RESET_HISTORY:],
                }
            snapshot = dict(self._state)
        self._save_disk_cache(snapshot)
        return snapshot

    @staticmethod
    def _predict_next_reset(
        last_reset_at: int | None,
        history_timestamps: list[int],
        now_ts: float,
    ) -> dict[str, Any]:
        if last_reset_at is None or last_reset_at <= 0:
            return {
                "avg_interval_days": DEFAULT_CADENCE_DAYS,
                "predicted_next_reset_at": None,
                "predicted_next_reset_iso": None,
                "prediction_basis": "no_history",
                "prediction_overdue": False,
            }
        # Filter distinct reset waves (at least 6 hours apart so follow-up replies don't skew cadence).
        waves: list[int] = []
        for ts in sorted(set(history_timestamps)):
            if not waves or (ts - waves[-1]) >= 6 * 3600:
                waves.append(ts)
        if len(waves) >= 2:
            gaps = [waves[i] - waves[i - 1] for i in range(1, len(waves))]
            avg_sec = sum(gaps) / len(gaps)
            avg_days = round(max(1.0, min(30.0, avg_sec / 86400.0)), 1)
            basis = "observed_history"
        else:
            avg_days = DEFAULT_CADENCE_DAYS
            basis = "cadence_estimate"
        predicted = int(last_reset_at + avg_days * 86400)
        overdue = predicted <= int(now_ts)
        return {
            "avg_interval_days": avg_days,
            "predicted_next_reset_at": predicted,
            "predicted_next_reset_iso": datetime.fromtimestamp(predicted, tz=timezone.utc).isoformat(),
            "prediction_basis": basis,
            "prediction_overdue": overdue,
        }

    def _build_response(self, state: dict[str, Any], *, enabled: bool) -> dict[str, Any]:
        now = time.time()
        lookback_hours = self._effective_lookback_hours()
        lookback_sec = lookback_hours * 3600.0
        dismissed_set = set(state.get("dismissed_ids") or [])
        reset_posts: list[dict[str, Any]] = []
        scanned_recent_count = 0
        hist_timestamps = [int(x) for x in (state.get("reset_history_timestamps") or []) if isinstance(x, (int, float)) and x > 0]
        for raw in state.get("posts") or []:
            if not isinstance(raw, dict):
                continue
            pub = raw.get("published_at")
            is_recent = True if pub is None else (now - float(pub)) <= lookback_sec
            if is_recent:
                scanned_recent_count += 1
            keywords = classify_reset_post(str(raw.get("text") or ""))
            if not keywords:
                continue
            if isinstance(pub, (int, float)) and pub > 0:
                hist_timestamps.append(int(pub))
            pid = str(raw.get("id") or "")
            reset_posts.append(
                {
                    "id": pid,
                    "url": str(raw.get("url") or TIBO_PROFILE_URL),
                    "text": str(raw.get("text") or ""),
                    "published_at": pub,
                    "published_iso": raw.get("published_iso"),
                    "matched_keywords": keywords,
                    "is_recent": is_recent,
                    "dismissed": pid in dismissed_set,
                }
            )
        reset_posts.sort(key=lambda item: int(item.get("published_at") or 0), reverse=True)
        active_alert = next((p for p in reset_posts if p["is_recent"] and not p["dismissed"]), None)
        latest_post = active_alert or (reset_posts[0] if reset_posts else None)

        last_known = state.get("last_known_reset") if isinstance(state.get("last_known_reset"), dict) else None
        last_reset_post = reset_posts[0] if reset_posts else last_known
        last_reset_at = (
            int(last_reset_post["published_at"])
            if isinstance(last_reset_post, dict) and isinstance(last_reset_post.get("published_at"), (int, float))
            else None
        )
        last_reset_iso = (
            datetime.fromtimestamp(last_reset_at, tz=timezone.utc).isoformat()
            if last_reset_at
            else (last_reset_post.get("published_iso") if isinstance(last_reset_post, dict) else None)
        )
        prediction = self._predict_next_reset(last_reset_at, hist_timestamps, now)

        has_recent_reset = any(p["is_recent"] for p in reset_posts)
        if has_recent_reset:
            tibo_says = "reset_now"
        elif state.get("ok"):
            tibo_says = "quiet"
        else:
            tibo_says = "offline"

        checked_at = state.get("checked_at")
        next_check_at = int(float(checked_at) + self._ttl_sec) if isinstance(checked_at, (int, float)) else None
        return {
            "enabled": enabled,
            "handle": TIBO_HANDLE,
            "display_name": TIBO_DISPLAY_NAME,
            "profile_url": TIBO_PROFILE_URL,
            "ok": bool(state.get("ok")),
            "source": state.get("source"),
            "checked_at": checked_at,
            "next_check_at": next_check_at,
            "lookback_hours": int(lookback_hours),
            "poll_interval_hours": round(self._ttl_sec / 3600.0, 1),
            "scanned_recent_count": scanned_recent_count,
            "has_alert": bool(enabled and active_alert is not None),
            "has_recent_reset": has_recent_reset,
            "tibo_says": tibo_says,
            "latest_reset_post": latest_post,
            "recent_reset_posts": [p for p in reset_posts if p["is_recent"]][:5],
            "last_reset_at": last_reset_at,
            "last_reset_iso": last_reset_iso,
            "last_reset_text": last_reset_post.get("text") if isinstance(last_reset_post, dict) else None,
            "last_reset_url": last_reset_post.get("url") if isinstance(last_reset_post, dict) else None,
            "reset_explanation_zh": RESET_EXPLANATION_ZH,
            "reset_explanation_en": RESET_EXPLANATION_EN,
            **prediction,
            "error": state.get("error"),
        }

    def get_status(self, *, enabled: bool = True, force: bool = False) -> dict[str, Any]:
        with self._lock:
            snapshot = dict(self._state)
        if not enabled:
            return self._build_response(snapshot, enabled=False)
        checked_at = snapshot.get("checked_at")
        stale = checked_at is None or (time.time() - float(checked_at)) >= self._ttl_sec
        if force or stale:
            snapshot = self._refresh_live()
        return self._build_response(snapshot, enabled=True)

    def dismiss(self, post_id: str, *, enabled: bool = True) -> dict[str, Any]:
        pid = str(post_id or "").strip()
        if not pid:
            raise ValueError("post_id must be a non-empty string.")
        with self._lock:
            dismissed = list(self._state.get("dismissed_ids") or [])
            if pid not in dismissed:
                dismissed.append(pid)
                dismissed = dismissed[-MAX_DISMISSED_IDS:]
            self._state["dismissed_ids"] = dismissed
            snapshot = dict(self._state)
        self._save_disk_cache(snapshot)
        return self._build_response(snapshot, enabled=enabled)
