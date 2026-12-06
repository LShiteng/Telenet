"""Central state machine coordinating scheduled joins, auto-watch, OBS, and remuxing."""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from PySide6.QtCore import QObject, Signal

from src.core.power import PowerGuard
from src.platforms import PLATFORM_LABELS
from src.platforms.google_meet import GoogleMeetController, GoogleMeetDetector
from src.platforms.parser import parse_meeting_input
from src.platforms.zoom import ZoomController, ZoomDetector
from src.recorder.obs_controller import OBSController
from src.recorder.remuxer import (
    build_output_mp4_path,
    export_bookmarks_markdown,
    remux_mkv_to_mp4,
)
from src.storage.config import AppSettings, SettingsManager
from src.storage.database import Account, Database, MeetingTask, RecordingRecord
from src.wemeet.controller import WeMeetController
from src.wemeet.detector import (
    WeMeetClientState,
    WeMeetDetector,
    WeMeetSnapshot,
    WindowInfo,
)
from src.wemeet.window_ops import (
    apply_non_intrusive_placement,
    get_foreground_hwnd,
)

logger = logging.getLogger(__name__)


class RecorderState(str, Enum):
    IDLE = "idle"
    ENSURING_LOGIN = "ensuring_login"
    WAITING_USER_LOGIN = "waiting_user_login"
    JOINING = "joining"
    RECORDING = "recording"
    FINALIZING = "finalizing"


@dataclass
class ActiveSession:
    recording: RecordingRecord
    task: MeetingTask | None
    trigger_source: str
    started_monotonic: float
    max_duration_seconds: float | None
    auto_leave_on_end: bool
    platform: str = "wemeet"
    last_bound_hwnd: int = 0
    last_bound_title: str = ""
    last_bound_area: int = 0
    started_in_meeting: bool = True
    not_in_meeting_since: float | None = None
    bookmarks: list[dict[str, object]] = field(default_factory=list)


