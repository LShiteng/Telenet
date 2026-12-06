"""Smart parser that auto-detects Tencent Meeting, Zoom, or Google Meet from URL/code or full invitation."""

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

INVITE_TITLE_RE = re.compile(
    r"(?:会议主题|主题|Topic|Subject)\s*[：:]\s*(.+)", re.IGNORECASE
)
INVITE_PWD_RE = re.compile(
    r"(?:会议密码|入会密码|密码|Passcode|Password)\s*[：:]\s*([A-Za-z0-9]{3,16})",
    re.IGNORECASE,
)
INVITE_TIME_RE = re.compile(
    r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})\s+(\d{1,2}):(\d{2})(?:\s*[-~至到]\s*(\d{1,2}):(\d{2}))?"
)
LABELED_CODE_RE = re.compile(
    r"(?:#腾讯会议|会议号|会议\s*ID|Meeting\s*ID)\s*[：:]\s*([\d\s-]{9,18})",
    re.IGNORECASE,
)
STANDALONE_CODE_RE = re.compile(r"(?<!\d)(\d{3}[\s-]?\d{3}[\s-]?\d{3,5})(?!\d)")


@dataclass
class ParsedMeeting:
    platform: str  # "wemeet" | "zoom" | "google_meet"
    meeting_code: str
    meeting_url: str = ""
    meeting_password: str = ""
    title: str = ""
    start_time: str = ""  # normalized "YYYY-MM-DD HH:MM:SS" if found
    duration_minutes: int = 0


def _extract_invitation_metadata(text: str) -> tuple[str, str, str, int]:
    """Extract (title, password, start_time, duration_minutes) from multi-line invite text."""
    title = ""
    m_title = INVITE_TITLE_RE.search(text)
    if m_title:
        title = m_title.group(1).strip()

    password = ""
    m_pwd = INVITE_PWD_RE.search(text)
    if m_pwd:
        password = m_pwd.group(1).strip()

    start_time = ""
    duration_minutes = 0
    m_time = INVITE_TIME_RE.search(text)
    if m_time:
        y, mo, d = int(m_time.group(1)), int(m_time.group(2)), int(m_time.group(3))
        sh, sm = int(m_time.group(4)), int(m_time.group(5))
        if 1 <= mo <= 12 and 1 <= d <= 31 and 0 <= sh <= 23 and 0 <= sm <= 59:
            start_time = f"{y:04d}-{mo:02d}-{d:02d} {sh:02d}:{sm:02d}:00"
            if m_time.group(6) is not None and m_time.group(7) is not None:
                eh, em = int(m_time.group(6)), int(m_time.group(7))
                diff = (eh * 60 + em) - (sh * 60 + sm)
                if diff <= 0:
                    diff += 24 * 60
                if 0 < diff <= 720:
                    duration_minutes = max(15, diff)

    return title, password, start_time, duration_minutes


def _extract_labeled_digits(text: str) -> str:
    m_lbl = LABELED_CODE_RE.search(text)
    if m_lbl:
        digits = "".join(c for c in m_lbl.group(1) if c.isdigit())
        if 9 <= len(digits) <= 13:
            return digits
    for line in text.splitlines():
        if INVITE_TIME_RE.search(line):
            continue
        m_num = STANDALONE_CODE_RE.search(line)
        if m_num:
            digits = "".join(c for c in m_num.group(1) if c.isdigit())
            if 9 <= len(digits) <= 13:
                return digits
    return ""


