"""OpenTelemetry -> Langfuse observability setup for the PydanticAI agent."""

from __future__ import annotations

import base64
import logging

logger = logging.getLogger(__name__)


def setup_observability(public_key: str, secret_key: str, host: str) -> None:
    """Configure OTEL exporter to Langfuse. Silent no-op if keys are absent."""
    if not public_key or not secret_key:
        logger.info("Langfuse keys not set — observability disabled.")
        return

    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from pydantic_ai import Agent

        auth = base64.b64encode(f"{public_key}:{secret_key}".encode()).decode()
        exporter = OTLPSpanExporter(
            endpoint=f"{host}/api/public/otel/v1/traces",
            headers={"Authorization": f"Basic {auth}"},
        )
        provider = TracerProvider()
        provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)

        Agent.instrument_all()
        logger.info("Langfuse observability enabled -> %s", host)

    except ImportError:
        logger.warning("opentelemetry packages not installed — skipping observability.")
    except Exception as exc:
        logger.warning("Observability setup failed: %s", exc)
