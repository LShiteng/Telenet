"""Zoom Desktop Client detector and automation controller (Windows)."""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from urllib.parse import quote

import psutil

from src.wemeet.controller import _bring_window_to_front
from src.wemeet.detector import (
    WeMeetClientState,
    WeMeetSnapshot,
    WindowInfo,
    enumerate_windows_for_pids,
)

logger = logging.getLogger(__name__)

ZOOM_PROCESS_NAMES = {"zoom.exe"}
ZOOM_MEETING_CLASSES = {"zpcontentviewwndclass", "confmultiwindowwndclass"}
ZOOM_MEETING_TITLE_TOKENS = (
    "zoom meeting",
    "zoom 会议",
    "screen share",
    "正在共享屏幕",
    "zoom webinar",
)
ZOOM_WAITING_TOKENS = ("waiting room", "等候室", "please wait, the meeting host")
ZOOM_ENDED_TOKENS = (
    "this meeting has been ended",
    "meeting has ended",
    "removed by the host",
    "此会议已被主持人结束",
    "会议已结束",
)


def find_zoom_pids() -> dict[int, str]:
    pids: dict[int, str] = {}
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            name = (proc.info.get("name") or "").strip()
            if name.lower() in ZOOM_PROCESS_NAMES:
                pids[int(proc.info["pid"])] = name
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return pids


class ZoomDetector:
    """Detects Zoom desktop client running state and active meeting windows."""

    def inspect(self) -> WeMeetSnapshot:
        pid_map = find_zoom_pids()
        if not pid_map:
            return WeMeetSnapshot(
                state=WeMeetClientState.NOT_RUNNING,
                detail="Zoom 客户端未运行",
            )

        windows = enumerate_windows_for_pids(pid_map)
        if not windows:
            return WeMeetSnapshot(
                state=WeMeetClientState.LOGGED_IN_IDLE,
                pids=list(pid_map.keys()),
                detail="Zoom 已在后台运行",
            )

        meeting_candidates: list[WindowInfo] = []
        waiting = False
        ended = False

        for win in windows:
            title_l = win.title.lower()
            cls_l = win.class_name.lower()
            if any(tok in title_l for tok in ZOOM_ENDED_TOKENS):
                ended = True
            if any(tok in title_l for tok in ZOOM_WAITING_TOKENS):
                waiting = True
            if cls_l in ZOOM_MEETING_CLASSES or any(
                tok in title_l for tok in ZOOM_MEETING_TITLE_TOKENS
            ):
                meeting_candidates.append(win)

        if meeting_candidates:
            best = max(meeting_candidates, key=lambda w: w.area)
            return WeMeetSnapshot(
                state=WeMeetClientState.IN_MEETING,
                pids=list(pid_map.keys()),
                windows=windows,
                meeting_window=best,
                meeting_ended_dialog=ended,
                detail=f"Zoom 会议进行中 ({best.title or best.class_name}, {best.width}x{best.height})",
            )

        if waiting:
            return WeMeetSnapshot(
                state=WeMeetClientState.WAITING_ROOM,
                pids=list(pid_map.keys()),
                windows=windows,
                detail="Zoom 等候室等待主持人准入",
            )

        return WeMeetSnapshot(
            state=WeMeetClientState.LOGGED_IN_IDLE,
            pids=list(pid_map.keys()),
            windows=windows,
            meeting_ended_dialog=ended,
            lobby_confirmed=True,
            detail="Zoom 客户端空闲就绪",
        )


class ZoomController:
    """Automates joining, popup dismissal, and leaving Zoom meetings."""

    def __init__(self, zoom_exe: str = "", detector: ZoomDetector | None = None) -> None:
        self.zoom_exe = zoom_exe
        self.detector = detector or ZoomDetector()

    def join_meeting(
        self,
        *,
        meeting_code: str,
        meeting_password: str = "",
        meeting_url: str = "",
        display_name: str = "",
        join_timeout_seconds: float = 90.0,
    ) -> WeMeetSnapshot:
        clean_code = "".join(c for c in meeting_code if c.isdigit())
        if clean_code:
            params = [f"confno={clean_code}"]
            if meeting_password:
                params.append(f"pwd={quote(meeting_password)}")
            if display_name:
                params.append(f"uname={quote(display_name)}")
            scheme_url = f"zoommtg://zoom.us/join?{'&'.join(params)}"
        elif meeting_url:
            scheme_url = meeting_url
        else:
            raise ValueError("Zoom 会议号或链接不能为空")

        logger.info("Launching Zoom join protocol for confno=%s", clean_code or meeting_url)
        try:
            os.startfile(scheme_url)  # type: ignore[attr-defined]
        except OSError:
            if meeting_url:
                os.startfile(meeting_url)  # type: ignore[attr-defined]
            else:
                raise

        deadline = time.monotonic() + join_timeout_seconds
        while time.monotonic() < deadline:
            time.sleep(1.5)
            snap = self.detector.inspect()
            if snap.state == WeMeetClientState.IN_MEETING:
                return snap
            # Handle optional "Join with Computer Audio" / recording consent button
            if snap.windows:
                self.dismiss_recording_notice_popup(snap.windows)
        return self.detector.inspect()

    def dismiss_recording_notice_popup(self, windows: list[WindowInfo]) -> bool:
        """Auto-click Zoom 'Got it / Continue / Join with Computer Audio' prompts."""
        labels = (
            "Got it",
            "我知道了",
            "知道了",
            "Continue",
            "继续",
            "Join with Computer Audio",
            "使用电脑音频加入",
        )
        try:
            import uiautomation as auto

            with auto.UIAutomationInitializerInThread():
                for win in windows:
                    if win.is_minimized:
                        continue
                    root = auto.ControlFromHandle(win.hwnd)
                    if not root:
                        continue
                    for label in labels:
                        btn = root.ButtonControl(Name=label, searchDepth=5)
                        if btn.Exists(0.08):
                            btn.Click()
                            logger.info("Clicked Zoom prompt button '%s'.", label)
                            return True
        except Exception as exc:
            logger.debug("Zoom popup dismiss skipped: %s", exc)
        return False

    def leave_meeting(self) -> bool:
        snap = self.detector.inspect()
        if snap.state != WeMeetClientState.IN_MEETING or not snap.meeting_window:
            return True
        try:
            import uiautomation as auto

            with auto.UIAutomationInitializerInThread():
                _bring_window_to_front(snap.meeting_window.hwnd)
                root = auto.ControlFromHandle(snap.meeting_window.hwnd)
                if root:
                    root.SendKeys("{Alt}q")
                    time.sleep(0.8)
                    for lbl in ("Leave Meeting", "离开会议", "Leave"):
                        btn = auto.ButtonControl(Name=lbl, searchDepth=4)
                        if btn.Exists(0.8):
                            btn.Click()
                            return True
        except Exception as exc:
            logger.warning("Zoom leave_meeting failed: %s", exc)
        return False
