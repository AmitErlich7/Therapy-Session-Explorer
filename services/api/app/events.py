"""Apply worker progress events to the job table, and consume them from RabbitMQ."""
import logging
import threading
import time

from therapy_common.messaging import JobMessage, connect, consume, declare_queues

from .db import Database

log = logging.getLogger(__name__)

STAGE_ORDER = ["submitted", "media", "transcription", "role_confirmation", "analysis"]
STORAGE_KEYS = ("transcript_key", "media_key", "audio_key", "result_key")


def apply_event(db: Database, msg: JobMessage) -> None:
    """Update a job from a worker event. Safe to call twice with the same event."""
    job = db.get_job(msg.job_id)
    if job is None:
        log.warning("event for unknown job %s ignored", msg.job_id)
        return
    if msg.stage not in STAGE_ORDER:
        log.warning("event with unknown stage %r ignored", msg.stage)
        return
    # A delayed duplicate from an earlier stage must not move the job backwards.
    if STAGE_ORDER.index(msg.stage) < STAGE_ORDER.index(job["stage"]):
        return
    fields = {"stage": msg.stage, "status": msg.settings.get("status", job["status"])}
    fields["reason"] = msg.settings.get("reason") if fields["status"] == "failed" else None
    for key in STORAGE_KEYS:
        if key in msg.storage:
            fields[key] = msg.storage[key]
    if "started_at" in msg.settings and msg.stage == "analysis":
        fields["analysis_started_at"] = msg.settings["started_at"]
    for key in ("transcription_cache", "analysis_cache", "deepgram_calls", "llm_calls"):
        if key in msg.settings:
            fields[key] = msg.settings[key]
    db.update_job(msg.job_id, **fields)


def start_event_consumer(rabbit_url: str, db: Database) -> threading.Thread:
    """Run the job.events consumer in a background thread; reconnect if the broker drops."""

    def run():
        while True:
            try:
                conn = connect(rabbit_url)
                channel = conn.channel()
                declare_queues(channel)
                consume(channel, "job.events", lambda m: apply_event(db, m),
                        on_error=lambda m, e: log.error("event for job %s failed: %s", m.job_id, e))
            except Exception as exc:  # noqa: BLE001 - keep the consumer alive
                log.error("event consumer restarting: %s", exc)
                time.sleep(3)

    thread = threading.Thread(target=run, name="job-events", daemon=True)
    thread.start()
    return thread
