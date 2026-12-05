"""Smart parser that auto-detects Tencent Meeting, Zoom, or Google Meet from URL/code."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

GOOGLE_MEET_RE = re.compile(
    r"(?:https?://)?meet\.google\.com/([a-z]{3}-[a-z]{4}-[a-z]{3}|[a-zA-Z0-9_-]+)",
    re.IGNORECASE,
)
ZOOM_URL_RE = re.compile(
    r"(?:https?://)?(?:[a-z0-9-]+\.)?zoom\.(?:us|com\.cn)/(?:j|wc/join|s)/(\d{9,13})",
    re.IGNORECASE,
)
ZOOM_SCHEME_RE = re.compile(r"zoommtg://[^\s]+", re.IGNORECASE)
WEMEET_URL_RE = re.compile(
    r"(?:https?://)?meeting\.tencent\.com/(?:dm|p|s)/([a-zA-Z0-9_-]+)",
    re.IGNORECASE,
)
MEET_CODE_ONLY_RE = re.compile(r"^[a-z]{3}-[a-z]{4}-[a-z]{3}$", re.IGNORECASE)


@dataclass
class ParsedMeeting:
    platform: str  # "wemeet" | "zoom" | "google_meet"
    meeting_code: str
    meeting_url: str = ""
    meeting_password: str = ""


def parse_meeting_input(
    raw_input: str,
    *,
    explicit_platform: str = "auto",
    explicit_password: str = "",
) -> ParsedMeeting:
    """Detect platform and extract normalized code, URL, and password from user input."""
    text = (raw_input or "").strip()
    pwd = (explicit_password or "").strip()

    # 1. Google Meet URL or xxx-xxxx-xxx code
    m_gm = GOOGLE_MEET_RE.search(text)
    if m_gm:
        code = m_gm.group(1).lower()
        url = f"https://meet.google.com/{code}"
        return ParsedMeeting(
            platform="google_meet",
            meeting_code=code,
            meeting_url=url,
            meeting_password="",
        )
    if MEET_CODE_ONLY_RE.match(text):
        code = text.lower()
        return ParsedMeeting(
            platform="google_meet",
            meeting_code=code,
            meeting_url=f"https://meet.google.com/{code}",
            meeting_password="",
        )

    # 2. Zoom URL or zoommtg:// scheme
    m_zoom = ZOOM_URL_RE.search(text)
    if m_zoom:
        code = m_zoom.group(1)
        url_str = text if text.startswith(("http://", "https://")) else f"https://{text}"
        parsed = urlparse(url_str)
        qs = parse_qs(parsed.query)
        extracted_pwd = (qs.get("pwd") or [""])[0]
        return ParsedMeeting(
            platform="zoom",
            meeting_code=code,
            meeting_url=url_str,
            meeting_password=pwd or extracted_pwd,
        )

    m_zscheme = ZOOM_SCHEME_RE.search(text)
    if m_zscheme:
        parsed = urlparse(m_zscheme.group(0))
        qs = parse_qs(parsed.query)
        code = (qs.get("confno") or [""])[0]
        extracted_pwd = (qs.get("pwd") or [""])[0]
        return ParsedMeeting(
            platform="zoom",
            meeting_code=code,
            meeting_url=m_zscheme.group(0),
            meeting_password=pwd or extracted_pwd,
        )

    # 3. Tencent Meeting URL
    m_wm = WEMEET_URL_RE.search(text)
    if m_wm:
        url_str = text if text.startswith(("http://", "https://")) else f"https://{text}"
        digits = "".join(c for c in m_wm.group(1) if c.isdigit())
        return ParsedMeeting(
            platform="wemeet",
            meeting_code=digits or m_wm.group(1),
            meeting_url=url_str,
            meeting_password=pwd,
        )

    # 4. Fallback by explicit platform or numeric meeting code
    digits = "".join(c for c in text if c.isdigit())
    platform = explicit_platform if explicit_platform in ("wemeet", "zoom", "google_meet") else "wemeet"
    if platform == "google_meet":
        code = text.strip().lower()
        url = code if code.startswith(("http://", "https://")) else f"https://meet.google.com/{code}"
        return ParsedMeeting(platform="google_meet", meeting_code=code, meeting_url=url)
    if platform == "zoom":
        return ParsedMeeting(
            platform="zoom",
            meeting_code=digits or text,
            meeting_url=f"https://zoom.us/j/{digits}" if digits else text,
            meeting_password=pwd,
        )
    return ParsedMeeting(
        platform="wemeet",
        meeting_code=digits or text,
        meeting_url="",
        meeting_password=pwd,
    )
