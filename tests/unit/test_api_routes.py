import json

import pytest
from fastapi.testclient import TestClient

from services.api.app.db import Database
from services.api.app.events import apply_event
from services.api.app.main import Settings, create_app
from therapy_common.messaging import JobMessage

A = {"X-API-Key": "ka"}
B = {"X-API-Key": "kb"}


class FakeStorage:
    def __init__(self):
        self.files = {}

    def put(self, key, data): self.files[key] = data
    def get(self, key): return self.files[key]
    def exists(self, key): return key in self.files
    def ensure_bucket(self): pass
    def presign(self, key, seconds): return f"https://store.test/{key}?expires={seconds}"


class FakePublisher:
    def __init__(self):
        self.sent = []

    def publish(self, queue, msg): self.sent.append((queue, msg))


@pytest.fixture
def env():
    db, store, pub = Database(":memory:"), FakeStorage(), FakePublisher()
    app = create_app(Settings(api_keys={"ka": "alice", "kb": "bob"}), db, store, pub)
    return TestClient(app), db, store, pub


TURNS = [
    {"id": "t1", "speaker": "speaker_0", "text": "How was work?", "start": 0, "end": 2},
    {"id": "t2", "speaker": "speaker_1", "text": "I feel sad when I close the shop alone.", "start": 15, "end": 20},
]
ROLES = {"speaker_0": "therapist", "speaker_1": "client"}


def transcript_item(**extra):
    item = {"title": "S1", "youtube_url": "https://www.youtube.com/watch?v=abc", "excerpt_start": "2:00",
            "duration": 60, "source": "transcript", "turns": TURNS}
    item.update(extra)
    return item


def submit(client, items, headers=A, files=None):
    if files:
        return client.post("/sessions", data={"items": json.dumps(items)}, files=files, headers=headers)
    return client.post("/sessions", json={"items": items}, headers=headers)


def test_requires_api_key(env):
    client, *_ = env
    assert client.get("/sessions").status_code == 401
    assert client.get("/sessions", headers={"X-API-Key": "wrong"}).status_code == 401


def test_transcript_with_roles_goes_straight_to_analysis_queue(env):
    client, db, store, pub = env
    res = submit(client, [transcript_item(roles=ROLES)]).json()["results"][0]
    assert "job_id" in res
    queue, msg = pub.sent[0]
    assert queue == "analysis.jobs" and msg.job_id == res["job_id"]
    assert msg.settings["roles"] == ROLES and msg.settings["owner"] == "alice"
    status = client.get(f"/jobs/{res['job_id']}", headers=A).json()
    assert (status["stage"], status["status"]) == ("analysis", "waiting")


def test_transcript_without_roles_waits_for_confirmation_then_queues_analysis(env):
    client, db, store, pub = env
    job_id = submit(client, [transcript_item()]).json()["results"][0]["job_id"]
    assert pub.sent == []
    status = client.get(f"/jobs/{job_id}", headers=A).json()
    assert (status["stage"], status["status"]) == ("role_confirmation", "waiting")
    got = client.get(f"/sessions/{job_id}/transcript", headers=A).json()
    assert got["turns"][1]["link"].endswith("t=135")  # excerpt starts 2:00, turn at 0:15
    r = client.post(f"/sessions/{job_id}/roles", json={"roles": ROLES, "prompt": "focus on work"}, headers=A)
    assert r.status_code == 200
    assert pub.sent[0][0] == "analysis.jobs" and pub.sent[0][1].settings["prompt"] == "focus on work"
    assert client.get(f"/jobs/{job_id}", headers=A).json()["status"] == "waiting"


def test_roles_rejected_before_transcript_ready_and_when_invalid(env):
    client, db, store, pub = env
    media_job = submit(client, [{"title": "M", "youtube_url": "https://youtu.be/x", "excerpt_start": 0,
                                 "duration": 30, "source": "media", "media_kind": "clip"}],
                       files={"file_0": ("c.mp4", b"bytes")}).json()["results"][0]["job_id"]
    assert client.post(f"/sessions/{media_job}/roles", json={"roles": ROLES}, headers=A).status_code == 409
    job_id = submit(client, [transcript_item()]).json()["results"][0]["job_id"]
    no_client = {"speaker_0": "therapist", "speaker_1": "therapist"}
    assert client.post(f"/sessions/{job_id}/roles", json={"roles": no_client}, headers=A).status_code == 422
    missing = {"speaker_0": "therapist"}
    assert client.post(f"/sessions/{job_id}/roles", json={"roles": missing}, headers=A).status_code == 422


def test_batch_missing_attachment_is_identified_and_others_proceed(env):
    client, db, store, pub = env
    media = {"title": "Needs file", "youtube_url": "https://youtu.be/x", "excerpt_start": 132,
             "duration": 60, "source": "media", "media_kind": "full_video"}
    res = submit(client, [media, transcript_item(roles=ROLES)]).json()["results"]
    assert "job_id" not in res[0] and "file_0" in res[0]["attach"] and "full video" in res[0]["attach"]
    assert "job_id" in res[1]
    assert len(client.get("/sessions", headers=A).json()["sessions"]) == 1


