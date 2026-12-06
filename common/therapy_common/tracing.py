"""OpenTelemetry helpers. Spans carry job IDs, counts and timings only - never transcripts, keys or URLs."""
import logging
import os
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.propagate import extract, inject
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor
from opentelemetry.trace import Status, StatusCode

log = logging.getLogger(__name__)
EU_ENDPOINT = "https://otlp.eu01.nr-data.net"

_tracer = TracerProvider().get_tracer("therapy-session-explorer")


def init_tracing(service_name: str, exporter=None, simple: bool = False) -> None:
    """Set up tracing for this process. Without an exporter and without a New Relic key, spans are
    still created (so trace context keeps flowing through messages) but are not sent anywhere."""
    global _tracer
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    if exporter is None:
        exporter = _new_relic_exporter()
    if exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(exporter) if simple else BatchSpanProcessor(exporter))
    _tracer = provider.get_tracer("therapy-session-explorer")


def _new_relic_exporter():
    key = os.getenv("NEW_RELIC_LICENSE_KEY", "")
    if not key:
        log.warning("NEW_RELIC_LICENSE_KEY not set: traces are not exported")
        return None
    endpoint = os.getenv("NEW_RELIC_OTLP_ENDPOINT", EU_ENDPOINT).rstrip("/")
    return OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces", headers={"api-key": key})


def inject_headers() -> dict:
    """W3C trace context of the current span, to put in a RabbitMQ message."""
    headers: dict = {}
    inject(headers)
    return headers


def context_from(headers: dict | None) -> Context | None:
    return extract(headers) if headers else None


@contextmanager
def start_span(name: str, job_id: str, headers: dict | None = None, **attributes):
    """Span for one stage of a job; continues the trace in `headers` when given.

    Exceptions mark the span as failed but their text is not recorded (it could contain anything)."""
    with _tracer.start_as_current_span(
        name, context=context_from(headers), attributes={"job.id": job_id, **attributes},
        record_exception=False, set_status_on_exception=False,
    ) as span:
        try:
            yield span
        except Exception as exc:
            span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            raise
