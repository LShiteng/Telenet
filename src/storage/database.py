"""SQLite storage for accounts, scheduled meeting tasks, and recording history."""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from src.storage.config import DEFAULT_DB_PATH
from src.storage.secrets import decrypt_secret, encrypt_secret


def utc_now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class Account:
    id: int | None
    alias: str
    identifier: str  # Phone / Email / Account ID
    login_mode: str = "client_session"  # "client_session" | "password_assist" | "qr_assist"
    password_enc: str = ""
    display_name: str = ""
    is_default: bool = False
    last_verified_at: str = ""
    created_at: str = ""

    def get_password(self) -> str:
        return decrypt_secret(self.password_enc)


@dataclass
class MeetingTask:
    id: int | None
    title: str
    meeting_code: str
    meeting_password_enc: str = ""
    platform: str = "wemeet"  # "wemeet" | "zoom" | "google_meet"
    meeting_url: str = ""
    account_id: int | None = None
    trigger_type: str = "once"  # "once" | "weekly" | "immediate"
    start_time: str = ""  # "YYYY-MM-DD HH:MM:SS"
    weekday: int | None = None  # 0=Mon..6=Sun for weekly tasks
    max_duration_minutes: int = 120
    mute_mic: bool = True
    disable_camera: bool = True
    auto_leave_on_end: bool = True
    status: str = "pending"  # "pending" | "running" | "completed" | "failed" | "cancelled"
    last_error: str = ""
    created_at: str = ""

    def get_meeting_password(self) -> str:
        return decrypt_secret(self.meeting_password_enc)


