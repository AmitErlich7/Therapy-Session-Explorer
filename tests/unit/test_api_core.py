import pytest
from fastapi import HTTPException

from services.api.app.auth import parse_api_keys, resolve_owner
from services.api.app.db import Database
from services.api.app.events import apply_event
from therapy_common.messaging import JobMessage


def make_db():
    db = Database(":memory:")
    db.create_job(job_id="j1", owner="alice", title="T", youtube_url="https://youtu.be/x",
                  excerpt_start=120, duration=60, source="transcript")
    return db


def test_parse_api_keys_and_resolve_owner():
    keys = parse_api_keys("alice:k1,bob:k2")
    assert resolve_owner(keys, "k2") == "bob"
    with pytest.raises(HTTPException) as e:
        resolve_owner(keys, "nope")
    assert e.value.status_code == 401
    with pytest.raises(HTTPException):
        resolve_owner(keys, None)


def test_new_job_defaults():
    job = make_db().get_job("j1")
    assert (job["stage"], job["status"]) == ("submitted", "waiting")


def test_event_updates_stage_status_and_storage_keys():
    db = make_db()
    apply_event(db, JobMessage("j1", "transcription", settings={"status": "running"}))
    assert db.get_job("j1")["status"] == "running"
    apply_event(db, JobMessage("j1", "role_confirmation", {"transcript_key": "a/b/t.json"},
                               {"status": "waiting"}))
    job = db.get_job("j1")
    assert (job["stage"], job["status"], job["transcript_key"]) == ("role_confirmation", "waiting", "a/b/t.json")


def test_failed_event_stores_reason():
    db = make_db()
    apply_event(db, JobMessage("j1", "transcription", settings={"status": "failed", "reason": "Deepgram 401"}))
    job = db.get_job("j1")
    assert job["status"] == "failed" and job["reason"] == "Deepgram 401"


def test_analysis_started_time_recorded():
    db = make_db()
    apply_event(db, JobMessage("j1", "analysis", settings={"status": "running", "started_at": 1000.0}))
    assert db.get_job("j1")["analysis_started_at"] == 1000.0


def test_late_duplicate_event_does_not_move_job_backwards():
    db = make_db()
    apply_event(db, JobMessage("j1", "analysis", {"result_key": "r.json"}, {"status": "finished"}))
    apply_event(db, JobMessage("j1", "transcription", settings={"status": "running"}))  # stale duplicate
    job = db.get_job("j1")
    assert (job["stage"], job["status"]) == ("analysis", "finished")


def test_event_for_unknown_job_is_ignored():
    apply_event(make_db(), JobMessage("ghost", "media", settings={"status": "running"}))
