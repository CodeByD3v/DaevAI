"""Unit tests for :pymod:`core.resilience` — CircuitBreaker and TokenBucketRateLimiter.

Covers state transitions, failure counting, recovery timeout mechanics,
token consumption, refill behaviour, and capacity validation.
"""

from __future__ import annotations

import asyncio
import time
from unittest.mock import patch

import pytest

from core.resilience import (
    CircuitBreaker,
    CircuitOpenError,
    CircuitState,
    TokenBucketRateLimiter,
)


# ============================================================================
# CircuitBreaker
# ============================================================================


class TestCircuitBreakerInitialState:
    """Verify defaults right after construction."""

    def test_initial_state_is_closed(self) -> None:
        """A freshly created circuit breaker must start in the CLOSED state."""
        cb = CircuitBreaker("test")
        assert cb.state is CircuitState.CLOSED


class TestCircuitBreakerClosedBehaviour:
    """Tests while the circuit is in the CLOSED state."""

    def test_before_call_passes_when_closed(self) -> None:
        """before_call() must not raise when the circuit is CLOSED."""
        cb = CircuitBreaker("test", failure_threshold=3)
        # Should silently return None — no exception expected.
        cb.before_call()

    def test_single_failure_stays_closed(self) -> None:
        """Recording one failure must NOT open a circuit whose threshold > 1."""
        cb = CircuitBreaker("test", failure_threshold=5)
        cb.record_failure()
        assert cb.state is CircuitState.CLOSED
        assert cb._consecutive_failures == 1

    def test_record_success_resets_failure_count(self) -> None:
        """A successful call resets the internal failure counter to zero,
        even if failures were previously accumulated."""
        cb = CircuitBreaker("test", failure_threshold=5)

        # Accumulate some failures (but stay below threshold).
        for _ in range(3):
            cb.record_failure()
        assert cb._consecutive_failures == 3

        cb.record_success()
        assert cb._consecutive_failures == 0
        assert cb.state is CircuitState.CLOSED


class TestCircuitBreakerOpenBehaviour:
    """Tests for the CLOSED → OPEN transition and OPEN-state behaviour."""

    def test_failures_at_threshold_opens_circuit(self) -> None:
        """Reaching *exactly* failure_threshold consecutive failures must
        transition the circuit from CLOSED to OPEN."""
        threshold = 3
        cb = CircuitBreaker("test", failure_threshold=threshold)

        for _ in range(threshold):
            cb.record_failure()

        assert cb.state is CircuitState.OPEN

    def test_before_call_raises_when_open(self) -> None:
        """before_call() must raise CircuitOpenError when the circuit is OPEN
        and the recovery timeout has NOT yet elapsed."""
        cb = CircuitBreaker("test", failure_threshold=1, recovery_timeout=60.0)
        cb.record_failure()  # triggers OPEN
        assert cb.state is CircuitState.OPEN

        with pytest.raises(CircuitOpenError):
            cb.before_call()


class TestCircuitBreakerRecovery:
    """Tests for the OPEN → HALF_OPEN → CLOSED recovery path."""

    def test_recovery_timeout_transitions_to_half_open(self) -> None:
        """After the recovery timeout elapses, before_call() must
        transition the circuit from OPEN to HALF_OPEN (allowing a probe)."""
        timeout = 30.0
        cb = CircuitBreaker("test", failure_threshold=1, recovery_timeout=timeout)

        # Trip the breaker.  The state property now calls time.monotonic()
        # internally to check auto-transition, so the mock must stay active
        # for the assertion too.
        with patch("core.resilience.time.monotonic", return_value=1000.0):
            cb.record_failure()
            assert cb.state is CircuitState.OPEN

        # Simulate time advancing past the recovery window.
        with patch("core.resilience.time.monotonic", return_value=1000.0 + timeout + 1):
            cb.before_call()  # should NOT raise
            assert cb.state is CircuitState.HALF_OPEN

    def test_success_after_half_open_closes_circuit(self) -> None:
        """A successful probe while HALF_OPEN must transition back to CLOSED."""
        cb = CircuitBreaker("test", failure_threshold=1, recovery_timeout=10.0)

        # Trip → OPEN.
        with patch("core.resilience.time.monotonic", return_value=100.0):
            cb.record_failure()
            assert cb.state is CircuitState.OPEN

        # Advance past recovery timeout → HALF_OPEN.
        with patch("core.resilience.time.monotonic", return_value=200.0):
            cb.before_call()
            assert cb.state is CircuitState.HALF_OPEN

        # Probe succeeds → should go back to CLOSED.
        cb.record_success()
        assert cb.state is CircuitState.CLOSED
        assert cb._consecutive_failures == 0

    def test_failure_in_half_open_reopens_circuit(self) -> None:
        """A failed probe while HALF_OPEN must re-open the circuit
        (transition back to OPEN) immediately."""
        cb = CircuitBreaker("test", failure_threshold=1, recovery_timeout=10.0)

        # Trip → OPEN.
        with patch("core.resilience.time.monotonic", return_value=100.0):
            cb.record_failure()
            assert cb.state is CircuitState.OPEN

        # Advance past recovery timeout → HALF_OPEN.
        with patch("core.resilience.time.monotonic", return_value=200.0):
            cb.before_call()
            assert cb.state is CircuitState.HALF_OPEN

        # Probe fails → back to OPEN.  Keep mock active so the state
        # property's internal time.monotonic() call doesn't auto-transition.
        with patch("core.resilience.time.monotonic", return_value=200.1):
            cb.record_failure()
            assert cb.state is CircuitState.OPEN


