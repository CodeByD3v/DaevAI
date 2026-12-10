"""
Generic resilience primitives used by anything talking to an external
dependency (Binance REST, Binance WebSocket, and later any other API).
Deliberately generic and dependency-free so it isn't Binance-specific.
See docs/ARCHITECTURE.md §8 (Reliability).
"""

from __future__ import annotations

import asyncio
import time
from enum import Enum

from core.exceptions import DaevAIError
from core.logging import get_logger

log = get_logger(__name__)


class TokenBucketRateLimiter:
    """Classic token bucket. `capacity` tokens refill at `refill_rate`
    tokens/second. Call `acquire(weight)` before making a weighted request
    (Binance's REST limits are weight-based, not request-count-based) --
    it awaits until enough tokens are available rather than rejecting,
    since backing off silently is what we want for a background scanner.
    """

    def __init__(self, capacity: float, refill_rate: float) -> None:
        self._capacity = capacity
        self._refill_rate = refill_rate
        self._tokens = capacity
        self._last_refill = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self, weight: float = 1.0) -> None:
        if weight > self._capacity:
            raise ValueError(
                f"Requested weight {weight} exceeds bucket capacity {self._capacity}"
            )

        while True:
            async with self._lock:
                self._refill()
                if self._tokens >= weight:
                    self._tokens -= weight
                    return
                # Calculate wait time, then release the lock before sleeping
                # so concurrent callers aren't blocked while we wait.
                deficit = weight - self._tokens

            wait_s = deficit / self._refill_rate
            await asyncio.sleep(wait_s)

    def _refill(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_refill
        self._tokens = min(self._capacity, self._tokens + elapsed * self._refill_rate)
        self._last_refill = now


class CircuitState(str, Enum):
    CLOSED = "closed"        # normal operation
    OPEN = "open"             # failing -- reject calls immediately
    HALF_OPEN = "half_open"   # cooldown elapsed -- allow one trial call


class CircuitOpenError(DaevAIError):
    """Raised when a call is attempted while the circuit is OPEN."""


class CircuitBreaker:
    """Opens after `failure_threshold` consecutive failures. Stays open
    for `recovery_timeout` seconds, then allows one trial call
    (HALF_OPEN); success closes it again, failure re-opens it.
    """

    def __init__(
        self,
        name: str,
        failure_threshold: int = 5,
        recovery_timeout: float = 30.0,
    ) -> None:
        self.name = name
        self._failure_threshold = failure_threshold
        self._recovery_timeout = recovery_timeout
        self._state = CircuitState.CLOSED
        self._consecutive_failures = 0
        self._opened_at: float | None = None
        # Guards HALF_OPEN so exactly ONE trial call is let through per
        # cooldown window, not every caller that happens to check in
        # during that window. Without this, concurrent callers sharing
        # one CircuitBreaker (e.g. this project's Scheduler runs
        # symbol_refresh, funding_rate_poll, and open_interest_poll as
        # independent concurrent tasks, all calling through the same
        # BinanceRestClient) could all be let through simultaneously the
        # moment the cooldown elapses -- multiple calls hitting a
        # dependency that's still actually down, which is exactly what
        # the HALF_OPEN "cautious single probe" state exists to prevent.
        # No lock needed: before_call() has no `await` in it, so the
        # check-and-claim below is already atomic under asyncio's
        # cooperative scheduling.
        self._half_open_trial_claimed = False

    @property
    def state(self) -> CircuitState:
        if (
            self._state == CircuitState.OPEN
            and self._opened_at is not None
            and time.monotonic() - self._opened_at >= self._recovery_timeout
        ):
            self._state = CircuitState.HALF_OPEN
        return self._state

    def before_call(self) -> None:
        current = self.state
        if current == CircuitState.OPEN:
            raise CircuitOpenError(f"circuit '{self.name}' is open")
        if current == CircuitState.HALF_OPEN:
            if self._half_open_trial_claimed:
                raise CircuitOpenError(
                    f"circuit '{self.name}' is half-open and a trial call "
                    "is already in flight -- wait for it to resolve"
                )
            self._half_open_trial_claimed = True

    def record_success(self) -> None:
        if self._state != CircuitState.CLOSED:
            log.info("circuit_breaker.closed", name=self.name)
        self._state = CircuitState.CLOSED
        self._consecutive_failures = 0
        self._opened_at = None
        self._half_open_trial_claimed = False

    def record_failure(self) -> None:
        self._consecutive_failures += 1
        if self._consecutive_failures >= self._failure_threshold:
            if self._state != CircuitState.OPEN:
                log.error(
                    "circuit_breaker.opened",
                    name=self.name,
                    consecutive_failures=self._consecutive_failures,
                )
            self._state = CircuitState.OPEN
            self._opened_at = time.monotonic()
            self._half_open_trial_claimed = False