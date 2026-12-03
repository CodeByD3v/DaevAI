# P0-C: settled funding history

Status: implemented locally for review; not deployed. Requires migration `c5d9a3e7f128`
(additive table `funding_settlements`; the downgrade refuses to drop a non-empty table).

## What it does
- `tools/backfill_funding.py` loads exact settlements from `GET /fapi/v1/fundingRate` into
  `funding_settlements` (`symbol`, `settlement_ms`, `rate`, `mark_price`, `source`, `observed_ms`).
- The backtest loader prefers these rows. Snapshot-derived rates (`funding_rates`) are used only
  where no exact settlement lies within 30 minutes. Exact times are rounded to the minute.
- `FundingSchedule` no longer adds an assumed settlement next to a stored one with millisecond jitter.
- Backtest output now reports funding amounts separately for stored and assumed settlements.

## Rate limits (Binance docs, checked 2026-12-03)
`limit` <= 200 shares a 500 requests / 5 min / IP budget with `/fapi/v1/fundingInfo`; `limit` > 200 only
100 / 5 min. The tool pages with 200, caps itself at 300 per 5 min by default (the collector shares the
IP), and stops the whole run on HTTP 429/418. The docs page is internally inconsistent on the default
limit (100 vs 200 for the no-time-range call); the tool always sends an explicit limit and time range.

## Operating procedure
1. `--symbols BTCUSDT,ETHUSDT,CYBERUSDT --dry-run` (fetch, write nothing). Read the earliest/latest/count
   per symbol. Do not assume a full year is served for every symbol.
2. `--symbols all --estimate` for the request count and time.
3. Run `--symbols all --days-back 400`. It resumes after each symbol's newest stored settlement, commits
   every page, and never rewrites an existing row. Re-run after any stop.

## Limits
- `Special` rates (stock-dividend funding) are counted and reported, not stored.
- Delisted symbols are not fetched (the registry lists active symbols only).
- Funding history before a symbol's listing does not exist; symbols with a shorter history keep assumed
  settlements outside their stored range, and the backtest report says how many.
- This improves cost realism. It does not make any strategy profitable.