# ============================================================================
# TokenBucketRateLimiter
# ============================================================================


class TestTokenBucketAcquire:
    """Core acquire() semantics — consumption, blocking, and validation."""

    @pytest.mark.asyncio
    async def test_acquire_consumes_tokens(self) -> None:
        """Acquiring tokens must subtract the requested weight from the
        internal token count."""
        rl = TokenBucketRateLimiter(capacity=10.0, refill_rate=1.0)
        # Fix time so refill adds nothing between calls.
        with patch("core.resilience.time.monotonic", return_value=1000.0):
            rl._last_refill = 1000.0
            rl._tokens = 10.0
            await rl.acquire(weight=3.0)
            assert rl._tokens == pytest.approx(7.0)

    @pytest.mark.asyncio
    async def test_acquire_blocks_when_insufficient_tokens(self) -> None:
        """When the bucket doesn't have enough tokens, acquire() must
        wait (non-busy) until refill provides them, then succeed."""
        # Use a high refill rate so the test completes quickly.
        rl = TokenBucketRateLimiter(capacity=10.0, refill_rate=200.0)
        rl._tokens = 0.0  # drain the bucket

        acquired = asyncio.Event()

        async def _acquire_and_signal() -> None:
            await rl.acquire(weight=1.0)
            acquired.set()

        task = asyncio.create_task(_acquire_and_signal())

        # The acquire call must eventually succeed as tokens refill.
        # We give it a generous timeout but expect it to finish much sooner.
        try:
            await asyncio.wait_for(acquired.wait(), timeout=2.0)
        except asyncio.TimeoutError:
            pytest.fail("acquire() did not unblock within the expected time")
        finally:
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    @pytest.mark.asyncio
    async def test_acquire_rejects_weight_exceeding_capacity(self) -> None:
        """Requesting more tokens than the bucket's capacity must raise
        ValueError immediately (it would block forever otherwise)."""
        rl = TokenBucketRateLimiter(capacity=5.0, refill_rate=1.0)

        with pytest.raises(ValueError, match="exceeds bucket capacity"):
            await rl.acquire(weight=10.0)


class TestTokenBucketRefill:
    """Verify that tokens refill correctly over time."""

    @pytest.mark.asyncio
    async def test_tokens_refill_over_time(self) -> None:
        """After draining the bucket, elapsed time should add tokens at
        the configured refill_rate, capped at capacity."""
        capacity = 10.0
        refill_rate = 5.0  # 5 tokens/sec
        rl = TokenBucketRateLimiter(capacity=capacity, refill_rate=refill_rate)

        # Drain the bucket and fix the clock at t=100.
        with patch("core.resilience.time.monotonic", return_value=100.0):
            rl._tokens = 0.0
            rl._last_refill = 100.0

        # Advance 1 second → expect 5 tokens added.
        with patch("core.resilience.time.monotonic", return_value=101.0):
            rl._refill()
            assert rl._tokens == pytest.approx(5.0)

        # Advance another 10 seconds → should cap at capacity.
        with patch("core.resilience.time.monotonic", return_value=111.0):
            rl._refill()
            assert rl._tokens == pytest.approx(capacity)


