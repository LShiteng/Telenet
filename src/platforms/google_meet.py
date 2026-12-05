"""Google Meet Web driver using an isolated local Edge/Chrome App window + CDP."""

from __future__ import annotations

import json
import logging
import subprocess
import time
import urllib.request
from pathlib import Path

import psutil
import websocket

from src.storage.config import DATA_DIR
from src.wemeet.detector import (
    WeMeetClientState,
    WeMeetSnapshot,
    WindowInfo,
    enumerate_windows_for_pids,
)

logger = logging.getLogger(__name__)

MEET_PROFILE_DIR = DATA_DIR / "meet_browser_profile"
GOOGLE_LOGIN_URL = "https://accounts.google.com/"
GOOGLE_MEET_HOME_URL = "https://meet.google.com/"


def _cdp_list_targets(port: int) -> list[dict[str, object]]:
    url = f"http://127.0.0.1:{port}/json/list"
    try:
        with urllib.request.urlopen(url, timeout=1.2) as resp:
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


def _find_isolated_meet_browser_pids(profile_dir: Path) -> dict[int, str]:
    """Find browser PIDs launched with our dedicated Meet user-data-dir (zero conflict with main browser)."""
    target_str = str(profile_dir.resolve()).lower()
    pids: dict[int, str] = {}
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            name = (proc.info.get("name") or "").strip()
            if name.lower() not in ("msedge.exe", "chrome.exe"):
                continue
            cmdline = " ".join(proc.info.get("cmdline") or []).lower()
            if target_str in cmdline or "meet_browser_profile" in cmdline:
                pids[int(proc.info["pid"])] = name
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return pids


class GoogleMeetDetector:
    """Detects active Google Meet sessions in the isolated Edge/Chrome app window."""

    def __init__(
        self,
        cdp_port: int = 9229,
        profile_dir: Path | None = None,
    ) -> None:
        self.cdp_port = cdp_port
        self.profile_dir = profile_dir or MEET_PROFILE_DIR

    def _find_meet_cdp_target(self) -> dict[str, object] | None:
        for t in _cdp_list_targets(self.cdp_port):
            if t.get("type") == "page" and "meet.google.com" in str(t.get("url", "")).lower():
                return t
        return None

    def inspect(self) -> WeMeetSnapshot:
        pid_map = _find_isolated_meet_browser_pids(self.profile_dir)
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
                    const waitingTokens = ['Asking to be let in', '正在请求加入', 'You will join the call when someone lets you in'];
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

        # Fallback if CDP unavailable but Meet room title is visible
        if best_win and "meet - " in best_win.title.lower():
            return WeMeetSnapshot(
                state=WeMeetClientState.IN_MEETING,
                pids=list(pid_map.keys()),
                windows=windows,
                meeting_window=best_win,
                meeting_code=code,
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
    """Launches isolated Edge/Chrome app window, persists Google login, and auto-joins via CDP."""

    def __init__(
        self,
        browser_exe: str,
        *,
        cdp_port: int = 9229,
        profile_dir: Path | None = None,
        detector: GoogleMeetDetector | None = None,
    ) -> None:
        self.browser_exe = browser_exe
        self.cdp_port = cdp_port
        self.profile_dir = profile_dir or MEET_PROFILE_DIR
        self.detector = detector or GoogleMeetDetector(
            cdp_port=cdp_port, profile_dir=self.profile_dir
        )

    def _launch_app_window(self, url: str) -> None:
        exe = Path(self.browser_exe)
        if not exe.is_file():
            raise FileNotFoundError(
                f"未找到用于 Google Meet 的浏览器（Edge/Chrome）: {self.browser_exe}"
            )
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            str(exe),
            f"--user-data-dir={self.profile_dir}",
            f"--remote-debugging-port={self.cdp_port}",
            f"--app={url}",
            "--window-size=1280,760",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=TranslateUI",
        ]
        logger.info("Launching isolated Google Meet browser (%s) -> %s", exe.name, url)
        subprocess.Popen(cmd)

    def open_google_login(self) -> None:
        """Open isolated browser window so user logs into Google ONCE and persists forever."""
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
            if snap.state == WeMeetClientState.IN_MEETING:
                return snap

            target = self.detector._find_meet_cdp_target()
            ws_url = str(target.get("webSocketDebuggerUrl", "")) if target else ""
            if not ws_url:
                continue

            try:
                if not media_configured and (mute_mic or disable_camera):
                    js_media = f"""
                    (() => {{
                        const wantMuteMic = {str(mute_mic).lower()};
                        const wantDisableCam = {str(disable_camera).lower()};
                        let changed = false;
                        document.querySelectorAll('div[role="button"], button').forEach(el => {{
                            const lbl = (el.getAttribute('aria-label') || '').toLowerCase();
                            const muted = el.getAttribute('data-is-muted');
                            if (wantMuteMic && (lbl.includes('microphone') || lbl.includes('麦克风')) && muted === 'false') {{
                                el.click();
                                changed = true;
                            }}
                            if (wantDisableCam && (lbl.includes('camera') || lbl.includes('摄像头')) && muted === 'false') {{
                                el.click();
                                changed = true;
                            }}
                        }});
                        return changed;
                    }})()
                    """
                    if _cdp_eval(ws_url, js_media):
                        media_configured = True
                        time.sleep(0.5)

                if not join_clicked:
                    js_join = """
                    (() => {
                        const targets = ['Join now', 'Ask to join', 'Switch here', '立即加入', '请求加入', '切换至此设备'];
                        for (const btn of document.querySelectorAll('button')) {
                            const txt = (btn.innerText || '').trim();
                            if (targets.some(t => txt.includes(t))) {
                                btn.click();
                                return txt;
                            }
                        }
                        return '';
                    })()
                    """
                    clicked = _cdp_eval(ws_url, js_join)
                    if clicked:
                        logger.info("Clicked Google Meet join button via CDP: %s", clicked)
                        join_clicked = True
            except Exception as exc:
                logger.debug("Google Meet CDP join step skipped: %s", exc)

        return self.detector.inspect()

    def dismiss_recording_notice_popup(self, _windows: list[WindowInfo]) -> bool:
        target = self.detector._find_meet_cdp_target()
        ws_url = str(target.get("webSocketDebuggerUrl", "")) if target else ""
        if not ws_url:
            return False
        try:
            js = """
            (() => {
                const labels = ['Got it', 'Dismiss', '知道了', '我知道了', '关闭'];
                for (const btn of document.querySelectorAll('button')) {
                    const txt = (btn.innerText || '').trim();
                    if (labels.includes(txt)) {
                        btn.click();
                        return true;
                    }
                }
                return false;
            })()
            """
            return bool(_cdp_eval(ws_url, js))
        except Exception:
            return False

    def leave_meeting(self) -> bool:
        target = self.detector._find_meet_cdp_target()
        ws_url = str(target.get("webSocketDebuggerUrl", "")) if target else ""
        if not ws_url:
            return True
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
        except Exception as exc:
            logger.warning("Google Meet leave_meeting failed: %s", exc)
            return False