class RecordingOrchestrator(QObject):
    """Coordinates background watcher, scheduler, WeMeet automation, and OBS recording."""

    state_changed = Signal(str, str)  # (state_value, human_message)
    wemeet_status_updated = Signal(object)  # WeMeetSnapshot
    recording_tick = Signal(int, str, str)  # (elapsed_seconds, title, trigger_source)
    audio_level_updated = Signal(float)  # normalized 0.0..1.0 real-time OBS audio peak
    bookmark_added = Signal(dict)  # {"sec": int, "ts": str, "note": str}
    tasks_updated = Signal()
    recordings_updated = Signal()
    accounts_updated = Signal()
    account_verify_finished = Signal(bool, str)  # (ok, message)
    login_required = Signal(str)  # emitted when QR/client login dialog should pop up
    notification = Signal(str, str)  # (title, message)
    log_message = Signal(str)

    def __init__(
        self,
        *,
        settings_manager: SettingsManager,
        db: Database,
        detector: WeMeetDetector | None = None,
        wemeet_ctrl: WeMeetController | None = None,
        zoom_detector: ZoomDetector | None = None,
        zoom_ctrl: ZoomController | None = None,
        google_meet_detector: GoogleMeetDetector | None = None,
        google_meet_ctrl: GoogleMeetController | None = None,
        obs_ctrl: OBSController | None = None,
        power_guard: PowerGuard | None = None,
    ) -> None:
        super().__init__()
        self.settings_manager = settings_manager
        self.settings: AppSettings = settings_manager.load()
        self.db = db
        self.detector = detector or WeMeetDetector()
        self.wemeet = wemeet_ctrl or WeMeetController(
            self.settings.wemeet_exe, detector=self.detector
        )
        self.zoom_detector = zoom_detector or ZoomDetector()
        self.zoom = zoom_ctrl or ZoomController(
            self.settings.zoom_exe, detector=self.zoom_detector
        )
        self.google_meet_detector = google_meet_detector or GoogleMeetDetector(
            browser_mode=self.settings.meet_browser_mode,
            cdp_port=self.settings.meet_cdp_port,
        )
        self.google_meet = google_meet_ctrl or GoogleMeetController(
            self.settings.meet_browser_exe,
            browser_mode=self.settings.meet_browser_mode,
            cdp_port=self.settings.meet_cdp_port,
            detector=self.google_meet_detector,
        )
        self.obs = obs_ctrl or OBSController(self.settings)
        self.power_guard = power_guard or PowerGuard()

        self._lock = threading.RLock()
        self._state = RecorderState.IDLE
        self._session: ActiveSession | None = None
        self._stop_event = threading.Event()
        self._stop_recording_requested = False
        self._leave_on_manual_stop = False
        self._consecutive_in_meeting: dict[str, int] = {
            "wemeet": 0,
            "zoom": 0,
            "google_meet": 0,
        }
        self._popup_check_counter = 0
        self._pinned_preview_window: WindowInfo | None = None
        self._pinned_monitor_mode: bool = False
        self._watch_thread: threading.Thread | None = None
        self._scheduler = BackgroundScheduler(timezone=datetime.now().astimezone().tzinfo)

    @property
    def state(self) -> RecorderState:
        with self._lock:
            return self._state

    @property
    def active_session(self) -> ActiveSession | None:
        with self._lock:
            return self._session

    def _set_state(self, new_state: RecorderState, message: str) -> None:
        with self._lock:
            self._state = new_state
        self._log(f"[状态] {new_state.value}: {message}")
        self.state_changed.emit(new_state.value, message)

    def _log(self, msg: str) -> None:
        logger.info(msg)
        self.log_message.emit(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")

    # ---------------- Lifecycle ----------------

    def start(self) -> None:
        if not self._scheduler.running:
            self._scheduler.start()
        self.reload_scheduler()
        if self._watch_thread is None or not self._watch_thread.is_alive():
            self._stop_event.clear()
            self._watch_thread = threading.Thread(
                target=self._watch_loop, name="WeMeetWatchLoop", daemon=True
            )
            self._watch_thread.start()
        self._log("后台调度与腾讯会议监听器已启动。")

    def shutdown(self) -> None:
        self._stop_event.set()
        if self.state == RecorderState.RECORDING:
            self.stop_current_recording(leave_meeting=False)
            time.sleep(1.5)
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)
        self.power_guard.release()
        self.obs.disconnect()

    def apply_settings(self, new_settings: AppSettings) -> None:
        self.settings = new_settings
        self.settings_manager.save(new_settings)
        self.wemeet.wemeet_exe = new_settings.wemeet_exe
        self.zoom.zoom_exe = new_settings.zoom_exe
        self.google_meet.browser_exe = new_settings.meet_browser_exe
        self.google_meet.browser_mode = new_settings.meet_browser_mode
        self.google_meet.cdp_port = new_settings.meet_cdp_port
        self.google_meet_detector.browser_mode = new_settings.meet_browser_mode
        self.google_meet_detector.cdp_port = new_settings.meet_cdp_port
        self.obs.update_settings(new_settings)
        self.reload_scheduler()
        self._log("设置已保存并生效。")

    def _inspect_platform(self, platform: str) -> WeMeetSnapshot:
        if platform == "zoom":
            return self.zoom_detector.inspect()
        if platform == "google_meet":
            return self.google_meet_detector.inspect()
        return self.detector.inspect()

    def _leave_platform(self, platform: str) -> bool:
        if platform == "zoom":
            return self.zoom.leave_meeting()
        if platform == "google_meet":
            return self.google_meet.leave_meeting()
        return self.wemeet.leave_meeting()

    def _dismiss_platform_popup(self, platform: str, windows: list[WindowInfo]) -> bool:
        if platform == "zoom":
            return self.zoom.dismiss_recording_notice_popup(windows)
        if platform == "google_meet":
            return self.google_meet.dismiss_recording_notice_popup(windows)
        return self.wemeet.dismiss_recording_notice_popup(windows)

    def list_all_meeting_windows(self) -> list[tuple[str, WindowInfo]]:
        """Enumerate visible windows across Tencent Meeting, Zoom, and Google Meet."""
        items: list[tuple[str, WindowInfo]] = []
        for plat in ("wemeet", "zoom", "google_meet"):
            try:
                snap = self._inspect_platform(plat)
                for w in snap.windows:
                    items.append((plat, w))
            except Exception:
                continue
        return items

    def open_google_meet_login(self) -> None:
        self.google_meet.open_google_login()
        self._log("已打开 Google Meet 独立浏览器窗口，请登录一次 Google 账号即可持久化复用。")

    def set_auto_watch_enabled(self, enabled: bool) -> None:
        self.settings.auto_watch_enabled = enabled
        self.settings_manager.save(self.settings)
        self._log(f"手动入会后台自动监听已{'开启' if enabled else '暂停'}。")

    # ---------------- Scheduling ----------------

    def reload_scheduler(self) -> None:
        if not self._scheduler.running:
            return
        self._scheduler.remove_all_jobs()
        now = datetime.now()
        lead = timedelta(seconds=max(0, self.settings.pre_join_seconds))

        for task in self.db.list_tasks(include_finished=False):
            if task.status != "pending" or task.id is None:
                continue
            if task.trigger_type == "once" and task.start_time:
                try:
                    dt = datetime.strptime(task.start_time, "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    continue
                run_at = dt - lead
                if run_at < now - timedelta(minutes=10):
                    # Past missed window
                    continue
                if run_at < now:
                    run_at = now + timedelta(seconds=2)
                self._scheduler.add_job(
                    self._dispatch_scheduled_task,
                    trigger=DateTrigger(run_date=run_at),
                    args=[task.id],
                    id=f"task_{task.id}",
                    replace_existing=True,
                )
            elif task.trigger_type == "weekly" and task.start_time and task.weekday is not None:
                try:
                    t = datetime.strptime(task.start_time, "%H:%M")
                except ValueError:
                    try:
                        t = datetime.strptime(task.start_time, "%Y-%m-%d %H:%M:%S")
                    except ValueError:
                        continue
                # Subtract lead time
                dummy = datetime(2026, 1, 5 + int(task.weekday), t.hour, t.minute) - lead
                cron_dow = dummy.weekday()  # 0=Mon..6=Sun
                self._scheduler.add_job(
                    self._dispatch_scheduled_task,
                    trigger=CronTrigger(
                        day_of_week=cron_dow, hour=dummy.hour, minute=dummy.minute
                    ),
                    args=[task.id],
                    id=f"task_{task.id}",
                    replace_existing=True,
                )

    def _dispatch_scheduled_task(self, task_id: int) -> None:
        task = self.db.get_task(task_id)
        if not task or task.status != "pending":
            return
        threading.Thread(
            target=self.execute_meeting_task,
            args=(task, "scheduled"),
            name=f"TaskRunner-{task_id}",
            daemon=True,
        ).start()

    def trigger_immediate_join(
        self,
        *,
        title: str,
        meeting_code: str,
        meeting_password: str = "",
        platform: str = "auto",
        meeting_url: str = "",
        account_id: int | None = None,
        max_duration_minutes: int = 180,
        mute_mic: bool = True,
        disable_camera: bool = True,
        auto_leave_on_end: bool = True,
    ) -> MeetingTask:
        parsed = parse_meeting_input(
            meeting_url or meeting_code,
            explicit_platform=platform,
            explicit_password=meeting_password,
        )
        plat_name = PLATFORM_LABELS.get(parsed.platform, parsed.platform)
        task = self.db.create_task(
            title=title or f"{plat_name}_{parsed.meeting_code}",
            meeting_code=parsed.meeting_code,
            meeting_password=parsed.meeting_password,
            platform=parsed.platform,
            meeting_url=parsed.meeting_url,
            account_id=account_id,
            trigger_type="immediate",
            start_time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            max_duration_minutes=max_duration_minutes,
            mute_mic=mute_mic,
            disable_camera=disable_camera,
            auto_leave_on_end=auto_leave_on_end,
        )
        self.tasks_updated.emit()
        threading.Thread(
            target=self.execute_meeting_task,
            args=(task, "immediate"),
            name=f"ImmediateTask-{task.id}",
            daemon=True,
        ).start()
        return task

    def mark_session_persisted(self, account_id: int | None = None) -> None:
        """Persist verified login state so future launches silently reuse the client session."""
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.settings.session_persisted = True
        self.settings.last_login_verified_at = now_str
        self.settings_manager.save(self.settings)

        acc = (
            self.db.get_account(account_id)
            if account_id is not None
            else self.db.get_default_account()
        )
        if acc is None:
            acc = self.db.upsert_account(
                alias="本机已登录账号",
                identifier="客户端持久化会话",
                login_mode="client_session",
                is_default=True,
            )
        if acc.id is not None:
            self.db.mark_account_verified(acc.id)
        self.accounts_updated.emit()

    def clear_persisted_session(self) -> None:
        self.settings.session_persisted = False
        self.settings_manager.save(self.settings)

    def ensure_background_client_session_async(self) -> None:
        """Silently launch Tencent Meeting in background if user already persisted login before."""
        if not self.settings.session_persisted:
            return

        def _worker() -> None:
            try:
                snap = self.detector.inspect()
                if snap.state == WeMeetClientState.NOT_RUNNING:
                    self._log("检测到已保存持久化登录态，正在后台静默拉起腾讯会议复用会话...")
                    snap = self.wemeet.launch_client(timeout_seconds=15.0)
                    self.wemeet_status_updated.emit(snap)
                if snap.state == WeMeetClientState.LOGGED_OUT:
                    self.clear_persisted_session()
                    self.login_required.emit(
                        "检测到腾讯会议本地登录会话已过期，请重新扫码登录一次以恢复持久化。"
                    )
            except Exception as exc:
                logger.debug("Background session warm-up skipped: %s", exc)

        threading.Thread(target=_worker, name="SessionWarmupWorker", daemon=True).start()

    # ---------------- Account Verification ----------------

    def verify_account_login_async(self, account_id: int | None = None) -> None:
        threading.Thread(
            target=self._verify_account_login_worker,
            args=(account_id,),
            name="AccountVerifyWorker",
            daemon=True,
        ).start()

    def _verify_account_login_worker(self, account_id: int | None) -> None:
        account: Account | None = (
            self.db.get_account(account_id)
            if account_id is not None
            else self.db.get_default_account()
        )
        self._log(
            f"正在检测腾讯会议客户端登录状态（账号: {account.alias if account else '默认客户端'}）..."
        )
        try:
            snap = self.wemeet.ensure_logged_in(
                account,
                on_user_action_required=lambda msg: self.notification.emit(
                    "需要完成腾讯会议登录", msg
                ),
                wait_timeout_seconds=120.0,
                bring_to_front=True,
            )
            self.wemeet_status_updated.emit(snap)
            if snap.state in (
                WeMeetClientState.LOGGED_IN_IDLE,
                WeMeetClientState.IN_MEETING,
                WeMeetClientState.WAITING_ROOM,
            ):
                self.mark_session_persisted(account.id if account else None)
                msg = f"腾讯会议登录态已持久化就绪：{snap.detail}"
                self._log(msg)
                self.notification.emit("账号登录已持久化", msg)
                self.account_verify_finished.emit(True, msg)
            else:
                msg = f"登录态尚未就绪：{snap.detail}"
                self._log(msg)
                self.notification.emit("登录未完成", msg)
                self.account_verify_finished.emit(False, msg)
        except Exception as exc:
            msg = f"检测账号登录失败: {exc}"
            self._log(msg)
            self.notification.emit("账号检测失败", str(exc))
            self.account_verify_finished.emit(False, msg)

    def start_manual_recording_now(self) -> None:
        """Immediately start recording the active Tencent Meeting window on demand."""
        threading.Thread(
            target=self._manual_record_worker,
            name="ManualRecordStarter",
            daemon=True,
        ).start()

    def _manual_record_worker(self) -> None:
        if self.state != RecorderState.IDLE:
            self.notification.emit("无法重复开录", "当前已在录屏或执行任务中。")
            return
        try:
            # Prefer whichever platform is currently in a meeting
            chosen_platform = "wemeet"
            chosen_snap = self.detector.inspect()
            for plat in ("wemeet", "zoom", "google_meet"):
                sn = self._inspect_platform(plat)
                if sn.state == WeMeetClientState.IN_MEETING:
                    chosen_platform = plat
                    chosen_snap = sn
                    break
            target_win = chosen_snap.meeting_window or (
                max(chosen_snap.windows, key=lambda w: w.area)
                if chosen_snap.windows
                else None
            )
            plat_label = PLATFORM_LABELS.get(chosen_platform, chosen_platform)
            title = (
                (target_win.title if target_win and target_win.title else "")
                or f"{plat_label}手动录屏"
            )
            self._begin_recording_session(
                window=target_win,
                title=title,
                meeting_code=chosen_snap.meeting_code,
                trigger_source="manual",
                platform=chosen_platform,
                task=None,
                max_duration_seconds=None,
                auto_leave_on_end=False,
            )
        except Exception as exc:
            self._log(f"手动开始录屏失败: {exc}")
            self.notification.emit("手动录屏失败", str(exc))

    # ---------------- Task Execution ----------------

    def execute_meeting_task(self, task: MeetingTask, trigger_source: str) -> None:
        with self._lock:
            if self._state != RecorderState.IDLE:
                msg = f"当前状态为 {self._state.value}，跳过任务「{task.title}」"
                self._log(msg)
                if task.id is not None and task.trigger_type != "weekly":
                    self.db.update_task_status(task.id, "failed", msg)
                    self.tasks_updated.emit()
                return
            self._state = RecorderState.ENSURING_LOGIN

        if task.id is not None:
            self.db.update_task_status(task.id, "running")
            self.tasks_updated.emit()

        if self.settings.prevent_sleep_while_recording:
            self.power_guard.acquire()

        previous_fg_hwnd = get_foreground_hwnd()
        platform = task.platform or "wemeet"
        plat_label = PLATFORM_LABELS.get(platform, platform)
        account = (
            self.db.get_account(task.account_id)
            if task.account_id is not None
            else self.db.get_default_account()
        )

        try:
            if platform == "wemeet":
                self._set_state(
                    RecorderState.ENSURING_LOGIN, f"准备账号并启动腾讯会议（{task.title}）"
                )

                def _on_login_prompt(msg: str) -> None:
                    self._set_state(RecorderState.WAITING_USER_LOGIN, msg)
                    self.login_required.emit(msg)
                    self.notification.emit("腾讯会议需要扫码登录", msg)

                snap = self.wemeet.ensure_logged_in(
                    account,
                    on_user_action_required=_on_login_prompt,
                    wait_timeout_seconds=180.0,
                )
                if snap.state not in (
                    WeMeetClientState.LOGGED_IN_IDLE,
                    WeMeetClientState.IN_MEETING,
                    WeMeetClientState.WAITING_ROOM,
                ):
                    raise RuntimeError(f"腾讯会议未完成登录，无法自动入会: {snap.detail}")

                self.mark_session_persisted(account.id if account else None)

                self._set_state(
                    RecorderState.JOINING,
                    f"正在自动加入腾讯会议 {task.meeting_code}（{task.title}）...",
                )
                snap = self.wemeet.join_meeting(
                    meeting_code=task.meeting_code,
                    meeting_password=task.get_meeting_password(),
                    display_name=account.display_name if account else "",
                    mute_mic=task.mute_mic,
                    disable_camera=task.disable_camera,
                    join_timeout_seconds=120.0,
                )
            elif platform == "zoom":
                self._set_state(
                    RecorderState.JOINING,
                    f"正在自动加入 Zoom 会议 {task.meeting_code}（{task.title}）...",
                )
                snap = self.zoom.join_meeting(
                    meeting_code=task.meeting_code,
                    meeting_password=task.get_meeting_password(),
                    meeting_url=task.meeting_url,
                    display_name=account.display_name if account else "",
                    join_timeout_seconds=120.0,
                )
            elif platform == "google_meet":
                self._set_state(
                    RecorderState.JOINING,
                    f"正在独立浏览器中打开 Google Meet（{task.title}）...",
                )
                meet_url = task.meeting_url or f"https://meet.google.com/{task.meeting_code}"
                snap = self.google_meet.join_meeting(
                    meeting_url=meet_url,
                    mute_mic=task.mute_mic,
                    disable_camera=task.disable_camera,
                    join_timeout_seconds=120.0,
                )
            else:
                raise RuntimeError(f"不支持的会议平台: {platform}")

            if snap.state != WeMeetClientState.IN_MEETING:
                raise RuntimeError(
                    f"未能成功进入 {plat_label} 会议室（当前状态: {snap.state.value}）"
                )

            self._begin_recording_session(
                window=snap.meeting_window,
                title=task.title,
                meeting_code=task.meeting_code or snap.meeting_code,
                trigger_source=trigger_source,
                platform=platform,
                task=task,
                max_duration_seconds=float(task.max_duration_minutes * 60)
                if task.max_duration_minutes > 0
                else None,
                auto_leave_on_end=task.auto_leave_on_end,
            )
            if snap.meeting_window and self.settings.non_intrusive_mode != "none":
                placement_msg = apply_non_intrusive_placement(
                    snap.meeting_window.hwnd,
                    mode=self.settings.non_intrusive_mode,
                    previous_foreground_hwnd=previous_fg_hwnd,
                )
                self._log(f"[无感防打扰] {placement_msg}")
        except Exception as exc:
            err_msg = str(exc)
            self._log(f"任务「{task.title}」执行失败: {err_msg}")
            if task.id is not None:
                next_status = "pending" if task.trigger_type == "weekly" else "failed"
                self.db.update_task_status(task.id, next_status, err_msg)
                self.tasks_updated.emit()
            self.power_guard.release()
            self._set_state(RecorderState.IDLE, f"空闲（上次任务失败: {err_msg}）")
            self.notification.emit("自动入会录屏失败", f"{task.title}: {err_msg}")

    # ---------------- Recording Session Start / Stop ----------------

    def _begin_recording_session(
        self,
        *,
        window: WindowInfo | None,
        title: str,
        meeting_code: str,
        trigger_source: str,
        platform: str = "wemeet",
        task: MeetingTask | None,
        max_duration_seconds: float | None,
        auto_leave_on_end: bool,
    ) -> None:
        if self.settings.prevent_sleep_while_recording:
            self.power_guard.acquire()

        self.obs.bind_wemeet_sources(window)
        self.obs.start_recording(self.settings.ensure_output_dir())

        rec = self.db.create_recording(
            task_id=task.id if task else None,
            title=title,
            meeting_code=meeting_code,
            trigger_source=trigger_source,
            platform=platform,
        )
        self.recordings_updated.emit()

        with self._lock:
            self._stop_recording_requested = False
            self._leave_on_manual_stop = False
            self._popup_check_counter = 0
            self._session = ActiveSession(
                recording=rec,
                task=task,
                trigger_source=trigger_source,
                started_monotonic=time.monotonic(),
                max_duration_seconds=max_duration_seconds,
                auto_leave_on_end=auto_leave_on_end,
                platform=platform,
                last_bound_hwnd=window.hwnd if window else 0,
                last_bound_title=window.title if window else "",
                last_bound_area=window.area if window else 0,
                started_in_meeting=(trigger_source != "manual" or window is not None),
            )

        plat_label = PLATFORM_LABELS.get(platform, platform)
        if hasattr(self.obs, "start_audio_meter"):
            try:
                self.obs.start_audio_meter(lambda lvl: self.audio_level_updated.emit(lvl))
            except Exception:
                pass
        self._set_state(RecorderState.RECORDING, f"正在录制 [{plat_label}]：{title}")
        self.notification.emit("已自动开始录屏", f"[{plat_label}] 「{title}」正在录制至本地。")

    def add_recording_bookmark(self, note: str = "") -> dict[str, object] | None:
        """Drop a timestamped highlight bookmark into the active recording session."""
        with self._lock:
            session = self._session
            if session is None or self._state != RecorderState.RECORDING:
                return None
            sec = int(max(0.0, time.monotonic() - session.started_monotonic))
            h, rem = divmod(sec, 3600)
            m, s = divmod(rem, 60)
            ts = f"{h:02d}:{m:02d}:{s:02d}"
            entry: dict[str, object] = {
                "sec": sec,
                "ts": ts,
                "note": note.strip() or f"重点标记 #{len(session.bookmarks) + 1}",
            }
            session.bookmarks.append(entry)
            bookmarks_copy = list(session.bookmarks)
            rec_id = session.recording.id

        if rec_id is not None:
            self.db.update_recording_bookmarks(rec_id, bookmarks_copy)
        self._log(f"[重点标记] {ts} - {entry['note']}")
        self.bookmark_added.emit(entry)
        return entry

    def get_next_scheduled_summary(self) -> str:
        """Return human-readable summary & countdown for the next pending scheduled meeting."""
        now = datetime.now()
        upcoming: list[tuple[datetime, MeetingTask]] = []
        for task in self.db.list_tasks(include_finished=False):
            if task.status != "pending":
                continue
            dt: datetime | None = None
            if task.trigger_type == "once" and task.start_time:
                try:
                    dt = datetime.strptime(task.start_time, "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    dt = None
            elif task.trigger_type == "weekly" and task.start_time and task.weekday is not None:
                try:
                    t = datetime.strptime(task.start_time, "%H:%M")
                    days_ahead = (int(task.weekday) - now.weekday()) % 7
                    candidate = now.replace(
                        hour=t.hour, minute=t.minute, second=0, microsecond=0
                    ) + timedelta(days=days_ahead)
                    if candidate < now:
                        candidate += timedelta(days=7)
                    dt = candidate
                except ValueError:
                    dt = None
            if dt is not None and dt >= now - timedelta(minutes=2):
                upcoming.append((dt, task))

        if not upcoming:
            return "暂无待执行定时会议"
        upcoming.sort(key=lambda x: x[0])
        next_dt, next_task = upcoming[0]
        diff_min = max(0, int((next_dt - now).total_seconds() // 60))
        if diff_min >= 60:
            hrs, mins = divmod(diff_min, 60)
            eta = f"{hrs}小时{mins}分后"
        elif diff_min > 0:
            eta = f"{diff_min}分钟后"
        else:
            eta = "即将开始"
        return f"下场：{next_dt.strftime('%m-%d %H:%M')} · {next_task.title[:10]}（{eta}）"

    def stop_current_recording(self, leave_meeting: bool = False) -> None:
        with self._lock:
            if self._state != RecorderState.RECORDING:
                return
            self._stop_recording_requested = True
            self._leave_on_manual_stop = leave_meeting
        self._log("已收到手动停止录屏指令，正在结束录制...")

    def _finalize_active_session(self, *, reason: str, should_leave: bool) -> None:
        with self._lock:
            session = self._session
            if session is None:
                return
            self._session = None
            self._stop_recording_requested = False
            self._leave_on_manual_stop = False

        if hasattr(self.obs, "stop_audio_meter"):
            try:
                self.obs.stop_audio_meter()
            except Exception:
                pass
        self.audio_level_updated.emit(0.0)

        self._set_state(RecorderState.FINALIZING, f"正在保存并转封装录屏（{reason}）...")

        raw_mkv: Path | None = None
        mp4_path_str = ""
        duration_sec = max(0.0, time.monotonic() - session.started_monotonic)
        file_size = 0
        final_status = "completed"
        err_msg = ""

        try:
            raw_mkv = self.obs.stop_recording()
            # Wait briefly for OBS to flush MKV file trailer
            if raw_mkv:
                for _ in range(15):
                    if raw_mkv.is_file() and raw_mkv.stat().st_size > 0:
                        break
                    time.sleep(0.5)

            if should_leave:
                plat_label = PLATFORM_LABELS.get(session.platform, session.platform)
                self._log(f"按任务策略自动离开 {plat_label} 会议...")
                self._leave_platform(session.platform)

            if raw_mkv and raw_mkv.is_file():
                target_mp4 = build_output_mp4_path(
                    self.settings.ensure_output_dir(),
                    title=session.recording.title,
                    meeting_code=session.recording.meeting_code,
                )
                remux_res = remux_mkv_to_mp4(
                    ffmpeg_exe=self.settings.ffmpeg_exe,
                    ffprobe_exe=self.settings.ffprobe_exe,
                    raw_mkv_path=raw_mkv,
                    target_mp4_path=target_mp4,
                    delete_source=not self.settings.keep_raw_mkv,
                )
                mp4_path_str = str(remux_res.mp4_path)
                if remux_res.duration_seconds > 0:
                    duration_sec = remux_res.duration_seconds
                file_size = remux_res.file_size_bytes
            else:
                final_status = "failed"
                err_msg = "OBS 未返回有效录制文件"
        except Exception as exc:
            final_status = "failed"
            err_msg = str(exc)
            self._log(f"录屏保存/转封装异常: {err_msg}")
        finally:
            bookmarks_payload = json.dumps(session.bookmarks, ensure_ascii=False)
            if final_status == "completed" and mp4_path_str and session.bookmarks:
                try:
                    export_bookmarks_markdown(
                        Path(mp4_path_str), session.recording.title, session.bookmarks
                    )
                except Exception as exc:
                    logger.debug("Failed exporting bookmarks markdown: %s", exc)

            if session.recording.id is not None:
                self.db.finish_recording(
                    session.recording.id,
                    status=final_status,
                    raw_mkv_path=str(raw_mkv) if raw_mkv else "",
                    mp4_path=mp4_path_str,
                    duration_seconds=duration_sec,
                    file_size_bytes=file_size,
                    error_message=err_msg,
                    bookmarks_json=bookmarks_payload,
                )
                self.recordings_updated.emit()

            if session.task and session.task.id is not None:
                task_status = (
                    "pending"
                    if session.task.trigger_type == "weekly"
                    else ("completed" if final_status == "completed" else "failed")
                )
                self.db.update_task_status(session.task.id, task_status, err_msg)
                self.tasks_updated.emit()

            self.power_guard.release()
            self._set_state(RecorderState.IDLE, "空闲，等待定时任务或会议启动")
            if final_status == "completed":
                self.notification.emit(
                    "录屏已保存",
                    f"「{session.recording.title}」已保存至 {mp4_path_str}",
                )
            else:
                self.notification.emit("录屏保存失败", err_msg)

    # ---------------- Background Watch Loop ----------------

    def _watch_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.poll_once()
            except Exception as exc:
                logger.exception("Error in WeMeet watch loop: %s", exc)
            self._stop_event.wait(max(0.5, float(self.settings.poll_interval_seconds)))

    def poll_once(self) -> WeMeetSnapshot:
        """Execute a single multi-platform watcher tick (also directly callable in unit tests)."""
        wemeet_snap = self.detector.inspect()
        self.wemeet_status_updated.emit(wemeet_snap)
        current_state = self.state

        if current_state == RecorderState.IDLE:
            if self.settings.auto_watch_enabled:
                platform_checks: list[tuple[str, bool, WeMeetSnapshot | None]] = [
                    ("wemeet", self.settings.watch_wemeet, wemeet_snap),
                    ("zoom", self.settings.watch_zoom, None),
                    ("google_meet", self.settings.watch_google_meet, None),
                ]
                for plat, enabled, pre_snap in platform_checks:
                    if not enabled:
                        self._consecutive_in_meeting[plat] = 0
                        continue
                    snap = pre_snap if pre_snap is not None else self._inspect_platform(plat)
                    if snap.state == WeMeetClientState.IN_MEETING:
                        self._consecutive_in_meeting[plat] = (
                            self._consecutive_in_meeting.get(plat, 0) + 1
                        )
                        if self._consecutive_in_meeting[plat] >= 2:
                            for k in self._consecutive_in_meeting:
                                self._consecutive_in_meeting[k] = 0
                            win = snap.meeting_window
                            plat_label = PLATFORM_LABELS.get(plat, plat)
                            title = (win.title if win and win.title else "") or (
                                f"{plat_label}_{snap.meeting_code}"
                                if snap.meeting_code
                                else plat_label
                            )
                            self._log(
                                f"监听模式检测到 {plat_label} 手动入会：{title}，正在自动启动录屏..."
                            )
                            try:
                                self._begin_recording_session(
                                    window=win,
                                    title=title,
                                    meeting_code=snap.meeting_code,
                                    trigger_source="auto_watch",
                                    platform=plat,
                                    task=None,
                                    max_duration_seconds=None,
                                    auto_leave_on_end=False,
                                )
                            except Exception as exc:
                                self._log(f"监听模式启动录屏失败: {exc}")
                                self.notification.emit("自动录屏启动失败", str(exc))
                            break
                    else:
                        self._consecutive_in_meeting[plat] = 0
            else:
                for k in self._consecutive_in_meeting:
                    self._consecutive_in_meeting[k] = 0

        elif current_state == RecorderState.RECORDING:
            sess = self.active_session
            active_snap = (
                wemeet_snap
                if (sess is None or sess.platform == "wemeet")
                else self._inspect_platform(sess.platform)
            )
            self._handle_recording_tick(active_snap)

        return wemeet_snap

    def _handle_recording_tick(self, snap: WeMeetSnapshot) -> None:
        with self._lock:
            session = self._session
            manual_stop = self._stop_recording_requested
            leave_on_manual = self._leave_on_manual_stop
        if session is None:
            return

        now_mono = time.monotonic()
        elapsed = int(now_mono - session.started_monotonic)
        self.recording_tick.emit(elapsed, session.recording.title, session.trigger_source)

        # 1. Manual stop requested
        if manual_stop:
            self._finalize_active_session(
                reason="用户手动停止", should_leave=leave_on_manual
            )
            return

        # 2. Max duration exceeded (scheduled/immediate tasks)
        if (
            session.max_duration_seconds is not None
            and elapsed >= session.max_duration_seconds
        ):
            self._finalize_active_session(
                reason="已达预设最大时长", should_leave=session.auto_leave_on_end
            )
            return

        # 3. Auto-dismiss official "meeting is being recorded" popup every ~3 ticks
        if self.settings.auto_dismiss_recording_popup and (
            snap.windows or session.platform == "google_meet"
        ):
            self._popup_check_counter += 1
            if self._popup_check_counter % 3 == 0:
                if self._dismiss_platform_popup(session.platform, snap.windows):
                    plat_label = PLATFORM_LABELS.get(session.platform, session.platform)
                    self._log(f"已自动关闭 {plat_label} 官方录制提示弹框，防止遮挡画面。")

        # 4. Unified meeting-end detection & dynamic window rebind (applies to ALL modes)
        # 4a. Explicit "meeting ended / removed" dialog -> stop promptly
        if snap.meeting_ended_dialog:
            if session.not_in_meeting_since is None:
                session.not_in_meeting_since = now_mono
            elif (now_mono - session.not_in_meeting_since) >= min(2.0, self.settings.end_grace_seconds):
                self._finalize_active_session(
                    reason="检测到腾讯会议“会议已结束”提示", should_leave=False
                )
            return

        # 4b. Still actively in meeting -> keep recording & rebind if HWND/title changed
        if snap.state == WeMeetClientState.IN_MEETING:
            session.started_in_meeting = True
            session.not_in_meeting_since = None
            win = snap.meeting_window
            if win and (
                win.hwnd != session.last_bound_hwnd
                or win.title != session.last_bound_title
            ):
                try:
                    self.obs.bind_wemeet_sources(win)
                    session.last_bound_hwnd = win.hwnd
                    session.last_bound_title = win.title
                    session.last_bound_area = win.area
                    self._log(f"检测到会议窗口变化，已动态重绑画面：{win.title}")
                except Exception as exc:
                    logger.debug("Dynamic rebind failed: %s", exc)
            return

        # 4c. Client completely exited -> meeting ended
        if snap.state == WeMeetClientState.NOT_RUNNING:
            if session.not_in_meeting_since is None:
                session.not_in_meeting_since = now_mono
            elif (now_mono - session.not_in_meeting_since) >= self.settings.end_grace_seconds:
                self._finalize_active_session(
                    reason="检测到腾讯会议客户端已关闭", should_leave=False
                )
            return

        # 4d. Check whether our bound meeting window is still open and hasn't reverted to lobby
        bound_win = next(
            (w for w in snap.windows if session.last_bound_hwnd and w.hwnd == session.last_bound_hwnd),
            None,
        )
        reverted_to_lobby = bool(
            snap.lobby_confirmed
            or (
                bound_win is not None
                and session.last_bound_area > 0
                and bound_win.area < int(session.last_bound_area * 0.65)
            )
        )

        # In manual mode started before entering a meeting, wait until meeting window closes or lobby returns
        if bound_win is not None and not reverted_to_lobby and session.trigger_source == "manual":
            session.not_in_meeting_since = None
            return

        # For scheduled/immediate/auto_watch (or when bound meeting window closed / reverted to lobby):
        # stop recording automatically after end_grace_seconds!
        if bound_win is None or reverted_to_lobby or snap.state == WeMeetClientState.LOGGED_IN_IDLE:
            if session.not_in_meeting_since is None:
                session.not_in_meeting_since = now_mono
                self._log(
                    f"检测到会议可能已结束，等待 {self.settings.end_grace_seconds} 秒确认后自动结束录屏..."
                )
            elif (now_mono - session.not_in_meeting_since) >= self.settings.end_grace_seconds:
                self._finalize_active_session(
                    reason="会议已结束，自动结束录屏并保存 MP4", should_leave=False
                )
            return

        session.not_in_meeting_since = None

    def capture_live_preview_frame(
        self,
        *,
        target_mode: str = "auto",
        selected_window: WindowInfo | None = None,
        width: int = 1280,
        height: int = 720,
    ) -> tuple[bytes, str]:
        """Bind OBS preview source according to mode and return (png_bytes, source_desc)."""
        if self.state == RecorderState.RECORDING and target_mode == "auto":
            sess = self.active_session
            desc = (
                f"正在录制：{sess.last_bound_title or sess.recording.title}"
                if sess is not None
                else "正在录制当前会议画面"
            )
            png = self.obs.capture_preview_png(width=width, height=height)
            return png, desc

        snap = self.detector.inspect()
        if target_mode == "monitor":
            orig_mode = self.settings.capture_mode
            self.settings.capture_mode = "monitor"
            try:
                self.obs.bind_wemeet_sources(None)
            finally:
                self.settings.capture_mode = orig_mode
            desc = "显示器整屏捕获"
        elif target_mode == "window" and selected_window is not None:
            self.obs.bind_wemeet_sources(selected_window)
            desc = f"窗口：{selected_window.title or selected_window.class_name} ({selected_window.width}x{selected_window.height})"
        else:
            win = snap.meeting_window or (
                max(snap.windows, key=lambda w: w.area) if snap.windows else None
            )
            self.obs.bind_wemeet_sources(win)
            desc = (
                f"自动锁定：{win.title or win.class_name} ({win.width}x{win.height})"
                if win
                else "未检测到腾讯会议窗口，当前回退显示桌面画面"
            )
        png = self.obs.capture_preview_png(width=width, height=height)
        return png, desc

    # ---------------- Diagnostics & Test Recording ----------------

    def run_test_recording(self, duration_seconds: int = 5) -> tuple[bytes, Path]:
        """Run a short test recording via OBS + FFmpeg remux and return (preview_png, mp4_path)."""
        if self.state != RecorderState.IDLE:
            raise RuntimeError("当前正在执行会议任务或录屏，请先停止后再试录。")

        snap = self.detector.inspect()
        target_win = snap.meeting_window or (snap.windows[0] if snap.windows else None)
        self.obs.bind_wemeet_sources(target_win)
        time.sleep(0.8)
        preview_png = self.obs.capture_preview_png()

        self.obs.start_recording(self.settings.ensure_output_dir())
        time.sleep(max(2, duration_seconds))
        raw_mkv = self.obs.stop_recording()
        if not raw_mkv:
            raise RuntimeError("OBS 未生成测试录制文件")
        for _ in range(10):
            if raw_mkv.is_file() and raw_mkv.stat().st_size > 0:
                break
            time.sleep(0.4)

        out_mp4 = build_output_mp4_path(
            self.settings.ensure_output_dir(),
            title="环境测试录屏",
            meeting_code="",
        )
        res = remux_mkv_to_mp4(
            ffmpeg_exe=self.settings.ffmpeg_exe,
            ffprobe_exe=self.settings.ffprobe_exe,
            raw_mkv_path=raw_mkv,
            target_mp4_path=out_mp4,
            delete_source=not self.settings.keep_raw_mkv,
        )
        rec = self.db.create_recording(
            task_id=None,
            title="环境测试录屏",
            meeting_code="",
            trigger_source="test",
            raw_mkv_path=str(raw_mkv),
        )
        if rec.id is not None:
            self.db.finish_recording(
                rec.id,
                status="completed",
                raw_mkv_path=str(raw_mkv),
                mp4_path=str(res.mp4_path),
                duration_seconds=res.duration_seconds,
                file_size_bytes=res.file_size_bytes,
            )
            self.recordings_updated.emit()
        return preview_png, res.mp4_path
