"""GET /topics?q=... finds a topic across the caller's own sessions. Fictional text only."""
import json

import pytest
from fastapi.testclient import TestClient

from fakes import FakePublisher, FakeStorage
from services.api.app.db import Database
from services.api.app.events import apply_event
from services.api.app.main import Settings, create_app
from therapy_common.messaging import JobMessage

A, B = {"X-API-Key": "ka"}, {"X-API-Key": "kb"}
TURNS = [{"id": "t1", "speaker": "speaker_0", "text": "Hi", "start": 0, "end": 1},
         {"id": "t2", "speaker": "speaker_1", "text": "x", "start": 2, "end": 3}]


def quote(tid, text, start):
    return {"turn_id": tid, "speaker": "speaker_1", "text": text, "start": start, "end": start + 2}


def result(*topics):
    return {"topics": list(topics), "questions": [], "rejected": [], "note": None}


def topic(label, *mentions):
    feelings = {m["feeling"] for m in mentions}
    return {"topic": label, "mentions": list(mentions), "changes_feeling": len(feelings) > 1,
            "feeling_summary": "mixed" if len(feelings) > 1 else mentions[0]["feeling"]}


def mention(feeling, tid, text, start, reason="r"):
    return {"feeling": feeling, "reason": reason, "quotes": [quote(tid, text, start)]}


@pytest.fixture
def env():
    db, store = Database(":memory:"), FakeStorage()
    app = create_app(Settings(api_keys={"ka": "alice", "kb": "bob"}), db, store, FakePublisher())
    return TestClient(app), db, store


def add_session(client, db, store, headers, title, res, url="https://www.youtube.com/watch?v=abc", start=120):
    """Create a finished session whose analysis result is `res` (None = analysis not finished)."""
    item = {"title": title, "youtube_url": url, "excerpt_start": start, "duration": 60, "source": "transcript", "turns": TURNS}
    job_id = client.post("/sessions", json={"items": [item]}, headers=headers).json()["results"][0]["job_id"]
    if res is not None:
        owner = db.get_job(job_id)["owner"]
        key = f"{owner}/{job_id}/result.json"
        store.put(key, json.dumps(res).encode())
        apply_event(db, JobMessage(job_id, "analysis", {"result_key": key}, {"status": "finished"}))
    return job_id


def test_topic_is_found_across_sessions_with_titles_feelings_and_links(env):
    client, db, store = env
    add_session(client, db, store, A, "Session one", result(topic("work", mention("happy", "t2", "I love training new people", 15))))
    add_session(client, db, store, A, "Session two", result(topic("work", mention("sad", "t2", "I close the shop alone", 30),
                                                                   mention("frustrated", "t4", "The rota is unfair", 50))))
    add_session(client, db, store, A, "Session three", result(topic("family", mention("calm", "t2", "Sunday lunch", 5))))
    body = client.get("/topics", params={"q": "Work"}, headers=A).json()
    assert [r["session"]["title"] for r in body["results"]] == ["Session one", "Session two"]
    two = body["results"][1]
    assert two["topic"] == "work" and two["changes_feeling"] is True and two["matched_on"] == "topic"
    assert [m["feeling"] for m in two["mentions"]] == ["sad", "frustrated"]
    assert two["mentions"][0]["quotes"][0]["link"].endswith("t=150")  # excerpt starts 120, quote at 30
    assert body["sessions_searched"] == 3 and body["not_ready"] == 0


def test_never_returns_another_users_sessions(env):
    client, db, store = env
    add_session(client, db, store, A, "Alice's", result(topic("work", mention("sad", "t2", "alone", 1))))
    add_session(client, db, store, B, "Bob's", result(topic("work", mention("happy", "t2", "fun", 1))))
    titles = [r["session"]["title"] for r in client.get("/topics", params={"q": "work"}, headers=B).json()["results"]]
    assert titles == ["Bob's"]


def test_quote_text_match_returns_only_the_matching_mentions(env):
    client, db, store = env
    add_session(client, db, store, A, "S", result(topic("money", mention("anxious", "t2", "The shop rent is too high", 4),
                                                       mention("calm", "t4", "Savings are fine", 9))))
    body = client.get("/topics", params={"q": "shop"}, headers=A).json()
    assert len(body["results"]) == 1
    hit = body["results"][0]
    assert hit["matched_on"] == "text" and [m["feeling"] for m in hit["mentions"]] == ["anxious"]


def test_unclear_feeling_is_stated_plainly(env):
    client, db, store = env
    add_session(client, db, store, A, "S", result(topic("work", mention("unclear", "t2", "It is what it is", 4))))
    mention_out = client.get("/topics", params={"q": "work"}, headers=A).json()["results"][0]["mentions"][0]
    assert "could not tell" in mention_out["feeling_note"].lower()


def test_unfinished_sessions_are_counted_not_hidden(env):
    client, db, store = env
    add_session(client, db, store, A, "Done", result(topic("work", mention("sad", "t2", "alone", 1))))
    add_session(client, db, store, A, "Still analysing", None)
    body = client.get("/topics", params={"q": "work"}, headers=A).json()
    assert body["sessions_searched"] == 1 and body["not_ready"] == 1 and len(body["results"]) == 1


def test_no_match_gives_an_empty_list_and_missing_query_is_rejected(env):
    client, db, store = env
    add_session(client, db, store, A, "S", result(topic("work", mention("sad", "t2", "alone", 1))))
    assert client.get("/topics", params={"q": "holiday"}, headers=A).json()["results"] == []
    assert client.get("/topics", headers=A).status_code == 422
    assert client.get("/topics", params={"q": "  "}, headers=A).status_code == 422
    assert client.get("/topics", params={"q": "work"}).status_code == 401