def test_media_item_with_file_queues_media_job(env):
    client, db, store, pub = env
    media = {"title": "Clip", "youtube_url": "https://youtu.be/x", "excerpt_start": "2:12",
             "duration": 206, "source": "media", "media_kind": "clip"}
    job_id = submit(client, [media], files={"file_0": ("clip.mp4", b"video")}).json()["results"][0]["job_id"]
    queue, msg = pub.sent[0]
    assert queue == "media.jobs" and msg.settings["media_kind"] == "clip"
    assert store.get(msg.storage["media_key"]) == b"video"
    job = db.get_job(job_id)
    assert job["excerpt_start"] == 132.0 and (job["stage"], job["status"]) == ("media", "waiting")


def test_invalid_items_report_a_reason(env):
    client, *_ = env
    bad_turns = transcript_item(turns=[{"id": "t1", "speaker": "s", "text": "x", "start": 5, "end": 1}])
    res = submit(client, [bad_turns, {"title": "no url"}]).json()["results"]
    assert "error" in res[0] and "error" in res[1]


def test_other_user_is_denied_everywhere(env):
    client, db, store, pub = env
    job_id = submit(client, [transcript_item(roles=ROLES)]).json()["results"][0]["job_id"]
    for path in (f"/jobs/{job_id}", f"/sessions/{job_id}/transcript",
                 f"/sessions/{job_id}/result", f"/sessions/{job_id}/clip-link"):
        assert client.get(path, headers=B).status_code == 403, path
    assert client.post(f"/sessions/{job_id}/roles", json={"roles": ROLES}, headers=B).status_code == 403
    assert client.get("/sessions", headers=B).json()["sessions"] == []
    assert client.get("/jobs/nonexistent", headers=A).status_code == 404


def test_result_not_ready_then_served_with_links(env):
    client, db, store, pub = env
    job_id = submit(client, [transcript_item(roles=ROLES)]).json()["results"][0]["job_id"]
    assert client.get(f"/sessions/{job_id}/result", headers=A).status_code == 409
    key = f"alice/{job_id}/result.json"
    store.put(key, json.dumps({"findings": [{"topic": "work", "quotes": [{"turn_id": "t2", "start": 15}]}]}).encode())
    apply_event(db, JobMessage(job_id, "analysis", {"result_key": key}, {"status": "finished"}))
    result = client.get(f"/sessions/{job_id}/result", headers=A).json()
    assert result["findings"][0]["quotes"][0]["link"].endswith("t=135")
    assert result["session"]["title"] == "S1"


def test_clip_link_for_media_session_only(env):
    client, db, store, pub = env
    job_id = submit(client, [transcript_item(roles=ROLES)]).json()["results"][0]["job_id"]
    assert client.get(f"/sessions/{job_id}/clip-link", headers=A).status_code == 404
    media = {"title": "Clip", "youtube_url": "https://youtu.be/x", "excerpt_start": 0, "duration": 30,
             "source": "media", "media_kind": "clip"}
    mid = submit(client, [media], files={"file_0": ("c.mp4", b"v")}).json()["results"][0]["job_id"]
    apply_event(db, JobMessage(mid, "media", {"media_key": f"alice/{mid}/clip.mp4"}, {"status": "finished"}))
    link = client.get(f"/sessions/{mid}/clip-link", headers=A).json()
    assert link["url"].startswith("https://store.test/") and link["expires_in"] == 300


def test_health_needs_no_key(env):
    client, *_ = env
    assert client.get("/health").json() == {"ok": True}


def test_media_item_with_roles_is_rejected_with_explanation(env):
    client, *_ = env
    media = {"title": "M", "youtube_url": "https://youtu.be/x", "excerpt_start": 0, "duration": 30,
             "source": "media", "media_kind": "clip", "roles": ROLES}
    res = submit(client, [media], files={"file_0": ("c.mp4", b"v")}).json()["results"][0]
    assert "job_id" not in res and "after transcription" in res["error"]


def test_media_message_carries_content_hash_and_status_shows_cache_info(env):
    import hashlib
    client, db, store, pub = env
    media = {"title": "Clip", "youtube_url": "https://youtu.be/x", "excerpt_start": 0, "duration": 30,
             "source": "media", "media_kind": "clip"}
    job_id = submit(client, [media], files={"file_0": ("c.mp4", b"video-bytes")}).json()["results"][0]["job_id"]
    assert pub.sent[0][1].settings["content_hash"] == hashlib.sha256(b"video-bytes").hexdigest()
    apply_event(db, JobMessage(job_id, "role_confirmation", {"transcript_key": "k"},
                               {"status": "waiting", "transcription_cache": "hit", "deepgram_calls": 0}))
    view = client.get(f"/jobs/{job_id}", headers=A).json()
    assert view["cache"] == {"transcription": "hit", "analysis": None}
    assert view["calls"] == {"deepgram": 0, "llm": None}
