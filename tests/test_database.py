"""Tests for SQLite accounts, meeting tasks, and recording history."""

from pathlib import Path

from src.storage.database import Database


def test_accounts_crud_and_encrypted_password(tmp_path: Path):
    db = Database(tmp_path / "test.db")
    acc1 = db.upsert_account(
        alias="个人账号",
        identifier="13800138000",
        login_mode="password_assist",
        password_plain="SuperSecret123",
        display_name="张三",
    )
    assert acc1.id is not None
    assert acc1.is_default is True
    assert acc1.password_enc.startswith("dpapi:v1:")
    assert acc1.get_password() == "SuperSecret123"

    acc2 = db.upsert_account(
        alias="企业账号",
        identifier="work@example.com",
        login_mode="client_session",
        is_default=True,
    )
    assert acc2.is_default is True
    assert db.get_default_account().id == acc2.id

    db.mark_account_verified(acc2.id)
    reloaded = db.get_account(acc2.id)
    assert reloaded is not None and reloaded.last_verified_at != ""

    db.delete_account(acc1.id)
    assert len(db.list_accounts()) == 1


def test_tasks_and_recordings_lifecycle(tmp_path: Path):
    db = Database(tmp_path / "test.db")
    task = db.create_task(
        title="周会",
        meeting_code="123-456-789",
        meeting_password="8888",
        trigger_type="once",
        start_time="2026-12-06 10:00:00",
        max_duration_minutes=60,
    )
    assert task.meeting_code == "123456789"
    assert task.get_meeting_password() == "8888"
    assert task.status == "pending"

    rec = db.create_recording(
        task_id=task.id,
        title=task.title,
        meeting_code=task.meeting_code,
        trigger_source="scheduled",
    )
    assert rec.status == "recording"

    db.finish_recording(
        rec.id,
        status="completed",
        raw_mkv_path="raw.mkv",
        mp4_path="out.mp4",
        duration_seconds=125.5,
        file_size_bytes=1048576,
    )
    db.update_task_status(task.id, "completed")

    recs = db.list_recordings()
    assert len(recs) == 1
    assert recs[0].status == "completed"
    assert recs[0].mp4_path == "out.mp4"
    assert db.get_task(task.id).status == "completed"
