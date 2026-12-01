import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

import main
from core.health import HealthStatus, SystemHealth


async def test_periodic_health_logger_keeps_summary_and_reports_service_diagnostics(monkeypatch):
    health = SystemHealth(statuses=(
        HealthStatus(name="market_service", healthy=True),
        HealthStatus(name="paper_trading", healthy=False, detail="warmup pending",
                     diagnostics={"strategy_degradation": {"count": 1, "symbols": ["AAAUSDT"]}}),
    ))
    runtime = Mock(health=AsyncMock(return_value=health))
    logger = Mock()
    monkeypatch.setattr(main, "log", logger)
    monkeypatch.setattr(main.asyncio, "sleep", AsyncMock(side_effect=[None, asyncio.CancelledError()]))
    with pytest.raises(asyncio.CancelledError):
        await main._periodic_health_logger(runtime)
    logger.info.assert_called_once_with(
        "daevai.health_check", healthy=False, summary="UNHEALTHY: paper_trading",
        services={status.name: status.model_dump(mode="json") for status in health.statuses},
    )
