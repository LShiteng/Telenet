"""Automation controller for Tencent Meeting desktop client."""

from __future__ import annotations

import logging
import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import win32con
import win32gui

from src.storage.database import Account
from src.wemeet.detector import (
    WeMeetClientState,
    WeMeetDetector,
    WeMeetSnapshot,
    WindowInfo,
)

logger = logging.getLogger(__name__)


def _bring_window_to_front(hwnd: int) -> None:
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.SetForegroundWindow(hwnd)
    except Exception as exc:
        logger.debug("Could not bring hwnd=%s to front: %s", hwnd, exc)


class WeMeetController:
    """Automates launching, login-assistance, joining, and leaving Tencent Meeting."""

    def __init__(
        self,
        wemeet_exe: str,
        detector: WeMeetDetector | None = None,
    ) -> None:
        self.wemeet_exe = wemeet_exe
        self.detector = detector or WeMeetDetector()

    def launch_client(self, timeout_seconds: float = 20.0) -> WeMeetSnapshot:
        """Start Tencent Meeting executable if not already running."""
        snap = self.detector.inspect()
        if snap.state != WeMeetClientState.NOT_RUNNING:
            return snap

        exe = Path(self.wemeet_exe)
        if not exe.is_file():
            raise FileNotFoundError(f"未找到腾讯会议可执行文件: {self.wemeet_exe}")

        logger.info("Launching Tencent Meeting: %s", exe)
        subprocess.Popen([str(exe)], cwd=str(exe.parent))

        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            time.sleep(1.0)
            snap = self.detector.inspect()
            if snap.state != WeMeetClientState.NOT_RUNNING:
                return snap
        return self.detector.inspect()

    def bring_client_to_front(self) -> WeMeetSnapshot:
        """Launch or foreground the local Tencent Meeting window."""
        snap = self.launch_client()
        if snap.windows:
            primary = max(snap.windows, key=lambda w: w.area)
            _bring_window_to_front(primary.hwnd)
        else:
            # Running only in tray -> re-launching wemeetapp.exe raises its main window
            exe = Path(self.wemeet_exe)
            if exe.is_file():
                try:
                    subprocess.Popen([str(exe)], cwd=str(exe.parent))
                    time.sleep(1.5)
                    snap = self.detector.inspect()
                    if snap.windows:
                        _bring_window_to_front(max(snap.windows, key=lambda w: w.area).hwnd)
                except Exception as exc:
                    logger.debug("Could not raise tray WeMeet window: %s", exc)
        return snap

    def open_qr_login_page(self) -> WeMeetSnapshot:
        """Launch and foreground Tencent Meeting, switching to QR code login if on login screen."""
        snap = self.bring_client_to_front()
        if snap.windows:
            target = max(snap.windows, key=lambda w: w.area)
            _bring_window_to_front(target.hwnd)
            if snap.state == WeMeetClientState.LOGGED_OUT:
                self._try_switch_to_qr_tab(target.hwnd)
        return self.detector.inspect()

    def _try_switch_to_qr_tab(self, hwnd: int) -> bool:
        """Best-effort UIA switch to QR-code login tab on Tencent Meeting login window."""
        qr_labels = ("扫码登录", "微信登录", "二维码登录", "QR")
        try:
            import uiautomation as auto

            with auto.UIAutomationInitializerInThread():
                root = auto.ControlFromHandle(hwnd)
                if not root:
                    return False
                for label in qr_labels:
                    ctrl = root.ButtonControl(SubName=label, searchDepth=6)
                    if not ctrl.Exists(0.2):
                        ctrl = root.TextControl(SubName=label, searchDepth=6)
                    if ctrl.Exists(0.2):
                        ctrl.Click()
                        logger.info("Switched Tencent Meeting login window to '%s'.", label)
                        return True
        except Exception as exc:
            logger.debug("QR tab switch skipped: %s", exc)
        return False

    def ensure_logged_in(
        self,
        account: Account | None,
        *,
        on_user_action_required: Callable[[str], None] | None = None,
        wait_timeout_seconds: float = 120.0,
        bring_to_front: bool = False,
    ) -> WeMeetSnapshot:
        """Ensure WeMeet is running and logged in; assist password entry or prompt user."""
        snap = self.bring_client_to_front() if bring_to_front else self.launch_client()
        if snap.state in (
            WeMeetClientState.LOGGED_IN_IDLE,
            WeMeetClientState.IN_MEETING,
            WeMeetClientState.WAITING_ROOM,
        ):
            return snap

        if snap.state == WeMeetClientState.LOGGED_OUT:
            if account and account.login_mode == "password_assist":
                filled = self._assist_password_login(snap.windows, account)
                if filled:
                    time.sleep(3.0)
                    snap = self.detector.inspect()
                    if snap.state != WeMeetClientState.LOGGED_OUT:
                        return snap
            else:
                # Directly bring up and switch to QR login screen for the user
                if snap.windows:
                    _bring_window_to_front(snap.windows[0].hwnd)
                    self._try_switch_to_qr_tab(snap.windows[0].hwnd)

            msg = (
                f"腾讯会议需要登录账号（{account.alias if account else '当前客户端'}），"
                "请在弹出的腾讯会议窗口完成扫码或验证码登录。"
            )
            logger.warning(msg)
            if snap.windows:
                _bring_window_to_front(snap.windows[0].hwnd)
            if on_user_action_required:
                on_user_action_required(msg)

            deadline = time.monotonic() + wait_timeout_seconds
            while time.monotonic() < deadline:
                time.sleep(2.0)
                snap = self.detector.inspect()
                if snap.state in (
                    WeMeetClientState.LOGGED_IN_IDLE,
                    WeMeetClientState.IN_MEETING,
                    WeMeetClientState.WAITING_ROOM,
                ):
                    return snap

        return self.detector.inspect()

    def _assist_password_login(
        self, windows: list[WindowInfo], account: Account
    ) -> bool:
        """Best-effort UI Automation fill for phone/account + password on login window."""
        password = account.get_password()
        if not account.identifier or not password or not windows:
            return False

        try:
            import uiautomation as auto

            with auto.UIAutomationInitializerInThread():
                _bring_window_to_front(windows[0].hwnd)
                root = auto.ControlFromHandle(windows[0].hwnd)
                if not root:
                    return False

                # Switch to password login tab if present
                pwd_tab = root.TextControl(SubName="密码登录")
                if not pwd_tab.Exists(0.5):
                    pwd_tab = root.ButtonControl(SubName="密码登录")
                if pwd_tab.Exists(0.5):
                    pwd_tab.Click()
                    time.sleep(0.6)

                edits: list[object] = []

                def _walk(ctrl: object, depth: int = 0) -> None:
                    if depth > 6 or len(edits) >= 4:
                        return
                    try:
                        if getattr(ctrl, "ControlTypeName", "") == "EditControl":
                            edits.append(ctrl)
                        for ch in ctrl.GetChildren():
                            _walk(ch, depth + 1)
                    except Exception:
                        pass

                _walk(root)
                if len(edits) >= 2:
                    edits[0].Click()
                    edits[0].SendKeys("{Ctrl}a" + account.identifier, interval=0.02)
                    time.sleep(0.2)
                    edits[1].Click()
                    edits[1].SendKeys("{Ctrl}a" + password, interval=0.02)
                    time.sleep(0.2)

                    # Check agreement checkbox if unchecked
                    checkbox = root.CheckBoxControl(searchDepth=6)
                    if checkbox.Exists(0.3):
                        try:
                            if checkbox.GetTogglePattern().ToggleState == 0:
                                checkbox.Click()
                        except Exception:
                            pass

                    login_btn = root.ButtonControl(Name="登录", searchDepth=6)
                    if login_btn.Exists(0.5):
                        login_btn.Click()
                        logger.info("Submitted assisted password login form.")
                        return True
        except Exception as exc:
            logger.warning("Password login assist encountered an issue: %s", exc)
        return False

    def join_meeting(
        self,
        *,
        meeting_code: str,
        meeting_password: str = "",
        display_name: str = "",
        mute_mic: bool = True,
        disable_camera: bool = True,
        join_timeout_seconds: float = 90.0,
    ) -> WeMeetSnapshot:
        """Join a Tencent Meeting via wemeet:// URL scheme with UIA & window-diff detection."""
        clean_code = "".join(ch for ch in meeting_code if ch.isdigit())
        if not clean_code:
            raise ValueError("会议号不能为空")

        before_snap = self.detector.inspect()
        before_hwnds = {w.hwnd for w in before_snap.windows}

        # Prefer registered Windows URL scheme to open join flow directly
        url = f"wemeet://page/inmeeting?meeting_code={clean_code}"
        if meeting_password:
            url += f"&password={meeting_password}"
        logger.info("Triggering Tencent Meeting URL scheme: wemeet://page/inmeeting?meeting_code=%s", clean_code)
        try:
            os.startfile(url)  # type: ignore[attr-defined]
        except OSError as exc:
            logger.warning("URL scheme launch failed (%s), falling back to UIA.", exc)
            self._uia_open_join_dialog(clean_code, display_name, mute_mic, disable_camera)

        password_submitted = False
        prejoin_confirmed = False
        deadline = time.monotonic() + join_timeout_seconds
        start_mono = time.monotonic()

        while time.monotonic() < deadline:
            time.sleep(1.5)
            snap = self.detector.inspect()
            if snap.state == WeMeetClientState.IN_MEETING:
                if mute_mic or disable_camera:
                    self._enforce_in_meeting_media_state(
                        snap.meeting_window, mute_mic=mute_mic, disable_camera=disable_camera
                    )
                return snap

            # nxui window-diff detection: if a brand new large WeMeet window (>= 640x400)
            # appeared after launching wemeet://, treat it as the active meeting room window.
            if (time.monotonic() - start_mono) >= 4.0:
                new_large = [
                    w
                    for w in snap.windows
                    if w.hwnd not in before_hwnds
                    and not w.is_minimized
                    and not w.is_portrait_login_shape()
                    and w.width >= 640
                    and w.height >= 400
                    and "登录" not in w.title
                ]
                if new_large:
                    best = max(new_large, key=lambda w: w.area)
                    logger.info(
                        "Detected newly spawned meeting window via diff: %s (%dx%d)",
                        best.title,
                        best.width,
                        best.height,
                    )
                    return WeMeetSnapshot(
                        state=WeMeetClientState.IN_MEETING,
                        pids=snap.pids,
                        windows=snap.windows,
                        meeting_window=best,
                        meeting_code=clean_code,
                        detail=f"已进入会议室 ({best.title or best.class_name}, {best.width}x{best.height})",
                    )

            # Handle pre-join dialog or password popup via UIA
            if not prejoin_confirmed:
                prejoin_confirmed = self._handle_prejoin_dialog(
                    snap.windows,
                    meeting_code=clean_code,
                    display_name=display_name,
                    mute_mic=mute_mic,
                    disable_camera=disable_camera,
                )

            if meeting_password and not password_submitted:
                password_submitted = self._handle_password_dialog(
                    snap.windows, meeting_password
                )

        return self.detector.inspect()

    def _uia_open_join_dialog(
        self,
        meeting_code: str,
        display_name: str,
        mute_mic: bool,
        disable_camera: bool,
    ) -> None:
        snap = self.detector.inspect()
        if not snap.windows:
            return
        try:
            import uiautomation as auto

            with auto.UIAutomationInitializerInThread():
                for win in snap.windows:
                    root = auto.ControlFromHandle(win.hwnd)
                    btn = root.ButtonControl(SubName="加入会议", searchDepth=6)
                    if btn.Exists(0.5):
                        _bring_window_to_front(win.hwnd)
                        btn.Click()
                        time.sleep(1.0)
                        break
        except Exception as exc:
            logger.debug("Fallback UIA join trigger failed: %s", exc)

    def _handle_prejoin_dialog(
        self,
        windows: list[WindowInfo],
        *,
        meeting_code: str,
        display_name: str,
        mute_mic: bool,
        disable_camera: bool,
    ) -> bool:
        try:
            import uiautomation as auto

            with auto.UIAutomationInitializerInThread():
                for win in windows:
                    if win.is_minimized:
                        continue
                    root = auto.ControlFromHandle(win.hwnd)
                    if not root:
                        continue
                    # Pre-join dialog typically has a confirm "加入会议" button and a meeting code input
                    confirm_btn = root.ButtonControl(Name="加入会议", searchDepth=6)
                    if not confirm_btn.Exists(0.2):
                        continue
                    # Avoid clicking the main lobby's "加入会议" tile (lobby also has "快速会议")
                    if root.ButtonControl(SubName="快速会议", searchDepth=5).Exists(0.1):
                        continue

                    _bring_window_to_front(win.hwnd)
                    edits = self._find_edit_controls(root)
                    if edits and meeting_code:
                        cur_val = ""
                        try:
                            cur_val = edits[0].GetValuePattern().Value or ""
                        except Exception:
                            pass
                        if "".join(c for c in cur_val if c.isdigit()) != meeting_code:
                            edits[0].Click()
                            edits[0].SendKeys("{Ctrl}a" + meeting_code, interval=0.02)
                    if len(edits) >= 2 and display_name:
                        edits[1].Click()
                        edits[1].SendKeys("{Ctrl}a" + display_name, interval=0.02)

                    if mute_mic:
                        self._set_checkbox(root, "开启麦克风", False)
                    if disable_camera:
                        self._set_checkbox(root, "开启摄像头", False)

                    confirm_btn.Click()
                    logger.info("Confirmed pre-join dialog for meeting %s.", meeting_code)
                    return True
        except Exception as exc:
            logger.debug("Pre-join dialog handling skipped: %s", exc)
        return False

    def _handle_password_dialog(
        self, windows: list[WindowInfo], meeting_password: str
    ) -> bool:
        try:
            import uiautomation as auto

            with auto.UIAutomationInitializerInThread():
                for win in windows:
                    if win.is_minimized:
                        continue
                    root = auto.ControlFromHandle(win.hwnd)
                    if not root:
                        continue
                    pwd_label = root.TextControl(SubName="密码", searchDepth=5)
                    if not pwd_label.Exists(0.2):
                        continue
                    edits = self._find_edit_controls(root)
                    if not edits:
                        continue
                    _bring_window_to_front(win.hwnd)
                    edits[0].Click()
                    edits[0].SendKeys("{Ctrl}a" + meeting_password + "{Enter}", interval=0.03)
                    logger.info("Submitted meeting password dialog.")
                    return True
        except Exception as exc:
            logger.debug("Password dialog handling skipped: %s", exc)
        return False

    def _enforce_in_meeting_media_state(
        self,
        meeting_window: WindowInfo | None,
        *,
        mute_mic: bool,
        disable_camera: bool,
    ) -> None:
        if not meeting_window:
            return
        try:
            import uiautomation as auto

            with auto.UIAutomationInitializerInThread():
                root = auto.ControlFromHandle(meeting_window.hwnd)
                if not root:
                    return
                if mute_mic:
                    btn = root.ButtonControl(Name="静音", searchDepth=6)
                    if btn.Exists(0.3):
                        btn.Click()
                if disable_camera:
                    btn = root.ButtonControl(Name="停止视频", searchDepth=6)
                    if btn.Exists(0.3):
                        btn.Click()
        except Exception as exc:
            logger.debug("In-meeting media toggle skipped: %s", exc)

    def leave_meeting(self) -> bool:
        """Gracefully leave an active Tencent Meeting via UI Automation."""
        snap = self.detector.inspect()
        if snap.state != WeMeetClientState.IN_MEETING or not snap.meeting_window:
            return True

        try:
            import uiautomation as auto

            with auto.UIAutomationInitializerInThread():
                _bring_window_to_front(snap.meeting_window.hwnd)
                root = auto.ControlFromHandle(snap.meeting_window.hwnd)
                if not root:
                    return False

                for label in ("离开会议", "结束会议", "Leave"):
                    btn = root.ButtonControl(SubName=label, searchDepth=6)
                    if btn.Exists(0.5):
                        btn.Click()
                        time.sleep(0.8)
                        # Confirm secondary popup if shown
                        confirm = auto.ButtonControl(Name="离开会议", searchDepth=4)
                        if confirm.Exists(1.0):
                            confirm.Click()
                        logger.info("Left Tencent Meeting via UIA button '%s'.", label)
                        return True

                # Fallback: send Alt+Q (standard WeMeet leave shortcut) + Enter
                root.SendKeys("{Alt}q")
                time.sleep(0.8)
                confirm = auto.ButtonControl(Name="离开会议", searchDepth=4)
                if confirm.Exists(1.0):
                    confirm.Click()
                return True
        except Exception as exc:
            logger.warning("Graceful leave_meeting failed: %s", exc)
            return False

    def dismiss_recording_notice_popup(self, windows: list[WindowInfo]) -> bool:
        """Dismiss Tencent Meeting's official 'meeting is being recorded' consent popup."""
        if not windows:
            return False
        notice_tokens = ("正在录制", "会议录制中", "本会议已被录制", "开启了云录制", "being recorded")
        confirm_labels = ("我知道了", "知道了", "同意", "继续", "确定", "Got it", "Continue", "OK")
        try:
            import uiautomation as auto

            with auto.UIAutomationInitializerInThread():
                for win in windows:
                    if win.is_minimized:
                        continue
                    root = auto.ControlFromHandle(win.hwnd)
                    if not root:
                        continue
                    has_notice = any(
                        root.TextControl(SubName=tok, searchDepth=5).Exists(0.08)
                        for tok in notice_tokens
                    )
                    if not has_notice:
                        continue
                    for label in confirm_labels:
                        btn = root.ButtonControl(Name=label, searchDepth=5)
                        if btn.Exists(0.1):
                            btn.Click()
                            logger.info(
                                "Auto-dismissed official recording notice popup via '%s'.",
                                label,
                            )
                            return True
        except Exception as exc:
            logger.debug("dismiss_recording_notice_popup skipped: %s", exc)
        return False

    @staticmethod
    def _find_edit_controls(root: object) -> list[object]:
        edits: list[object] = []

        def _walk(ctrl: object, depth: int = 0) -> None:
            if depth > 6 or len(edits) >= 5:
                return
            try:
                if getattr(ctrl, "ControlTypeName", "") == "EditControl":
                    edits.append(ctrl)
                for ch in ctrl.GetChildren():
                    _walk(ch, depth + 1)
            except Exception:
                pass

        _walk(root)
        return edits

    @staticmethod
    def _set_checkbox(root: object, name_sub: str, desired: bool) -> None:
        try:
            cb = root.CheckBoxControl(SubName=name_sub, searchDepth=6)
            if cb.Exists(0.2):
                state = cb.GetTogglePattern().ToggleState
                if bool(state) != desired:
                    cb.Click()
        except Exception:
            pass
