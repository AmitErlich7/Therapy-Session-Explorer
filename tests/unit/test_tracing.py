import pytest
from opentelemetry.trace import StatusCode

from therapy_common.tracing import inject_headers, start_span


def by_name(spans, name):
    return next(s for s in spans.get_finished_spans() if s.name == name)


def test_child_span_continues_the_trace_from_message_headers(spans):
    with start_span("api.submit", "job-1"):
        headers = inject_headers()
    assert "traceparent" in headers
    with start_span("media.process", "job-1", headers):
        pass
    parent, child = by_name(spans, "api.submit"), by_name(spans, "media.process")
    assert child.context.trace_id == parent.context.trace_id
    assert child.parent.span_id == parent.context.span_id


def test_every_span_carries_the_job_id_and_extra_attributes(spans):
    with start_span("analysis.process", "job-9", **{"analysis.queued_at": 50.0}):
        pass
    attrs = by_name(spans, "analysis.process").attributes
    assert attrs["job.id"] == "job-9" and attrs["analysis.queued_at"] == 50.0


def test_failure_marks_span_as_error_without_recording_the_exception_message(spans):
    with pytest.raises(ValueError):
        with start_span("x", "job-1"):
            raise ValueError("token abc123 leaked")
    span = by_name(spans, "x")
    assert span.status.status_code == StatusCode.ERROR
    assert "abc123" not in str(span.status.description) and span.events == ()


def test_without_headers_a_new_trace_starts(spans):
    with start_span("a", "j1"):
        pass
    with start_span("b", "j2"):
        pass
    assert by_name(spans, "a").context.trace_id != by_name(spans, "b").context.trace_id
