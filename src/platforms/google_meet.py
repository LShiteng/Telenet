"""Google Meet Web driver supporting both existing Chrome/Edge Google login (default) and isolated CDP mode."""

from __future__ import annotations

import json
import logging
import re
import subprocess
import time
import urllib.request
from pathlib import Path

import psutil
import websocket

from src.storage.config import DATA_DIR
from src.wemeet.controller import _bring_window_to_front
from src.wemeet.detector import (
    WeMeetClientState,
    WeMeetSnapshot,
    WindowInfo,
    enumerate_windows_for_pids,
)

logger = logging.getLogger(__name__)

MEET_PROFILE_DIR = DATA_DIR / "meet_browser_profile"
GOOGLE_MEET_HOME_URL = "https://meet.google.com/"
MEET_CODE_TITLE_RE = re.compile(r"\b([a-z]{3}-[a-z]{4}-[a-z]{3})\b", re.IGNORECASE)
BROWSER_PROCESS_NAMES = {"chrome.exe", "msedge.exe"}
MEET_ENDED_UIA_TOKENS = (
    "You left the meeting",
    "The meeting has ended",
    "Return to home screen",
    "You were removed",
    "您已退出会议",
    "会议已结束",
    "返回主屏幕",
    "已退出通话",
    "已离开通话",
)


