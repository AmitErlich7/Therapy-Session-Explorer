"""Tracing across the services. Fictional text; uses the in-memory `spans` fixture."""
import json
from pathlib import Path

from fastapi.testclient import TestClient

from services.api.app.db import Database
from services.api.app.main import Settings, create_app
from services.analysis.app.worker import make_handler as analysis_handler
from services.transcription.app.worker import make_handler as transcription_handler
from therapy_common.messaging import JobMessage
from therapy_common.tracing import inject_headers, start_span

A = {"X-API-Key": "ka"}
SECRET_TEXT = "I feel sad when I close the shop alone"
TURNS = [
    {"id": "t1", "speaker": "speaker_0", "text": "How was your week?", "start": 0, "end": 2},
    {"id": "t2", "speaker": "speaker_1", "text": SECRET_TEXT + ".", "start": 2, "end": 6},
]
ROLES = {"speaker_0": "therapist", "speaker_1": "client"}


class FakeStorage:
    def __init__(self): self.files = {}
    def put(self, key, data): self.files[key] = data
    def get(self, key): return self.files[key]
    def exists(self, key): return key in self.files
    def ensure_bucket(self): pass
    def presign(self, key, seconds): return f"https://store.test/secret-signature/{key}"


class FakePublisher:
    def __init__(self): self.sent = []
    def publish(self, queue, msg): self.sent.append((queue, msg))


def trace_ids(spans, job_id):
    return {s.context.trace_id for s in spans.get_finished_spans() if s.attributes.get("job.id") == job_id}


def make_client():
    store, pub = FakeStorage(), FakePublisher()
    app = create_app(Settings(api_keys={"ka": "alice"}), Database(":memory:"), store, pub)
    return TestClient(app), store, pub


def submit_without_roles(client):
    item = {"title": "S", "youtube_url": "https://youtu.be/x", "excerpt_start": 0, "duration": 6,
            "source": "transcript", "turns": TURNS}
    return client.post("/sessions", json={"items": [item]}, headers=A).json()["results"][0]["job_id"]


def test_role_confirmation_request_continues_the_original_jobs_trace(spans):
    client, store, pub = make_client()
    job_id = submit_without_roles(client)
    client.post(f"/sessions/{job_id}/roles", json={"roles": ROLES}, headers=A).raise_for_status()
    names = {s.name for s in spans.get_finished_spans() if s.attributes.get("job.id") == job_id}
    assert {"api.submit_session", "api.confirm_roles", "api.queue_analysis"} <= names
    assert len(trace_ids(spans, job_id)) == 1  # one trace for the whole job
    queue, msg = pub.sent[0]
    assert queue == "analysis.jobs"
    trace_id = format(next(iter(trace_ids(spans, job_id))), "032x")
    assert msg.trace_headers["traceparent"].split("-")[1] == trace_id


def test_queue_span_records_when_analysis_was_queued(spans):
    client, store, pub = make_client()
    job_id = submit_without_roles(client)
    client.post(f"/sessions/{job_id}/roles", json={"roles": ROLES}, headers=A)
    queue_span = next(s for s in spans.get_finished_spans() if s.name == "api.queue_analysis")
    assert queue_span.attributes["analysis.queued_at"] == pub.sent[0][1].settings["queued_at"]


def test_analysis_span_records_start_time_and_wait_after_queueing(spans):
    storage, pub = FakeStorage(), FakePublisher()
    storage.put("alice/j1/transcript.json", json.dumps(TURNS).encode())
    with start_span("api.queue_analysis", "j1"):
        headers = inject_headers()
    chat = lambda messages: (json.dumps({"findings": [], "questions": []}), {"prompt_tokens": 10, "completion_tokens": 5})
    msg = JobMessage("j1", "analysis", {"transcript_key": "alice/j1/transcript.json"},
                     {"owner": "alice", "roles": ROLES, "prompt": None, "queued_at": 50.0}, headers)
    analysis_handler(storage, pub, chat, 3, "m", clock=lambda: 123.0)(msg)
    span = next(s for s in spans.get_finished_spans() if s.name == "analysis.process")
    assert span.attributes["analysis.queued_at"] == 50.0 and span.attributes["analysis.started_at"] == 123.0
    assert span.attributes["analysis.wait_seconds"] == 73.0
    assert span.attributes["analysis.cache"] == "miss" and span.attributes["llm.calls"] == 1
    assert span.context.trace_id == next(s for s in spans.get_finished_spans() if s.name == "api.queue_analysis").context.trace_id


def test_transcription_span_joins_the_trace_and_reports_cache(spans):
    storage, pub = FakeStorage(), FakePublisher()
    storage.put("alice/j1/audio.wav", b"RIFF")
    payload = {"results": {"utterances": [{"start": 0, "end": 1, "transcript": SECRET_TEXT, "speaker": 0}]}}
    with start_span("media.process", "j1"):
        headers = inject_headers()
    msg = JobMessage("j1", "transcription", {"audio_key": "alice/j1/audio.wav"},
                     {"owner": "alice", "content_hash": "h", "media_kind": "clip", "excerpt_start": 0, "duration": 5}, headers)
    transcription_handler(storage, pub, lambda audio: payload)(msg)
    span = next(s for s in spans.get_finished_spans() if s.name == "transcription.process")
    assert span.attributes["transcription.cache"] == "miss" and span.attributes["deepgram.calls"] == 1
    assert span.parent is not None


def test_no_transcript_text_keys_or_urls_in_any_span(spans):
    client, store, pub = make_client()
    job_id = submit_without_roles(client)
    client.post(f"/sessions/{job_id}/roles", json={"roles": ROLES}, headers=A)
    client.get(f"/sessions/{job_id}/transcript", headers=A)
    storage = FakeStorage()
    storage.put("alice/j2/transcript.json", json.dumps(TURNS).encode())
    chat = lambda m: (json.dumps({"findings": [{"topic": "work", "feeling": "sad", "reason": SECRET_TEXT, "turn_ids": ["t2"]}],
                                  "questions": []}), {})
    analysis_handler(storage, FakePublisher(), chat, 3, "m")(
        JobMessage("j2", "analysis", {"transcript_key": "alice/j2/transcript.json"},
                   {"owner": "alice", "roles": ROLES, "prompt": SECRET_TEXT}))
    everything = json.dumps([[dict(s.attributes), s.status.description, [dict(e.attributes) for e in s.events]]
                             for s in spans.get_finished_spans()], default=str)
    assert "job.id" in everything  # spans were really recorded
    for forbidden in (SECRET_TEXT, "secret-signature", "store.test", '"ka"', "X-API-Key"):
        assert forbidden not in everything, forbidden
