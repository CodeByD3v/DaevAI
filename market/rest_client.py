"""
Binance USDT-M Futures REST client. Only responsibility: talk to Binance
over HTTP with correct rate-limit/retry/circuit-breaker behavior. Does
not know about symbols, candles, or trading decisions -- see
docs/ARCHITECTURE.md §5.1.

Weight limits: Binance's futures REST API enforces a weight budget per
IP per minute (the exact number has changed over time and differs by
endpoint -- check https://binance-docs.github.io/apidocs/futures/en/
for current values). Rather than hardcode a number that may already be
stale, the limiter's capacity/refill_rate are configurable and default
to a conservative value; every method here also reads Binance's
X-MBX-USED-WEIGHT-1M response header so the limiter can be corrected
against ground truth rather than drifting from an assumed budget.

Testnet URL note (checked 2026-07-15): Binance renamed the Futures
Testnet REST endpoint from the historic `testnet.binancefuture.com` to
`demo-fapi.binance.com` as part of a broader "Demo Trading" rebrand --
see https://developers.binance.com/docs/derivatives/usds-margined-futures/general-info
("Testnet API Information"). The old domain may or may not still work
as an alias; this uses the officially documented current value. If
Binance moves it again, this is the one constant to check first.
"""

from __future__ import annotations

import asyncio
import random
from typing import Any

import aiohttp

from core.exceptions import MarketDataError, RateLimitError
from core.health import HealthStatus
from core.logging import get_logger
from core.resilience import CircuitBreaker, CircuitOpenError, TokenBucketRateLimiter

log = get_logger(__name__)

TESTNET_BASE_URL = "https://demo-fapi.binance.com"
MAINNET_BASE_URL = "https://fapi.binance.com"

# Conservative default -- deliberately well under Binance's published
# budget so a mis-estimated per-request weight doesn't trip a ban.
# Corrected at runtime from the X-MBX-USED-WEIGHT-1M response header.
DEFAULT_WEIGHT_CAPACITY = 1200.0
DEFAULT_WEIGHT_REFILL_PER_SECOND = 1200.0 / 60.0


class BinanceRestClient:
    """Implements the Service lifecycle protocol (start/stop/health/ready).
    Holds only a read-only market-data API key -- never the execution key.
    See docs/ARCHITECTURE.md §9 (Security Boundaries).
    """

    def __init__(
        self,
        api_key: str,
        testnet: bool = True,
        *,
        max_retries: int = 3,
        base_backoff_s: float = 0.5,
    ) -> None:
        self._api_key = api_key
        self._base_url = TESTNET_BASE_URL if testnet else MAINNET_BASE_URL
        self._max_retries = max_retries
        self._base_backoff_s = base_backoff_s
        self._session: aiohttp.ClientSession | None = None
        self._rate_limiter = TokenBucketRateLimiter(
            DEFAULT_WEIGHT_CAPACITY, DEFAULT_WEIGHT_REFILL_PER_SECOND
        )
        self._circuit = CircuitBreaker("binance_rest", failure_threshold=5, recovery_timeout=30.0)

    # -- Service lifecycle protocol --

    async def start(self) -> None:
        self._session = aiohttp.ClientSession(
            base_url=self._base_url,
            headers={"X-MBX-APIKEY": self._api_key} if self._api_key else {},
            timeout=aiohttp.ClientTimeout(total=10),
        )

    async def stop(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def health(self) -> HealthStatus:
        if self._session is None or self._session.closed:
            return HealthStatus(name="binance_rest", healthy=False, detail="not started")
        if self._circuit.state.value == "open":
            return HealthStatus(name="binance_rest", healthy=False, detail="circuit open")
        return HealthStatus(name="binance_rest", healthy=True)

    async def ready(self) -> bool:
        status = await self.health()
        return status.healthy

    # -- Requests --

    async def get(self, path: str, params: dict[str, Any] | None = None, weight: int = 1) -> Any:
        """GET a public/read-only endpoint. Raises MarketDataError on
        unrecoverable failure, RateLimitError if Binance itself rejects
        the request for being rate-limited (distinct from our own
        pre-emptive limiter -- this means we still hit their ceiling,
        which the caller should treat as a signal to back off harder)."""
        if self._session is None:
            raise MarketDataError("BinanceRestClient.start() must be called before get()")

        self._circuit.before_call()  # raises CircuitOpenError if open
        await self._rate_limiter.acquire(weight)

        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                async with self._session.get(path, params=params) as resp:
                    self._sync_weight_from_headers(resp)

                    if resp.status == 200:
                        self._circuit.record_success()
                        return await resp.json()

                    if resp.status in (429, 418):
                        # Binance says: back off. Respect Retry-After if given.
                        retry_after = float(resp.headers.get("Retry-After", "1"))
                        log.error(
                            "binance_rest.rate_limited",
                            status=resp.status,
                            retry_after=retry_after,
                            attempt=attempt,
                        )
                        self._circuit.record_failure()
                        if attempt >= self._max_retries:
                            raise RateLimitError(f"Binance rate limit hit (status {resp.status})")
                        await asyncio.sleep(retry_after)
                        continue

                    if 500 <= resp.status < 600:
                        # Server-side, transient -- worth retrying. Deliberately
                        # do NOT raise here: raising would be caught by the
                        # `except MarketDataError` below, which exists to make
                        # 4xx errors fail immediately without retry. Setting
                        # last_exc and falling through to the loop's backoff
                        # logic is what actually triggers a retry attempt.
                        body = await resp.text()
                        last_exc = MarketDataError(f"Binance {resp.status}: {body[:200]}")
                        self._circuit.record_failure()
                        log.info("binance_rest.server_error_retrying", path=path, status=resp.status, attempt=attempt)
                    else:
                        # Any other 4xx is a client error -- our request is
                        # wrong, retrying won't help, fail immediately.
                        body = await resp.text()
                        self._circuit.record_failure()
                        raise MarketDataError(f"Binance {resp.status}: {body[:200]}")

            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                last_exc = MarketDataError(f"network error calling {path}: {exc}")
                self._circuit.record_failure()

            except MarketDataError:
                raise  # 4xx client errors: don't retry, propagate immediately

            if attempt < self._max_retries:
                backoff = self._base_backoff_s * (2**attempt) + random.uniform(0, 0.25)
                log.info("binance_rest.retrying", path=path, attempt=attempt, backoff_s=round(backoff, 2))
                await asyncio.sleep(backoff)

        assert last_exc is not None
        raise last_exc

    def _sync_weight_from_headers(self, resp: aiohttp.ClientResponse) -> None:
        """Correct our local rate-limit tracking against Binance's own
        ground truth, rather than trusting our estimated per-call weight
        to stay accurate forever."""
        used = resp.headers.get("X-MBX-USED-WEIGHT-1M")
        if used is not None:
            try:
                used_weight = float(used)
                remaining = max(0.0, DEFAULT_WEIGHT_CAPACITY - used_weight)
                # Don't let this silently increase our budget above what we
                # already tracked -- only correct downward toward reality.
                self._rate_limiter._tokens = min(self._rate_limiter._tokens, remaining)
            except ValueError:
                pass