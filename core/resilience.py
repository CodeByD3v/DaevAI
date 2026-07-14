"""
Resilience primitives shared across network-facing services: a token-
bucket rate limiter and a circuit breaker.  The REST client composes
both to stay within Binance's weight budget *and* to stop hammering
an endpoint that keeps failing.  See docs/ARCHITECTURE.md §5.1.
"""

from __future__ import annotations

import asyncio
import enum
import time

from core.exceptions import MarketDataError
from core.logging import get_logger

log = get_logger(__name__)


# ---------------------------------------------------------------------------
# Circuit breaker
# ---------------------------------------------------------------------------

class CircuitState(enum.Enum):
    """Tri-state used by :class:`CircuitBreaker`.

    * **CLOSED** — normal operation, requests flow through.
    * **OPEN** — too many consecutive failures, all calls are rejected
      immediately with :exc:`CircuitOpenError`.
    * **HALF_OPEN** — the recovery timeout has elapsed while the circuit
      was open; a single probe request is allowed through to test
      whether the upstream has recovered.
    """

    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitOpenError(MarketDataError):
    """Raised by :meth:`CircuitBreaker.before_call` when the circuit is
    OPEN and the recovery timeout has not yet elapsed.  Callers should
    treat this like a fast-fail — do **not** retry immediately."""


class CircuitBreaker:
    """Three-state circuit breaker (CLOSED → OPEN → HALF_OPEN → CLOSED).

    Parameters
    ----------
    name:
        Human-readable label used in log lines and error messages.
    failure_threshold:
        Number of consecutive failures before the circuit transitions
        from CLOSED to OPEN.
    recovery_timeout:
        Seconds to wait in the OPEN state before allowing a single
        probe request (HALF_OPEN).
    """

    def __init__(
        self,
        name: str,
        failure_threshold: int = 5,
        recovery_timeout: float = 30.0,
    ) -> None:
        self._name = name
        self._failure_threshold = failure_threshold
        self._recovery_timeout = recovery_timeout

        self._state = CircuitState.CLOSED
        self._failure_count: int = 0
        self._last_failure_time: float = 0.0

    # -- Public interface ----------------------------------------------------

    @property
    def state(self) -> CircuitState:
        """Current circuit state (read-only)."""
        return self._state

    def before_call(self) -> None:
        """Gate that must be called before every outgoing request.

        * **CLOSED / HALF_OPEN** — returns immediately, allowing the
          call to proceed.
        * **OPEN** — checks whether *recovery_timeout* has elapsed.
          If yes, transitions to HALF_OPEN and allows the call
          (a single probe).  If no, raises :exc:`CircuitOpenError`.
        """
        if self._state is CircuitState.CLOSED:
            return

        if self._state is CircuitState.HALF_OPEN:
            # Already probing — allow the call through.
            return

        # State is OPEN.  Check if we should transition to HALF_OPEN.
        elapsed = time.monotonic() - self._last_failure_time
        if elapsed >= self._recovery_timeout:
            self._state = CircuitState.HALF_OPEN
            log.info(
                "circuit_breaker.half_open",
                name=self._name,
                elapsed_s=round(elapsed, 2),
            )
            return

        raise CircuitOpenError(
            f"Circuit '{self._name}' is OPEN — call rejected "
            f"(recovery in {self._recovery_timeout - elapsed:.1f}s)"
        )

    def record_success(self) -> None:
        """Record a successful call.  Resets the failure counter and
        transitions the circuit back to CLOSED (regardless of current
        state), indicating the upstream is healthy."""
        if self._state is not CircuitState.CLOSED:
            log.info(
                "circuit_breaker.closed",
                name=self._name,
                previous_state=self._state.value,
            )
        self._failure_count = 0
        self._state = CircuitState.CLOSED

    def record_failure(self) -> None:
        """Record a failed call.  Increments the failure counter and
        transitions to OPEN if the threshold is exceeded."""
        self._failure_count += 1
        self._last_failure_time = time.monotonic()

        if self._state is CircuitState.HALF_OPEN:
            # The single probe request failed — back to OPEN.
            self._state = CircuitState.OPEN
            log.warning(
                "circuit_breaker.open",
                name=self._name,
                reason="half_open probe failed",
            )
            return

        if self._failure_count >= self._failure_threshold:
            self._state = CircuitState.OPEN
            log.warning(
                "circuit_breaker.open",
                name=self._name,
                failure_count=self._failure_count,
                threshold=self._failure_threshold,
            )


# ---------------------------------------------------------------------------
# Token-bucket rate limiter
# ---------------------------------------------------------------------------

class TokenBucketRateLimiter:
    """Async token-bucket rate limiter.

    Tokens refill at a constant *refill_rate* (tokens / second) up to
    *capacity*.  A caller that needs to spend *weight* tokens calls
    :meth:`acquire` which blocks (non-busy) until sufficient tokens
    are available, then atomically subtracts them.

    The ``_tokens`` attribute is intentionally public so that the
    Binance REST client can sync our local tracking against the
    ``X-MBX-USED-WEIGHT-1M`` response header without going through a
    method call (see :pymod:`market.rest_client`).

    Parameters
    ----------
    capacity:
        Maximum number of tokens the bucket can hold.
    refill_rate:
        Tokens added per second (fractional values are fine).
    """

    def __init__(self, capacity: float, refill_rate: float) -> None:
        self._capacity = capacity
        self._refill_rate = refill_rate
        self._tokens: float = capacity  # start full
        self._last_refill: float = time.monotonic()
        self._lock = asyncio.Lock()

    # -- Internal helpers ----------------------------------------------------

    def _refill(self) -> None:
        """Add tokens based on elapsed time since the last refill.

        Called internally while the lock is held — never call from
        outside :meth:`acquire`."""
        now = time.monotonic()
        elapsed = now - self._last_refill
        if elapsed > 0:
            self._tokens = min(
                self._capacity,
                self._tokens + elapsed * self._refill_rate,
            )
            self._last_refill = now

    # -- Public interface ----------------------------------------------------

    async def acquire(self, weight: float = 1.0) -> None:
        """Wait until *weight* tokens are available, then consume them.

        The method uses a short polling interval (token-deficit /
        refill_rate) rather than a fixed sleep, so it adapts to both
        small and large weights without unnecessary latency.

        Parameters
        ----------
        weight:
            Number of tokens to consume for this call.

        Raises
        ------
        ValueError
            If *weight* exceeds the bucket capacity (would block forever).
        """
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
                # Calculate how long we need to wait for enough tokens.
                deficit = weight - self._tokens

            wait_seconds = deficit / self._refill_rate
            await asyncio.sleep(wait_seconds)
