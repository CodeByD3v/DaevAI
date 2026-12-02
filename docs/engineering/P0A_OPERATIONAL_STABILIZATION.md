# P0-A operational stabilization

The local `codex/phase-4-1-p0-a` branch fast-forwarded from `42e4050` to
main at `d13fce962134cf76bf96c1080553a1898f45c48e`. Commits after the
requested revision `9b8b92d4c1c70e4e9c4e900bc1644dc962a7f338` are
documentation only. The changes below are a local review diff.

## Findings and changes

- The owner observed healthy market service and unhealthy paper trading. The
  production paper reason is still unknown. The periodic logger only exposed
  service names through its summary. `daevai.health_check` retains `healthy`
  and `summary` and adds `services` with the detail and diagnostics for each
  service. Paper diagnostics include counts and up to five symbols per
  category, readiness reasons and the cumulative ledger persistence error count.
- Paper startup previously took its trade universe from historical symbol rows.
  Active exchange snapshots now determine paper eligibility using the research
  classification rules and the configured allow-list. Delisting removes the
  instrument from readiness and strategy health, and cancels pending entry
  quantities. Existing positions keep mark protection and held-bar accounting.
  The historical symbol store still receives and retains exchange snapshots.
- When verified history is committed, paper can reload a degraded symbol from
  contiguous COMPLETE candles ending at the latest closed bar. Loads use
  20-symbol batches, a 120-bar per-symbol lookback and a 10-second query deadline.
  A periodic pass discovers delayed storage commits and operator repairs.
  Revision checks discard snapshots overtaken by live processing. Rebuilding
  feeds only indicators, so it emits no entry intent or held-bar update.
- Initial priority requests previously spent the post-socket reserve. Both
  priority and ordinary initial work now reserve handoff weight. The initial
  and handoff reports record historical outcomes. Current deficiencies use
  separate minute intervals and clear on committed coverage, while older gaps
  without proven bounds remain explicit.
- Runtime status previously depended on REST return values and event publication
  alone. Runtime repair now uses the kline membership captured when a group
  disconnects, with an active-universe fallback for unknown membership. It
  writes missing minutes and verified closed aggregates through the existing
  precedence rules and reads committed COMPLETE minute coverage before certifying
  the gap. A finalized aggregate can be repaired in storage without emitting a
  second live close. Forming aggregates still receive recovered minutes.
- Runtime repair uses pages up to four hours, six pages per pass, no more than
  two attempts per page, a per-page deadline and a shared per-pass weight budget.
  The worker automatically resumes a PARTIAL batch after a 60-second cooldown
  for up to four passes total. The checkpoint is process-local and valid for
  the same symbol scope. A later process must recheck stored coverage. Work
  that exhausts those limits remains PARTIAL, with terminal counts and bounded
  gap identifiers in diagnostics. The bounded queue retains unresolved audit
  records when saturated. Shutdown cancels repair and cooldown waits.

## Verification

The logger omission and handoff reserve loss were reproduced with the new
regressions on an isolated archive of the requested revision. The changed
tests cover active listings and delistings, ignored out-of-universe events,
held-position protection, racing warmup, scoped pagination and resumption,
repeated gap delivery, and shutdown. Disposable PostgreSQL tests cover a live
write racing the REST repair, recovery after aggregate finalization, rollback
after a write error, and exhausted budgets. The first integration run caught
a missing test import, which was corrected.

### Pytest and PostgreSQL

`python -m pytest tests -q --tb=short` passed **584 tests** in **34.87 s**
with the PostgreSQL integration tests enabled. A fresh disposable PostgreSQL
18.6 database ran the full migration chain to `f4a1c9d2e730`. The targeted
non-PostgreSQL run passed **53** with the three new opt-in cases skipped.

### Ruff, MyPy and whitespace

Ruff and MyPy (`--explicit-package-bases`) passed on all 12 changed Python
files. `git diff --check` passed. Repository-wide checks still report 63
Ruff and 79 MyPy errors. Both counts were reproduced on the requested base.

### 817-symbol benchmark

