"""Production wiring: reads settings from environment variables.

Run with: uvicorn services.api.app.asgi:build --factory --host 0.0.0.0 --port 8000
"""
import os

from therapy_common.messaging import connect, declare_queues, publish
from therapy_common.storage import Storage

from .auth import parse_api_keys
from .db import Database
from .main import Settings, create_app


class RabbitPublisher:
    """Opens a short-lived connection per publish, so a broker restart never leaves us stuck."""

    def __init__(self, url: str):
        self.url = url

    def publish(self, queue: str, msg) -> None:
        conn = connect(self.url, retries=3, delay=1)
        try:
            channel = conn.channel()
            declare_queues(channel)
            publish(channel, queue, msg)
        finally:
            conn.close()


def build():
    rabbit_url = os.environ["RABBITMQ_URL"]
    settings = Settings(
        api_keys=parse_api_keys(os.environ["API_KEYS"]),
        clip_link_seconds=int(os.getenv("CLIP_LINK_SECONDS", "300")),
        rabbit_url=rabbit_url,
    )
    storage = Storage(os.environ["S3_ENDPOINT"], os.getenv("S3_BUCKET", "therapy"),
                      public_endpoint=os.getenv("S3_PUBLIC_ENDPOINT"))
    db = Database(os.getenv("DB_PATH", "/data/jobs.db"))
    return create_app(settings, db, storage, RabbitPublisher(rabbit_url))
