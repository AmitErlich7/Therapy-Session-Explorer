"""Analysis worker: transcript + roles -> verified findings and follow-up questions."""
import json
import logging
import os
import time

from therapy_common.messaging import JobMessage, RabbitPublisher, make_event, run_consumer
from therapy_common.models import Turn
from therapy_common.storage import Storage

from .analysis import analyse
from .llm import LLMError, OpenRouterClient

log = logging.getLogger(__name__)


def make_handler(storage, publisher, chat, max_calls: int, model: str, clock=time.time):
    def handle(msg: JobMessage) -> None:
        job, s = msg.job_id, msg.settings
        publisher.publish("job.events", make_event(job, "analysis", "running",
                                                   started_at=clock(), queued_at=s.get("queued_at")))
        turns = [Turn(**t) for t in json.loads(storage.get(msg.storage["transcript_key"]))]
        result = analyse(turns, s["roles"], s.get("prompt"), chat, max_calls)
        result["model"] = model
        key = f"{s['owner']}/{job}/result.json"
        storage.put(key, json.dumps(result).encode())
        publisher.publish("job.events", make_event(job, "analysis", "finished", storage={"result_key": key}))

    return handle


def make_error_handler(publisher):
    def on_error(msg: JobMessage, exc: Exception) -> None:
        reason = str(exc) if isinstance(exc, LLMError) else f"Analysis failed ({type(exc).__name__})"
        log.error("analysis job %s failed: %s", msg.job_id, reason)
        publisher.publish("job.events", make_event(msg.job_id, "analysis", "failed", reason=reason))

    return on_error


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    url = os.environ["RABBITMQ_URL"]
    storage = Storage(os.environ["S3_ENDPOINT"], os.getenv("S3_BUCKET", "therapy"))
    storage.ensure_bucket()
    publisher = RabbitPublisher(url)
    model = os.getenv("LLM_MODEL", "z-ai/glm-5.3-flash")
    client = OpenRouterClient(os.getenv("OPENROUTER_API_KEY", ""), model, os.getenv("LLM_REASONING_EFFORT", "minimal"))
    handler = make_handler(storage, publisher, client, int(os.getenv("LLM_MAX_CALLS", "3")), model)
    run_consumer(url, "analysis.jobs", handler, make_error_handler(publisher))


if __name__ == "__main__":
    main()
