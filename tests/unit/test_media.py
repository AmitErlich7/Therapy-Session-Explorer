import subprocess
from pathlib import Path

import pytest

from services.media.app.media import MediaError, cut_excerpt, extract_audio, probe_duration
from services.media.app.worker import make_handler
from therapy_common.messaging import JobMessage, make_event


def make_video(path: Path, seconds: float, audio: bool = True) -> Path:
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc=size=160x120:rate=10:duration={seconds}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p"] + (["-c:a", "aac"] if audio else []) + [str(path)]
    subprocess.run(cmd, check=True)
    return path


class FakeStorage:
    def __init__(self): self.files = {}
    def put(self, key, data): self.files[key] = data
    def get(self, key): return self.files[key]


class FakePublisher:
    def __init__(self): self.sent = []
    def publish(self, queue, msg): self.sent.append((queue, msg))


@pytest.fixture(scope="module")
def video6(tmp_path_factory):
    return make_video(tmp_path_factory.mktemp("v") / "six.mp4", 6)


def test_cut_excerpt_has_requested_length(video6, tmp_path):
    out = tmp_path / "cut.mp4"
    cut_excerpt(video6, 2, 3, out)
    assert probe_duration(out) == pytest.approx(3, abs=0.4)


def test_extract_audio_makes_wav(video6, tmp_path):
    out = tmp_path / "a.wav"
    extract_audio(video6, out)
    assert out.read_bytes()[:4] == b"RIFF"
    assert probe_duration(out) == pytest.approx(6, abs=0.3)


def test_video_without_audio_track_is_a_clear_error(tmp_path):
    silent = make_video(tmp_path / "silent.mp4", 2, audio=False)
    with pytest.raises(MediaError, match="audio"):
        extract_audio(silent, tmp_path / "a.wav")


def setup_job(video_path, kind, start, duration):
    storage, pub = FakeStorage(), FakePublisher()
    storage.put("alice/j1/upload", Path(video_path).read_bytes())
    msg = JobMessage("j1", "media", {"media_key": "alice/j1/upload"},
                     {"owner": "alice", "media_kind": kind, "excerpt_start": start,
                      "duration": duration, "roles": None, "prompt": None})
    return storage, pub, msg


def test_full_video_is_cut_and_audio_extracted(video6, tmp_path):
    storage, pub, msg = setup_job(video6, "full_video", 2, 3)
    make_handler(storage, pub, tmp_path)(msg)
    assert probe_duration(_save(storage.files["alice/j1/clip.mp4"], tmp_path / "c.mp4")) == pytest.approx(3, abs=0.4)
    assert storage.files["alice/j1/audio.wav"][:4] == b"RIFF"
    nxt = next(m for q, m in pub.sent if q == "transcribe.jobs")
    assert nxt.job_id == "j1"
    assert nxt.storage == {"media_key": "alice/j1/clip.mp4", "audio_key": "alice/j1/audio.wav"}
    assert nxt.settings["owner"] == "alice"
    events = [(q, m) for q, m in pub.sent if q == "job.events"]
    assert events[-1][1].settings["status"] == "finished"
    assert events[-1][1].storage["media_key"] == "alice/j1/clip.mp4"


def test_precut_clip_is_stored_as_supplied(tmp_path):
    clip = make_video(tmp_path / "clip.mp4", 3)
    storage, pub, msg = setup_job(clip, "clip", 132, 3)
    make_handler(storage, pub, tmp_path)(msg)
    assert storage.files["alice/j1/clip.mp4"] == clip.read_bytes()
    assert any(q == "transcribe.jobs" for q, _ in pub.sent)


def test_full_video_too_short_for_excerpt_says_what_to_attach(video6, tmp_path):
    storage, pub, msg = setup_job(video6, "full_video", 5, 10)
    with pytest.raises(MediaError, match="shorter than"):
        make_handler(storage, pub, tmp_path)(msg)
    assert not any(q == "transcribe.jobs" for q, _ in pub.sent)


def test_long_file_declared_as_clip_is_flagged(video6, tmp_path):
    storage, pub, msg = setup_job(video6, "clip", 0, 2)
    with pytest.raises(MediaError, match="full_video"):
        make_handler(storage, pub, tmp_path)(msg)


def test_make_event_shape():
    ev = make_event("j1", "media", "failed", reason="bad file", storage={"media_key": "k"})
    assert (ev.job_id, ev.stage, ev.storage) == ("j1", "media", {"media_key": "k"})
    assert ev.settings == {"status": "failed", "reason": "bad file"}


def _save(data, path):
    path.write_bytes(data)
    return path


def test_error_handler_reports_user_safe_reason():
    from services.media.app.worker import make_error_handler
    pub = FakePublisher()
    make_error_handler(pub)(JobMessage("j1", "media"), MediaError("no audio"))
    make_error_handler(pub)(JobMessage("j1", "media"), KeyError("secret-key-name"))
    first, second = (m.settings for _, m in pub.sent)
    assert first == {"status": "failed", "reason": "no audio"}
    assert "secret-key-name" not in second["reason"] and "KeyError" in second["reason"]
