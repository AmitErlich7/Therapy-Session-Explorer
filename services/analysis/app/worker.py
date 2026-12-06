"""Analysis worker: transcript + roles -> verified findings and follow-up questions."""
import hashlib
import json
import logging
import os
import time

from therapy_common.cache import analysis_cache_key, cache_get, content_hash
from therapy_common.messaging import JobMessage, RabbitPublisher, make_event, run_consumer
from therapy_common.models import Turn
from therapy_common.storage import Storage
from therapy_common.tracing import init_tracing, start_span

from .analysis import analyse
from .llm import LLMError, OpenRouterClient
from .prompt import SYSTEM

log = logging.getLogger(__name__)
# Changing the built-in prompt changes this, so old cached analyses are not reused.
PROMPT_VERSION = hashlib.sha256(SYSTEM.encode()).hexdigest()[:12]


def make_handler(storage, publisher, chat, max_calls: int, model: str, clock=time.time):
    def handle(msg: JobMessage) -> None:
        started, queued = clock(), msg.settings.get("queued_at")
        attrs = {"analysis.started_at": started}
        if queued is not None:  # how long the job waited in the queue
            attrs.update({"analysis.queued_at": queued, "analysis.wait_seconds": round(started - queued, 3)})
        with start_span("analysis.process", msg.job_id, msg.trace_headers, **attrs) as span:
            _process(msg, started, span)

    def _process(msg: JobMessage, started: float, span) -> None:
        job, s = msg.job_id, msg.settings
        publisher.publish("job.events", make_event(job, "analysis", "running",
                                                   started_at=started, queued_at=s.get("queued_at")))
        transcript = storage.get(msg.storage["transcript_key"])
        cache_key = analysis_cache_key(s["owner"], content_hash(transcript), s["roles"], s.get("prompt"),
                                       model, PROMPT_VERSION)
        cached = cache_get(storage, cache_key)
        if cached is not None:
            result = json.loads(cached)
            # Nothing was sent to the model for this job, so report no calls or tokens.
            result.update(cache="hit", llm_calls=0, usage={"prompt_tokens": 0, "completion_tokens": 0})
        else:
            turns = [Turn(**t) for t in json.loads(transcript)]
            result = analyse(turns, s["roles"], s.get("prompt"), chat, max_calls)
            result.update(model=model, cache="miss")
            storage.put(cache_key, json.dumps(result).encode())
        span.set_attribute("analysis.cache", result["cache"])
        span.set_attribute("llm.calls", result["llm_calls"])
        span.set_attribute("llm.model", model)
        key = f"{s['owner']}/{job}/result.json"
        storage.put(key, json.dumps(result).encode())
        publisher.publish("job.events", make_event(job, "analysis", "finished", storage={"result_key": key},
                                                   analysis_cache=result["cache"], llm_calls=result["llm_calls"]))

    return handle


def make_error_handler(publisher):
    def on_error(msg: JobMessage, exc: Exception) -> None:
        reason = str(exc) if isinstance(exc, LLMError) else f"Analysis failed ({type(exc).__name__})"
        log.error("analysis job %s failed: %s", msg.job_id, reason)
        publisher.publish("job.events", make_event(msg.job_id, "analysis", "failed", reason=reason))

    return on_error


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    init_tracing("analysis-worker")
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
