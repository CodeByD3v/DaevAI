"""
Periodic jobs (symbol registry refresh, funding rate polling, daily
rollups) kept separate from the real-time event flow.

The :class:`Scheduler` implements the Service lifecycle protocol
(``start`` / ``stop`` / ``health`` / ``ready``) so it can be managed
by the runtime alongside every other platform component.
See docs/ARCHITECTURE.md §2.
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from core.health import HealthStatus
from core.logging import get_logger

log = get_logger(__name__)

# All jobs launch together in start() (see below), so without a jitter
# every job's first execution fires at the exact same instant -- a
# "thundering herd" that spikes CPU/network I/O and can trip Binance
# rate limits right at boot, before the token bucket has had a chance
# to establish steady state. A small random delay before each job's
# first iteration staggers that initial burst; capped at half a job's
# own interval so it never meaningfully delays a fast-interval job.
_MAX_STARTUP_JITTER_S = 5.0


@dataclass
class _JobSpec:
    """Internal bookkeeping for a single registered periodic job."""

    name: str
    coro_factory: Callable[[], Awaitable[None]]
    interval_seconds: float
    task: asyncio.Task[None] | None = field(default=None, repr=False)


class Scheduler:
    """Runs periodic background jobs as ``asyncio.Task`` instances.

    Jobs are registered *before* the scheduler is started via
    :meth:`add_job`, then launched together when :meth:`start` is
    called.  Each job runs in an infinite loop:

    1. Call the ``coro_factory`` callable to get a fresh coroutine.
    2. ``await`` the coroutine.
    3. Sleep for ``interval_seconds``.
    4. Go to 1.

    If the coroutine raises, the exception is logged and the loop
    continues — one failing iteration must never crash the whole job.

    On :meth:`stop`, all tasks are cancelled and awaited so the event
    loop can shut down cleanly.
    """

    def __init__(self) -> None:
        self._jobs: list[_JobSpec] = []
        self._started: bool = False

    # -- Job registration ----------------------------------------------------

    def add_job(
        self,
        name: str,
        coro_factory: Callable[[], Awaitable[None]],
        interval_seconds: float,
    ) -> None:
        """Register a periodic job.

        Parameters
        ----------
        name:
            Human-readable label used in log lines and health output.
        coro_factory:
            A **zero-argument callable** that returns an awaitable each
            time it is called.  This is a factory rather than a bare
            coroutine so that the scheduler can invoke it repeatedly
            across iterations.
        interval_seconds:
            Delay (in seconds) between the *end* of one iteration and
            the *start* of the next.
        """
        if self._started:
            log.warning(
                "scheduler.add_job_while_running",
                job=name,
                detail="Job will not be started until next restart.",
            )
        self._jobs.append(
            _JobSpec(
                name=name,
                coro_factory=coro_factory,
                interval_seconds=interval_seconds,
            )
        )
        log.info("scheduler.job_registered", job=name, interval_s=interval_seconds)

    # -- Service lifecycle protocol ------------------------------------------

    async def start(self) -> None:
        """Launch all registered jobs as concurrent ``asyncio.Task`` instances."""
        for job in self._jobs:
            job.task = asyncio.create_task(
                self._run_loop(job),
                name=f"scheduler:{job.name}",
            )
            log.info("scheduler.job_started", job=job.name)

        self._started = True
        log.info("scheduler.started", job_count=len(self._jobs))

    async def stop(self) -> None:
        """Cancel every running job and wait for clean teardown."""
        log.info("scheduler.stopping", job_count=len(self._jobs))

        for job in self._jobs:
            if job.task is not None and not job.task.done():
                job.task.cancel()

        # Await all tasks so CancelledError is raised inside each loop
        # and any cleanup finalizers can run.
        await asyncio.gather(
            *(job.task for job in self._jobs if job.task is not None),
            return_exceptions=True,
        )

        for job in self._jobs:
            job.task = None

        self._started = False
        log.info("scheduler.stopped")

    async def health(self) -> HealthStatus:
        """Report scheduler health.

        Healthy when started.  The detail string includes the number of
        active (non-done) tasks so operators can spot a job that died
        unexpectedly outside of normal shutdown.
        """
        if not self._started:
            return HealthStatus(
                name="scheduler",
                healthy=False,
                detail="not started",
            )
        active = sum(
            1 for job in self._jobs
            if job.task is not None and not job.task.done()
        )
        return HealthStatus(
            name="scheduler",
            healthy=True,
            detail=f"{active}/{len(self._jobs)} jobs active",
        )

    async def ready(self) -> bool:
        """The scheduler is ready once :meth:`start` has been called."""
        status = await self.health()
        return status.healthy

    # -- Internal loop -------------------------------------------------------

    async def _run_loop(self, job: _JobSpec) -> None:
        """Infinite loop for a single periodic job.

        Exceptions raised by the job's coroutine are caught and logged
        so that a transient failure (e.g. a network hiccup during symbol
        refresh) doesn't kill the recurring task.
        """
        jitter = random.uniform(0, min(_MAX_STARTUP_JITTER_S, job.interval_seconds / 2))
        if jitter > 0:
            log.debug("scheduler.job_startup_jitter", job=job.name, jitter_s=round(jitter, 2))
            try:
                await asyncio.sleep(jitter)
            except asyncio.CancelledError:
                log.info("scheduler.job_cancelled", job=job.name)
                raise

        while True:
            try:
                await job.coro_factory()
            except asyncio.CancelledError:
                log.info("scheduler.job_cancelled", job=job.name)
                raise  # Let the task terminate cleanly.
            except Exception:
                log.exception("scheduler.job_error", job=job.name)
            try:
                await asyncio.sleep(job.interval_seconds)
            except asyncio.CancelledError:
                log.info("scheduler.job_cancelled", job=job.name)
                raise