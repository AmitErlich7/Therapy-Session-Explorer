import json

import pytest

from services.transcription.app.deepgram_client import TranscriptionError, turns_from_deepgram
from services.transcription.app.worker import make_error_handler, make_handler
from therapy_common.messaging import JobMessage

PAYLOAD = {"results": {"utterances": [
    {"start": 0.0, "end": 2.4, "transcript": "How was your week?", "speaker": 0},
    {"start": 2.9, "end": 7.1, "transcript": "I love the shifts when I train someone new.", "speaker": 1},
    {"start": 7.5, "end": 9.0, "transcript": "And closing the shop?", "speaker": 0},
]}}


class FakeStorage:
    def __init__(self): self.files = {}
    def put(self, key, data): self.files[key] = data
    def get(self, key): return self.files[key]


class FakePublisher:
    def __init__(self): self.sent = []
    def publish(self, queue, msg): self.sent.append((queue, msg))


def test_turns_have_ordered_unique_ids_and_speaker_labels():
    turns = turns_from_deepgram(PAYLOAD)
    assert [t.id for t in turns] == ["t1", "t2", "t3"]
    assert [t.speaker for t in turns] == ["speaker_0", "speaker_1", "speaker_0"]
    assert turns[1].text == "I love the shifts when I train someone new."
    assert all(t.start < t.end for t in turns)


def test_falls_back_to_words_when_no_utterances():
    words = [{"word": "hello", "punctuated_word": "Hello", "start": 0.0, "end": 0.4, "speaker": 0},
             {"word": "there", "punctuated_word": "there.", "start": 0.4, "end": 0.8, "speaker": 0},
             {"word": "hi", "punctuated_word": "Hi.", "start": 1.0, "end": 1.2, "speaker": 1}]
    payload = {"results": {"channels": [{"alternatives": [{"words": words}]}]}}
    turns = turns_from_deepgram(payload)
    assert [(t.speaker, t.text) for t in turns] == [("speaker_0", "Hello there."), ("speaker_1", "Hi.")]


def test_no_speech_is_a_clear_error():
    with pytest.raises(TranscriptionError, match="No speech"):
        turns_from_deepgram({"results": {"utterances": []}})


def test_handler_stores_transcript_and_waits_for_role_confirmation():
    storage, pub = FakeStorage(), FakePublisher()
    storage.put("alice/j1/audio.wav", b"RIFFfake")
    seen = []
    handler = make_handler(storage, pub, lambda audio: seen.append(audio) or PAYLOAD)
    handler(JobMessage("j1", "transcription", {"media_key": "alice/j1/clip.mp4", "audio_key": "alice/j1/audio.wav"},
                       {"owner": "alice"}))
    assert seen == [b"RIFFfake"]
    stored = json.loads(storage.files["alice/j1/transcript.json"])
    assert stored[1]["speaker"] == "speaker_1" and stored[1]["start"] == 2.9
    assert not any(q == "analysis.jobs" for q, _ in pub.sent)  # analysis only after roles are confirmed
    last = pub.sent[-1][1]
    assert (last.stage, last.settings["status"], last.storage) == (
        "role_confirmation", "waiting", {"transcript_key": "alice/j1/transcript.json"})


def test_error_handler_reports_reason_without_internals():
    pub = FakePublisher()
    make_error_handler(pub)(JobMessage("j1", "transcription"), TranscriptionError("No speech was detected"))
    make_error_handler(pub)(JobMessage("j1", "transcription"), ValueError("token abc123"))
    first, second = (m.settings for _, m in pub.sent)
    assert first["reason"] == "No speech was detected"
    assert "abc123" not in second["reason"]
