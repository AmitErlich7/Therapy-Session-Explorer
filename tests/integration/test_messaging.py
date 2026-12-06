"""Needs RabbitMQ on localhost:5672 and SeaweedFS S3 on localhost:8333."""
import urllib.request
import uuid

from therapy_common.messaging import (
    QUEUES, JobMessage, connect, consume, declare_queues, publish,
)
from therapy_common.storage import Storage

RABBIT_URL = "amqp://guest:guest@localhost:5672/"


def test_message_json_round_trip():
    msg = JobMessage("job-1", "media", {"bucket": "b", "key": "k"}, {"x": 1}, {"traceparent": "00-a-b-01"})
    assert JobMessage.from_json(msg.to_json()) == msg


def test_publish_then_consume_returns_equal_message():
    conn = connect(RABBIT_URL, retries=3, delay=1)
    ch = conn.channel()
    declare_queues(ch)
    ch.queue_purge("media.jobs")
    sent = JobMessage(str(uuid.uuid4()), "media", {"bucket": "b", "key": "k"})
    publish(ch, "media.jobs", sent)
    got = []

    def handler(msg):
        got.append(msg)
        ch.stop_consuming()

    consume(ch, "media.jobs", handler)
    assert got == [sent]
    conn.close()


def test_queues_are_durable_and_messages_persistent():
    conn = connect(RABBIT_URL, retries=3, delay=1)
    ch = conn.channel()
    declare_queues(ch)
    ch.queue_purge("analysis.jobs")
    publish(ch, "analysis.jobs", JobMessage("j", "analysis"))
    for q in QUEUES:
        ch.queue_declare(q, durable=True, passive=False)  # raises if declared non-durable
    _, props, _ = ch.basic_get("analysis.jobs", auto_ack=True)
    assert props.delivery_mode == 2
    conn.close()


def test_failed_handler_does_not_requeue_forever():
    conn = connect(RABBIT_URL, retries=3, delay=1)
    ch = conn.channel()
    declare_queues(ch)
    ch.queue_purge("transcribe.jobs")
    publish(ch, "transcribe.jobs", JobMessage("j", "transcribe"))
    errors = []

    def handler(msg):
        raise RuntimeError("boom")

    def on_error(msg, exc):
        errors.append(str(exc))
        ch.stop_consuming()

    consume(ch, "transcribe.jobs", handler, on_error=on_error)
    assert errors == ["boom"]
    assert ch.queue_declare("transcribe.jobs", durable=True).method.message_count == 0
    conn.close()


def test_storage_put_get_and_presign():
    store = Storage("http://localhost:8333", f"test-{uuid.uuid4().hex[:8]}")
    store.ensure_bucket()
    store.put("a/b.txt", b"hello")
    assert store.get("a/b.txt") == b"hello"
    url = store.presign("a/b.txt", 60)
    assert urllib.request.urlopen(url).read() == b"hello"
