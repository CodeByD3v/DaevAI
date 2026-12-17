# F06 3-symbol funding pipeline qualification (owner-run, artifacts pending)

Status: PARTIAL pipeline check, not a strategy claim and not full-universe qualification. Values are owner-reported from server output pasted in the working session; command lines, request budget and artifact checksums are PENDING and must be copied from the server history and the output directories before this record is treated as evidence.

- Funding backfill (real run after a dry run): BTCUSDT, ETHUSDT, SOLUSDT, 1,095 settlements each, 2025-12-12 08:00 to 2026-12-12 00:00 UTC, source `binance_fundingRate:mainnet`, 0 issues. Commands and request budget: PENDING.
- Candle verification: the three 1h series are 9,434 `COMPLETE` bars each from 2025-11-14 00:00. Re-fetch corrected a few old partial bars (BTC 3, ETH 5, SOL 5, 0 close changes); originals saved on the server as `~/backups/candles_3sym_1h_before_verify_20261212.csv` (checksum PENDING).
- Strict baseline backtest: `--symbols BTCUSDT,ETHUSDT,SOLUSDT --timeframe 1h --start 2025-12-13 --end 2026-12-12 --funding-mode strict --out ~/backtests/baseline_strict_20261212b`. 3/3 symbols replayed; 1,298 exact-settlement funding charges at settlement marks, 0 assumed; end equity 6,587.16 (-34.13%), 608 trades, win rate 42.9%, profit factor 0.87, max drawdown 44.19%, fees 2,689.22, funding 76.64. Manifest `code_version` `d20e82d...`, `database_schema_revisions` `[d7e2b4f9a601]`. Artifact checksums: PENDING.
- Limits: the liquidation source limitation (F04) applies; 1h control with 3 symbols only; no 4h research profile; no survivorship or delisting analysis. These numbers say nothing about a profitable strategy.

Evidence class: OWNER-RUN, author-transcribed. Classification: a bounded 3-symbol pipeline check; NOT full-universe research qualification and NOT a profitability claim. No secrets or connection strings recorded. Revisions: replay ran on reported deployed `d20e82d`.
