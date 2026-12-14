"""OpenTelemetry setup for the worker.

Spans go over OTLP/HTTP to the OTel Collector, which forwards them to Tempo.
Nothing is sent unless OTEL_EXPORTER_OTLP_ENDPOINT is set (so the CLI and
local runs stay quiet). Service name comes from OTEL_SERVICE_NAME.

There is no OTel library for nats-py, so trace context crosses NATS by hand:
`inject()` puts the W3C `traceparent` into message headers, `extract()` reads
it back. Same as HTTP headers.
"""

import os

from opentelemetry import propagate, trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider

tracer = trace.get_tracer("reelfarm.worker")
_provider: TracerProvider | None = None


def setup() -> None:
    global _provider
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.botocore import BotocoreInstrumentor
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    _provider = TracerProvider(resource=Resource.create({
        "k8s.pod.name": os.environ.get("POD_NAME", ""),
        "k8s.node.name": os.environ.get("NODE_NAME", ""),
    }))
    _provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(_provider)
    BotocoreInstrumentor().instrument()  # a span per S3 call


def flush() -> None:
    """Send finished spans now. Used before risky work, so a killed attempt still shows."""
    if _provider:
        _provider.force_flush(timeout_millis=2000)


def shutdown() -> None:
    if _provider:
        _provider.shutdown()


def inject() -> dict:
    headers: dict = {}
    propagate.inject(headers)
    return headers


def extract(headers: dict | None):
    return propagate.extract(headers or {})


def trace_id() -> str | None:
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else None