@dataclass
class RecordingRecord:
    id: int | None
    task_id: int | None
    title: str
    meeting_code: str
    trigger_source: str  # "scheduled" | "immediate" | "auto_watch" | "manual" | "test"
    started_at: str
    platform: str = "wemeet"
    ended_at: str = ""
    duration_seconds: float = 0.0
    file_size_bytes: int = 0
    raw_mkv_path: str = ""
    mp4_path: str = ""
    status: str = "recording"  # "recording" | "remuxing" | "completed" | "failed"
    error_message: str = ""
    bookmarks_json: str = "[]"

    def get_bookmarks(self) -> list[dict[str, object]]:
        try:
            data = json.loads(self.bookmarks_json or "[]")
            return data if isinstance(data, list) else []
        except Exception:
            return []


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alias TEXT NOT NULL,
    identifier TEXT NOT NULL,
    login_mode TEXT NOT NULL DEFAULT 'client_session',
    password_enc TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    is_default INTEGER NOT NULL DEFAULT 0,
    last_verified_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meeting_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    meeting_code TEXT NOT NULL,
    meeting_password_enc TEXT NOT NULL DEFAULT '',
    account_id INTEGER,
    trigger_type TEXT NOT NULL DEFAULT 'once',
    start_time TEXT NOT NULL DEFAULT '',
    weekday INTEGER,
    max_duration_minutes INTEGER NOT NULL DEFAULT 120,
    mute_mic INTEGER NOT NULL DEFAULT 1,
    disable_camera INTEGER NOT NULL DEFAULT 1,
    auto_leave_on_end INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'pending',
    last_error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (account_id) REFERENCES accounts(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS recordings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER,
    title TEXT NOT NULL,
    meeting_code TEXT NOT NULL DEFAULT '',
    trigger_source TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT NOT NULL DEFAULT '',
    duration_seconds REAL NOT NULL DEFAULT 0.0,
    file_size_bytes INTEGER NOT NULL DEFAULT 0,
    raw_mkv_path TEXT NOT NULL DEFAULT '',
    mp4_path TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'recording',
    error_message TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (task_id) REFERENCES meeting_tasks(id) ON DELETE SET NULL
);
"""


class Database:
    """Thread-safe SQLite repository."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(SCHEMA_SQL)
            # Backwards-compatible migrations for multi-platform columns
            self._ensure_column(conn, "meeting_tasks", "platform", "TEXT NOT NULL DEFAULT 'wemeet'")
            self._ensure_column(conn, "meeting_tasks", "meeting_url", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "recordings", "platform", "TEXT NOT NULL DEFAULT 'wemeet'")
            self._ensure_column(conn, "recordings", "bookmarks_json", "TEXT NOT NULL DEFAULT '[]'")

    @staticmethod
    def _ensure_column(conn: sqlite3.Connection, table: str, column: str, col_def: str) -> None:
        cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_def}")

    # ---------------- Accounts ----------------

    def list_accounts(self) -> list[Account]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM accounts ORDER BY is_default DESC, id ASC"
            ).fetchall()
        return [self._row_to_account(r) for r in rows]

    def get_account(self, account_id: int) -> Account | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM accounts WHERE id = ?", (account_id,)
            ).fetchone()
        return self._row_to_account(row) if row else None

    def get_default_account(self) -> Account | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM accounts ORDER BY is_default DESC, id ASC LIMIT 1"
            ).fetchone()
        return self._row_to_account(row) if row else None

    def upsert_account(
        self,
        *,
        alias: str,
        identifier: str,
        login_mode: str = "client_session",
        password_plain: str | None = None,
        display_name: str = "",
        is_default: bool = False,
        account_id: int | None = None,
    ) -> Account:
        with self._lock, self._connect() as conn:
            if is_default:
                conn.execute("UPDATE accounts SET is_default = 0")

            if account_id is None:
                # If no account exists yet, make the first one default automatically.
                existing_count = conn.execute(
                    "SELECT COUNT(*) FROM accounts"
                ).fetchone()[0]
                effective_default = 1 if (is_default or existing_count == 0) else 0
                password_enc = encrypt_secret(password_plain or "")
                now = utc_now_iso()
                cur = conn.execute(
                    """
                    INSERT INTO accounts (
                        alias, identifier, login_mode, password_enc,
                        display_name, is_default, last_verified_at, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, '', ?)
                    """,
                    (
                        alias.strip(),
                        identifier.strip(),
                        login_mode,
                        password_enc,
                        display_name.strip(),
                        effective_default,
                        now,
                    ),
                )
                new_id = cur.lastrowid
            else:
                if password_plain is not None:
                    password_enc = encrypt_secret(password_plain)
                    conn.execute(
                        """
                        UPDATE accounts
                        SET alias = ?, identifier = ?, login_mode = ?,
                            password_enc = ?, display_name = ?, is_default = ?
                        WHERE id = ?
                        """,
                        (
                            alias.strip(),
                            identifier.strip(),
                            login_mode,
                            password_enc,
                            display_name.strip(),
                            1 if is_default else 0,
                            account_id,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE accounts
                        SET alias = ?, identifier = ?, login_mode = ?,
                            display_name = ?, is_default = ?
                        WHERE id = ?
                        """,
                        (
                            alias.strip(),
                            identifier.strip(),
                            login_mode,
                            display_name.strip(),
                            1 if is_default else 0,
                            account_id,
                        ),
                    )
                new_id = account_id

            row = conn.execute(
                "SELECT * FROM accounts WHERE id = ?", (new_id,)
            ).fetchone()
            return self._row_to_account(row)

    def mark_account_verified(self, account_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE accounts SET last_verified_at = ? WHERE id = ?",
                (utc_now_iso(), account_id),
            )

    def set_default_account(self, account_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("UPDATE accounts SET is_default = 0")
            conn.execute(
                "UPDATE accounts SET is_default = 1 WHERE id = ?", (account_id,)
            )

    def delete_account(self, account_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))

    # ---------------- Meeting Tasks ----------------

    def list_tasks(self, include_finished: bool = True) -> list[MeetingTask]:
        with self._lock, self._connect() as conn:
            if include_finished:
                rows = conn.execute(
                    "SELECT * FROM meeting_tasks ORDER BY id DESC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM meeting_tasks WHERE status IN ('pending', 'running') ORDER BY start_time ASC"
                ).fetchall()
        return [self._row_to_task(r) for r in rows]

    def get_task(self, task_id: int) -> MeetingTask | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM meeting_tasks WHERE id = ?", (task_id,)
            ).fetchone()
        return self._row_to_task(row) if row else None

    def create_task(
        self,
        *,
        title: str,
        meeting_code: str,
        meeting_password: str = "",
        platform: str = "wemeet",
        meeting_url: str = "",
        account_id: int | None = None,
        trigger_type: str = "once",
        start_time: str = "",
        weekday: int | None = None,
        max_duration_minutes: int = 120,
        mute_mic: bool = True,
        disable_camera: bool = True,
        auto_leave_on_end: bool = True,
    ) -> MeetingTask:
        clean_code = (
            "".join(ch for ch in meeting_code if ch.isdigit())
            if platform in ("wemeet", "zoom")
            else meeting_code.strip()
        )
        pwd_enc = encrypt_secret(meeting_password) if meeting_password else ""
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO meeting_tasks (
                    title, meeting_code, meeting_password_enc, platform, meeting_url,
                    account_id, trigger_type, start_time, weekday, max_duration_minutes,
                    mute_mic, disable_camera, auto_leave_on_end, status,
                    last_error, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', '', ?)
                """,
                (
                    title.strip() or f"会议_{clean_code}",
                    clean_code,
                    pwd_enc,
                    platform,
                    meeting_url.strip(),
                    account_id,
                    trigger_type,
                    start_time,
                    weekday,
                    max_duration_minutes,
                    1 if mute_mic else 0,
                    1 if disable_camera else 0,
                    1 if auto_leave_on_end else 0,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM meeting_tasks WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
        return self._row_to_task(row)

    def update_task(
        self,
        task_id: int,
        *,
        title: str,
        meeting_code: str,
        meeting_password: str | None = None,
        platform: str = "wemeet",
        meeting_url: str = "",
        account_id: int | None = None,
        trigger_type: str = "once",
        start_time: str = "",
        weekday: int | None = None,
        max_duration_minutes: int = 120,
        mute_mic: bool = True,
        disable_camera: bool = True,
        auto_leave_on_end: bool = True,
    ) -> MeetingTask | None:
        clean_code = (
            "".join(ch for ch in meeting_code if ch.isdigit())
            if platform in ("wemeet", "zoom")
            else meeting_code.strip()
        )
        with self._lock, self._connect() as conn:
            if meeting_password is not None:
                pwd_enc = encrypt_secret(meeting_password) if meeting_password else ""
                conn.execute(
                    """
                    UPDATE meeting_tasks
                    SET title = ?, meeting_code = ?, meeting_password_enc = ?, platform = ?,
                        meeting_url = ?, account_id = ?, trigger_type = ?, start_time = ?,
                        weekday = ?, max_duration_minutes = ?, mute_mic = ?, disable_camera = ?,
                        auto_leave_on_end = ?, status = 'pending', last_error = ''
                    WHERE id = ?
                    """,
                    (
                        title.strip() or f"会议_{clean_code}",
                        clean_code,
                        pwd_enc,
                        platform,
                        meeting_url.strip(),
                        account_id,
                        trigger_type,
                        start_time,
                        weekday,
                        max_duration_minutes,
                        1 if mute_mic else 0,
                        1 if disable_camera else 0,
                        1 if auto_leave_on_end else 0,
                        task_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE meeting_tasks
                    SET title = ?, meeting_code = ?, platform = ?, meeting_url = ?,
                        account_id = ?, trigger_type = ?, start_time = ?, weekday = ?,
                        max_duration_minutes = ?, mute_mic = ?, disable_camera = ?,
                        auto_leave_on_end = ?, status = 'pending', last_error = ''
                    WHERE id = ?
                    """,
                    (
                        title.strip() or f"会议_{clean_code}",
                        clean_code,
                        platform,
                        meeting_url.strip(),
                        account_id,
                        trigger_type,
                        start_time,
                        weekday,
                        max_duration_minutes,
                        1 if mute_mic else 0,
                        1 if disable_camera else 0,
                        1 if auto_leave_on_end else 0,
                        task_id,
                    ),
                )
            row = conn.execute(
                "SELECT * FROM meeting_tasks WHERE id = ?", (task_id,)
            ).fetchone()
        return self._row_to_task(row) if row else None

    def update_task_status(
        self, task_id: int, status: str, last_error: str = ""
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE meeting_tasks SET status = ?, last_error = ? WHERE id = ?",
                (status, last_error, task_id),
            )

    def delete_task(self, task_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM meeting_tasks WHERE id = ?", (task_id,))

    # ---------------- Recordings ----------------

    def create_recording(
        self,
        *,
        task_id: int | None,
        title: str,
        meeting_code: str,
        trigger_source: str,
        platform: str = "wemeet",
        raw_mkv_path: str = "",
    ) -> RecordingRecord:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO recordings (
                    task_id, title, meeting_code, trigger_source, platform,
                    started_at, raw_mkv_path, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'recording')
                """,
                (task_id, title, meeting_code, trigger_source, platform, now, raw_mkv_path),
            )
            row = conn.execute(
                "SELECT * FROM recordings WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
        return self._row_to_recording(row)

    def finish_recording(
        self,
        recording_id: int,
        *,
        status: str,
        raw_mkv_path: str = "",
        mp4_path: str = "",
        duration_seconds: float = 0.0,
        file_size_bytes: int = 0,
        error_message: str = "",
        bookmarks_json: str | None = None,
    ) -> None:
        with self._lock, self._connect() as conn:
            if bookmarks_json is not None:
                conn.execute(
                    """
                    UPDATE recordings
                    SET ended_at = ?, status = ?, raw_mkv_path = ?, mp4_path = ?,
                        duration_seconds = ?, file_size_bytes = ?, error_message = ?,
                        bookmarks_json = ?
                    WHERE id = ?
                    """,
                    (
                        utc_now_iso(),
                        status,
                        raw_mkv_path,
                        mp4_path,
                        duration_seconds,
                        file_size_bytes,
                        error_message,
                        bookmarks_json,
                        recording_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE recordings
                    SET ended_at = ?, status = ?, raw_mkv_path = ?, mp4_path = ?,
                        duration_seconds = ?, file_size_bytes = ?, error_message = ?
                    WHERE id = ?
                    """,
                    (
                        utc_now_iso(),
                        status,
                        raw_mkv_path,
                        mp4_path,
                        duration_seconds,
                        file_size_bytes,
                        error_message,
                        recording_id,
                    ),
                )

    def update_recording_bookmarks(
        self, recording_id: int, bookmarks: list[dict[str, object]]
    ) -> None:
        payload = json.dumps(bookmarks, ensure_ascii=False)
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE recordings SET bookmarks_json = ? WHERE id = ?",
                (payload, recording_id),
            )

    def rename_recording(
        self, recording_id: int, new_title: str, new_mp4_path: str | None = None
    ) -> None:
        with self._lock, self._connect() as conn:
            if new_mp4_path is not None:
                conn.execute(
                    "UPDATE recordings SET title = ?, mp4_path = ? WHERE id = ?",
                    (new_title.strip(), new_mp4_path, recording_id),
                )
            else:
                conn.execute(
                    "UPDATE recordings SET title = ? WHERE id = ?",
                    (new_title.strip(), recording_id),
                )

    def list_recordings(self) -> list[RecordingRecord]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM recordings ORDER BY id DESC"
            ).fetchall()
        return [self._row_to_recording(r) for r in rows]

    def delete_recording(self, recording_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM recordings WHERE id = ?", (recording_id,))

    # ---------------- Helpers ----------------

    @staticmethod
    def _row_to_account(row: sqlite3.Row) -> Account:
        return Account(
            id=row["id"],
            alias=row["alias"],
            identifier=row["identifier"],
            login_mode=row["login_mode"],
            password_enc=row["password_enc"],
            display_name=row["display_name"],
            is_default=bool(row["is_default"]),
            last_verified_at=row["last_verified_at"],
            created_at=row["created_at"],
        )

    @staticmethod
    def _row_to_task(row: sqlite3.Row) -> MeetingTask:
        keys = row.keys()
        return MeetingTask(
            id=row["id"],
            title=row["title"],
            meeting_code=row["meeting_code"],
            meeting_password_enc=row["meeting_password_enc"],
            platform=row["platform"] if "platform" in keys else "wemeet",
            meeting_url=row["meeting_url"] if "meeting_url" in keys else "",
            account_id=row["account_id"],
            trigger_type=row["trigger_type"],
            start_time=row["start_time"],
            weekday=row["weekday"],
            max_duration_minutes=row["max_duration_minutes"],
            mute_mic=bool(row["mute_mic"]),
            disable_camera=bool(row["disable_camera"]),
            auto_leave_on_end=bool(row["auto_leave_on_end"]),
            status=row["status"],
            last_error=row["last_error"],
            created_at=row["created_at"],
        )

    @staticmethod
    def _row_to_recording(row: sqlite3.Row) -> RecordingRecord:
        keys = row.keys()
        return RecordingRecord(
            id=row["id"],
            task_id=row["task_id"],
            title=row["title"],
            meeting_code=row["meeting_code"],
            trigger_source=row["trigger_source"],
            platform=row["platform"] if "platform" in keys else "wemeet",
            started_at=row["started_at"],
            ended_at=row["ended_at"],
            duration_seconds=float(row["duration_seconds"]),
            file_size_bytes=int(row["file_size_bytes"]),
            raw_mkv_path=row["raw_mkv_path"],
            mp4_path=row["mp4_path"],
            status=row["status"],
            error_message=row["error_message"],
            bookmarks_json=row["bookmarks_json"] if "bookmarks_json" in keys else "[]",
        )
