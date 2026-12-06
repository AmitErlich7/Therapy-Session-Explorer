"""RabbitMQ helpers: durable queues, persistent messages, manual acks."""
import json
import logging
import time
from dataclasses import asdict, dataclass, field
from typing import Callable

import pika

log = logging.getLogger(__name__)

QUEUES = ["media.jobs", "transcribe.jobs", "analysis.jobs", "job.events"]


@dataclass
class JobMessage:
    """What travels through the queues. Never carries transcripts or secrets."""
    job_id: str
    stage: str
    storage: dict = field(default_factory=dict)  # e.g. {"bucket": ..., "key": ...}
    settings: dict = field(default_factory=dict)
    trace_headers: dict = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, text: str | bytes) -> "JobMessage":
        return cls(**json.loads(text))


def connect(url: str, retries: int = 30, delay: float = 2.0) -> pika.BlockingConnection:
    """Connect to the broker, waiting while it is still starting."""
    for attempt in range(1, retries + 1):
        try:
            return pika.BlockingConnection(pika.URLParameters(url))
        except pika.exceptions.AMQPConnectionError:
            if attempt == retries:
                raise
            log.info("RabbitMQ not ready (attempt %d/%d)", attempt, retries)
            time.sleep(delay)
    raise RuntimeError("unreachable")


def declare_queues(channel) -> None:
    for queue in QUEUES:
        channel.queue_declare(queue=queue, durable=True)


def publish(channel, queue: str, msg: JobMessage) -> None:
    channel.basic_publish(
        exchange="",
        routing_key=queue,
        body=msg.to_json().encode(),
        properties=pika.BasicProperties(delivery_mode=2, content_type="application/json"),
    )


def consume(
    channel,
    queue: str,
    handler: Callable[[JobMessage], None],
    on_error: Callable[[JobMessage, Exception], None] | None = None,
) -> None:
    """Run `handler` per message; ack only after it succeeds.

    A failing handler is reported through `on_error` and the message is dropped
    (not requeued), so one bad job cannot loop forever.
    """
    channel.basic_qos(prefetch_count=1)

    def callback(ch, method, properties, body):
        msg = JobMessage.from_json(body)
        try:
            handler(msg)
        except Exception as exc:  # noqa: BLE001 - report every handler failure
            ch.basic_nack(method.delivery_tag, requeue=False)
            if on_error:
                on_error(msg, exc)
            return
        ch.basic_ack(method.delivery_tag)

    channel.basic_consume(queue=queue, on_message_callback=callback)
    channel.start_consuming()
