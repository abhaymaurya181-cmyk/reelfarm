"""OpenTelemetry setup for the API.

Spans go over OTLP/HTTP to the OTel Collector, which forwards them to Tempo.
Nothing is sent unless OTEL_EXPORTER_OTLP_ENDPOINT is set (tests stay quiet).

Trace shape: POST /jobs is the root of a job's trace. Each frame's publish
is a child, and the W3C `traceparent` goes into the NATS message headers, so
the worker continues the same trace. Workers send it back on their events, so
`event.record` (and its SQL) joins the trace too.
"""

import os

from opentelemetry import propagate, trace

tracer = trace.get_tracer("reelfarm.api")


def setup(app, engine) -> None:
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider()
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    # Probes and scrapes would be most of the traces and say nothing.
    FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz,readyz,metrics")
    SQLAlchemyInstrumentor().instrument(engine=engine.sync_engine)


def inject(headers: dict) -> dict:
    propagate.inject(headers)
    return headers


def extract(headers: dict | None):
    return propagate.extract(headers or {})
