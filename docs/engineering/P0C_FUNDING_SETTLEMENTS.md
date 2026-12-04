# P0-C: settled funding history

Status: implemented locally after the correctness review (C-R01..C-R06); not deployed. Requires migration
`c5d9a3e7f128` (additive table `funding_settlements`, primary key `(symbol, settlement_ms, source)`; the
downgrade refuses to drop a non-empty table).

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
- Coverage separates known-missing settlements (a hole that is a whole multiple of the interval with equal
  intervals on both sides), ambiguous holes (interval changes or odd gaps), unknown leading/trailing edges,
  and insufficient evidence (fewer than two exact settlements). Only exact settlements count as evidence.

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
- Writes are idempotent and never rewrite history. An existing row with a different rate is reported as a
  conflict and kept. `Special` rates are counted and not stored.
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