class TestTokenBucketDirectAccess:
    """Verify that the _tokens attribute is directly accessible and writable.

    The Binance REST client syncs the local token count against the
    ``X-MBX-USED-WEIGHT-1M`` response header by writing directly to
    ``_tokens`` (see core/resilience.py docstring).
    """

    def test_direct_token_access(self) -> None:
        """_tokens must be readable and writable so external callers
        (e.g. rest_client) can sync bucket state from response headers."""
        rl = TokenBucketRateLimiter(capacity=100.0, refill_rate=1.0)

        # Read
        assert isinstance(rl._tokens, float)
        assert rl._tokens == pytest.approx(100.0)

        # Write
        rl._tokens = 42.0
        assert rl._tokens == pytest.approx(42.0)


class TestCircuitBreakerHalfOpenSingleTrial:
    """Regression coverage for a real gap: before_call() previously let
    EVERY caller through during HALF_OPEN, not just one. This matters
    for this project specifically because multiple Scheduler jobs
    (symbol_refresh, funding_rate_poll, open_interest_poll) run as
    independent concurrent tasks sharing one BinanceRestClient and
    therefore one CircuitBreaker -- if the cooldown elapses while two
    of them are both mid-poll, both would previously be let through
    simultaneously, defeating the point of a single cautious probe."""

    def test_only_one_caller_is_let_through_during_half_open(self) -> None:
        cb = CircuitBreaker("test", failure_threshold=3, recovery_timeout=0.05)
        
        with patch("core.resilience.time.monotonic", return_value=100.0):
            for _ in range(3):
                cb.record_failure()
            assert cb.state == CircuitState.OPEN

        with patch("core.resilience.time.monotonic", return_value=100.06):
            allowed = 0
            for _ in range(5):
                try:
                    cb.before_call()
                    allowed += 1
                except CircuitOpenError:
                    pass

            assert allowed == 1

    def test_trial_slot_frees_up_after_success(self) -> None:
        """Once the trial call's outcome is reported, the gate should
        reset -- a NEW half-open window (after the circuit re-opens and
        cools down again) should allow exactly one more trial, not stay
        permanently locked from the first trial."""
        cb = CircuitBreaker("test", failure_threshold=1, recovery_timeout=0.05)
        
        with patch("core.resilience.time.monotonic", return_value=100.0):
            cb.record_failure()
            assert cb.state == CircuitState.OPEN

        with patch("core.resilience.time.monotonic", return_value=100.06):
            cb.before_call()  # claims the one trial slot
            cb.record_success()  # circuit closes, slot released
            assert cb.state == CircuitState.CLOSED

            cb.before_call()  # normal CLOSED-state call, must not raise
            cb.record_failure()  # re-opens immediately (threshold=1)
            assert cb.state == CircuitState.OPEN

        with patch("core.resilience.time.monotonic", return_value=100.12):
            cb.before_call()  # a NEW half-open window's single trial
            try:
                cb.before_call()  # a second concurrent caller in this new window
                raise AssertionError("second caller should have been rejected")
            except CircuitOpenError:
                pass

    def test_trial_slot_frees_up_after_failure(self) -> None:
        """Same as above, but the trial fails instead of succeeding --
        the circuit re-opens, and the gate must not stay stuck claimed
        forever once that happens."""
        cb = CircuitBreaker("test", failure_threshold=3, recovery_timeout=0.05)
        
        with patch("core.resilience.time.monotonic", return_value=100.0):
            for _ in range(3):
                cb.record_failure()
            assert cb.state == CircuitState.OPEN

        with patch("core.resilience.time.monotonic", return_value=100.06):
            cb.before_call()  # claims the trial slot
            cb.record_failure()  # trial failed -- re-opens
            assert cb.state == CircuitState.OPEN

        with patch("core.resilience.time.monotonic", return_value=100.12):
            allowed = 0
            for _ in range(3):
                try:
                    cb.before_call()
                    allowed += 1
                except CircuitOpenError:
                    pass
            assert allowed == 1  # gate correctly reset, not stuck from before


class TestCircuitOpenErrorHierarchy:
    """Regression coverage: CircuitOpenError previously inherited from
    bare Exception instead of the project's own DaevAIError hierarchy
    (see core/exceptions.py) -- inconsistent with every other
    project-specific exception, even though nothing currently catches
    DaevAIError specifically (everything uses a broad `except Exception`),
    so this wasn't an active bug, just a design inconsistency worth
    pinning now before something starts relying on the hierarchy."""

    def test_circuit_open_error_is_a_daevai_error(self) -> None:
        from core.exceptions import DaevAIError

        assert issubclass(CircuitOpenError, DaevAIError)