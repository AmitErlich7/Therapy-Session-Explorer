"""The feeling timeline. Fictional text only."""
import json

import pytest
from fastapi.testclient import TestClient

from fakes import FakePublisher, FakeStorage
from services.api.app.db import Database
from services.api.app.events import apply_event
from services.api.app.main import Settings, create_app
from services.api.app.timeline import build_timeline
from therapy_common.messaging import JobMessage

A, B = {"X-API-Key": "ka"}, {"X-API-Key": "kb"}


def m(feeling, start, text="words", tid=None, reason="r"):
    return {"feeling": feeling, "reason": reason,
            "quotes": [{"turn_id": tid or f"t{int(start)}", "speaker": "speaker_1", "text": text, "start": start, "end": start + 2}]}


def topic(label, *mentions):
    return {"topic": label, "mentions": list(mentions)}


def result(*topics):
    return {"topics": list(topics)}


def test_moments_from_all_topics_are_ordered_by_time():
    out = build_timeline(result(topic("work", m("sad", 30), m("happy", 5)), topic("family", m("calm", 12))), 0)
    assert [(x["at"], x["topic"], x["feeling"]) for x in out["moments"]] == [
        (5, "work", "happy"), (12, "family", "calm"), (30, "work", "sad")]


def test_shift_inside_the_same_topic_is_flagged_as_such():
    out = build_timeline(result(topic("work", m("happy", 5), m("sad", 30))), 0)
    first, second = out["moments"]
    assert first["shift"] is None
    assert second["shift"] == {"from": "happy", "from_topic": "work", "same_topic": True, "seconds_since": 25}
    assert out["summary"]["shifts"] == 1 and out["summary"]["same_topic_shifts"] == 1


def test_shift_between_different_topics_is_not_a_same_topic_shift():
    out = build_timeline(result(topic("work", m("happy", 5)), topic("family", m("sad", 20))), 0)
    assert out["moments"][1]["shift"]["same_topic"] is False
    assert out["summary"]["same_topic_shifts"] == 0


def test_same_feeling_again_is_not_a_shift():
    out = build_timeline(result(topic("work", m("sad", 5), m("sad", 20))), 0)
    assert out["summary"]["shifts"] == 0 and out["moments"][1]["shift"] is None


def test_unclear_moment_is_never_a_shift_and_the_next_clear_one_compares_with_the_last_clear():
    out = build_timeline(result(topic("work", m("happy", 5), m("unclear", 15), m("sad", 25))), 0)
    unclear, sad = out["moments"][1], out["moments"][2]
    assert unclear["shift"] is None and "could not tell" in unclear["feeling_note"].lower()
    assert sad["shift"]["from"] == "happy" and sad["shift"]["seconds_since"] == 20
    assert out["summary"]["shifts"] == 1


def test_summary_describes_the_arc_without_repeating_a_feeling():
    out = build_timeline(result(topic("work", m("happy", 5), m("happy", 10), m("sad", 20), m("frustrated", 40))), 0)
    s = out["summary"]
    assert (s["opening_feeling"], s["closing_feeling"]) == ("happy", "frustrated")
    assert s["feelings_in_order"] == ["happy", "sad", "frustrated"] and s["moments"] == 4 and s["note"] is None


def test_too_few_moments_says_so_instead_of_inventing_a_trend():
    one = build_timeline(result(topic("work", m("sad", 5))), 0)
    assert one["summary"]["shifts"] == 0 and "too few" in one["summary"]["note"].lower()
    empty = build_timeline(result(), 0)
    assert empty["moments"] == [] and "too few" in empty["summary"]["note"].lower()
    assert empty["summary"]["opening_feeling"] is None


def test_video_clock_is_the_moment_in_the_original_video():
    out = build_timeline(result(topic("work", m("happy", 15))), 132)  # excerpt starts at 2:12
    assert out["moments"][0]["video_clock"] == "2:27" and out["moments"][0]["at"] == 15


# ---- the route ----
@pytest.fixture
def env():
    db, store = Database(":memory:"), FakeStorage()
    return TestClient(create_app(Settings(api_keys={"ka": "alice", "kb": "bob"}), db, store, FakePublisher())), db, store


def seed(client, db, store, res):
    turns = [{"id": "t1", "speaker": "speaker_0", "text": "Hi", "start": 0, "end": 1}]
    item = {"title": "S", "youtube_url": "https://www.youtube.com/watch?v=abc", "excerpt_start": 120, "duration": 60,
            "source": "transcript", "turns": turns}
    job_id = client.post("/sessions", json={"items": [item]}, headers=A).json()["results"][0]["job_id"]
    if res is not None:
        key = f"alice/{job_id}/result.json"
        store.put(key, json.dumps(res).encode())
        apply_event(db, JobMessage(job_id, "analysis", {"result_key": key}, {"status": "finished"}))
    return job_id


def test_route_returns_timeline_with_playback_links(env):
    client, db, store = env
    job_id = seed(client, db, store, result(topic("work", m("happy", 15), m("sad", 30))))
    body = client.get(f"/sessions/{job_id}/timeline", headers=A).json()
    assert [x["feeling"] for x in body["moments"]] == ["happy", "sad"]
    assert body["moments"][1]["quotes"][0]["link"].endswith("t=150")
    assert body["moments"][1]["video_clock"] == "2:30" and body["session"]["title"] == "S"


def test_route_is_owner_only_and_needs_a_finished_analysis(env):
    client, db, store = env
    ready = seed(client, db, store, result(topic("work", m("happy", 1))))
    pending = seed(client, db, store, None)
    assert client.get(f"/sessions/{ready}/timeline", headers=B).status_code == 403
    assert client.get(f"/sessions/{pending}/timeline", headers=A).status_code == 409
    assert client.get("/sessions/nope/timeline", headers=A).status_code == 404
    assert client.get(f"/sessions/{ready}/timeline").status_code == 401
