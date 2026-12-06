"""Media worker: cut the excerpt, extract audio, store both, hand the job to transcription."""
import logging
import os
import tempfile
from pathlib import Path

from therapy_common.messaging import JobMessage, RabbitPublisher, make_event, run_consumer
from therapy_common.storage import Storage
from therapy_common.tracing import init_tracing, inject_headers, start_span

from .media import MediaError, cut_excerpt, extract_audio, probe_duration

log = logging.getLogger(__name__)
TOLERANCE = 1.0  # seconds of slack when comparing media length to the excerpt


def make_handler(storage, publisher, workdir=None):
    def handle(msg: JobMessage) -> None:
        with start_span("media.process", msg.job_id, msg.trace_headers, **{"media.kind": msg.settings["media_kind"]}):
            _process(msg)

    def _process(msg: JobMessage) -> None:
        job = msg.job_id
        s = msg.settings
        owner, start, duration = s["owner"], float(s["excerpt_start"]), float(s["duration"])
        publisher.publish("job.events", make_event(job, "media", "running"))
        with tempfile.TemporaryDirectory(dir=workdir) as tmp:
            src = Path(tmp) / "upload"
            src.write_bytes(storage.get(msg.storage["media_key"]))
            total = probe_duration(src)
            if s["media_kind"] == "full_video":
                if total < start + duration - TOLERANCE:
                    raise MediaError(
                        f"The video is {total:.0f}s, shorter than the {start + duration:.0f}s the excerpt needs. "
                        "Attach the full video, or declare the file as a pre-cut clip (media_kind 'clip').")
                clip = Path(tmp) / "clip.mp4"
                cut_excerpt(src, start, duration, clip)
            else:
                if total > duration + max(2.0, 0.1 * duration):
                    raise MediaError(
                        f"The file is {total:.0f}s but the excerpt is {duration:.0f}s, so it looks like "
                        "a full video. Resubmit with media_kind 'full_video'.")
                clip = src  # a pre-cut clip is used exactly as supplied
            audio = Path(tmp) / "audio.wav"
            extract_audio(clip, audio)
            clip_key, audio_key = f"{owner}/{job}/clip.mp4", f"{owner}/{job}/audio.wav"
            storage.put(clip_key, clip.read_bytes())
            storage.put(audio_key, audio.read_bytes())
        keys = {"media_key": clip_key, "audio_key": audio_key}
        publisher.publish("transcribe.jobs", JobMessage(job, "transcription", keys, s, inject_headers()))
        publisher.publish("job.events", make_event(job, "media", "finished", storage=keys))

    return handle


def make_error_handler(publisher):
    def on_error(msg: JobMessage, exc: Exception) -> None:
        reason = str(exc) if isinstance(exc, MediaError) else f"Media processing failed ({type(exc).__name__})"
        log.error("media job %s failed: %s", msg.job_id, reason)
        publisher.publish("job.events", make_event(msg.job_id, "media", "failed", reason=reason))

    return on_error


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    init_tracing("media-worker")
    url = os.environ["RABBITMQ_URL"]
    storage = Storage(os.environ["S3_ENDPOINT"], os.getenv("S3_BUCKET", "therapy"))
    storage.ensure_bucket()
    publisher = RabbitPublisher(url)
    run_consumer(url, "media.jobs", make_handler(storage, publisher), make_error_handler(publisher))


if __name__ == "__main__":
    main()
