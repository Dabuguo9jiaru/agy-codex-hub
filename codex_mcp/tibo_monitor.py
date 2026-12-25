"""Monitor Thibault Sottiaux (@thsottiaux / Tibo) X posts for Codex rate-limit reset announcements.

Stdlib-only monitor using verified Bluesky mirrors, FxEmbed, legacy feed bridges and
OpenAI Status, with disk-backed caching and cross-source dismissal persistence.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
import html
import json
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable, Iterator
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


TIBO_HANDLE = "thsottiaux"
TIBO_X_USER_ID = "1953337039510003712"
TIBO_BLUESKY_MIRROR_DIDS = {
    "did:plc:rcaom2u2hfsm3aqab5dfvhxs": ("selfhosted", "thsottiaux-mirr.selfhosted.social"),
    "did:plc:rcelwndiefenpjvnm6uood4t": ("eurosky", "thsottiaux-bot.eurosky.social"),
}
DEFAULT_OPENAI_STATUS_URL = "https://status.openai.com/api/v2/incidents.json"
_STATUS_FRESH_MAX_AGE_SEC = 6 * 3600
_INCIDENT_RECENT_WINDOW_SEC = 48 * 3600
TIBO_DISPLAY_NAME = "Tibo (@thsottiaux)"
TIBO_PROFILE_URL = f"https://x.com/{TIBO_HANDLE}"
DEFAULT_CACHE_TTL_SEC = 30 * 60
DEFAULT_LOOKBACK_HOURS = 24
OFFICIAL_RESET_HISTORY_MAX_AGE_DAYS = 30
OFFICIAL_RESET_HISTORY_MAX_AGE_SEC = OFFICIAL_RESET_HISTORY_MAX_AGE_DAYS * 86400
MAX_DISMISSED_IDS = 50

RESET_EXPLANATION_ZH = (
    "重置提醒分为三部分：① Tibo (@thsottiaux) 官方发文公告的重置计划、疑似信号与重置记录；"
    "② 未公告且未按一周（7 天）周期提前发生的静默重置（按账号周额度突变自动推断）；"
    "③ 综合 @thsottiaux 动态与 OpenAI Status 故障上下文的多源信号研判。"
    "本提醒仅告知重置动态，不是真实重置卡，不会发放或消耗重置额度。"
)
RESET_EXPLANATION_EN = (
    "Reset reminders have three parts: (1) official @thsottiaux announcements, soft reset signals & recent resets, "
    "(2) unannounced off-cycle silent resets detected when weekly quota refills before its 7-day cycle ends, "
    "and (3) a multi-signal advisory combining @thsottiaux posts with OpenAI Status incidents. "
    "Reminder only — not a real reset card and cannot grant or redeem credits."
)

DEFAULT_FEED_URLS: tuple[str, ...] = (
    *(f"https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed?actor={urllib.parse.quote(did)}&limit=25"
      for did in TIBO_BLUESKY_MIRROR_DIDS),
    f"https://api.fxtwitter.com/2/profile/id:{TIBO_X_USER_ID}/statuses?count=25",
    f"https://r.jina.ai/https://x.com/{TIBO_HANDLE}",
    f"https://nitter.poast.org/{TIBO_HANDLE}/rss",
    f"https://xcancel.com/{TIBO_HANDLE}/rss",
    f"https://nitter.net/{TIBO_HANDLE}/rss",
    f"https://syndication.twitter.com/srv/timeline-profile/screen-name/{TIBO_HANDLE}",
)

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_NEXT_DATA_RE = re.compile(
    r'<script[^>]+id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)
_STATUS_ID_RE = re.compile(r"/status/(\d+)")


def _clean_text(raw: str) -> str:
    # Strip quoted posts before flattening feed markup into the author's own words.
    raw = re.sub(r"<blockquote\b[^>]*>.*?</blockquote>", " ", raw or "", flags=re.I | re.S)
    no_tags = _HTML_TAG_RE.sub(" ", raw)
    unescaped = html.unescape(no_tags)
    return " ".join(unescaped.split()).strip()


def _parse_timestamp(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return int(raw) if 0 < raw < 253402300800 else None
    text = str(raw).strip()
    if text.isdecimal() and len(text) == 10:
        return int(text)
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


def _iso(ts: int | None) -> str | None:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat() if ts is not None else None


_OFFSETS = {
    "UTC": 0, "GMT": 0, "Z": 0, "PST": -8, "PDT": -7, "EST": -5, "EDT": -4,
    "MST": -7, "MDT": -6, "BST": 1, "IST": 5.5, "AEST": 10, "AEDT": 11,
    "CST": -6, "CDT": -5, "CET": 1, "CEST": 2, "JST": 9, "SGT": 8, "HKT": 8,
}
_US_ZONES = {
    "PT": ("America/Los_Angeles", -8), "MT": ("America/Denver", -7),
    "CT": ("America/Chicago", -6), "ET": ("America/New_York", -5),
}
_ZONE_NAMES = {"PACIFIC TIME": "PT", "MOUNTAIN TIME": "MT", "CENTRAL TIME": "CT", "EASTERN TIME": "ET"}
_ZONE = (r"(?:(?:UTC|GMT)?[+-]\d{1,2}(?::?\d{2})?|"
         + "|".join((*_US_ZONES, *_ZONE_NAMES, *_OFFSETS)) + r")\b")
_CLOCK = re.compile(
    r"(?<![\d:+-])(?P<hour>\d{1,2})(?::(?P<minute>\d{2})(?::(?P<second>\d{2}))?)?"
    r"\s*(?P<ampm>[ap]\.?m\.?)?(?:\s*(?:in\s+)?\(?(?P<zone>" + _ZONE + r")\)?)?(?!\w)", re.I,
)
_WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_DAY = re.compile(r"\b(tomorrow|today|tonight|" + "|".join(_WEEKDAYS) + r")\b", re.I)
_DATE = re.compile(
    r"\b(?:(\d{4})-(\d{2})-(\d{2})|"
    r"(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
    r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
    r"\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?)(?=\b|T\d)", re.I,
)
_APPROX = r"(?:~|≈|\b(?:around|about|roughly|approximately|approx\.?|circa))\s*"


def _zone(name: str, local: datetime) -> timezone | ZoneInfo:
    name = _ZONE_NAMES.get(name, name)
    if name in _US_ZONES:
        zone_id, standard = _US_ZONES[name]
        try:
            return ZoneInfo(zone_id)
        except ZoneInfoNotFoundError:
            # Modern US rules, for Windows installations without an IANA database.
            def sunday(month: int, first_day: int) -> datetime:
                start = datetime(local.year, month, first_day, 2)
                return start + timedelta(days=(6 - start.weekday()) % 7)

            dst = sunday(3, 8) <= local < sunday(11, 1)
            return timezone(timedelta(hours=standard + int(dst)))
    if name in _OFFSETS:
        return timezone(timedelta(hours=_OFFSETS[name]))
    offset = re.fullmatch(r"(?:UTC|GMT)?([+-])(\d{1,2})(?::?(\d{2}))?", name)
    if not offset or int(offset[3] or 0) >= 60:
        raise ValueError("Invalid UTC offset")
    delta = timedelta(hours=int(offset[2]), minutes=int(offset[3] or 0))
    return timezone(delta if offset[1] == "+" else -delta)


def _schedule_time(text: str, published: int | None, *, future: bool) -> dict[str, Any]:
    result = dict(scheduled_at=None, scheduled_iso=None, time_precision="unknown",
                  source_timezone=None, time_phrase=None)
    # Only the destination of a move is a new schedule. Keep any leading date.
    text = re.sub(r"\bfrom\s+.+?\s+to\s+(?=(?:around\s+|~)?\d|tomorrow|today|tonight)", "", text, flags=re.I)
    relative = re.search(r"\bin\s+(" + _APPROX + r")?(\d{1,5})\s*(hours?|hrs?|h|minutes?|mins?|m)\b", text, re.I)
    if relative:
        result["time_phrase"] = relative[0]
        if published is not None:
            ts = published + int(relative[2]) * (3600 if relative[3].lower().startswith("h") else 60)
            result.update(scheduled_at=ts, scheduled_iso=_iso(ts),
                          time_precision="approximate" if relative[1] else "exact", source_timezone="UTC")
        return result

    date = _DATE.search(text)
    day = _DAY.search(text)
    hint = date or day or re.search(r"\b(?:by\s+)?EOD\b", text, re.I)
    if hint:
        result["time_phrase"] = hint[0]
    for clock in _CLOCK.finditer(text):
        if date and date.start() <= clock.start() < date.end():
            continue
        prefix = text[:clock.start()]
        modifier = re.search(r"(?:\b(?:at|by)\s+)?(" + _APPROX + r")?$", prefix, re.I)
        if clock["minute"] or clock["ampm"] or clock["zone"] or modifier[0]:
            break
    else:
        return result

    zone = (clock["zone"] or "UTC").upper()
    start = modifier.start()
    if hint and hint.end() <= start and start - hint.end() < 20:
        start = hint.start()
    result["time_phrase"] = text[start:clock.end()].strip()
    if not clock["zone"]:
        # Treat an unfamiliar suffix as an unsupported zone, never as implicit UTC.
        suffix = text[clock.end():].lstrip()
        if re.match(r"[a-zA-Z(+\-]", suffix) and not (
            _DAY.match(suffix) or _DATE.match(suffix)
            or re.match(r"(?:for|on|and|with|to|so|as|when|this|we|the|all|across|everywhere|globally)\b", suffix, re.I)
        ):
            return result
    result["source_timezone"] = zone
    try:
        hour = int(clock["hour"])
        if clock["ampm"]:
            if not 1 <= hour <= 12:
                return result
            hour = hour % 12 + 12 * (clock["ampm"].lower().startswith("p"))
        if published is None and not (date and (date[1] or date[6])):
            return result
        anchor = datetime.fromtimestamp(published or 0, timezone.utc)
        local = anchor.astimezone(_zone(zone, anchor.replace(tzinfo=None))).replace(tzinfo=None)
        if date:
            if date[1]:
                local = datetime(int(date[1]), int(date[2]), int(date[3]))
            else:
                month = _MONTHS.index(date[4][:3].lower()) + 1
                local = datetime(int(date[6] or local.year), month, int(date[5]))
        elif day:
            name = day[0].lower()
            if name in _WEEKDAYS:
                local += timedelta(days=(_WEEKDAYS.index(name) - local.weekday()) % 7)
            elif name == "tomorrow":
                local += timedelta(days=1)
        local = local.replace(hour=hour, minute=int(clock["minute"] or 0), second=int(clock["second"] or 0))
        ts = int(local.replace(tzinfo=_zone(zone, local)).timestamp())
        if future and published and ts < published and not date and (not day or day[0].lower() in _WEEKDAYS):
            local += timedelta(days=7 if day else 1)
            ts = int(local.replace(tzinfo=_zone(zone, local)).timestamp())
        result.update(scheduled_at=ts, scheduled_iso=_iso(ts),
                      time_precision="approximate" if modifier[1] else "exact")
    except (ValueError, OverflowError, OSError):
        pass
    return result


_RESET = re.compile(r"\breset(?:s|ting)?\b")
_WEEKLY = re.compile(r"\b(?:weekly|week[- ]long|7[- ]?(?:days?|d))\b")
_FIVE = re.compile(r"\b(?:5|five)[ -]?(?:hours?|hrs?|h)\b")
_LIMIT = r"(?:rate[ -]?limits?|usage(?: limits?)?|quotas?|limits?)"
_TARGET = re.compile(
    rf"\b(?:global|codex|{_LIMIT})\s+(?:(?:codex|global|{_LIMIT}|will|be|have|been|are|were)\s+){{0,5}}reset(?:s|ting)?\b|"
    rf"\breset(?:s|ting)?\s+(?:(?:the|our|all|your|everyone's|codex|global)\s+)*(?:{_LIMIT}|codex)\b|"
    r"\breset(?:s|ting)?\s+(?:for everyone|globally|again|by eod|"
    r"(?:(?:will|is|are|just|now|already)\s+)*(?:land(?:s|ed|ing)?|drop(?:s|ped|ping)?|hit(?:s|ting)?|"
    r"roll(?:s|ed|ing)?\s+out|go(?:es|ing)?\s+live|com(?:es|ing)|happen(?:s|ing)?|scheduled|rescheduled|live)|"
    r"(?:tomorrow|today|tonight|soon|in\s+\d|at\s+\d|by\s+\d))\b"
)
_CANCEL = re.compile(
    r"\b(?:cancel(?:l?ed|l?ing)?|called off|postponed|scrapped|"
    r"(?:no|not|never|won't|isn't|aren't|don't|didn't|can't|cannot)(?: \w+){0,5} reset(?:s|ting)?|"
    r"resets?(?: \w+){0,4} (?:won't|isn't|will not|not happening|is not|no longer))\b"
)
_DONE = re.compile(
    r"\b(?:(?:have|has|just|already|we've|been|did)\s+(?:just |now |already )?reset|"
    r"completed|done|live now|is live|rolled out|right now|is out|happened|yesterday|landed|dropped|"
    r"reset (?:is )?(?:complete|live|now)|(?:limits|quotas) (?:are|were) reset|"
    r"enjoy (?:the |your )?reset|resetting\b.{0,40}\bnow)\b"
)
_FUTURE = re.compile(
    r"\b(?:will|we'll|going to|scheduled|rescheduled|moving|moved|planning to|resetting|coming|upcoming|"
    r"landing|dropping|hitting|rolling out|going live|"
    r"we're doing|we are doing|soon|later|tonight|tomorrow|eod)\b"
)
_FUTURE_PASSIVE = re.compile(r"\b(?:will|going to) be (?:completed|done|live)\b")
_BUTTON = re.compile(r"\breset buttons?\b", re.I)
_NON_QUOTA = (r"(?:factory|hardware|router|device|phone|pc|laptop|console|controller|ui|app|settings|password|"
              r"cache|session|git|branch|repo|workspace|game|dev|browser|modal|dialog|form|software)")
_NON_QUOTA_BUTTON = re.compile(
    rf"\b{_NON_QUOTA}(?:'s)?[ -]reset buttons?\b|"
    rf"\breset buttons? (?:on|in|for|of) (?:(?:a|the|my|your|our|this|that) )?{_NON_QUOTA}\b|"
    rf"(?:^|[\s,(])(?:in|on|inside|within) (?:(?:a|the|my|your|our|this|that) )?{_NON_QUOTA}\b|"
    r"\b(?:add(?:ed|ing)?|ship(?:ped|ping)?|build(?:ing)?|built|created?|design(?:ed)?|put(?:ting)?|"
    r"included?|fix(?:ed)?|removed?) (?:a|the|an) reset buttons?\b"
)
_BUTTON_PREP = re.compile(
    r"\b(?:generating|making|polishing|warming|dusting|hovering|eyeing|testing|prepping|preparing|reaching|"
    r"finger on|ready to|tempted to|thinking about|about to|itch(?:ing|y)? to|glowing|calling|tuning|upgrading|"
    r"sound\b.*\bfor)\b"
)
_PRESSED = r"(?:pressed|hit|pushed|slammed|clicked|triggered|smashed)"
_BUTTON_DONE = re.compile(
    rf"\b(?:i|we)(?:'ve| have)? (?:just |already )?{_PRESSED} (?:my|the) reset buttons?\b|"
    rf"\breset buttons? (?:was |were |has been |have been |is |are )?(?:just |already )?{_PRESSED}\b"
)
_BUTTON_INTENT = re.compile(
    r"\b(?:(?:will|we'll|i'll|going to|gonna) (?:press|hit|push|slam|trigger|click|smash)|"
    r"pressing|hitting|pushing|slamming|triggering|clicking|smashing) (?:my|the) reset buttons?\b"
)
_BACK_TO_FULL = re.compile(
    r"(?:^|[.!?;]\s+)(?:(?:Tibo )?@thsottiaux )?"
    r"(?:(?:we['’]re|we are|everyone['’]s|everyone is|all users are|codex is|you['’]re|you are)\s+|"
    r"(?:(?:all|your|our|everyone['’]s|codex|weekly|usage|rate)\s+){0,3}"
    r"(?:rate[ -]?limits?|usage(?: limits?)?|quotas?|limits?)(?:\s+(?:are|is))?\s+)?"
    r"back to 100%"
    r"(?=$|[.!?;,)]|\s+(?:for\s+(?:everyone|all|codex|plus|pro|users?)|again|now|on\s+codex|limits?|quotas?|usage)\b)",
    re.I,
)
_TEASE_TTL_SEC = 48 * 3600
_DEADLINE_PHRASE = re.compile(r"\bby\b", re.I)
_OFFICIAL_EARLY_ROLLOUT_SEC = 6 * 3600
_OFFICIAL_POST_ROLLOUT_SEC = 12 * 3600
_UNCONFIRMED_ROLLOUT_SEC = 36 * 3600


def extract_reset_event(post: dict[str, Any]) -> dict[str, Any]:
    """Extract the announcement separately from feed provenance and recency checks."""
    raw = _clean_text(str(post.get("text") or ""))
    clauses = re.split(
        r"(?<=[!?;])\s+|(?<![ap]\.m)\.\s+|"
        r"(?:,\s+|\s+and\s+)(?=(?:and )?(?:with |share )?(?:more )?(?:details|updates)\b)",
        raw, flags=re.I,
    )
    # Keep button chatter (especially "right now") out of announcement timing.
    announcements, buttons = [], []
    for clause in clauses:
        if not _RESET.search(clause.lower()):
            continue
        if _BUTTON.search(clause):
            subclauses = re.split(r"(?:,\s*(?:and|but|while|so)\s+|,\s+|\s+(?:and|but|while)\s+)", clause, flags=re.I)
            if len(subclauses) > 1 and any(_RESET.search(sub.lower()) and not _BUTTON.search(sub) for sub in subclauses):
                non_button = [sub for sub in subclauses if not _BUTTON.search(sub)]
                button_parts = [sub for sub in subclauses if _BUTTON.search(sub)]
                if non_button:
                    announcements.append(", ".join(non_button))
                buttons.extend(button_parts)
                continue
            buttons.append(clause)
        else:
            announcements.append(clause)
    event = _extract_reset_clause(" ".join(announcements), post)
    if event["scope"] in {"weekly", "global"} and event["kind"] in {"scheduled", "completed", "cancelled"}:
        return event
    for clause in buttons:
        button = _extract_reset_clause(clause, post)
        if button["kind"] in {"scheduled", "completed"}:
            return button
        if button["kind"] != "irrelevant" and event["kind"] != "tease":
            event = button
    return event


def _extract_reset_clause(raw: str, post: dict[str, Any]) -> dict[str, Any]:
    text = raw.lower().replace("’", "'").replace("‑", "-")
    reset = _RESET.search(text)
    event = dict(kind="irrelevant", scope="unknown", evidence=[], scheduled_at=None,
                 scheduled_iso=None, time_precision="unknown", source_timezone=None, time_phrase=None)
    if not reset or re.search(
        r"\b(?:passwords?|settings?|git|context|cache|sessions?|factory|devices?|branch(?:es)?|repos?|workspaces?)\s+reset\b|"
        r"\breset(?:ting)? (?:your |the )?(?:passwords?|settings?|context|cache|sessions?|devices?|branch(?:es)?|repos?|workspaces?)\b", text
    ):
        return event

    weekly = _WEEKLY.search(text)
    excluded_weekly = re.search(
        r"\b(?:not|excluding|except|without|but not)\s+(?:the |your |our )?(?:weekly|7[- ]?days?)\b|"
        r"\bweekly(?: limits?| quotas?)? (?:won't|will not|"
        r"(?:are |is |will be |remain )?(?:unaffected|unchanged|not affected|excluded))\b", text,
    )
    if excluded_weekly:
        weekly = None
    # Relative delays are independent of the quota window.
    scope_text = re.sub(r"\bin\s+(?:" + _APPROX + r")?\d+\s*(?:hours?|hrs?|h)\b", "", text)
    five = _FIVE.search(scope_text)
    excluded = excluded_weekly or re.search(
        r"\b(?:daily|hourly|monthly|yearly|24[- ]?(?:hours?|h)|1[- ]?(?:day|d))\b", scope_text
    )
    target = _TARGET.search(text)
    button = _BUTTON.search(text)
    if button:
        if (five or excluded or _NON_QUOTA_BUTTON.search(text)
                or re.search(r"\b(?:no|not|never|cannot|\w+n't)\b", text)):
            return event
    elif weekly:
        event["scope"] = "weekly"
    elif five:
        event["scope"] = "five_hour"
    elif excluded:
        return event
    elif target or _CANCEL.search(text) or re.search(r"\bwe(?:'ll| will)? reset\b", text):
        event["scope"] = "global"

    if re.search(r"\b(?:banked|banking|bank a|reset credits?|reset cards?|redeem)\b", text):
        event["kind"] = "banked_credit"
    elif "?" in text or re.search(r"\b(?:if|unless|either|might|maybe|could|would|should|considering)\b", text):
        event["kind"] = "conditional"
    elif button:
        prep = _BUTTON_PREP.search(text)
        if prep or re.search(r"\bmy reset buttons?\b", text):
            event["kind"] = "tease"
        intent = bool(_BUTTON_INTENT.search(text))
        if not prep and (intent or _BUTTON_DONE.search(text)):
            published = _parse_timestamp(post.get("published_at"))
            timing = _schedule_time(raw, published, future=intent)
            if intent:
                if timing["time_phrase"] or re.search(r"\b(?:soon|later)\b", text):
                    event.update(timing, kind="scheduled")
            elif not (_FUTURE.search(text) or re.search(r"\b(?:i'll|gonna|next)\b|\bin (?:" + _APPROX + r")?\d", text)
                      or (timing["scheduled_at"] or 0) > (published or 0)):
                event["kind"] = "completed"
        if event["kind"] != "irrelevant":
            event.update(scope="global", evidence=[button[0]])
        return event
    elif _CANCEL.search(text):
        event["kind"] = "cancelled"
    elif event["scope"] != "unknown":
        published = _parse_timestamp(post.get("published_at"))
        future = bool(_FUTURE.search(text))
        timing = _schedule_time(raw, published, future=future)
        past_clock = (not future and published is not None and timing["scheduled_at"] is not None
                      and timing["scheduled_at"] <= published)
        if past_clock or (_DONE.search(text) and not _FUTURE_PASSIVE.search(text)):
            event["kind"] = "completed"
        elif future or timing["time_phrase"]:
            event.update(timing, kind="scheduled")
        elif re.search(r"\b(?:we|limits|quotas) reset\b", text):
            event["kind"] = "completed"
    if event["kind"] != "irrelevant":
        event["evidence"] = list(dict.fromkeys(m[0] for m in (reset, weekly or five, target) if m))
    return event


def classify_reset_post(text: str) -> list[str]:
    """Compatibility API for confirmed weekly/global reset announcements."""
    event = extract_reset_event({"text": text})
    if event["scope"] in {"weekly", "global"} and event["kind"] in {"scheduled", "completed"}:
        return event["evidence"]
    return []


_STATUS_AUTHOR = re.compile(r"/([A-Za-z0-9_]+)/status/\d+", re.I)
_STATUS_HOSTS = {"x.com", "www.x.com", "twitter.com", "www.twitter.com", "nitter.net", "nitter.poast.org", "xcancel.com"}
_MIRROR_STATUS_LINK = re.compile(rf"https://(?:www\.)?(?:x|twitter)\.com/{TIBO_HANDLE}/status/([0-9]+)")
_AUTHOR_PREFIX = re.compile(r"^(?:RT|Retweeted|Reposted)\s+(?:by\s+)?@(\w{1,15})\b", re.I)
_TIMELINE_HEADER = re.compile(
    r"^[\w .'-]{1,40}\s+@(\w{1,15})\b(?=\s*(?:$|·|\d+[smhd]\b|[A-Z][a-z]{2}\s+\d))", re.I,
)


def _snowflake_timestamp(pid: str) -> int | None:
    if re.fullmatch(r"\d{1,20}", pid) and (1 << 41) < int(pid) < (1 << 64):
        return ((int(pid) >> 22) + 1288834974657) // 1000
    return None


def _author_name(author: Any) -> str:
    if isinstance(author, dict):
        author = author.get("screen_name") or author.get("username") or author.get("handle") or author.get("name")
    value = str(author or "").strip()
    handle = re.search(r"@(\w{1,15})\b", value)
    if handle:
        return handle[1]
    return value if re.fullmatch(r"\w{1,15}", value) and value.lower() != "tibo" else ""


def _normalize_post(
    *,
    post_id: str,
    text: str,
    url: str | None = None,
    published_at: int | None = None,
    authors: tuple[Any, ...] = (),
) -> dict[str, Any] | None:
    cleaned = _clean_text(text)
    url = str(url or "").strip()
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    status = _STATUS_ID_RE.search(parts.path)
    pid = status[1] if status else str(post_id or "").strip()
    if not pid or not cleaned:
        return None
    trusted = parts.scheme in {"http", "https"} and parts.hostname in _STATUS_HOSTS
    path = _STATUS_AUTHOR.match(parts.path) if trusted else None
    prefix = _AUTHOR_PREFIX.match(cleaned)
    handles = [_author_name(author) for author in authors]
    if path:
        handles.append(path[1])
    # Text attribution can contradict a permalink, but cannot authenticate Tibo.
    if prefix and prefix[1].lower() != TIBO_HANDLE:
        handles.append(prefix[1])
    # Any conflicting author evidence wins over a profile timeline or cached canonical URL.
    other = next((h for h in handles if h and h.lower() != TIBO_HANDLE), None)
    handle = other or (TIBO_HANDLE if any(handles) else None)
    if path:
        url = f"https://x.com/{path[1]}/status/{pid}"
    elif not url and handle:
        url = f"https://x.com/{handle}/status/{pid}"
    if published_at is None:
        published_at = _snowflake_timestamp(pid)
    return {
        "id": pid,
        "url": url,
        "text": cleaned,
        "author_handle": handle,
        "author_verified": handle == TIBO_HANDLE,
        "published_at": published_at,
        "published_iso": _iso(published_at),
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
    if not isinstance(data, dict):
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
        if isinstance(tweet.get("retweeted_status"), dict):
            tweet = tweet["retweeted_status"]
        pid = tweet.get("id_str") or tweet.get("id") or ""
        text = tweet.get("full_text") or tweet.get("text") or ""
        created = _parse_timestamp(tweet.get("created_at"))
        permalink = tweet.get("permalink")
        url = f"https://x.com{permalink}" if isinstance(permalink, str) and permalink.startswith("/") else permalink
        post = _normalize_post(post_id=str(pid), text=str(text), url=url, published_at=created,
                               authors=(tweet.get("user"), tweet.get("screen_name"), tweet.get("author_handle")))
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
        author = ""
        pub = None
        for child in elem:
            ctag = _local(child.tag)
            ctext = (child.text or "").strip()
            if ctag == "title" and not title:
                title = ctext
            elif ctag in {"description", "summary", "content", "encoded"} and not desc:
                desc = ctext
            elif ctag in {"creator", "author"}:
                author = next((el.text for el in child if _local(el.tag) == "name"), ctext)
            elif ctag == "link":
                href = child.attrib.get("href")
                link = (href or ctext or link).strip()
            elif ctag in {"guid", "id"} and not guid:
                guid = ctext
            elif ctag in {"pubdate", "published", "updated"} and pub is None:
                pub = _parse_timestamp(ctext)
        text = desc if len(_clean_text(desc)) >= len(_clean_text(title)) else title
        if not _STATUS_ID_RE.search(link) and _STATUS_ID_RE.search(guid):
            link = guid
        prefix = _AUTHOR_PREFIX.match(_clean_text(title))
        conflict = prefix[1] if prefix and prefix[1].lower() != TIBO_HANDLE else None
        post = _normalize_post(post_id=guid, text=text, url=link, published_at=pub,
                               authors=(author, conflict))
        if post:
            posts.append(post)
    return posts


def parse_bluesky_feed(data: dict[str, Any]) -> list[dict[str, Any]]:
    posts = []
    for item in data["feed"]:
        if not isinstance(item, dict) or item.get("reason"):
            continue
        raw = item.get("post")
        if not isinstance(raw, dict) or not isinstance(raw.get("author"), dict):
            continue
        did = raw["author"].get("did")
        if not isinstance(did, str) or did not in TIBO_BLUESKY_MIRROR_DIDS:
            continue
        uri = raw.get("uri")
        prefix = f"at://{did}/app.bsky.feed.post/"
        if not isinstance(uri, str) or not uri.startswith(prefix):
            continue
        rkey = uri[len(prefix):]
        record = raw.get("record")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", rkey) or not isinstance(record, dict):
            continue
        created = _parse_timestamp(record.get("createdAt"))
        if not created or not isinstance(record.get("text"), str):
            continue

        tag, handle = TIBO_BLUESKY_MIRROR_DIDS[did]
        pid = f"bsky:{tag}:{rkey}"
        url = f"https://bsky.app/profile/{handle}/post/{rkey}"
        published = created
        links = []
        facets = record.get("facets")
        if isinstance(facets, list):
            for facet in facets:
                if isinstance(facet, dict) and isinstance(facet.get("features"), list):
                    links.extend(f.get("uri") for f in facet["features"] if isinstance(f, dict))
        embed = record.get("embed")
        if isinstance(embed, dict) and isinstance(embed.get("external"), dict):
            links.append(embed["external"].get("uri"))
        for link in links:
            match = _MIRROR_STATUS_LINK.fullmatch(link) if isinstance(link, str) else None
            if match:
                ts = _snowflake_timestamp(match[1])
                if ts is not None and abs(ts - created) <= 120:
                    pid, published = match[1], ts
                    url = f"{TIBO_PROFILE_URL}/status/{pid}"
                    break
        post = _normalize_post(post_id=pid, text=record["text"], url=url, published_at=published,
                               authors=(TIBO_HANDLE,))
        if post:
            post["source_provenance"] = "bluesky_mirror"
            posts.append(post)
    return posts


def parse_fxembed_feed(data: dict[str, Any]) -> list[dict[str, Any]]:
    if data.get("code") != 200 or data.get("stale") is True or data.get("errors") is not None:
        return []
    posts = []
    for raw in data["results"]:
        if not isinstance(raw, dict) or raw.get("type") != "status" or raw.get("reposted_by") is not None:
            continue
        pid = str(raw.get("id") or "")
        author = raw.get("author")
        if (not re.fullmatch(r"\d+", pid) or not isinstance(author, dict)
                or str(author.get("id") or "") != TIBO_X_USER_ID
                or str(author.get("screen_name") or "").lower() != TIBO_HANDLE):
            continue
        raw_text = raw.get("raw_text")
        text = raw_text.get("text") if isinstance(raw_text, dict) else None
        if not isinstance(text, str):
            text = raw.get("text")
        if not isinstance(text, str):
            continue
        created = raw.get("created_timestamp")
        published = _parse_timestamp(created if created is not None else raw.get("created_at"))
        post = _normalize_post(post_id=pid, text=text, url=f"{TIBO_PROFILE_URL}/status/{pid}", published_at=published)
        if post:
            posts.append(post)
    return posts


def parse_json_feed(body: str) -> list[dict[str, Any]]:
    """Extract posts from AT Protocol, FxEmbed or simple JSON feeds."""
    try:
        data = json.loads(body)
    except ValueError:
        return []
    if isinstance(data, dict):
        if isinstance(data.get("feed"), list):
            return parse_bluesky_feed(data)
        if isinstance(data.get("results"), list):
            return parse_fxembed_feed(data)
        data = data.get("items") or data.get("tweets") or data.get("posts")
    return _normalize_rows(data)


def _normalize_rows(rows: Any) -> list[dict[str, Any]]:
    if not isinstance(rows, list):
        return []
    posts: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        pid = row.get("id") or row.get("id_str") or ""
        text = row.get("full_text") or row.get("text") or row.get("content_text") or row.get("title") or ""
        url = row.get("url") or row.get("link")
        pub = _parse_timestamp(row.get("published_at") or row.get("date_published") or row.get("created_at"))
        authors = row.get("authors")
        post = _normalize_post(
            post_id=str(pid), text=str(text), url=url, published_at=pub,
            authors=(row.get("author_handle"), row.get("screen_name"), row.get("username"),
                     row.get("user"), row.get("author"), authors[0] if isinstance(authors, list) and authors else None),
        )
        if post and row.get("author_verified") is False:
            post["author_verified"] = False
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
    """Group repeated permalink, timestamp and engagement links by status ID."""
    links = list(re.finditer(
        r"\[([^\]]*)\]\((https?://(?:www\.)?(?:x|twitter)\.com/[^/\s)]+/status/(\d+)[^)]*)\)",
        body or "", re.I,
    ))
    groups: dict[str, dict[str, Any]] = {}
    for idx, link in enumerate(links):
        label, url, pid = link.groups()
        group = groups.setdefault(pid, {"url": url, "parts": [], "published": None, "authors": []})
        path = _STATUS_AUTHOR.search(url)
        if path and path[1].lower() != TIBO_HANDLE:
            group["url"] = url
        prefix = _TIMELINE_HEADER.match(label.strip()) or _AUTHOR_PREFIX.match(label.strip())
        if prefix and prefix[1].lower() != TIBO_HANDLE:
            group["authors"].append(prefix[1])
        if group["published"] is None:
            group["published"] = _parse_timestamp(label) or _snowflake_timestamp(pid) or _parse_relative_age(label)
        end = links[idx + 1].start() if idx + 1 < len(links) else len(body)
        snippet = re.split(r"\r?\n#{1,3}\s+", body[link.end():end], maxsplit=1)[0]
        snippet = re.sub(r"(?m)^[ \t]*>.*", " ", snippet)
        snippet = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", snippet)
        snippet = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", snippet)
        snippet = _clean_text(snippet)
        header = _TIMELINE_HEADER.match(snippet)
        if header and header[1].lower() != TIBO_HANDLE:
            group["authors"].append(header[1])
        if snippet and snippet not in group["parts"]:
            group["parts"].append(snippet)

    posts = []
    for pid, group in groups.items():
        text = " ".join(group["parts"])
        text = re.sub(r"(?:\s+[\d,.]+[KMB]?){2,}[\s*]*$", "", text, flags=re.I)
        post = _normalize_post(post_id=pid, text=text, url=group["url"], published_at=group["published"],
                               authors=tuple(group["authors"]))
        if post:
            posts.append(post)
    return posts


def parse_feed_payload(body: str) -> list[dict[str, Any]]:
    stripped = (body or "").lstrip()
    if not stripped:
        return []
    if stripped.startswith("{") or stripped.startswith("["):
        posts = parse_json_feed(stripped)
        if posts or stripped.startswith("{"):
            return posts
    if "__NEXT_DATA__" in stripped:
        posts = parse_syndication_html(stripped)
        if posts:
            return posts
    rss = parse_rss_or_atom(stripped)
    if rss:
        return rss
    return parse_markdown_timeline(stripped)


def _is_jina_reader_url(url: str) -> bool:
    return urllib.parse.urlsplit(url).netloc.lower() == "r.jina.ai"


def _default_http_get(url: str, timeout_sec: float = 8.0, max_bytes: int = 512 * 1024) -> str:
    is_jina = _is_jina_reader_url(url)
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; AGYCodexHub/2.5; +https://github.com/Dabuguo9jiaru/agy-codex-hub)",
        "Accept": "application/rss+xml, application/xml, application/json, text/html;q=0.9, */*;q=0.8",
    }
    if is_jina:
        # Request raw markdown with links preserved and bypass stale error snapshots on r.jina.ai.
        headers.update({
            "X-Return-Format": "markdown",
            "X-No-Cache": "true",
            "X-Timeout": "15",
        })
    effective_timeout = max(timeout_sec, 20.0) if is_jina else timeout_sec
    attempts = 2 if is_jina else 1
    last_exc: Exception | None = None
    for attempt in range(attempts):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=effective_timeout) as resp:
                raw = resp.read(max_bytes)
                encoding = resp.headers.get_content_charset() or "utf-8"
                return raw.decode(encoding, errors="replace")
        except urllib.error.HTTPError:
            raise
        except (urllib.error.URLError, OSError) as exc:
            last_exc = exc
            if attempt + 1 >= attempts:
                raise
            time.sleep(0.5)
    raise last_exc or OSError("Request failed")


def _cmp_revision(a: list[Any], b: list[Any]) -> int:
    left, right = int(a[0]), int(b[0])
    if left != right:
        return (left > right) - (left < right)
    # Mirror record keys from different repos and X snowflakes have no common within-second ordering.
    x, y = a[1], b[1]
    if x == y:
        return 0
    both_numeric = x.isascii() and x.isdigit() and y.isascii() and y.isdigit()
    same_mirror = ":" in x and ":" in y and x.rsplit(":", 1)[0] == y.rsplit(":", 1)[0]
    if not (both_numeric or same_mirror):
        return 0
    return (x > y) - (x < y)


def _post_fingerprint(post: dict[str, Any]) -> dict[str, Any]:
    text = " ".join(post["text"].casefold().split()).removeprefix(f"tibo @{TIBO_HANDLE} ")
    return {"published_at": int(post["published_at"]), "hash": sha256(text.encode()).hexdigest()[:16]}


def _is_dismissed(post: dict[str, Any], dismissed_ids: set[str], dismissed_fps: list[dict[str, Any]]) -> bool:
    if post["id"] in dismissed_ids:
        return True
    if not dismissed_fps:
        return False
    fp = _post_fingerprint(post)
    return any(other["hash"] == fp["hash"] and abs(other["published_at"] - fp["published_at"]) <= 120
               for other in dismissed_fps)


_CODEX_INCIDENT = re.compile(r"\b(?:codex|chatgpt\s+work|chatgpt\s+(?:plans?|plus|pro|team|business))\b", re.I)
_LIMIT_INCIDENT = re.compile(r"\b(?:rate[ -]?limits?|usage[ -]?limits?|quotas?)\b", re.I)


def _filter_incidents(active: list[dict[str, Any]], recent: list[dict[str, Any]], *,
                      now: float, last_reset_at: int | None = None) -> dict[str, list[dict[str, Any]]]:
    """Apply the same time and resolution rules at ingestion and on cached reads."""
    seen = set()
    groups = {"active_incidents": [], "recent_incidents": []}
    for key, rows in (("active_incidents", active), ("recent_incidents", recent)):
        for row in rows:
            resolved = row.get("resolved_at")
            unresolved = row["status"] not in {"resolved", "postmortem"} and resolved is None
            if unresolved != (key == "active_incidents") or row["id"] in seen:
                continue
            at = resolved or row["created_at"]
            if row["created_at"] > now + 300 or (resolved is not None and resolved < row["created_at"]):
                continue
            if last_reset_at and at <= last_reset_at:
                continue
            if not unresolved and not 0 <= now - at <= _INCIDENT_RECENT_WINDOW_SEC:
                continue
            seen.add(row["id"])
            groups[key].append(row)
        groups[key].sort(key=lambda row: row.get("resolved_at") or row["created_at"], reverse=True)
        groups[key] = groups[key][:5]
    return groups


def parse_openai_status_incidents(body: str, now: int | float | None = None) -> dict[str, list[dict[str, Any]]]:
    data = json.loads(body)
    if not isinstance(data, dict) or not isinstance(data.get("incidents"), list):
        raise ValueError("Expected an OpenAI Status incidents list")
    now = time.time() if now is None else now
    incidents = []
    for raw in data["incidents"]:
        if not isinstance(raw, dict):
            continue
        inc_id = raw.get("id")
        if not isinstance(inc_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", inc_id):
            continue
        name = raw["name"] if isinstance(raw.get("name"), str) else ""
        parts = [name]
        for key, field in (("components", "name"), ("incident_updates", "body")):
            rows = raw.get(key)
            if isinstance(rows, list):
                parts.extend(row[field] for row in rows if isinstance(row, dict) and isinstance(row.get(field), str))
        text = "\n".join(parts)
        if not (_CODEX_INCIDENT.search(text) or (re.search(r"\bchatgpt\b", text, re.I) and _LIMIT_INCIDENT.search(text))):
            continue
        created = _parse_timestamp(raw.get("created_at"))
        resolved = _parse_timestamp(raw.get("resolved_at"))
        if not created or created > now + 300:
            continue
        if raw.get("resolved_at") is not None and (not resolved or resolved > now + 300 or resolved < created):
            continue
        url = raw.get("shortlink")
        if not isinstance(url, str) or not url.startswith("https://status.openai.com/"):
            url = f"https://status.openai.com/incidents/{inc_id}"
        incidents.append({
            "id": inc_id, "name": name, "status": str(raw.get("status") or "").lower(),
            "impact": str(raw.get("impact") or "none").lower(), "url": url,
            "created_at": created, "created_iso": _iso(created),
            "resolved_at": resolved, "resolved_iso": _iso(resolved),
        })
    return _filter_incidents(incidents, incidents, now=now)


def _build_reset_advisory(*, active_plan: dict[str, Any] | None, unconfirmed_plan: dict[str, Any] | None,
                          tease_signal: dict[str, Any] | None, status_context: dict[str, Any],
                          last_reset_at: int | None, now: float, max_status_age_sec: int) -> dict[str, Any]:
    checked = status_context.get("checked_at")
    fresh = (bool(status_context.get("ok")) and isinstance(checked, (int, float))
             and 0 <= now - checked <= max_status_age_sec)
    active, recent = [], []
    if fresh:
        groups = _filter_incidents(status_context.get("active_incidents", []), status_context.get("recent_incidents", []),
                                   now=now, last_reset_at=last_reset_at)
        active, recent = groups["active_incidents"], groups["recent_incidents"]

    factors = []
    for kind, weight, post in (("active_plan", "confirmed", active_plan), ("unconfirmed_plan", "high", unconfirmed_plan),
                               ("tease_signal", "medium", tease_signal)):
        if post:
            factors.append({"kind": kind, "weight": weight, "title": post.get("text"),
                            "url": post.get("url"), "at": post.get("published_at")})
    latest = None
    major_active = False
    for kind, rows in (("active_incident", active), ("recent_incident", recent)):
        for row in rows:
            if row["impact"] not in {"minor", "major", "critical"}:
                continue
            if latest is None:
                latest = row
            major = kind == "active_incident" and row["impact"] in {"major", "critical"}
            major_active |= major
            factors.append({"kind": kind, "weight": "medium" if major else "low", "title": row["name"],
                            "url": row["url"], "at": row.get("resolved_at") or row["created_at"]})
    if active_plan:
        level = "confirmed"
    elif unconfirmed_plan or (tease_signal and latest):
        level = "high"
    elif tease_signal or major_active:
        level = "medium"
    elif latest:
        level = "low"
    else:
        level = "none"
    return {
        "level": level, "basis": "multi_signal", "status_ok": fresh, "status_checked_at": checked,
        "active_incident_count": len(active), "recent_incident_count": len(recent),
        "latest_incident": latest, "factors": factors,
    }


_CACHE_LOCK = threading.Lock()


@contextmanager
def _locked_cache(path: Path) -> Iterator[None]:
    """Lock a stable sibling across read/merge/replace, including across processes."""
    from .fs_utils import interprocess_lock

    with interprocess_lock(path, thread_lock=_CACHE_LOCK):
        yield


class TiboResetMonitor:
    """Thread-safe SWR monitor for @thsottiaux Codex rate-limit reset posts."""

    def __init__(
        self,
        cache_path: Path,
        *,
        fetcher: Callable[[str, float], str] | None = None,
        ttl_sec: int = DEFAULT_CACHE_TTL_SEC,
        lookback_hours: int | None = None,
        status_fetcher: Callable[[str, float], str] | None = None,
        status_url: str | None = None,
    ) -> None:
        self._cache_path = cache_path
        self._fetcher = fetcher or _default_http_get
        self._status_url = status_url
        self._status_fetcher = status_fetcher
        if status_fetcher is None and fetcher is None:
            self._status_fetcher = lambda url, timeout: _default_http_get(url, timeout_sec=timeout, max_bytes=2 * 1024 * 1024)
        self._ttl_sec = max(60, int(ttl_sec))
        self._lookback_hours = lookback_hours
        try:
            with _locked_cache(self._cache_path):
                self._state = self._load_disk_cache()
        except OSError:
            # Client startup and live quota reads must work with an unwritable cache.
            self._state = self._empty_state()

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

    def _resolve_status_url(self) -> str:
        return self._status_url or os.environ.get("CODEX_OPENAI_STATUS_URL", "").strip() or DEFAULT_OPENAI_STATUS_URL

    @staticmethod
    def _empty_state() -> dict[str, Any]:
        return {
            "schema_version": 2, "checked_at": None, "ok": False, "source": None, "error": None,
            "posts": [], "dismissed_ids": [], "last_known_reset": None, "active_plans": [],
            "unconfirmed_plan": None, "plan_revision": [0, ""], "quota_baselines": {}, "inferred_resets": [],
            "baseline_epochs": {}, "tease_signal": None, "tease_revision": [0, ""],
            "dismissed_fingerprints": [],
            "status_context": {"checked_at": None, "ok": False, "error": None,
                               "active_incidents": [], "recent_incidents": []},
        }

    def _load_disk_cache(self) -> dict[str, Any]:
        state = self._empty_state()
        try:
            data = json.loads(self._cache_path.read_text(encoding="utf-8-sig"))
        except (FileNotFoundError, ValueError):
            return state
        if not isinstance(data, dict):
            return state
        if data.get("schema_version") == 2:
            for key in state:
                if key in data and (state[key] is None or isinstance(data[key], type(state[key]))):
                    state[key] = data[key]
            state["dismissed_fingerprints"] = [
                fp for fp in state["dismissed_fingerprints"] if isinstance(fp, dict)
                and isinstance(fp.get("hash"), str) and isinstance(fp.get("published_at"), int)
            ][-MAX_DISMISSED_IDS:]
            if state["dismissed_ids"]:
                dismissed_set = set(state["dismissed_ids"])
                fps = list(state["dismissed_fingerprints"])
                for post in [*state["active_plans"], state["unconfirmed_plan"], state["tease_signal"], *state["posts"]]:
                    if isinstance(post, dict) and post.get("id") in dismissed_set and post.get("published_at") and isinstance(post.get("text"), str):
                        fp = _post_fingerprint(post)
                        if fp not in fps:
                            fps.append(fp)
                state["dismissed_fingerprints"] = fps[-MAX_DISMISSED_IDS:]
            context = state["status_context"]
            if (type(context.get("checked_at")) not in (int, float, type(None))
                    or not isinstance(context.get("ok"), bool)
                    or not isinstance(context.get("error"), (str, type(None)))
                    or not all(isinstance(context.get(key), list) for key in ("active_incidents", "recent_incidents"))):
                context = state["status_context"] = self._empty_state()["status_context"]
            for key in ("active_incidents", "recent_incidents"):
                context[key] = [
                    row for row in context[key] if isinstance(row, dict)
                    and all(isinstance(row.get(k), str) for k in ("id", "name", "url", "status", "impact"))
                    and type(row.get("created_at")) is int and type(row.get("resolved_at")) in (int, type(None))
                ]
            return state

        # v1 synthesized Tibo URLs, even for unrelated authors. No post is trustworthy.
        state.update(checked_at=_parse_timestamp(data.get("checked_at")), ok=bool(data.get("ok")),
                     source=data.get("source"), error=data.get("error"),
                     dismissed_ids=[str(pid) for pid in data.get("dismissed_ids") or []][-MAX_DISMISSED_IDS:])
        self._save_disk_cache(state)
        return state

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        with _locked_cache(self._cache_path):
            disk = self._load_disk_cache()
            local = self._state
            if local != disk:
                # Disk wins ties. This includes same-second feed refreshes and
                # same-second observations made by another client.
                if (local["checked_at"] or 0) > (disk["checked_at"] or 0):
                    for key in ("posts", "checked_at", "ok", "source", "error"):
                        disk[key] = local[key]
                if (local["status_context"].get("checked_at") or 0) > (disk["status_context"].get("checked_at") or 0):
                    disk["status_context"] = local["status_context"]
                if _cmp_revision(local["plan_revision"], disk["plan_revision"]) > 0:
                    for key in ("active_plans", "unconfirmed_plan", "plan_revision"):
                        disk[key] = local[key]
                if _cmp_revision(local["tease_revision"], disk["tease_revision"]) > 0:
                    disk["tease_signal"] = local["tease_signal"]
                    disk["tease_revision"] = local["tease_revision"]
                if disk["tease_signal"] and _cmp_revision(disk["plan_revision"], disk["tease_revision"]) >= 0:
                    disk["tease_signal"] = None
                    disk["tease_revision"] = disk["plan_revision"]
                last = local["last_known_reset"]
                last_ts = self._official_reset_ts(last)
                disk_ts = self._official_reset_ts(disk["last_known_reset"])
                if last and last_ts > disk_ts:
                    disk["last_known_reset"] = last
                for key in ("dismissed_ids", "dismissed_fingerprints"):
                    older = [value for value in local[key] if value not in disk[key]]
                    disk[key] = (older + disk[key])[-MAX_DISMISSED_IDS:]
                events = {e["id"]: e for e in local["inferred_resets"] + disk["inferred_resets"]}
                disk["inferred_resets"] = list(events.values())
                for aid, baseline in local["quota_baselines"].items():
                    if local["baseline_epochs"].get(aid, 0) != disk["baseline_epochs"].get(aid, 0):
                        continue
                    current = disk["quota_baselines"].get(aid)
                    if not current or baseline["observed_at"] > current["observed_at"]:
                        disk["quota_baselines"][aid] = baseline
            self._state = disk
            try:
                yield
            except Exception:
                # Don't merge a failed write back into the next transaction.
                self._state = local
                raise

    def _save_disk_cache(self, state: dict[str, Any]) -> None:
        from .fs_utils import atomic_write_json

        atomic_write_json(self._cache_path, state, indent=2, ensure_ascii=False, trailing_newline=False)

    def clear_account_baseline(self, account_id: str) -> None:
        with self._transaction():
            self._state["quota_baselines"].pop(account_id, None)
            # Invalidate stale instances even if the ID is reused in the same second.
            epochs = self._state["baseline_epochs"]
            epochs[account_id] = epochs.get(account_id, 0) + 1
            self._save_disk_cache(self._state)

    @staticmethod
    def _official_reset_ts(item: dict[str, Any] | None) -> int:
        if not isinstance(item, dict):
            return 0
        raw = item.get("reset_at") or item.get("published_at")
        return int(raw) if isinstance(raw, (int, float)) and raw > 0 else 0

    @classmethod
    def _is_recent_official_history(cls, item: dict[str, Any] | None, now: float) -> bool:
        ts = cls._official_reset_ts(item)
        return ts > 0 and 0 <= (now - ts) <= OFFICIAL_RESET_HISTORY_MAX_AGE_SEC

    @classmethod
    def _official_reset_covers(cls, state: dict[str, Any], detected_at: int) -> bool:
        """Return True if an observed early quota refill falls inside an announced official reset wave."""
        if detected_at <= 0:
            return False

        def _covers_scheduled(plan: dict[str, Any] | None) -> bool:
            if not isinstance(plan, dict) or not plan.get("author_verified"):
                return False
            pub = int(plan.get("published_at") or 0)
            sched = int(plan.get("scheduled_at") or 0)
            if pub <= 0 or sched <= 0:
                return False
            if _DEADLINE_PHRASE.search(str(plan.get("time_phrase") or "")):
                return pub < detected_at <= sched + _OFFICIAL_POST_ROLLOUT_SEC
            earliest = max(pub + 60, sched - _OFFICIAL_EARLY_ROLLOUT_SEC)
            return earliest <= detected_at <= sched + _OFFICIAL_POST_ROLLOUT_SEC

        for plan in state.get("active_plans") or ():
            if _covers_scheduled(plan):
                return True

        pending = state.get("unconfirmed_plan")
        if isinstance(pending, dict) and pending.get("author_verified"):
            pub = int(pending.get("published_at") or 0)
            if pub > 0 and pub + 60 <= detected_at <= pub + _UNCONFIRMED_ROLLOUT_SEC:
                return True

        last = state.get("last_known_reset")
        if isinstance(last, dict) and last.get("author_verified"):
            if _covers_scheduled(last):
                return True
            reset_at = cls._official_reset_ts(last)
            if reset_at > 0 and (reset_at - _OFFICIAL_EARLY_ROLLOUT_SEC) <= detected_at <= (reset_at + _OFFICIAL_POST_ROLLOUT_SEC):
                return True

        return False

    @classmethod
    def _record_posts(cls, state: dict[str, Any], posts: list[dict[str, Any]], now: int) -> None:
        state["posts"] = posts
        ordered = sorted(posts, key=lambda p: int(p.get("published_at") or 0))
        batch_tease = state["tease_signal"]
        for post in ordered:
            published = post["published_at"]
            if not post["author_verified"] or not published or published > now:
                continue
            event = extract_reset_event(post)
            if event["kind"] == "irrelevant" and _BACK_TO_FULL.search(str(post.get("text") or "")):
                # Tibo frequently confirms an announced global rollout with a terse "Back to 100%." follow-up.
                last = state.get("last_known_reset")
                pending = state.get("unconfirmed_plan")
                tease = batch_tease
                follows_plan = (
                    any(
                        (p.get("published_at") or 0) < published <= (p.get("scheduled_at") or 0) + _OFFICIAL_POST_ROLLOUT_SEC
                        for p in state["active_plans"]
                    )
                    or (
                        isinstance(pending, dict)
                        and (pending.get("published_at") or 0) < published <= (pending.get("published_at") or 0) + 48 * 3600
                    )
                    or (
                        tease and tease.get("author_verified")
                        and (tease.get("published_at") or 0) < published <= (tease.get("published_at") or 0) + _TEASE_TTL_SEC
                    )
                    or (
                        isinstance(last, dict)
                        and bool(last.get("scheduled_at"))
                        and (last.get("published_at") or 0) < published <= (last.get("scheduled_at") or 0) + _OFFICIAL_POST_ROLLOUT_SEC
                    )
                )
                if follows_plan:
                    event = {**event, "kind": "completed", "scope": "global", "evidence": ["back to 100%"]}
            if event["scope"] not in {"weekly", "global"} or now - published > OFFICIAL_RESET_HISTORY_MAX_AGE_SEC:
                continue
            item = {**post, **event, "matched_keywords": event["evidence"]}
            revision = [published, post["id"].zfill(20)]
            plan_order = _cmp_revision(revision, state["plan_revision"])
            batch_rev = [batch_tease["published_at"], batch_tease["id"].zfill(20)] if batch_tease else [0, ""]
            if event["kind"] == "tease":
                if plan_order <= 0:
                    continue
                if _cmp_revision(revision, batch_rev) >= 0:
                    batch_tease = item
                if _cmp_revision(revision, state["tease_revision"]) > 0:
                    state["tease_signal"] = item
                    state["tease_revision"] = revision
                continue
            if event["kind"] == "completed":
                completed = {**item, "reset_at": published, "reset_iso": _iso(published)}
                prev_last = state["last_known_reset"]
                supersedes_promoted_deadline = (
                    isinstance(prev_last, dict)
                    and bool(prev_last.get("scheduled_at"))
                    and published > int(prev_last.get("published_at") or 0)
                    and published <= int(prev_last.get("scheduled_at") or 0) + _OFFICIAL_POST_ROLLOUT_SEC
                )
                if published > cls._official_reset_ts(prev_last) or supersedes_promoted_deadline:
                    state["last_known_reset"] = completed
            if event["kind"] in {"scheduled", "cancelled", "completed"}:
                # Keep revisions after cancellation/expiry so stale mirrors cannot resurrect signals.
                mixed_tie = plan_order == 0 and revision != state["plan_revision"]
                already_resolved = (
                    plan_order == 0
                    and not state["active_plans"]
                    and state["unconfirmed_plan"] is None
                    and state["plan_revision"] != [0, ""]
                )
                if plan_order < 0 or (event["kind"] == "scheduled" and (mixed_tie or already_resolved)):
                    continue
                cur_plan_id = str(state["plan_revision"][1])
                rev_id = str(revision[1])
                keep_canonical_plan_rev = (
                    mixed_tie
                    and cur_plan_id.isascii() and cur_plan_id.isdigit()
                    and not (rev_id.isascii() and rev_id.isdigit())
                )
                effective_plan_rev = state["plan_revision"] if keep_canonical_plan_rev else revision
                if _cmp_revision(effective_plan_rev, state["tease_revision"]) >= 0:
                    state["tease_signal"] = None
                    state["tease_revision"] = effective_plan_rev
                if _cmp_revision(effective_plan_rev, batch_rev) >= 0:
                    batch_tease = None
                state["plan_revision"] = effective_plan_rev
                state["active_plans"] = []
                state["unconfirmed_plan"] = None
                if event["kind"] == "scheduled":
                    if event["time_precision"] == "unknown":
                        state["unconfirmed_plan"] = item
                    elif event["scheduled_at"] > now:
                        state["active_plans"] = [item]
        if state["inferred_resets"]:
            state["inferred_resets"] = [
                e for e in state["inferred_resets"]
                if not cls._official_reset_covers(state, int(e.get("detected_at") or 0))
            ]

    def _prune_plans(self, now: int) -> bool:
        changed = False
        kept: list[dict[str, Any]] = []
        for plan in self._state["active_plans"]:
            sched = plan.get("scheduled_at") or 0
            if sched > now:
                kept.append(plan)
                continue
            changed = True
            if (
                plan.get("author_verified")
                and plan.get("kind") == "scheduled"
                and plan.get("time_precision") in {"exact", "approximate"}
                and sched > 0
                and 0 <= (now - sched) <= OFFICIAL_RESET_HISTORY_MAX_AGE_SEC
                and sched > self._official_reset_ts(self._state.get("last_known_reset"))
            ):
                self._state["last_known_reset"] = {
                    **plan,
                    "kind": "completed",
                    "reset_at": int(sched),
                    "reset_iso": _iso(int(sched)),
                }
        self._state["active_plans"] = kept
        tease = self._state["tease_signal"]
        if tease and now - tease["published_at"] > _TEASE_TTL_SEC:
            self._state["tease_signal"] = None
            changed = True
        last = self._state.get("last_known_reset")
        if last is not None and not self._is_recent_official_history(last, now):
            self._state["last_known_reset"] = None
            changed = True
        inferred_before = self._state.get("inferred_resets") or []
        inferred_kept = [
            e for e in inferred_before
            if not self._official_reset_covers(self._state, int(e.get("detected_at") or 0))
        ]
        if len(inferred_kept) != len(inferred_before):
            self._state["inferred_resets"] = inferred_kept
            changed = True
        return changed

    def observe_quota(
        self, *, account_id: str, account_label: str | None = None,
        account_fingerprint: str | None = None,
        secondary: dict[str, Any] | None = None, reset_credits_available: int | None = None,
        observed_at: int | None = None, was_manual_reset_credit: bool = False,
    ) -> dict[str, Any] | None:
        """Compare consecutive live weekly snapshots from a single account."""
        if not account_id or not isinstance(secondary, dict):
            return None
        minutes = secondary.get("window_minutes")
        if isinstance(minutes, (int, float)) and 0 < minutes < 4 * 24 * 60:
            return None
        remaining = secondary.get("remaining_percent")
        if type(remaining) not in (float, int) or not 0 <= remaining <= 100:
            return None
        now = int(time.time() if observed_at is None else observed_at)
        resets_at = _parse_timestamp(secondary.get("resets_at"))
        with self._transaction():
            baselines = self._state["quota_baselines"]
            prev = baselines.get(account_id, {})
            if prev.get("observed_at", 0) > now:
                return None
            baselines[account_id] = {
                "account_fingerprint": account_fingerprint,
                "remaining_percent": remaining, "resets_at": resets_at,
                "reset_credits_available": reset_credits_available, "observed_at": now,
            }
            prev_rem = prev.get("remaining_percent")
            due = prev.get("resets_at")
            credits = prev.get("reset_credits_available")
            redeemed = credits is not None and reset_credits_available is not None and reset_credits_available < credits
            history = self._state["inferred_resets"]
            event = None
            same_account = prev.get("account_fingerprint") == account_fingerprint
            early_before_due = due is not None and due - now >= 3600
            cycle_shifted = resets_at is not None and due is not None and resets_at - due >= 3600
            delta = (remaining - prev_rem) if prev_rem is not None else None
            cycle_shifted_refill = (
                cycle_shifted and prev_rem is not None and prev_rem <= 98 and delta is not None and delta >= 2
            )
            in_place_refill = (
                prev_rem is not None and prev_rem <= 98 and delta is not None
                and ((remaining >= 99 and delta >= 2) or (remaining >= 95 and delta >= 10))
            )
            if (
                same_account
                and early_before_due
                and (cycle_shifted_refill or in_place_refill)
                and not was_manual_reset_credit and not redeemed
                and not self._official_reset_covers(self._state, now)
                and not any(
                    item["account_id"] == account_id and (
                        now - item["detected_at"] < 3600 or item["prev_weekly_resets_at"] == due
                    ) for item in history
                )
            ):
                pid = f"inferred:{account_id}:{now}"
                event = {
                    "id": pid, "kind": "inferred_from_quota",
                    "account_id": account_id, "account_label": account_label or account_id,
                    "detected_at": now, "detected_iso": _iso(now),
                    "prev_weekly_remaining_percent": prev_rem, "curr_weekly_remaining_percent": remaining,
                    "prev_weekly_resets_at": due, "curr_weekly_resets_at": resets_at,
                    "hours_before_normal_reset": round((due - now) / 3600.0, 1),
                    "dismissed": pid in self._state["dismissed_ids"],
                }
                # Retain the latest event plus all waves still eligible for deduplication.
                history = [e for e in history if e["prev_weekly_resets_at"] > now or e["detected_at"] > now - 86400]
                self._state["inferred_resets"] = [*history, event.copy()]
            self._save_disk_cache(self._state)
            return event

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
                    posts = parsed[:25]
                    used_source = url
                    break
                errors.append(f"{url}: no posts parsed")
            except (OSError, urllib.error.URLError, ValueError, RuntimeError) as exc:
                errors.append(f"{url}: {exc}")

        feed_ts = int(time.time())
        status_ts = feed_ts
        context = None
        if self._status_fetcher is not None:
            try:
                body = self._status_fetcher(self._resolve_status_url(), 8.0)
                status_ts = int(time.time())
                incidents = parse_openai_status_incidents(body, now=status_ts)
                context = {"checked_at": status_ts, "ok": True, "error": None, **incidents}
            except Exception as exc:
                status_ts = int(time.time())
                context = {"checked_at": status_ts, "ok": False, "error": str(exc),
                           "active_incidents": [], "recent_incidents": []}
        with self._transaction():
            disk_checked = int(self._state.get("checked_at") or 0)
            commit_now = max(int(time.time()), feed_ts, status_ts, disk_checked)
            self._prune_plans(commit_now)
            if context is not None and status_ts > (self._state["status_context"].get("checked_at") or 0):
                self._state["status_context"] = context
            if feed_ts >= disk_checked:
                if used_source is not None:
                    self._record_posts(self._state, posts, commit_now)
                    self._state.update(checked_at=feed_ts, ok=True, source=used_source, error=None)
                else:
                    self._state.update(checked_at=feed_ts, ok=False,
                                       error="; ".join(errors[:2]) or "Unable to reach @thsottiaux feed sources")
            self._prune_plans(commit_now)
            self._save_disk_cache(self._state)
            return dict(self._state)

    def _build_response(self, state: dict[str, Any], *, enabled: bool) -> dict[str, Any]:
        now = time.time()
        lookback_hours = self._effective_lookback_hours()
        cutoff = now - lookback_hours * 3600
        dismissed = set(state["dismissed_ids"])
        fingerprints = state["dismissed_fingerprints"]
        reset_posts = []
        scanned_recent_count = 0
        for post in state["posts"]:
            pub = post.get("published_at")
            if not pub or pub > now:
                continue
            recent = pub >= cutoff
            scanned_recent_count += int(recent)
            if not post.get("author_verified"):
                continue
            event = extract_reset_event(post)
            if event["kind"] in {"scheduled", "completed"} and event["scope"] in {"weekly", "global"}:
                reset_posts.append({**post, **event, "matched_keywords": event["evidence"],
                                    "is_recent": recent, "dismissed": _is_dismissed(post, dismissed, fingerprints)})
        reset_posts.sort(key=lambda item: item["published_at"], reverse=True)
        recent_posts = [p for p in reset_posts if p["is_recent"]]

        signal_cutoff = now - _TEASE_TTL_SEC
        unconfirmed_cutoff = now - max(lookback_hours * 3600, _TEASE_TTL_SEC)
        active = unconfirmed = tease = None
        signal = state["tease_signal"]
        if signal and signal.get("author_verified") is True and signal_cutoff <= signal["published_at"] <= now:
            tease = {**signal, "dismissed": _is_dismissed(signal, dismissed, fingerprints)}
        pending = state["unconfirmed_plan"]
        if pending and pending.get("author_verified") and unconfirmed_cutoff <= pending["published_at"] <= now:
            unconfirmed = {**pending, "dismissed": _is_dismissed(pending, dismissed, fingerprints)}
        for plan in state["active_plans"]:
            if (plan.get("author_verified") and plan.get("published_at") and plan["kind"] == "scheduled"
                    and plan["scope"] in {"weekly", "global"} and plan["time_precision"] in {"exact", "approximate"}
                    and plan["scheduled_at"] > now):
                active = {**plan, "dismissed": _is_dismissed(plan, dismissed, fingerprints)}
                break

        history = [
            {**e, "dismissed": e["id"] in dismissed}
            for e in state["inferred_resets"]
            if not self._official_reset_covers(state, int(e.get("detected_at") or 0))
        ]
        latest = max(history, key=lambda e: (e["detected_at"], e["id"]), default=None)
        inferred = max(
            (e for e in history if 0 <= now - e["detected_at"] < 86400),
            key=lambda e: (not e["dismissed"], e["detected_at"], e["id"]),
            default=None,
        )
        last_post = state["last_known_reset"]
        if not self._is_recent_official_history(last_post, now):
            last_post = None
        last_official = (
            {
                **last_post,
                "reset_at": self._official_reset_ts(last_post),
                "reset_iso": _iso(self._official_reset_ts(last_post)),
                "dismissed": _is_dismissed(last_post, dismissed, fingerprints),
            }
            if last_post
            else None
        )
        last_reset_at = last_official["reset_at"] if last_official else None
        last_source = "official_post" if last_official else None
        if latest and latest["detected_at"] > (last_reset_at or 0):
            last_reset_at = latest["detected_at"]
            last_source = "inferred_quota"
            last_post = None

        advisory = _build_reset_advisory(
            active_plan=active, unconfirmed_plan=unconfirmed, tease_signal=tease,
            status_context=state["status_context"], last_reset_at=last_reset_at, now=now,
            max_status_age_sec=_STATUS_FRESH_MAX_AGE_SEC,
        )
        if not enabled:
            status = "disabled"
        elif active:
            status = "scheduled"
        elif inferred:
            status = "inferred_reset"
        elif unconfirmed:
            status = "unconfirmed"
        elif tease:
            status = "teased"
        else:
            status = "quiet" if state["ok"] else "offline"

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
            "has_alert": bool(enabled and ((active and not active["dismissed"])
                                           or (inferred and not inferred["dismissed"]))),
            "has_recent_reset": bool(recent_posts),
            "tibo_says": status,
            "plan_status": status,
            "active_plan": active,
            "unconfirmed_plan": unconfirmed,
            "tease_signal": tease,
            "inferred_reset": inferred,
            "last_inferred_reset": latest,
            "last_official_reset": last_official,
            "latest_reset_post": reset_posts[0] if reset_posts else None,
            "recent_reset_posts": recent_posts[:5],
            "last_reset_at": last_reset_at,
            "last_reset_iso": _iso(last_reset_at),
            "last_reset_source": last_source,
            "last_reset_text": last_post["text"] if last_post else None,
            "last_reset_url": last_post["url"] if last_post else None,
            "avg_interval_days": None,
            "predicted_next_reset_at": None,
            "predicted_next_reset_iso": None,
            "reset_advisory": advisory,
            "prediction_basis": "disabled",
            "prediction_overdue": False,
            "reset_explanation_zh": RESET_EXPLANATION_ZH,
            "reset_explanation_en": RESET_EXPLANATION_EN,
            "error": state.get("error"),
        }

    def get_status(self, *, enabled: bool = True, force: bool = False) -> dict[str, Any]:
        with self._transaction():
            if self._prune_plans(int(time.time())):
                self._save_disk_cache(self._state)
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
        pre_candidates = [
            *self._state.get("active_plans", []),
            self._state.get("unconfirmed_plan"),
            self._state.get("tease_signal"),
            *self._state.get("posts", []),
        ]
        with self._transaction():
            dismissed = list(self._state.get("dismissed_ids") or [])
            if pid not in dismissed:
                dismissed.append(pid)
                dismissed = dismissed[-MAX_DISMISSED_IDS:]
            self._state["dismissed_ids"] = dismissed
            candidates = [*self._state["active_plans"], self._state["unconfirmed_plan"],
                          self._state["tease_signal"], *self._state["posts"], *pre_candidates]
            for post in candidates:
                if isinstance(post, dict) and post.get("id") == pid and post.get("published_at") and isinstance(post.get("text"), str):
                    fp = _post_fingerprint(post)
                    fps = self._state["dismissed_fingerprints"]
                    if fp not in fps:
                        self._state["dismissed_fingerprints"] = [*fps, fp][-MAX_DISMISSED_IDS:]
                    break
            snapshot = dict(self._state)
            self._save_disk_cache(snapshot)
        return self._build_response(snapshot, enabled=enabled)
