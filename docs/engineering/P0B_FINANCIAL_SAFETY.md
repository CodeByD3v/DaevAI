# P0-B financial safety

Final review dated **2026-12-02 (Asia/Calcutta)**. Reviewed P0-B head
`b5cb088600a6817c1b2bc23b5469c7d4a5a24927` was synchronized with main at
`479feb179ddddee632cc61613e07f9f8d552f082`. The main tree matched the parent
of the reviewed P0-B commit. Integrating PR #5 and #6 merge history left the
reviewed P0-B file tree intact.

## Findings and decisions

- **B-R01.** Before correction, two unsupported direction values reached
  paper's enum attribute lookup, and string and object prices raised
  `TypeError`. Backtest and paper now reject unsupported direction values
  as `invalid_direction` and reject malformed or non-finite prices with the
  corresponding price reason. The validator runs at the signal boundary,
  after tick rounding in paper, and against observed and modeled execution
  prices. Tests also cover negative expiry, negative infinity, target rounding
  collapse, through-target execution gaps, and valid short entries.
- **B-R02.** Delaying the first save showed a second save could start before
  it completed. A separate failure after the first partial fill showed that
  a successful retry left its unfilled remainder queued. Ledger saves now
  serialize within the exchange instance. Fills, funding, liquidation,
  protective and reduce-only exits, and bookkeeping changes mark a new
  in-memory revision before yielding. The writer snapshots the current ledger
  inside its lock and advances the saved revision only on success. An older
  successful snapshot does not reopen entries while a later revision needs
  to commit. When a save fails, the exchange cancels every unfilled entry
  quantity and keeps the filled position and all protective exits. Failure
  notifications run outside the save lock. The fill callback can therefore
  persist position metadata without reentering a held lock.
- **B-R03.** On the baseline, an audit record marked structurally invalid
  still produced a candle-based TARGET. New invalid strategy intents that can
  be stored safely get the existing signal row with status `INVALID` and the
  original rejection reason. Non-storable input is logged with its signal
  ID and reason. The in-memory and PostgreSQL candidate queries exclude
  `INVALID` before applying the limit, and the resolver also guards direct
  calls. Ordinary portfolio, risk, and execution rejections remain eligible
  for scoring. Unmarked historical records retain optional expiry and target
  semantics and the `BUY`/`SELL` aliases. Unrecognized historical directions
  stay unresolved. Existing signal and outcome rows are preserved.
- **B-R04.** A repository-wide audit of `place_order` found one application
  caller, `PaperTradingService._act_on_intent`. It validates stop, target, and
  expiry before submitting a strategy order. The lower-level `PaperExchange`
  simulates a price order and validates the protection prices available on that
  order. Direct callers elsewhere are test fixtures. Expiry remains service
  bookkeeping, and legacy positions load and protect with their optional fields.
  The correction uses the existing order model and database schema.

## Verification

The first targeted run on the baseline had seven failures covering direction
and price handling, overlapping writes, partial-fill cancellation, and invalid
resolver output. The regression suite also tests failed saves during liquidation,
the other protective exit paths, write serialization and stale success, and
legacy position restoration.

The PostgreSQL test holds a row lock until a competing state upsert fails with
the configured lock timeout. Liquidation closes the in-memory position and
queued entry exposure is canceled. The older committed snapshot stays visible
until a retry saves the current ledger. A separate PostgreSQL check verifies
that the invalid row and its reason remain auditable alongside eligible
ordinary and legacy candidates. Both checks use isolated disposable data.

- Full suite, `python -m pytest tests -q --tb=short` with
  `DAEVAI_RUN_DB_TESTS=1`: **635 passed in 36.57 s** on local PostgreSQL
  18.6 at existing migration head `f4a1c9d2e730`.
- Scoped Ruff and MyPy (`--explicit-package-bases`): **passed** for all 13
  changed Python files. `git diff --check` passed.

## B-R05 automatic persistence retry

Review head `b25c896f55c58a4869e4492012fe20c77257ea67` was accepted for
B-R01 through B-R04. The new PostgreSQL regression reproduced the remaining
stall on that head. A row lock caused the final STOP exit's ledger save to
time out. After the lock was released, the portfolio was empty and persistence
stayed degraded until the regression's two-second observation timeout.

The paper service now owns one retry task. Its poll starts at 15 seconds,
doubles while a save still needs attention, and caps at 120 seconds. Healthy
polls do not write. A retry defers to an active writer and bounds its own store
call to 10 seconds. It uses the existing serialized snapshot writer without
incrementing the ledger revision. The service cancels and awaits the task on
shutdown.

With the correction, releasing the PostgreSQL lock is enough to commit the
unchanged empty snapshot and reopen entries. The test verifies that the old
entry remains canceled and recovery requires no new mark, trade, manual save,
or restart. A second regression covers a stalled retry, its timeout, and
shutdown during the next attempt.

The full PostgreSQL-enabled suite passed **637 tests in 35.35 s** against
the existing disposable PostgreSQL 18.6 database at `f4a1c9d2e730`.
Scoped Ruff and MyPy passed for all four changed Python files, and
`git diff --check` passed.

## Remaining limits

The lock and revisions coordinate writers in one paper exchange process. They
do not coordinate independent processes or make ledger snapshots, signal
status, and outcome rows one transaction. That work remains P2-A. Legacy
unmarked rows cannot be classified retrospectively from reason strings alone.
Local verification qualifies this patch for review. Production release
qualification remains separate.
