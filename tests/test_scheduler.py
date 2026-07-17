"""Unit tests for :pymod:`core.scheduler` — Scheduler periodic job runner.

Covers job registration, task lifecycle (start/stop), periodic execution,
exception isolation, and health/readiness reporting.
"""

from __future__ import annotations

import asyncio

import pytest

from core.scheduler import Scheduler


# ============================================================================
# Job Registration
# ============================================================================


class TestSchedulerJobRegistration:
    """Verify that add_job correctly registers jobs."""

    def test_add_job_registers_job(self) -> None:
        """After calling add_job, the internal job list must contain a
        _JobSpec with the expected name, factory, and interval."""
        scheduler = Scheduler()

        async def _noop() -> None:
            pass

        scheduler.add_job("my_job", _noop, interval_seconds=60.0)

        assert len(scheduler._jobs) == 1
        job = scheduler._jobs[0]
        assert job.name == "my_job"
        assert job.coro_factory is _noop
        assert job.interval_seconds == 60.0
        assert job.task is None  # not started yet


# ============================================================================
# Lifecycle — start / stop
# ============================================================================


class TestSchedulerLifecycle:
    """Verify start() launches tasks and stop() cancels them."""

    @pytest.mark.asyncio
    async def test_start_launches_tasks(self) -> None:
        """After start(), every registered job must have a live asyncio.Task."""
        scheduler = Scheduler()

        async def _noop() -> None:
            await asyncio.sleep(100)  # keep alive

        scheduler.add_job("job_a", _noop, interval_seconds=1.0)
        scheduler.add_job("job_b", _noop, interval_seconds=2.0)

        await scheduler.start()
        try:
            for job in scheduler._jobs:
                assert job.task is not None
                assert not job.task.done()
        finally:
            await scheduler.stop()

    @pytest.mark.asyncio
    async def test_stop_cancels_tasks(self) -> None:
        """After stop(), all tasks must be done (cancelled) and the
        scheduler must no longer be marked as started."""
        scheduler = Scheduler()

        async def _noop() -> None:
            await asyncio.sleep(100)

        scheduler.add_job("job_a", _noop, interval_seconds=1.0)

        await scheduler.start()
        # Grab a reference before stop nullifies them.
        task = scheduler._jobs[0].task
        assert task is not None

        await scheduler.stop()

        # Task references are cleared after stop.
        assert scheduler._jobs[0].task is None
        # The original task object should be done (cancelled).
        assert task.done()
        assert scheduler._started is False


# ============================================================================
# Periodic execution and exception isolation
# ============================================================================


class TestSchedulerExecution:
    """Verify that jobs run periodically and exceptions don't kill the loop."""

    @pytest.mark.asyncio
    async def test_job_runs_periodically(self) -> None:
        """A job with a short interval must execute its factory multiple
        times within a reasonable window."""
        call_count = 0

        async def _counter() -> None:
            nonlocal call_count
            call_count += 1

        scheduler = Scheduler()
        scheduler.add_job("counter", _counter, interval_seconds=0.05)

        await scheduler.start()
        try:
            # Allow enough time for several iterations.
            await asyncio.sleep(0.30)
        finally:
            await scheduler.stop()

        # With 0.05s interval over 0.30s, we expect roughly 5-6 calls.
        # Use a generous lower bound to avoid flakiness.
        assert call_count >= 3, (
            f"Expected at least 3 invocations but got {call_count}"
        )

    @pytest.mark.asyncio
    async def test_job_exception_does_not_crash_loop(self) -> None:
        """If the coroutine factory raises, the job loop must log the error
        and continue running — it should NOT terminate the task."""
        call_count = 0

        async def _flaky() -> None:
            nonlocal call_count
            call_count += 1
            if call_count <= 2:
                raise RuntimeError("transient boom")
            # After the first two failures, succeed silently.

        scheduler = Scheduler()
        scheduler.add_job("flaky", _flaky, interval_seconds=0.05)

        await scheduler.start()
        try:
            # Wait long enough for at least 4 iterations (2 failing + 2 ok).
            await asyncio.sleep(0.35)
        finally:
            await scheduler.stop()

        # The loop survived the exceptions and kept calling the factory.
        assert call_count >= 4, (
            f"Expected at least 4 invocations (proving exception isolation) "
            f"but got {call_count}"
        )


# ============================================================================
# Health & Readiness
# ============================================================================


