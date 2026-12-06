import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from therapy_common import tracing


@pytest.fixture
def spans():
    """Collect finished spans in memory; tracing is reset for every test."""
    exporter = InMemorySpanExporter()
    tracing.init_tracing("test", exporter=exporter, simple=True)
    yield exporter
    tracing.init_tracing("test", exporter=None)
