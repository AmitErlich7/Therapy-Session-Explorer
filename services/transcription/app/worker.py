"""Transcription worker: audio -> speaker turns, then wait for the owner to confirm roles."""
import json
import logging
import os
from dataclasses import asdict

from therapy_common.cache import cache_get, transcript_cache_key
from therapy_common.messaging import JobMessage, RabbitPublisher, make_event, run_consumer
from therapy_common.storage import Storage
from therapy_common.tracing import init_tracing, start_span

from .deepgram_client import DeepgramClient, TranscriptionError, turns_from_deepgram

log = logging.getLogger(__name__)


def make_handler(storage, publisher, transcribe, stt_model: str = "nova-3"):
    """`transcribe(audio_bytes) -> deepgram payload`; injected so tests need no network."""

    def handle(msg: JobMessage) -> None:
        with start_span("transcription.process", msg.job_id, msg.trace_headers) as span:
            _process(msg, span)

    def _process(msg: JobMessage, span) -> None:
        job, owner = msg.job_id, msg.settings["owner"]
        publisher.publish("job.events", make_event(job, "transcription", "running"))
        cache_key = transcript_cache_key(owner, msg.settings["content_hash"], msg.settings["media_kind"],
                                         msg.settings["excerpt_start"], msg.settings["duration"], stt_model)
        data = cache_get(storage, cache_key)
        hit = data is not None
        if not hit:
            turns = turns_from_deepgram(transcribe(storage.get(msg.storage["audio_key"])))
            data = json.dumps([asdict(t) for t in turns]).encode()
            storage.put(cache_key, data)
        span.set_attribute("transcription.cache", "hit" if hit else "miss")
        span.set_attribute("deepgram.calls", 0 if hit else 1)
        key = f"{owner}/{job}/transcript.json"
        storage.put(key, data)
        # Analysis is queued by the API once the owner confirms who is client and therapist.
        publisher.publish("job.events", make_event(
            job, "role_confirmation", "waiting", storage={"transcript_key": key},
            transcription_cache="hit" if hit else "miss", deepgram_calls=0 if hit else 1))

    return handle


def make_error_handler(publisher):
    def on_error(msg: JobMessage, exc: Exception) -> None:
        reason = str(exc) if isinstance(exc, TranscriptionError) else f"Transcription failed ({type(exc).__name__})"
        log.error("transcription job %s failed: %s", msg.job_id, reason)
        publisher.publish("job.events", make_event(msg.job_id, "transcription", "failed", reason=reason))

    return on_error


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    init_tracing("transcription-worker")
    url = os.environ["RABBITMQ_URL"]
    storage = Storage(os.environ["S3_ENDPOINT"], os.getenv("S3_BUCKET", "therapy"))
    storage.ensure_bucket()
    publisher = RabbitPublisher(url)
    client = DeepgramClient(os.getenv("DEEPGRAM_API_KEY", ""), os.getenv("DEEPGRAM_MODEL", "nova-3"))
    run_consumer(url, "transcribe.jobs", make_handler(storage, publisher, client, client.model), make_error_handler(publisher))


if __name__ == "__main__":
    main()
