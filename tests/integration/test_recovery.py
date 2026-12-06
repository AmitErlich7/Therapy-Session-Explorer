"""Recovery tests against the real Compose stack. Run with:  pytest tests/integration/test_recovery.py

Needs `docker compose up --build -d` to have been run once, and DEEPGRAM/OPENROUTER keys in .env.
The media test also needs RECOVERY_MEDIA=<path to a short spoken audio/video file> (fictional speech).
"""
import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://localhost:8000"
ROLES = {"speaker_0": "therapist", "speaker_1": "client"}
TURNS = [
    {"id": "t1", "speaker": "speaker_0", "text": "How was your week?", "start": 0, "end": 2},
    {"id": "t2", "speaker": "speaker_1", "text": "I love the shifts when I train someone new.", "start": 2, "end": 6},
    {"id": "t3", "speaker": "speaker_0", "text": "And closing the shop?", "start": 6, "end": 8},
    {"id": "t4", "speaker": "speaker_1", "text": "I feel sad when I close the shop alone.", "start": 8, "end": 12},
]


def compose(*args: str) -> None:
    subprocess.run(["docker", "compose", *args], cwd=ROOT, check=True, capture_output=True, timeout=300)


def api_key() -> str:
    for line in (ROOT / ".env").read_text().splitlines():
        if line.startswith("API_KEYS="):
            return line.split("=", 1)[1].split(",")[0].split(":", 1)[1].strip()
    raise RuntimeError("API_KEYS missing from .env")


def headers() -> dict:
    return {"X-API-Key": api_key()}


def wait_for(check, timeout=120, interval=2):
    end = time.time() + timeout
    while time.time() < end:
        try:
            value = check()
            if value:
                return value
        except (httpx.HTTPError, OSError):
            pass  # the API may be restarting
        time.sleep(interval)
    raise AssertionError("timed out waiting")


def api_up():
    return httpx.get(f"{BASE}/health", timeout=3).status_code == 200


def status(job_id):
    return httpx.get(f"{BASE}/jobs/{job_id}", headers=headers(), timeout=10).json()


def submit_transcript(title: str, prompt: str) -> str:
    item = {"title": title, "youtube_url": "https://www.youtube.com/watch?v=abc", "excerpt_start": "2:00",
            "duration": 12, "source": "transcript", "turns": TURNS, "roles": ROLES, "prompt": prompt}
    res = httpx.post(f"{BASE}/sessions", json={"items": [item]}, headers=headers(), timeout=30).json()
    return res["results"][0]["job_id"]


@pytest.fixture(autouse=True)
def stack_running():
    compose("up", "-d")
    wait_for(api_up)
    yield
    compose("up", "-d")  # always leave the stack running


def test_stopped_analysis_worker_does_not_break_api_and_job_finishes_after_restart():
    compose("stop", "analysis-worker")
    job_id = submit_transcript("Recovery A", f"recovery-a-{time.time()}")
    assert httpx.get(f"{BASE}/sessions", headers=headers(), timeout=10).status_code == 200  # API still answers
    time.sleep(4)
    view = status(job_id)
    assert (view["stage"], view["status"]) == ("analysis", "waiting")
    compose("start", "analysis-worker")
    done = wait_for(lambda: (s := status(job_id))["status"] == "finished" and s, timeout=90)
    assert done["job_id"] == job_id and done["analysis_started_at"] > done["analysis_queued_at"]


def test_waiting_job_and_finished_job_both_survive_docker_compose_down():
    finished_id = submit_transcript("Recovery B1", f"recovery-b1-{time.time()}")
    wait_for(lambda: status(finished_id)["status"] == "finished", timeout=90)
    result_before = httpx.get(f"{BASE}/sessions/{finished_id}/result", headers=headers(), timeout=10).json()

    compose("stop", "analysis-worker")
    waiting_id = submit_transcript("Recovery B2", f"recovery-b2-{time.time()}")
    time.sleep(3)
    assert status(waiting_id)["status"] == "waiting"

    compose("down")  # containers removed; named volumes stay
    compose("up", "-d")
    wait_for(api_up)

    # the finished job is still there, with the same result
    result_after = httpx.get(f"{BASE}/sessions/{finished_id}/result", headers=headers(), timeout=10).json()
    assert result_after["topics"] == result_before["topics"]
    # the job that was waiting in the queue is delivered to the restarted worker and finishes under its old ID
    done = wait_for(lambda: (s := status(waiting_id))["status"] == "finished" and s, timeout=120)
    assert done["job_id"] == waiting_id


@pytest.mark.skipif(not os.getenv("RECOVERY_MEDIA"), reason="set RECOVERY_MEDIA to a short spoken file")
def test_media_job_transcribes_while_analysis_worker_is_stopped_and_clip_survives_restart():
    media = Path(os.environ["RECOVERY_MEDIA"])
    compose("stop", "analysis-worker")
    item = {"title": "Recovery C", "youtube_url": "https://www.youtube.com/watch?v=abc", "excerpt_start": 0,
            "duration": 51, "source": "media", "media_kind": "clip"}
    with media.open("rb") as f:
        res = httpx.post(f"{BASE}/sessions", data={"items": json.dumps([item])}, files={"file_0": f},
                         headers=headers(), timeout=60).json()
    job_id = res["results"][0]["job_id"]
    wait_for(lambda: status(job_id)["stage"] == "role_confirmation", timeout=120)  # transcription finished
    turns = httpx.get(f"{BASE}/sessions/{job_id}/transcript", headers=headers(), timeout=10).json()["turns"]
    assert len(turns) >= 2
    httpx.post(f"{BASE}/sessions/{job_id}/roles", json={"roles": ROLES}, headers=headers(), timeout=10).raise_for_status()
    time.sleep(3)
    assert status(job_id)["status"] == "waiting"  # queued, worker offline

    compose("down")
    compose("up", "-d")
    wait_for(api_up)
    wait_for(lambda: status(job_id)["status"] == "finished", timeout=120)
    link = httpx.get(f"{BASE}/sessions/{job_id}/clip-link", headers=headers(), timeout=10).json()["url"]
    assert len(urllib.request.urlopen(link).read()) > 1000  # the stored clip still plays