def _cdp_list_targets(port: int) -> list[dict[str, object]]:
    url = f"http://127.0.0.1:{port}/json/list"
    try:
        with urllib.request.urlopen(url, timeout=1.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data if isinstance(data, list) else []
    except Exception:
        return []


def _cdp_eval(ws_url: str, expression: str, timeout: float = 3.0) -> object:
    ws = websocket.create_connection(ws_url, timeout=timeout)
    try:
        payload = {
            "id": 1,
            "method": "Runtime.evaluate",
            "params": {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": False,
            },
        }
        ws.send(json.dumps(payload))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            raw = ws.recv()
            msg = json.loads(raw)
            if msg.get("id") == 1:
                result = msg.get("result", {}).get("result", {})
                return result.get("value")
    finally:
        try:
            ws.close()
        except Exception:
            pass
    return None


def _find_browser_pids(
    *, isolated_only: bool, profile_dir: Path
) -> dict[int, str]:
    target_str = str(profile_dir.resolve()).lower()
    pids: dict[int, str] = {}
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            name = (proc.info.get("name") or "").strip()
            if name.lower() not in BROWSER_PROCESS_NAMES:
                continue
            if isolated_only:
                cmdline = " ".join(proc.info.get("cmdline") or []).lower()
                if target_str not in cmdline and "meet_browser_profile" not in cmdline:
                    continue
            pids[int(proc.info["pid"])] = name
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return pids


def is_google_meet_room_title(title: str) -> tuple[bool, str]:
    """Return (is_meet_room, extracted_code) for a Chrome/Edge window title."""
    t = (title or "").strip()
    tl = t.lower()
    m = MEET_CODE_TITLE_RE.search(t)
    code = m.group(1).lower() if m else ""
    if code and ("meet" in tl or "google" in tl or tl.startswith(code)):
        return True, code
    # Active Google Meet app/tab titles start with "Meet - <name/code>" (NOT "Google Meet - ...")
    if tl.startswith("meet - ") or tl.startswith("meet – "):
        return True, code
    return False, ""


class GoogleMeetDetector:
    """Detects active Google Meet windows in either user's regular Chrome/Edge or isolated profile."""

    def __init__(
        self,
        *,
        browser_mode: str = "system_browser",
        cdp_port: int = 9229,
        profile_dir: Path | None = None,
    ) -> None:
        self.browser_mode = browser_mode
        self.cdp_port = cdp_port
        self.profile_dir = profile_dir or MEET_PROFILE_DIR

    def _find_meet_cdp_target(self) -> dict[str, object] | None:
        for t in _cdp_list_targets(self.cdp_port):
            if t.get("type") == "page" and "meet.google.com" in str(t.get("url", "")).lower():
                return t
        return None

    def inspect(self) -> WeMeetSnapshot:
        if self.browser_mode == "isolated_browser":
            return self._inspect_isolated()
        return self._inspect_system_browser()

    def _inspect_system_browser(self) -> WeMeetSnapshot:
        """Scan user's existing Chrome/Edge windows for any active Google Meet room."""
        pid_map = _find_browser_pids(isolated_only=False, profile_dir=self.profile_dir)
        if not pid_map:
            return WeMeetSnapshot(
                state=WeMeetClientState.NOT_RUNNING,
                detail="浏览器未运行",
            )

        windows = enumerate_windows_for_pids(pid_map)
        meet_room_candidates: list[tuple[WindowInfo, str]] = []
        meet_home_windows: list[WindowInfo] = []

        for w in windows:
            is_room, code = is_google_meet_room_title(w.title)
            if is_room:
                meet_room_candidates.append((w, code))
            elif "google meet" in w.title.lower():
                meet_home_windows.append(w)

        if meet_room_candidates:
            best_win, best_code = max(meet_room_candidates, key=lambda item: item[0].area)
            # Check via lightweight UIA if meeting ended page is displayed inside this Meet window
            ended = self._uia_check_meet_ended(best_win.hwnd)
            if ended:
                return WeMeetSnapshot(
                    state=WeMeetClientState.LOGGED_IN_IDLE,
                    pids=list(pid_map.keys()),
                    windows=[w for w, _ in meet_room_candidates],
                    meeting_ended_dialog=True,
                    lobby_confirmed=True,
                    detail="Google Meet 会议已结束",
                )
            return WeMeetSnapshot(
                state=WeMeetClientState.IN_MEETING,
                pids=list(pid_map.keys()),
                windows=[w for w, _ in meet_room_candidates],
                meeting_window=best_win,
                meeting_code=best_code,
                detail=f"Google Meet 会议进行中 ({best_code or best_win.title})",
            )

        return WeMeetSnapshot(
            state=WeMeetClientState.LOGGED_IN_IDLE,
            pids=list(pid_map.keys()),
            windows=meet_home_windows,
            lobby_confirmed=True,
            detail="Google Meet 空闲（复用浏览器已有谷歌账号）",
        )

    @staticmethod
    def _uia_check_meet_ended(hwnd: int) -> bool:
        try:
            import uiautomation as auto

            with auto.UIAutomationInitializerInThread():
                root = auto.ControlFromHandle(hwnd)
                if not root:
                    return False
                for tok in ("You left the meeting", "The meeting has ended", "您已退出会议", "会议已结束", "返回主屏幕"):
                    if root.TextControl(SubName=tok, searchDepth=6).Exists(0.04):
                        return True
        except Exception:
            pass
        return False

    def _inspect_isolated(self) -> WeMeetSnapshot:
        pid_map = _find_browser_pids(isolated_only=True, profile_dir=self.profile_dir)
        windows = enumerate_windows_for_pids(pid_map) if pid_map else []
        meet_windows = [
            w for w in windows if "meet" in w.title.lower() or "google" in w.title.lower()
        ] or windows

        target = self._find_meet_cdp_target()
        if not pid_map and target is None:
            return WeMeetSnapshot(
                state=WeMeetClientState.NOT_RUNNING,
                detail="Google Meet 独立浏览器未运行",
            )

        best_win = max(meet_windows, key=lambda w: w.area) if meet_windows else None
        url = str(target.get("url", "")) if target else ""
        ws_url = str(target.get("webSocketDebuggerUrl", "")) if target else ""

        dom_state = ""
        if ws_url:
            try:
                js = """
                (() => {
                    const text = (document.body ? document.body.innerText : '') || '';
                    const endedTokens = [
                        'You left the meeting', 'The meeting has ended', 'Return to home screen',
                        'You were removed from the meeting', '您已退出会议', '会议已结束',
                        '返回主屏幕', '已退出通话', '已离开通话', 'You have been removed'
                    ];
                    if (endedTokens.some(t => text.includes(t))) return 'ended';
                    const leaveBtn = document.querySelector(
                        'button[aria-label*="Leave call"], button[aria-label*="退出通话"], button[aria-label*="离开通话"]'
                    );
                    if (leaveBtn) return 'in_meeting';
                    const waitingTokens = ['Asking to be let in', '正在请求加入'];
                    if (waitingTokens.some(t => text.includes(t))) return 'waiting';
                    if (location.hostname.includes('accounts.google.com')) return 'logged_out';
                    return 'lobby';
                })()
                """
                dom_state = str(_cdp_eval(ws_url, js) or "")
            except Exception as exc:
                logger.debug("Google Meet CDP probe skipped: %s", exc)

        code = ""
        if "meet.google.com/" in url:
            part = url.split("meet.google.com/", 1)[1].split("?", 1)[0].strip("/")
            if part and "-" in part:
                code = part

        if dom_state == "in_meeting" and best_win is not None:
            return WeMeetSnapshot(
                state=WeMeetClientState.IN_MEETING,
                pids=list(pid_map.keys()),
                windows=windows,
                meeting_window=best_win,
                meeting_code=code,
                detail=f"Google Meet 会议进行中 ({code or best_win.title})",
            )
        if dom_state == "ended":
            return WeMeetSnapshot(
                state=WeMeetClientState.LOGGED_IN_IDLE,
                pids=list(pid_map.keys()),
                windows=windows,
                meeting_ended_dialog=True,
                lobby_confirmed=True,
                detail="Google Meet 会议已结束",
            )
        if dom_state == "waiting":
            return WeMeetSnapshot(
                state=WeMeetClientState.WAITING_ROOM,
                pids=list(pid_map.keys()),
                windows=windows,
                detail="Google Meet 正在等待主持人准入",
            )
        if dom_state == "logged_out":
            return WeMeetSnapshot(
                state=WeMeetClientState.LOGGED_OUT,
                pids=list(pid_map.keys()),
                windows=windows,
                detail="Google Meet 独立浏览器尚未登录 Google 账号",
            )

        if best_win:
            is_room, title_code = is_google_meet_room_title(best_win.title)
            if is_room:
                return WeMeetSnapshot(
                    state=WeMeetClientState.IN_MEETING,
                    pids=list(pid_map.keys()),
                    windows=windows,
                    meeting_window=best_win,
                    meeting_code=code or title_code,
                    detail=f"Google Meet 会议中 ({best_win.title})",
                )

        return WeMeetSnapshot(
            state=WeMeetClientState.LOGGED_IN_IDLE,
            pids=list(pid_map.keys()),
            windows=windows,
            lobby_confirmed=True,
            detail="Google Meet 独立浏览器空闲",
        )


class GoogleMeetController:
    """Opens Google Meet using existing browser Google account (default) or isolated CDP browser."""

    def __init__(
        self,
        browser_exe: str,
        *,
        browser_mode: str = "system_browser",
        cdp_port: int = 9229,
        profile_dir: Path | None = None,
        detector: GoogleMeetDetector | None = None,
    ) -> None:
        self.browser_exe = browser_exe
        self.browser_mode = browser_mode
        self.cdp_port = cdp_port
        self.profile_dir = profile_dir or MEET_PROFILE_DIR
        self.detector = detector or GoogleMeetDetector(
            browser_mode=browser_mode,
            cdp_port=cdp_port,
            profile_dir=self.profile_dir,
        )

    def _launch_app_window(self, url: str) -> None:
        exe = Path(self.browser_exe)
        if not exe.is_file():
            raise FileNotFoundError(
                f"未找到 Chrome / Edge 浏览器: {self.browser_exe}"
            )
        if self.browser_mode == "isolated_browser":
            self.profile_dir.mkdir(parents=True, exist_ok=True)
            cmd = [
                str(exe),
                f"--user-data-dir={self.profile_dir}",
                f"--remote-debugging-port={self.cdp_port}",
                f"--app={url}",
                "--window-size=1280,760",
                "--no-first-run",
                "--no-default-browser-check",
            ]
        else:
            # Mode 2 (default): directly reuse user's existing Chrome/Edge profile & Google login!
            # --force-renderer-accessibility exposes Join/Mute buttons reliably to Windows UIA.
            cmd = [
                str(exe),
                f"--app={url}",
                "--new-window",
                "--force-renderer-accessibility",
            ]
        logger.info(
            "Launching Google Meet (%s, mode=%s) -> %s",
            exe.name,
            self.browser_mode,
            url,
        )
        subprocess.Popen(cmd)

    def open_google_login(self) -> None:
        """Open Google Meet in the configured browser so user can verify/sign into Google."""
        self._launch_app_window(GOOGLE_MEET_HOME_URL)

    def join_meeting(
        self,
        *,
        meeting_url: str,
        mute_mic: bool = True,
        disable_camera: bool = True,
        join_timeout_seconds: float = 120.0,
    ) -> WeMeetSnapshot:
        if not meeting_url:
            raise ValueError("Google Meet 链接不能为空")

        self._launch_app_window(meeting_url)

        deadline = time.monotonic() + join_timeout_seconds
        media_configured = False
        join_clicked = False

        while time.monotonic() < deadline:
            time.sleep(2.0)
            snap = self.detector.inspect()

            if self.browser_mode == "isolated_browser":
                if snap.state == WeMeetClientState.IN_MEETING:
                    return snap
                self._try_cdp_auto_join(
                    mute_mic=mute_mic,
                    disable_camera=disable_camera,
                    media_configured=media_configured,
                    join_clicked=join_clicked,
                )
            else:
                # Mode 2: reuse existing Chrome/Edge Google account.
                # Keep polling for the green-room "Join now / 立即加入" button as the page loads,
                # click mute/cam + join, and confirm entry into the meeting room.
                if snap.state == WeMeetClientState.IN_MEETING and snap.meeting_window:
                    hwnd = snap.meeting_window.hwnd
                    if self._uia_is_in_active_call(hwnd):
                        return snap
                    if not join_clicked:
                        clicked = self._try_uia_click_join(
                            hwnd,
                            mute_mic=mute_mic and not media_configured,
                            disable_camera=disable_camera and not media_configured,
                        )
                        media_configured = True
                        if clicked:
                            join_clicked = True
                            time.sleep(2.5)
                            return self.detector.inspect()
                    elif (deadline - time.monotonic()) < (join_timeout_seconds - 18.0):
                        return snap

        return self.detector.inspect()

    @staticmethod
    def _uia_is_in_active_call(hwnd: int) -> bool:
        """Check whether the Google Meet window already shows the in-call Leave button."""
        try:
            import uiautomation as auto

            with auto.UIAutomationInitializerInThread():
                root = auto.ControlFromHandle(hwnd)
                if not root:
                    return False
                for lbl in ("Leave call", "退出通话", "离开通话"):
                    if root.ButtonControl(SubName=lbl, searchDepth=8).Exists(0.06):
                        return True
        except Exception:
            pass
        return False

    def _try_uia_click_join(
        self, hwnd: int, *, mute_mic: bool, disable_camera: bool
    ) -> bool:
        """Best-effort UIA assist in user's regular Chrome/Edge Meet window."""
        join_labels = ("Join now", "Ask to join", "Switch here", "立即加入", "请求加入", "加入")
        try:
            import uiautomation as auto

            with auto.UIAutomationInitializerInThread():
                root = auto.ControlFromHandle(hwnd)
                if not root:
                    return False
                if mute_mic:
                    mic_btn = root.ButtonControl(SubName="关闭麦克风", searchDepth=8)
                    if not mic_btn.Exists(0.1):
                        mic_btn = root.ButtonControl(SubName="Turn off microphone", searchDepth=8)
                    if mic_btn.Exists(0.1):
                        mic_btn.Click()
                if disable_camera:
                    cam_btn = root.ButtonControl(SubName="关闭摄像头", searchDepth=8)
                    if not cam_btn.Exists(0.1):
                        cam_btn = root.ButtonControl(SubName="Turn off camera", searchDepth=8)
                    if cam_btn.Exists(0.1):
                        cam_btn.Click()
                for label in join_labels:
                    btn = root.ButtonControl(Name=label, searchDepth=8)
                    if btn.Exists(0.15):
                        btn.Click()
                        logger.info("Clicked Google Meet UIA join button '%s'.", label)
                        return True
        except Exception as exc:
            logger.debug("Google Meet UIA join assist skipped: %s", exc)
        return False

    def _try_cdp_auto_join(
        self,
        *,
        mute_mic: bool,
        disable_camera: bool,
        media_configured: bool,
        join_clicked: bool,
    ) -> None:
        target = self.detector._find_meet_cdp_target()
        ws_url = str(target.get("webSocketDebuggerUrl", "")) if target else ""
        if not ws_url:
            return
        try:
            if not media_configured and (mute_mic or disable_camera):
                js_media = f"""
                (() => {{
                    const wantMuteMic = {str(mute_mic).lower()};
                    const wantDisableCam = {str(disable_camera).lower()};
                    document.querySelectorAll('div[role="button"], button').forEach(el => {{
                        const lbl = (el.getAttribute('aria-label') || '').toLowerCase();
                        const muted = el.getAttribute('data-is-muted');
                        if (wantMuteMic && (lbl.includes('microphone') || lbl.includes('麦克风')) && muted === 'false') el.click();
                        if (wantDisableCam && (lbl.includes('camera') || lbl.includes('摄像头')) && muted === 'false') el.click();
                    }});
                    return true;
                }})()
                """
                _cdp_eval(ws_url, js_media)
            if not join_clicked:
                js_join = """
                (() => {
                    const targets = ['Join now', 'Ask to join', 'Switch here', '立即加入', '请求加入'];
                    for (const btn of document.querySelectorAll('button')) {
                        const txt = (btn.innerText || '').trim();
                        if (targets.some(t => txt.includes(t))) { btn.click(); return txt; }
                    }
                    return '';
                })()
                """
                _cdp_eval(ws_url, js_join)
        except Exception as exc:
            logger.debug("Google Meet CDP join step skipped: %s", exc)

    def dismiss_recording_notice_popup(self, windows: list[WindowInfo]) -> bool:
        if self.browser_mode == "isolated_browser":
            target = self.detector._find_meet_cdp_target()
            ws_url = str(target.get("webSocketDebuggerUrl", "")) if target else ""
            if ws_url:
                try:
                    js = """
                    (() => {
                        const labels = ['Got it', 'Dismiss', '知道了', '我知道了', '关闭'];
                        for (const btn of document.querySelectorAll('button')) {
                            if (labels.includes((btn.innerText || '').trim())) { btn.click(); return true; }
                        }
                        return false;
                    })()
                    """
                    return bool(_cdp_eval(ws_url, js))
                except Exception:
                    return False
            return False

        # System browser mode: UIA check on the Meet window
        try:
            import uiautomation as auto

            with auto.UIAutomationInitializerInThread():
                for w in windows:
                    if w.is_minimized:
                        continue
                    root = auto.ControlFromHandle(w.hwnd)
                    if not root:
                        continue
                    for lbl in ("Got it", "我知道了", "知道了", "Dismiss"):
                        btn = root.ButtonControl(Name=lbl, searchDepth=7)
                        if btn.Exists(0.08):
                            btn.Click()
                            return True
        except Exception:
            pass
        return False

    def leave_meeting(self) -> bool:
        if self.browser_mode == "isolated_browser":
            target = self.detector._find_meet_cdp_target()
            ws_url = str(target.get("webSocketDebuggerUrl", "")) if target else ""
            if ws_url:
                try:
                    js = """
                    (() => {
                        const btn = document.querySelector(
                            'button[aria-label*="Leave call"], button[aria-label*="退出通话"], button[aria-label*="离开通话"]'
                        );
                        if (btn) { btn.click(); return true; }
                        return false;
                    })()
                    """
                    return bool(_cdp_eval(ws_url, js))
                except Exception:
                    pass
        snap = self.detector.inspect()
        if snap.meeting_window:
            try:
                import uiautomation as auto

                with auto.UIAutomationInitializerInThread():
                    _bring_window_to_front(snap.meeting_window.hwnd)
                    root = auto.ControlFromHandle(snap.meeting_window.hwnd)
                    if root:
                        for lbl in ("Leave call", "退出通话", "离开通话"):
                            btn = root.ButtonControl(SubName=lbl, searchDepth=8)
                            if btn.Exists(0.3):
                                btn.Click()
                                return True
            except Exception as exc:
                logger.warning("Google Meet UIA leave failed: %s", exc)
        return False
