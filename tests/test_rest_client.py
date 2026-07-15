"""Unit tests for market/rest_client.py — BinanceRestClient."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest

from core.exceptions import MarketDataError, RateLimitError
from core.health import HealthStatus
from market.rest_client import (
    BinanceRestClient,
    MAINNET_BASE_URL,
    TESTNET_BASE_URL,
)


@pytest.fixture()
def client() -> BinanceRestClient:
    return BinanceRestClient(api_key="test_api_key", testnet=True, max_retries=2, base_backoff_s=0.01)


def test_client_init() -> None:
    # Testnet client
    client_testnet = BinanceRestClient(api_key="test_key", testnet=True)
    assert client_testnet._base_url == TESTNET_BASE_URL
    assert client_testnet._api_key == "test_key"
    assert client_testnet._max_retries == 3
    assert client_testnet._base_backoff_s == 0.5

    # Mainnet client
    client_mainnet = BinanceRestClient(api_key="test_key", testnet=False)
    assert client_mainnet._base_url == MAINNET_BASE_URL


@pytest.mark.asyncio
async def test_client_start_stop(client: BinanceRestClient) -> None:
    assert client._session is None
    await client.start()
    assert client._session is not None
    assert client._session.closed is False
    # Check headers
    assert client._session.headers.get("X-MBX-APIKEY") == "test_api_key"

    await client.stop()
    assert client._session is None


@pytest.mark.asyncio
async def test_client_health_lifecycle(client: BinanceRestClient) -> None:
    # Before starting
    health = await client.health()
    assert health.healthy is False
    assert "not started" in health.detail
    assert await client.ready() is False

    # After starting
    await client.start()
    health = await client.health()
    assert health.healthy is True
    assert await client.ready() is True

    # When circuit is open
    client._circuit.record_failure()
    client._circuit.record_failure()
    client._circuit.record_failure()
    client._circuit.record_failure()
    client._circuit.record_failure()
    assert client._circuit.state.value == "open"

    health = await client.health()
    assert health.healthy is False
    assert "circuit open" in health.detail
    assert await client.ready() is False

    await client.stop()


@pytest.mark.asyncio
async def test_get_not_started(client: BinanceRestClient) -> None:
    with pytest.raises(MarketDataError, match="must be called before get"):
        await client.get("/fapi/v1/ping")


@pytest.mark.asyncio
async def test_get_success(client: BinanceRestClient) -> None:
    await client.start()

    mock_response = MagicMock()
    mock_response.status = 200
    mock_response.json = AsyncMock(return_value={"status": "ok"})
    mock_response.headers = {}

    mock_get = MagicMock()
    mock_get.__aenter__ = AsyncMock(return_value=mock_response)
    mock_get.__aexit__ = AsyncMock(return_value=None)

    # Patch the session's get method
    with patch.object(client._session, "get", return_value=mock_get):
        result = await client.get("/fapi/v1/ping")
        assert result == {"status": "ok"}
        assert client._circuit._failure_count == 0

    await client.stop()


@pytest.mark.asyncio
async def test_get_4xx_client_error(client: BinanceRestClient) -> None:
    await client.start()

    mock_response = MagicMock()
    mock_response.status = 400
    mock_response.text = AsyncMock(return_value="Bad Request")
    mock_response.headers = {}

    mock_get = MagicMock()
    mock_get.__aenter__ = AsyncMock(return_value=mock_response)
    mock_get.__aexit__ = AsyncMock(return_value=None)

    with patch.object(client._session, "get", return_value=mock_get):
        with pytest.raises(MarketDataError, match="Binance 400: Bad Request"):
            await client.get("/invalid")

        # Non-429 4xx errors should fail immediately and increment failure count
        assert client._circuit._failure_count == 1

    await client.stop()


@pytest.mark.asyncio
async def test_get_429_rate_limited(client: BinanceRestClient) -> None:
    await client.start()

    mock_response_429 = MagicMock()
    mock_response_429.status = 429
    mock_response_429.headers = {"Retry-After": "0.01"}
    mock_response_429.text = AsyncMock(return_value="Rate limit exceeded")

    mock_response_200 = MagicMock()
    mock_response_200.status = 200
    mock_response_200.json = AsyncMock(return_value={"status": "recovered"})
    mock_response_200.headers = {}

    # First attempt: 429, Second attempt: 200
    mock_get_429 = MagicMock()
    mock_get_429.__aenter__ = AsyncMock(return_value=mock_response_429)
    mock_get_429.__aexit__ = AsyncMock(return_value=None)

    mock_get_200 = MagicMock()
    mock_get_200.__aenter__ = AsyncMock(return_value=mock_response_200)
    mock_get_200.__aexit__ = AsyncMock(return_value=None)

    with patch.object(client._session, "get", side_effect=[mock_get_429, mock_get_200]):
        result = await client.get("/fapi/v1/ping")
        assert result == {"status": "recovered"}

    await client.stop()


@pytest.mark.asyncio
async def test_get_429_exhausted(client: BinanceRestClient) -> None:
    await client.start()

    mock_response = MagicMock()
    mock_response.status = 429
    mock_response.headers = {"Retry-After": "0.01"}
    mock_response.text = AsyncMock(return_value="Rate limit exceeded")

    mock_get = MagicMock()
    mock_get.__aenter__ = AsyncMock(return_value=mock_response)
    mock_get.__aexit__ = AsyncMock(return_value=None)

    # All retries fail with 429 (max_retries = 2, so 3 attempts total)
    with patch.object(client._session, "get", return_value=mock_get):
        with pytest.raises(RateLimitError, match="Binance rate limit hit"):
            await client.get("/fapi/v1/ping")

    await client.stop()


@pytest.mark.asyncio
async def test_get_5xx_retries_and_recovers(client: BinanceRestClient) -> None:
    await client.start()

    mock_response_502 = MagicMock()
    mock_response_502.status = 502
    mock_response_502.text = AsyncMock(return_value="Bad Gateway")
    mock_response_502.headers = {}

    mock_response_200 = MagicMock()
    mock_response_200.status = 200
    mock_response_200.json = AsyncMock(return_value={"status": "recovered"})
    mock_response_200.headers = {}

    mock_get_502 = MagicMock()
    mock_get_502.__aenter__ = AsyncMock(return_value=mock_response_502)
    mock_get_502.__aexit__ = AsyncMock(return_value=None)

    mock_get_200 = MagicMock()
    mock_get_200.__aenter__ = AsyncMock(return_value=mock_response_200)
    mock_get_200.__aexit__ = AsyncMock(return_value=None)

    with patch.object(client._session, "get", side_effect=[mock_get_502, mock_get_200]):
        result = await client.get("/fapi/v1/ping")
        assert result == {"status": "recovered"}

    await client.stop()


@pytest.mark.asyncio
async def test_get_network_error_retries_and_exhausts(client: BinanceRestClient) -> None:
    await client.start()

    with patch.object(client._session, "get", side_effect=aiohttp.ClientError("connection refused")):
        with pytest.raises(MarketDataError, match="network error calling"):
            await client.get("/fapi/v1/ping")

    await client.stop()


def test_sync_weight_from_headers(client: BinanceRestClient) -> None:
    mock_response = MagicMock()
    # If header is missing, token budget should not change
    mock_response.headers = {}
    initial_tokens = client._rate_limiter._tokens
    client._sync_weight_from_headers(mock_response)
    assert client._rate_limiter._tokens == initial_tokens

    # Correcting downward based on high weight used
    mock_response.headers = {"X-MBX-USED-WEIGHT-1M": "1000"}
    client._sync_weight_from_headers(mock_response)
    # Remaining capacity = 1200 - 1000 = 200
    assert client._rate_limiter._tokens <= 200.0

    # Test correction doesn't increase tokens above tracked amount if used weight is low
    client._rate_limiter._tokens = 50.0
    mock_response.headers = {"X-MBX-USED-WEIGHT-1M": "10"}  # remaining 1190
    client._sync_weight_from_headers(mock_response)
    # Token budget should remain at 50, not jump to 1190
    assert client._rate_limiter._tokens == 50.0