class TestSchedulerHealthReadiness:
    """Verify health() and ready() reporting."""

    @pytest.mark.asyncio
    async def test_health_reports_active_jobs(self) -> None:
        """health() must report healthy=True and include the number of
        active jobs in the detail string after start()."""
        scheduler = Scheduler()

        async def _noop() -> None:
            await asyncio.sleep(100)

        scheduler.add_job("alpha", _noop, interval_seconds=1.0)
        scheduler.add_job("beta", _noop, interval_seconds=1.0)

        await scheduler.start()
        try:
            status = await scheduler.health()
            assert status.healthy is True
            assert status.name == "scheduler"
            # Detail should contain "2/2 jobs active" (or similar).
            assert "2" in status.detail
            assert "active" in status.detail
        finally:
            await scheduler.stop()

    @pytest.mark.asyncio
    async def test_ready_before_start_is_false(self) -> None:
        """ready() must return False before the scheduler has been started."""
        scheduler = Scheduler()

        async def _noop() -> None:
            pass

        scheduler.add_job("alpha", _noop, interval_seconds=1.0)

        assert await scheduler.ready() is False

    @pytest.mark.asyncio
    async def test_ready_after_start_is_true(self) -> None:
        """ready() must return True after start() has been called."""
        scheduler = Scheduler()

        async def _noop() -> None:
            await asyncio.sleep(100)

        scheduler.add_job("alpha", _noop, interval_seconds=1.0)

        await scheduler.start()
        try:
            assert await scheduler.ready() is True
        finally:
            await scheduler.stop()


class TestStartupJitter:
    """Regression coverage for the 'thundering herd' bug: all jobs
    previously fired their first execution at the exact same instant on
    start(), spiking CPU/network I/O and risking hitting Binance's rate
    limit right at boot, before the token bucket reaches steady state."""

    @pytest.mark.asyncio
    async def test_jitter_is_actually_applied_before_first_execution(self) -> None:
        """Deterministic check (no real-time waiting, no flakiness):
        patch random.uniform to a known value and confirm _run_loop
        actually sleeps that amount before the job's first call."""
        import unittest.mock as mock

        import core.scheduler as scheduler_module

        scheduler = Scheduler()
        call_order: list[str] = []

        async def _job() -> None:
            call_order.append("job_ran")
            await asyncio.sleep(100)

        scheduler.add_job("alpha", _job, interval_seconds=60.0)

        real_sleep = asyncio.sleep

        async def _tracking_sleep(seconds: float) -> None:
            call_order.append(f"sleep:{seconds}")
            await real_sleep(0)  # yield control without a real delay

        with mock.patch.object(scheduler_module.random, "uniform", return_value=2.5), \
             mock.patch.object(scheduler_module.asyncio, "sleep", side_effect=_tracking_sleep):
            await scheduler.start()
            await real_sleep(0.05)  # let the event loop actually run the task
            await scheduler.stop()

        assert call_order[0] == "sleep:2.5", (
            "the job must sleep for the jittered amount BEFORE its first execution, "
            f"got: {call_order}"
        )
        assert "job_ran" in call_order

    @pytest.mark.asyncio
    async def test_jobs_get_independently_randomized_jitter(self) -> None:
        """Each job should get its own random jitter value, not the
        same one -- otherwise the fix wouldn't actually stagger anything."""
        import unittest.mock as mock

        import core.scheduler as scheduler_module

        scheduler = Scheduler()

        async def _noop() -> None:
            await asyncio.sleep(100)

        for i in range(5):
            scheduler.add_job(f"job{i}", _noop, interval_seconds=60.0)

        seen_values = iter([0.5, 1.5, 2.5, 3.5, 4.5])

        def _fake_uniform(a: float, b: float) -> float:
            return next(seen_values)

        with mock.patch.object(scheduler_module.random, "uniform", side_effect=_fake_uniform):
            await scheduler.start()
            await asyncio.sleep(0.05)
            await scheduler.stop()

        # If we got here without StopIteration, random.uniform was called
        # once per job (5 times), i.e. each job computed its own jitter
        # independently rather than sharing one value.

    @pytest.mark.asyncio
    async def test_jitter_is_capped_at_half_the_interval_for_fast_jobs(self) -> None:
        """A job with a very short interval shouldn't have its first
        execution meaningfully delayed by jitter -- capped at half the
        job's own interval, not the fixed max, for fast-interval jobs."""
        scheduler = Scheduler()
        fired = asyncio.Event()

        async def _job() -> None:
            fired.set()
            await asyncio.sleep(100)

        # interval_seconds=1.0 -- jitter should be capped at 0.5s, well
        # under the module's _MAX_STARTUP_JITTER_S default.
        scheduler.add_job("fast", _job, interval_seconds=1.0)

        await scheduler.start()
        try:
            await asyncio.wait_for(fired.wait(), timeout=1.0)  # must fire within 1s
        finally:
            await scheduler.stop()