def parse_meeting_input(
    raw_input: str,
    *,
    explicit_platform: str = "auto",
    explicit_password: str = "",
) -> ParsedMeeting:
    """Detect platform and extract normalized code, URL, password, and schedule metadata."""
    text = (raw_input or "").strip()
    title, extracted_pwd, start_time, duration_minutes = _extract_invitation_metadata(text)
    pwd = (explicit_password or "").strip() or extracted_pwd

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
            title=title,
            start_time=start_time,
            duration_minutes=duration_minutes,
        )
    if MEET_CODE_ONLY_RE.match(text):
        code = text.lower()
        return ParsedMeeting(
            platform="google_meet",
            meeting_code=code,
            meeting_url=f"https://meet.google.com/{code}",
            meeting_password="",
            title=title,
            start_time=start_time,
            duration_minutes=duration_minutes,
        )

    # 2. Zoom URL or zoommtg:// scheme
    m_zoom = ZOOM_URL_RE.search(text)
    if m_zoom:
        code = m_zoom.group(1)
        m_full = re.search(r"(?:https?://)?(?:[a-z0-9-]+\.)?zoom\.(?:us|com\.cn)/[^\s]+", text, re.I)
        url_raw = m_full.group(0) if m_full else text
        url_str = url_raw if url_raw.startswith(("http://", "https://")) else f"https://{url_raw}"
        parsed = urlparse(url_str)
        qs = parse_qs(parsed.query)
        url_pwd = (qs.get("pwd") or [""])[0]
        return ParsedMeeting(
            platform="zoom",
            meeting_code=code,
            meeting_url=url_str,
            meeting_password=(explicit_password or "").strip() or url_pwd or extracted_pwd,
            title=title,
            start_time=start_time,
            duration_minutes=duration_minutes,
        )

    m_zscheme = ZOOM_SCHEME_RE.search(text)
    if m_zscheme:
        parsed = urlparse(m_zscheme.group(0))
        qs = parse_qs(parsed.query)
        code = (qs.get("confno") or [""])[0]
        url_pwd = (qs.get("pwd") or [""])[0]
        return ParsedMeeting(
            platform="zoom",
            meeting_code=code,
            meeting_url=m_zscheme.group(0),
            meeting_password=(explicit_password or "").strip() or url_pwd or extracted_pwd,
            title=title,
            start_time=start_time,
            duration_minutes=duration_minutes,
        )

    # 3. Tencent Meeting URL
    m_wm = WEMEET_URL_RE.search(text)
    if m_wm:
        url_raw = m_wm.group(0)
        url_str = url_raw if url_raw.startswith(("http://", "https://")) else f"https://{url_raw}"
        labeled_digits = _extract_labeled_digits(text)
        url_digits = "".join(c for c in m_wm.group(1) if c.isdigit())
        return ParsedMeeting(
            platform="wemeet",
            meeting_code=labeled_digits or url_digits or m_wm.group(1),
            meeting_url=url_str,
            meeting_password=pwd,
            title=title,
            start_time=start_time,
            duration_minutes=duration_minutes,
        )

    # 4. Multi-line invitation without URL (e.g., #腾讯会议：588-863-455 or Zoom Meeting ID)
    labeled_digits = _extract_labeled_digits(text)
    text_lower = text.lower()
    if explicit_platform in ("wemeet", "zoom", "google_meet"):
        platform = explicit_platform
    elif "zoom" in text_lower:
        platform = "zoom"
    else:
        platform = "wemeet"

    if platform == "google_meet":
        code = text.strip().lower()
        url = code if code.startswith(("http://", "https://")) else f"https://meet.google.com/{code}"
        return ParsedMeeting(
            platform="google_meet",
            meeting_code=code,
            meeting_url=url,
            title=title,
            start_time=start_time,
            duration_minutes=duration_minutes,
        )

    digits = labeled_digits or "".join(c for c in text if c.isdigit())
    if platform == "zoom":
        return ParsedMeeting(
            platform="zoom",
            meeting_code=digits or text,
            meeting_url=f"https://zoom.us/j/{digits}" if digits else text,
            meeting_password=pwd,
            title=title,
            start_time=start_time,
            duration_minutes=duration_minutes,
        )

    return ParsedMeeting(
        platform="wemeet",
        meeting_code=digits or text,
        meeting_url="",
        meeting_password=pwd,
        title=title,
        start_time=start_time,
        duration_minutes=duration_minutes,
    )
