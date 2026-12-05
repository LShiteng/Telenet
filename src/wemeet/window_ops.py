"""Non-intrusive window placement helpers (send-to-back, secondary monitor, focus restore)."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)

HWND_BOTTOM = 1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SW_RESTORE = 9
MONITORINFOF_PRIMARY = 0x00000001


@dataclass
class MonitorRect:
    left: int
    top: int
    right: int
    bottom: int
    is_primary: bool

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


def get_foreground_hwnd() -> int:
    try:
        return int(ctypes.windll.user32.GetForegroundWindow() or 0)
    except Exception:
        return 0


def restore_foreground_hwnd(hwnd: int) -> bool:
    """Restore keyboard/mouse focus back to the user's previous working window."""
    if not hwnd:
        return False
    try:
        user32 = ctypes.windll.user32
        if not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd):
            return False
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception as exc:
        logger.debug("restore_foreground_hwnd(%s) skipped: %s", hwnd, exc)
        return False


def send_window_to_bottom(hwnd: int) -> bool:
    """Push a window behind all other normal windows WITHOUT minimizing (keeps WGC rendering alive)."""
    if not hwnd:
        return False
    try:
        user32 = ctypes.windll.user32
        if not user32.IsWindow(hwnd):
            return False
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        ok = bool(
            user32.SetWindowPos(
                hwnd,
                HWND_BOTTOM,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            )
        )
        return ok
    except Exception as exc:
        logger.debug("send_window_to_bottom(%s) failed: %s", hwnd, exc)
        return False


def list_monitors() -> list[MonitorRect]:
    """Enumerate connected physical and virtual display monitors."""
    monitors: list[MonitorRect] = []
    user32 = ctypes.windll.user32
    MONITORENUMPROC = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(wintypes.RECT),
        wintypes.LPARAM,
    )

    def _cb(hmon, _hdc, _lprect, _lparam) -> bool:
        try:
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(_MONITORINFO)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                work = info.rcWork
                monitors.append(
                    MonitorRect(
                        left=int(work.left),
                        top=int(work.top),
                        right=int(work.right),
                        bottom=int(work.bottom),
                        is_primary=bool(info.dwFlags & MONITORINFOF_PRIMARY),
                    )
                )
        except Exception:
            pass
        return True

    try:
        user32.EnumDisplayMonitors(0, 0, MONITORENUMPROC(_cb), 0)
    except Exception as exc:
        logger.debug("EnumDisplayMonitors failed: %s", exc)
    return monitors


def move_window_to_secondary_monitor(hwnd: int) -> bool:
    """Move a meeting window onto a non-primary (extended/virtual) monitor if one exists."""
    if not hwnd:
        return False
    secondary = [m for m in list_monitors() if not m.is_primary]
    if not secondary:
        return False
    target = secondary[0]
    try:
        user32 = ctypes.windll.user32
        if not user32.IsWindow(hwnd):
            return False
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        width = min(1280, max(800, target.width - 40))
        height = min(720, max(540, target.height - 40))
        x = target.left + max(0, (target.width - width) // 2)
        y = target.top + max(0, (target.height - height) // 2)
        ok = bool(
            user32.SetWindowPos(
                hwnd,
                HWND_BOTTOM,
                x,
                y,
                width,
                height,
                SWP_NOACTIVATE,
            )
        )
        if ok:
            logger.info(
                "Moved meeting window hwnd=%s to secondary monitor (%d,%d %dx%d)",
                hwnd,
                x,
                y,
                width,
                height,
            )
        return ok
    except Exception as exc:
        logger.debug("move_window_to_secondary_monitor failed: %s", exc)
        return False


def apply_non_intrusive_placement(
    meeting_hwnd: int,
    *,
    mode: str,
    previous_foreground_hwnd: int = 0,
) -> str:
    """Apply configured non-intrusive placement after joining a meeting.

    Modes:
    - "none": leave Tencent Meeting window as-is
    - "send_to_back": push meeting window behind active work windows & restore user focus
    - "secondary_monitor": move meeting window to extended/virtual monitor (fallback: send_to_back) & restore focus
    """
    if mode == "none" or not meeting_hwnd:
        return "保持默认窗口位置"

    action_desc = ""
    if mode == "secondary_monitor":
        if move_window_to_secondary_monitor(meeting_hwnd):
            action_desc = "已自动将腾讯会议移至扩展副屏录屏"
        else:
            send_window_to_bottom(meeting_hwnd)
            action_desc = "未检测到扩展副屏，已将腾讯会议自动置底（不遮挡办公）"
    elif mode == "send_to_back":
        send_window_to_bottom(meeting_hwnd)
        action_desc = "已将腾讯会议窗口置底（保持后台 WGC 清晰录屏）"

    if previous_foreground_hwnd and previous_foreground_hwnd != meeting_hwnd:
        if restore_foreground_hwnd(previous_foreground_hwnd):
            action_desc += "，并已归还之前的工作窗口焦点"
    return action_desc