The Windows benchmark uses fixed input for 817 symbols. Its combined stage
exercises 391,343 constituent observations and startup reconciliation. The
runtime stage omits one closed minute per symbol from a 60-minute page and
drives the commit-and-readback recovery path with simulated database and REST
boundaries. These results measure application work. They do not establish
network, PostgreSQL load or ARM/Linux capacity at deployment scale.

| Stage | Seconds | Peak process RSS | Maximum loop lag |
| --- | ---: | ---: | ---: |
| Startup recovery at `9b8b92d` | 22.719 | 507.5 MiB | 381 ms |
| Startup recovery with the patch | 19.866 | 507.3 MiB | 334 ms |
| Runtime repair with one missing minute per symbol | 4.075 | 72.1 MiB | 21 ms |

The runtime workload accounted for 817 repaired minutes, zero unresolved
minutes, 817 simulated REST weight, and 14,706 aggregate upsert attempts.
The combined run measured 841.1 MiB process peak and 396 ms maximum lag.
Timing varies on this host. The two startup measurements use the same
input and environment, with one run per revision. Existing AWS resource
gates remain applicable.

Changed files cover `core/health.py`, `main.py`, the market event, candle,
WebSocket and recovery modules, the paper service and exchange, three test
modules, this report and `tools/benchmark_phase41.py`.

## PR #5 final review

On reviewed head `95f962a`, the eligibility regression stayed unhealthy after
the deficient symbol left the entry scope. The page-cap regression stopped
after two pages when the test delivered the gap only once. Both failures were
reproduced before the corrections.

- **R14.** The existing scheduler now rechecks up to 20 symbols per minute
  with reads bounded to eight hours per symbol per tick. It subtracts only
  committed, aligned COMPLETE minutes from bounded startup deficiencies.
  PostgreSQL coverage verifies that an external repair clears affected minutes
  and UNKNOWN data and unbounded older deficiencies remain outstanding. The
  operational priority scope reflects current paper eligibility. Held positions
  keep recovery priority at startup and separate mark-based protection.
- **R17.** One worker deduplicates gap keys while queued or in progress and
  retains a bounded record of recently finished keys. A follow-up pass
  preserves verified pages and refreshes the per-pass budget after cooldown.
  Tests cover the page cap, temporary failures, depleted budgets, duplicate
  delivery, terminal diagnostics, and cancellation during repair and cooldown.
- **Aggregate readiness.** The original and corrected heads both pass the
  real PostgreSQL regression in which recovering a minute leaves another
  constituent missing from the same 1h candle. The minute gap is RECOVERED,
  the 1h row remains INCOMPLETE, and paper defers an entry until two consecutive
  verified strategy candles meet the test strategy's warmup requirement.
  Runtime logs label gap coverage as `1m` and report aggregate rows rebuilt
  separately.

The changes are scoped to `main.py`, `market/market_service.py`,
`paper/service.py`, `tests/test_recovery_priority.py`, and this report.
The prior benchmark and deployment limits above still describe the workload.

Final verification ran `python -m pytest tests -q --tb=short` with
`DAEVAI_RUN_DB_TESTS=1` against a fresh disposable PostgreSQL 18.6 database
migrated to `f4a1c9d2e730`. All **590 tests passed in 34.85 s**. Scoped Ruff
and MyPy (`--explicit-package-bases`) passed for all four changed Python
files, and `git diff --check` passed.

## V3 recovery integration

Compared the supplied `market_service.py`, `test_recovery_priority.py` and
`RECOVERY_FIXES_v3.diff` with the PR #5 implementation at `f0e9af2`
(`ab1b357` adds only the memory update). On that baseline, both short-coverage
regressions reported RECOVERED on the first pass and both debounce regressions
ran on the first reconnect's timer. The tightened tests reproduced all four
failures before changing the worker.

The existing worker now waits 150 seconds after the latest accepted reconnect,
up to 300 seconds from the first pending reconnect. It uses a monotonic clock
for those deadlines. At the cap, a late reconnect's closing candle may still
be buffered. The page reader only uses required minute opens whose closes
have had at least 60 seconds to settle. Its exclusive committed coverage
endpoint advances the cursor. The required exclusive endpoint is one minute
after the open of the reconnect-ending minute, including when reconnect lands
exactly on a minute boundary. A short verified prefix remains PARTIAL and uses
the existing four-pass continuation with a 60-second cooldown.

