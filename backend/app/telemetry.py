"""OpenTelemetry tracer and Prometheus metrics. Events are also persisted so the UI can show the debate trail."""

import os

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from prometheus_client import Counter, Histogram

SERVICE = "p29-debate-and-consensus-evaluator"
tracer = trace.get_tracer(SERVICE, "1.0.0")

debates_finished = Counter("p29_debates", "Terminal debate outcomes", ["reason"])
debater_attempts = Counter("p29_debater_attempts", "Debater model attempts by debater and outcome", ["debater", "outcome"])
verdicts_total = Counter("p29_verdicts", "Verdicts by kind", ["verdict"])
invalid_positions = Counter("p29_invalid_positions", "Debater positions rejected by validation or role rules")
injection_flags = Counter("p29_injection_flags", "Untrusted sentences flagged as instruction-like")
rounds_histogram = Histogram("p29_rounds", "Rounds used per debate", buckets=(1, 2, 3, 4, 5))
debate_seconds = Histogram(
    "p29_debate_seconds",
    "End-to-end debate latency",
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 20, 30, 60),
)


def configure_tracing() -> TracerProvider:
    provider = TracerProvider(resource=Resource.create({"service.name": SERVICE}))
    trace.set_tracer_provider(provider)
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    if endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces")))
    return provider
