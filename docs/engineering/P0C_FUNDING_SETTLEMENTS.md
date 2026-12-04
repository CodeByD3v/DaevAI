# P0-C: settled funding history

Status: revised after the correctness review (C-R01..C-R09); not deployed. Requires migration `c5d9a3e7f128`
(additive tables `funding_settlements`, primary key `(symbol, settlement_ms, source)`, and
`funding_settlement_issues`; the downgrade refuses to drop either table while it holds rows).

## Replay semantics
- Charge = side x rate x quantity x price, where price is the settlement `mark_price` when stored
  (`SETTLEMENT_MARK`) and otherwise the bar close (`ESTIMATED_BAR_CLOSE`, labelled as an estimate).
- Settlement timestamps are raw (no rounding). A bar charges settlements with `previous end < t <= end`.
  An exit at a gap open charges only settlements at or before the exit open.
- Every charge is labelled by rate source: `EXACT_SETTLEMENT`, `SNAPSHOT_DERIVED` (not authoritative),
  `ASSUMED`. Results report counts and amounts by rate source and by price source; the sums reconcile with
  the per-trade funding.

## Modes
- `compat` (default): exact settlements where stored, snapshot-derived where nothing exact is within
  30 minutes, assumed grid points elsewhere. Provenance is always reported.
- `strict` (`--funding-mode strict`): exact settlements only, never an assumed rate and never the snapshot
  fallback. A symbol whose exposure window is not supported by exact evidence is excluded and reported.
- Coverage separates known-missing settlements, ambiguous holes, unknown leading/trailing edges, insufficient
  evidence (fewer than two exact settlements) and unresolved conflicting/Special records. Only exact
  settlements count as evidence. (C-R07)
  - A hole is *known missing* only when two equal valid (1/2/4/8 h) intervals lie on each side of it and the
    hole is a whole multiple of that interval. With less corroboration an invalid gap is *ambiguous*; a
    valid gap beside a different interval is an ordinary interval change.
  - A window edge is supported only when the stored history's own edge interval is valid, agrees with the
    next interval, and the edge lies within that interval of the nearest settlement. An invalid observed
    interval (for example settlements at 16 h, 32 h, 40 h, 48 h and exposure 1-15 h) establishes nothing.
  - Inferred continuity is not independently verified history; where the evidence cannot say, the result is
    unsupported, not supported.
- Universe consistency (C-R08): `Backtester` raises if `BacktestConfig.funding_mode` and
  `FundingSchedule.strict` disagree. Results carry `replayed_symbols`; the CLI computes the traded count,
  buy-and-hold benchmarks, coverage summary and the replay from that same set (strict exclusions removed).
  If every symbol is excluded the result has a non-empty `insufficient_data`, the CLI prints
  `INSUFFICIENT DATA`, writes the metrics and exits 2.

## Loader
`load_funding_history` reads mainnet rows only. Unexpected database errors propagate. A missing
`funding_settlements` table raises `FundingDataError` unless the caller explicitly allows a snapshot
fallback; that result says so and `run_backtest` records it in the metrics.

## Backfill tool (`tools/backfill_funding.py`)
- Own client with `max_retries=0`: every physical request is counted, the first HTTP 429/418 stops the
  whole run. Local policy (not Binance's): page 200, 300 requests per 5 min (hard ceiling 500), overall
  cap 2,500 per run, pause between symbols. Binance documents 500 requests / 5 min / IP for `limit` <= 200
  (shared with `/fapi/v1/fundingInfo`) and a smaller budget above 200; the docs are inconsistent about the
  default limit, so an explicit limit and time range are always sent.
- Each page is validated whole: wrong symbol, malformed or non-finite numbers, out-of-range or future
  timestamps, out-of-order rows, duplicate timestamps, oversize pages. Rows before the first bad row are
  stored; the cursor never passes unverified data and the symbol is reported INCOMPLETE.
- Writes are idempotent and never rewrite history. A stored row is *identical* only if rate AND mark price
  both match; any difference is a conflict, kept as stored, reported, and recorded in
  `funding_settlement_issues`. `Special` rates are counted, recorded there as well, and not stored as
  settlements. Strict research treats a symbol with an issue record inside its exposure window as
  unsupported (compat mode only reports it) until the evidence is reviewed. (C-R09)
- A finished pagination run is not proof of complete history. The endpoint may serve less than requested;
  coverage is judged from the stored exact settlements (strict mode), not from the run having completed.
- `--repair --start X --end Y` fetches only leading, internal and trailing gaps the stored evidence shows
  in that bounded window. ISO values with a timezone are converted to UTC; naive values mean UTC.
- Testnet needs `--allow-testnet` and is stored under source `binance_fundingRate:testnet`, which the
  backtest loader never reads.
- Exit codes: 0 clean, 1 error / rate limit / incomplete, 2 invalid arguments, 3 finished with rows needing
  review (Special, rejected, conflicts).

## Procedure
1. `--symbols BTCUSDT,ETHUSDT --dry-run` (no database). Check earliest/latest/count per symbol.
2. `--symbols all --estimate`.
3. Run `--symbols all --days-back 400`; re-run after any stop (resumes). Use `--repair` for holes.

## Limits
- Delisted symbols are not fetched; history before a listing does not exist.
- Exact settlements remove assumed rates only where they are stored. This improves cost realism; it does
  not make any strategy profitable.

## Verification record (2026-12-04)
- Fresh disposable PostgreSQL 16 database: full chain to `c5d9a3e7f128`; ORM columns equal
  information_schema columns for both tables; primary keys as documented; `mark_price` NUMERIC(38,10).
- Existing `funding_rates` and `paper_state` rows survived upgrade, guarded-downgrade refusals (rows in
  either new table) and an empty-table downgrade followed by upgrade.
- Full PostgreSQL-enabled suite: 711 passed, 1 skipped. Collection reconciles as 637 on main `51b4f17` plus 74
  in `tests/test_funding_settlements.py` (the earlier "642" and "704" figures did not match actual collection).
- Scoped Ruff and MyPy (`--explicit-package-bases`) and `git diff --check` passed.
- Not done: venue-history qualification (what Binance serves per symbol and for how long) and the corrected
  baseline backtest rerun. No profitability claim is made.
