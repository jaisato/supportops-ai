from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from supportops.infrastructure.config import Settings


def configure(config: Settings, service: str):
    if config.otlp_endpoint:
        provider = TracerProvider(resource=Resource.create({"service.name": service}))
        headers = dict(part.split("=", 1) for part in config.otlp_headers.split(",") if "=" in part)
        provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=config.otlp_endpoint, headers=headers))
        )
        trace.set_tracer_provider(provider)
    return trace.get_tracer(service)
