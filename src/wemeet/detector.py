"""Detect Tencent Meeting (wemeetapp.exe) process, login status, and in-meeting windows."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import logging
import re
from dataclasses import dataclass, field
from enum import Enum

import psutil

logger = logging.getLogger(__name__)

WEMEET_PROCESS_NAMES = {"wemeetapp.exe", "wemeet.exe"}
MEETING_CODE_RE = re.compile(r"(?<!\d)(\d{3}[\s-]?\d{3}[\s-]?\d{3,5})(?!\d)")

IN_MEETING_KEYWORDS = (
    "离开会议",
    "结束会议",
    "解除静音",
    "静音",
    "开启视频",
    "停止视频",
    "共享屏幕",
    "管理成员",
    "邀请",
    "Leave",
    "End Meeting",
    "Unmute",
)
IN_MEETING_TITLE_TOKENS = (
    "的会议",
    "的快速会议",
    "的预定会议",
    "共享屏幕",
    "腾讯会议 -",
    "会议中",
    "Meeting -",
    "VooV Meeting -",
)
IN_MEETING_CLASS_TOKENS = (
    "inmeeting",
    "meetingwnd",
    "videownd",
    "screenshare",
)
WAITING_ROOM_KEYWORDS = ("等候室", "等待主持人", "Waiting room", "请耐心等待")
LOGIN_KEYWORDS = (
    "扫码登录",
    "验证码登录",
    "密码登录",
    "微信登录",
    "手机号登录",
    "SSO",
    "登录腾讯会议",
    "Sign in",
    "Log in",
)
LOBBY_KEYWORDS = ("加入会议", "快速会议", "预定会议", "Join", "Schedule")
ENDED_KEYWORDS = (
    "会议已结束",
    "主持人已结束",
    "已被移出",
    "您已被主持人移出",
    "已离开会议",
    "Meeting has ended",
    "removed from the meeting",
)
IGNORED_NON_MEETING_TITLES = (
    "元宝纪要",
    "会议纪要",
    "AI小助手",
    "设置",
    "关于腾讯会议",
    "历史会议",
    "录制文件",
)


def is_ignored_non_meeting_window(win: WindowInfo) -> bool:
    """Return True for WeMeet side dialogs/summary panels that are not meeting rooms."""
    title = (win.title or "").strip()
    return any(tok in title for tok in IGNORED_NON_MEETING_TITLES)


class WeMeetClientState(str, Enum):
    NOT_RUNNING = "not_running"
    LOGGED_OUT = "logged_out"
    LOGGED_IN_IDLE = "logged_in_idle"
    WAITING_ROOM = "waiting_room"
    IN_MEETING = "in_meeting"
    UNKNOWN = "unknown"


@dataclass
class WindowInfo:
    hwnd: int
    pid: int
    title: str
    class_name: str
    exe_name: str
    left: int
    top: int
    right: int
    bottom: int
    is_minimized: bool = False

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)

    @property
    def area(self) -> int:
        return self.width * self.height

    def is_portrait_login_shape(self) -> bool:
        """Tencent Meeting login card is typically narrow/portrait (~360-500 x 450-650)."""
        if self.is_minimized:
            return False
        return (
            300 <= self.width <= 520
            and 400 <= self.height <= 700
            and self.height > self.width
        )

    def obs_window_selector(self) -> str:
        """Encode window tuple in OBS win-capture format: Title:Class:Executable."""
        def _obs_escape(text: str) -> str:
            return text.replace("#", "#22").replace(":", "#3A")

        return f"{_obs_escape(self.title)}:{_obs_escape(self.class_name)}:{_obs_escape(self.exe_name)}"


@dataclass
class WeMeetSnapshot:
    state: WeMeetClientState
    pids: list[int] = field(default_factory=list)
    windows: list[WindowInfo] = field(default_factory=list)
    meeting_window: WindowInfo | None = None
    meeting_code: str = ""
    meeting_ended_dialog: bool = False
    lobby_confirmed: bool = False
    detail: str = ""


def find_wemeet_pids() -> dict[int, str]:
    """Return mapping of pid -> executable basename for running WeMeet processes."""
    pids: dict[int, str] = {}
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            name = (proc.info.get("name") or "").strip()
            if name.lower() in WEMEET_PROCESS_NAMES:
                pids[int(proc.info["pid"])] = name
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return pids


def enumerate_windows_for_pids(pid_map: dict[int, str]) -> list[WindowInfo]:
    """Enumerate visible top-level windows belonging to the given PIDs via ctypes."""
    if not pid_map:
        return []
    results: list[WindowInfo] = []
    user32 = ctypes.windll.user32
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd: int, _lparam: int) -> bool:
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            pid_val = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_val))
            pid = int(pid_val.value)
            if pid not in pid_map:
                return True

            title_len = user32.GetWindowTextLengthW(hwnd)
            title_buf = ctypes.create_unicode_buffer(title_len + 1)
            if title_len > 0:
                user32.GetWindowTextW(hwnd, title_buf, title_len + 1)
            title = title_buf.value

            cls_buf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cls_buf, 256)
            class_name = cls_buf.value

            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            minimized = bool(user32.IsIconic(hwnd))
            info = WindowInfo(
                hwnd=int(hwnd),
                pid=pid,
                title=title,
                class_name=class_name,
                exe_name=pid_map[pid],
                left=int(rect.left),
                top=int(rect.top),
                right=int(rect.right),
                bottom=int(rect.bottom),
                is_minimized=minimized,
            )
            # Filter out tiny tooltip / shadow / system helper windows
            if minimized or (info.width >= 240 and info.height >= 160):
                results.append(info)
        except Exception:
            pass
        return True

    try:
        user32.EnumWindows(WNDENUMPROC(_callback), 0)
    except Exception as exc:
        logger.debug("EnumWindows failed: %s", exc)
    return results


def _collect_uia_names(hwnd: int, max_depth: int = 5, max_nodes: int = 80) -> list[str]:
    """Safely collect control names inside a window via Windows UI Automation."""
    names: list[str] = []
    try:
        import uiautomation as auto

        with auto.UIAutomationInitializerInThread():
            root = auto.ControlFromHandle(hwnd)
            if not root:
                return names
            stack: list[tuple[object, int]] = [(root, 0)]
            visited = 0
            while stack and visited < max_nodes:
                ctrl, depth = stack.pop()
                visited += 1
                try:
                    name = (ctrl.Name or "").strip()
                    if name:
                        names.append(name)
                except Exception:
                    pass
                if depth < max_depth:
                    try:
                        children = ctrl.GetChildren()
                        for child in reversed(children[:25]):
                            stack.append((child, depth + 1))
                    except Exception:
                        pass
    except Exception as exc:
        logger.debug("UIA scan skipped for hwnd=%s: %s", hwnd, exc)
    return names


def extract_meeting_code(texts: list[str]) -> str:
    """Extract normalized 9-11 digit meeting code from window titles or control texts."""
    for text in texts:
        m = MEETING_CODE_RE.search(text)
        if m:
            digits = re.sub(r"\D", "", m.group(1))
            if 9 <= len(digits) <= 11:
                return digits
    return ""


class WeMeetDetector:
    """Detector compatible with both Qt and Tencent Meeting 3.43+ nxui/WebView2 clients."""

    def __init__(self, enable_uia: bool = True) -> None:
        self.enable_uia = enable_uia
        self._last_logged_sig: tuple[tuple[str, str, int, int], ...] = ()

    def inspect(self) -> WeMeetSnapshot:
        pid_map = find_wemeet_pids()
        if not pid_map:
            return WeMeetSnapshot(
                state=WeMeetClientState.NOT_RUNNING,
                detail="腾讯会议客户端未运行",
            )

        windows = enumerate_windows_for_pids(pid_map)
        sig = tuple((w.title, w.class_name, w.width, w.height) for w in windows)
        if sig != self._last_logged_sig:
            self._last_logged_sig = sig
            logger.info("WeMeet windows changed: %s", sig)

        if not windows:
            return WeMeetSnapshot(
                state=WeMeetClientState.LOGGED_IN_IDLE,
                pids=list(pid_map.keys()),
                detail="腾讯会议已在后台托盘运行",
            )

        meeting_candidates: list[tuple[int, WindowInfo, str]] = []
        waiting_detected = False
        login_detected = False
        lobby_detected = False
        ended_detected = False

        for win in windows:
            if is_ignored_non_meeting_window(win):
                continue
            texts = [win.title]
            if self.enable_uia and not win.is_minimized:
                texts.extend(_collect_uia_names(win.hwnd))
            joined = "\n".join(texts)
            cls_lower = win.class_name.lower()

            if any(kw in joined for kw in ENDED_KEYWORDS):
                ended_detected = True

            if any(kw in joined for kw in WAITING_ROOM_KEYWORDS):
                waiting_detected = True

            code = extract_meeting_code(texts)

            in_meeting_hits = sum(1 for kw in IN_MEETING_KEYWORDS if kw in joined)
            lobby_hits = sum(1 for kw in LOBBY_KEYWORDS if kw in joined)
            login_hits = sum(1 for kw in LOGIN_KEYWORDS if kw in joined)

            meeting_score = 0
            if in_meeting_hits >= 2:
                meeting_score += 50 + in_meeting_hits * 10
            elif in_meeting_hits == 1 and lobby_hits == 0 and win.width >= 600:
                meeting_score += 25

            if code and lobby_hits == 0:
                meeting_score += 35
            if any(tok in win.title for tok in IN_MEETING_TITLE_TOKENS):
                meeting_score += 40
            if any(tok in cls_lower for tok in IN_MEETING_CLASS_TOKENS):
                meeting_score += 40

            if meeting_score >= 30 and lobby_hits == 0:
                meeting_candidates.append((meeting_score, win, code))

            if lobby_hits >= 2:
                lobby_detected = True
            if (
                login_hits >= 2
                or "登录" in win.title
                or "Sign in" in win.title
            ) and lobby_hits == 0 and in_meeting_hits == 0:
                login_detected = True

        # 1. Explicit in-meeting window match
        if meeting_candidates:
            meeting_candidates.sort(key=lambda item: (item[0], item[1].area), reverse=True)
            _, best_win, best_code = meeting_candidates[0]
            return WeMeetSnapshot(
                state=WeMeetClientState.IN_MEETING,
                pids=list(pid_map.keys()),
                windows=windows,
                meeting_window=best_win,
                meeting_code=best_code,
                meeting_ended_dialog=ended_detected,
                detail=f"会议进行中 ({best_win.title or best_win.class_name}, {best_win.width}x{best_win.height})",
            )

        # 2. Multi-window nxui heuristic: when two+ large visible WeMeet windows coexist
        #    (lobby + separate meeting room window), the largest one >= 760x500 is typically the meeting room
        large_visible = [
            w
            for w in windows
            if not w.is_minimized
            and w.width >= 760
            and w.height >= 500
            and not is_ignored_non_meeting_window(w)
        ]
        if len(large_visible) >= 2:
            large_visible.sort(key=lambda w: w.area, reverse=True)
            best_win = large_visible[0]
            return WeMeetSnapshot(
                state=WeMeetClientState.IN_MEETING,
                pids=list(pid_map.keys()),
                windows=windows,
                meeting_window=best_win,
                meeting_code=extract_meeting_code([best_win.title]),
                meeting_ended_dialog=ended_detected,
                detail=f"会议进行中 ({best_win.title or best_win.class_name}, {best_win.width}x{best_win.height})",
            )

        if waiting_detected:
            return WeMeetSnapshot(
                state=WeMeetClientState.WAITING_ROOM,
                pids=list(pid_map.keys()),
                windows=windows,
                meeting_ended_dialog=ended_detected,
                detail="正在等候室等待主持人准入",
            )

        # 3. Portrait login card heuristic for nxui when UIA has 0 buttons
        if not lobby_detected and (
            login_detected
            or (len(windows) == 1 and windows[0].is_portrait_login_shape())
        ):
            w0 = windows[0]
            return WeMeetSnapshot(
                state=WeMeetClientState.LOGGED_OUT,
                pids=list(pid_map.keys()),
                windows=windows,
                detail=f"腾讯会议处于登录界面 ({w0.title or w0.class_name}, {w0.width}x{w0.height})",
            )

        # 4. Logged-in lobby: explicit UIA lobby OR nxui main window (non-portrait / minimized)
        primary = max(windows, key=lambda w: w.area)
        if lobby_detected or primary.is_minimized or primary.width >= 540 or primary.width >= primary.height:
            return WeMeetSnapshot(
                state=WeMeetClientState.LOGGED_IN_IDLE,
                pids=list(pid_map.keys()),
                windows=windows,
                meeting_ended_dialog=ended_detected,
                lobby_confirmed=lobby_detected,
                detail=f"腾讯会议已登录就绪 ({primary.title or primary.class_name}, {primary.width}x{primary.height})",
            )

        return WeMeetSnapshot(
            state=WeMeetClientState.LOGGED_IN_IDLE,
            pids=list(pid_map.keys()),
            windows=windows,
            meeting_ended_dialog=ended_detected,
            lobby_confirmed=lobby_detected,
            detail=f"腾讯会议运行中 ({primary.title or primary.class_name}, {primary.width}x{primary.height})",
        )