The V3 scenarios cover eventual proof after a short pass, terminal PARTIAL
without proof, and a later reconnect extending the same batch. The additional
cap variant checks that the sliding timer cannot extend the wait indefinitely.
A PostgreSQL case observes a recently closed reconnect minute, verifies that
REST is skipped until it settles, and then checks committed repair and
finalized aggregate reconstruction. The first integration run exposed two
fixture assertions that still expected the old REST end boundary. They were
updated to check the reconnect minute explicitly.

The final `python -m pytest tests -q --tb=short` run passed **595 tests in
37.83 s** with PostgreSQL integration enabled. A follow-up removed a timing
assumption from the cooldown regression by measuring from the prior repair
attempt instead of the later status event. The run reused the existing
disposable localhost database at `f4a1c9d2e730`. Scoped Ruff and MyPy passed
for `market/market_service.py` and `tests/test_recovery_priority.py`, and
`git diff --check` passed.

## Historical recovery follow-up

The two independently reviewed files were compared against main
`bb7b535fc47c87fdf1a4a894cb8840e4494631fd` and integrated verbatim on
`codex/p0-a-historical-recovery`. The comparison found changes only to
startup gap accounting, coverage rechecks, and the three appended regressions.

- Known older gaps retain their full half-open bounds, from the next aligned
  minute after the last stored candle through the startup recovery window's
  opening boundary. The fixed **48-hour operational horizon** is anchored at
  that window's start. The recent portion feeds operational health, while
  earlier known ranges appear separately in `historical_recovery_unresolved`.
  A symbol with only known historical gaps can have healthy operational coverage.
- The existing periodic recheck examines up to 20 symbols per tick and up to
  eight hours per symbol. It subtracts only committed, aligned COMPLETE minute
  runs. Partial repairs leave exact unresolved intervals. Fully covered
  intervals clear from current diagnostics. UNKNOWN rows and absent minutes
  supply no coverage, and deficiencies with unknown bounds remain explicitly
  unresolved. The original startup recovery evidence is preserved.
- Known intervals and scan cursors are process-local. They describe gaps found
  on this startup and cannot serve as a durable inventory across restarts.
  Further chronological scheduling optimization is deferred. The existing
  scheduler and WebSocket timeout values remain in use.

The supplied tests check full bounds and the 48-hour split, retention of
unknown boundaries, and partial and complete repairs against PostgreSQL.
The full suite passed **640 tests in 36.10 s**, three above the merged
P0-B baseline of 637. Verification used
`python -m pytest tests -q --tb=short` with `DAEVAI_RUN_DB_TESTS=1` against
an isolated PostgreSQL 18.6 clone of the disposable schema at
`f4a1c9d2e730`. Scoped Ruff, MyPy (`--explicit-package-bases`), and
`git diff --check` passed.

Production qualification still requires a verified backup and isolated
restore, rollback and position-protection checks, representative ARM/Linux
resource evidence, and live recovery and health verification. WebSocket
disconnect diagnostics remain open. Correlate group and connection IDs,
close reasons and reconnect timing with persisted gaps before drawing
conclusions about the production disconnects. P0-C is the next implementation
package after this follow-up is accepted.

## Recheck scheduling (historical vs operational)

`_recheck_startup_coverage` serves current operational windows first, paper-eligible symbols before
others, and reserves up to four of its twenty reads per cycle for historical windows so they are not
starved. Each read covers at most eight hours, so the per-cycle bound is unchanged: twenty symbols,
eight hours each. Operational and historical windows keep separate cursors. A large unresolved
historical interval therefore does not delay operational health recovery.

Limits: the 48-hour operational horizon is a fixed policy. Historical tracking is process-local and
is lost on restart. Deficiencies with unknown boundaries stay conservative and are never cleared by
recent data. None of this certifies historical candle integrity.
