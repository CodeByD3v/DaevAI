"""
Structured logging setup (structlog), JSON output, correlation-ID
propagation per event chain so a single trade can be traced end to end
across every service's log lines.

Usage:
    from core.logging import configure_logging, get_logger
    configure_logging(config)
    log = get_logger(__name__)
    log.info("market_service.started", symbol_count=412)
"""

from __future__ import annotations

import logging
import sys

import structlog

from core.config import Settings

_configured = False


def configure_logging(config: Settings) -> None:
    """Idempotent -- safe to call more than once (e.g. in tests)."""
    global _configured
    if _configured:
        return

    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=getattr(logging, config.log_level.upper(), logging.INFO),
    )

    shared_processors: list = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    renderer = (
        structlog.processors.JSONRenderer()
        if config.log_format == "json"
        else structlog.dev.ConsoleRenderer()
    )

    structlog.configure(
        processors=shared_processors + [renderer],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, config.log_level.upper(), logging.INFO)
        ),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )
    _configured = True


def get_logger(name: str = "") -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)


def bind_correlation_id(correlation_id: str) -> None:
    """Bind a correlation_id to the current context so every log line
    emitted while processing one event chain carries it automatically,
    without threading it through every function signature."""
    structlog.contextvars.bind_contextvars(correlation_id=correlation_id)


def clear_correlation_id() -> None:
    structlog.contextvars.unbind_contextvars("correlation_id")
