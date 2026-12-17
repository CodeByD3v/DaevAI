# Paper trading (Phase 4)

A simulated account that trades the live market with no money and no orders sent to Binance. It runs the same chain a live
system will: **Strategy → signal recorded → Risk → Exchange → outcome recorded.** The only fake part is the exchange.

## Turn it on

Off by default. In the server's `.env`:

```
PAPER_TRADING_ENABLED=true
PAPER_TIMEFRAME=1h            # 1m 5m 15m 1h 4h
PAPER_SYMBOLS=                # comma list; empty = every symbol the collector sees
PAPER_INITIAL_BALANCE=10000
PAPER_RISK_PER_TRADE=0.01     # fraction of equity lost if the stop is hit
PAPER_LEVERAGE=3
PAPER_MAX_POSITIONS=10
PAPER_LATENCY_MS=300
```

`PAPER_RISK_PER_TRADE` (equity fraction), `PAPER_LEVERAGE` (multiplier) and
`PAPER_MAX_POSITIONS` (position count) supply the paper risk engine's current
settings. The `daevai.config_loaded` log includes these values and the paper
trading status. `MAX_RISK_PER_TRADE_PCT`, `MAX_DAILY_LOSS_PCT`,
`MAX_CONCURRENT_POSITIONS` and `MAX_LEVERAGE` are parsed and reserved for
Phase 5. The `MAX_*_PCT` settings use percentage points (`1.0` means 1%).

`PAPER_TIMEFRAME` currently defaults to **1h**. The first research coverage
priority is **4h** across the configured COIN perpetual universe; that research
priority does not change the paper setting.

1. `alembic upgrade head` before restarting the collector. For the P0-A migration and rollback sequence, see [`RUNBOOK.md`](RUNBOOK.md#phase-41-p0-a-rollout).
2. Restart the service just after a 4h boundary (see the runbook). It refuses to start if `ENVIRONMENT=live`.
3. Read the boot log and the paper-trading health detail as separate conditions. There is no single "ready" line.
   - `paper_exchange.restored` (balance, position count) is logged only when a saved ledger was found and loaded. A first run with no saved ledger does not log it.
   - `paper_trading.started` (with `restored_positions`) only says the service has started and its handlers are subscribed.
   - **Strategy history / continuity:** each symbol's indicator history is rebuilt from stored `COMPLETE` bars. A background `warmup_reload` fills missing or discontinuous history; `paper_trading.warmup_reload_failed` and `paper_trading.strategy_continuity_lost` are the warnings. While any symbol is pending, health reads `strategy continuity/warmup pending: N symbols`.
   - **Market recovery / per-symbol entry readiness:** `paper_trading.entry_readiness` (`ready`, `reason`, `recovery_status`) reports the market-data gate for new entries on that symbol. It is not a statement that a new trade can be executed. Health reads `new-entry readiness pending: SYMBOL (reason)` while a symbol is gated.
   - **Persistence:** `paper_exchange.persist_failed` and the health detail `state save failing` (see Limits).
   - **Instrument metadata:** health reads `orders awaiting symbol specifications: ...` while an order waits for exchange metadata.
   - Existing-position protective processing (stop, target, liquidation, expiry and reduce-only closes) is not switched off by any of the entry restrictions above. It still needs a valid current mark price and, for market-style exits, instrument metadata; health reads `position protection awaiting current marks: ...` or `expiry awaiting a fresh post-deadline mark: ...` when those are missing.

## What happens

- A closed candle on `PAPER_TIMEFRAME` goes to the strategy. If it proposes a trade, the signal is written to `signals` first.
- Only candles marked `COMPLETE` can warm the strategy or create a paper decision. Missing or legacy `UNKNOWN` bars are logged and skipped. The startup replay fills a bounded recent 1m window from stored complete observations and Binance REST, then rebuilds complete aggregate bars. Restored bars may warm indicators and advance bars held on existing positions, but any entry intent from that replay is discarded.
- Candle aggregation deduplicates constituents by minute open, chooses conflicting duplicates deterministically, and calculates OHLC in timestamp order. A missing minute stays open for a five-minute late-arrival grace period; after that the emitted bar is `INCOMPLETE` and is ineligible for a new decision.
- A symbol allow-list restricts new entries. It does not prevent held-bar expiry accounting for an already open position; mark-price stops, targets and liquidation checks continue through the existing paper exchange. During startup, each symbol also has a separate entry-readiness gate: it stays closed through recovery and REST handoff, and opens only after that symbol has received a verified complete live 1m candle. A limited or slow symbol does not block protection or eligible entries for another symbol.
- The independent mark-price socket starts before exchange-info loading and candle reconciliation, after paper positions have been restored. Its normal manager lifecycle reuses the same task, cancels it on failed startup, and stops it on shutdown. WebSocket marks must be positive, finite and at most 15 seconds old; stale/future marks cannot simulate historical fills. Stream health is degraded until a current valid observation arrives; paper health also identifies held symbols without current marks.
- If a restored position expires before exchange-info arrives, its reduce-only order waits for actual symbol specifications. Paper health reports `orders awaiting symbol specifications`; `fills_deferred_missing_spec` counts deferred fill attempts. Fresh marks continue to check stops, liquidation and targets, which can cancel the waiting expiry. Metadata arrival clears this health reason but executes no cached-price fill; the next live mark can fill the expiry using the real tick/lot rules. No placeholder precision is introduced, and new entries remain subject to the startup readiness gate.
- New entries require a complete bar no more than `PAPER_ENTRY_MAX_AGE_SECONDS` old (default 120 seconds). Older verified bars can update strategy state, but their entry intent is discarded. Expiry needs a fresh mark received after the position's deadline (`PAPER_EXPIRY_MARK_MAX_AGE_SECONDS`, default 15 seconds); if one is unavailable, the position stays open and paper health turns degraded instead of inventing an exit price.
- A position stores the last candle open time used for held-bar accounting. On restart, replayed candles cannot count twice. Legacy positions without that cursor adopt the latest warmup or latest closed open as their starting cursor, so recovery does not retroactively add holding periods.
- Paper expiry is intentionally timed from the actual fill timestamp rather than only from the current backtest bar count. That protects against late or replayed candles but is not exact paper/backtest expiry parity; parity is a later validation requirement.
- Risk sizes it (same `size_position` as the backtester), then the order goes to the paper exchange, which fills at the next mark
  price after the latency, with slippage and fees. Stop, target, expiry and liquidation close it; funding is charged.
- Closing writes a `signal_outcomes` row (`verification_source = paper_exchange`). Signals that were rejected or never traded are
  scored later from candles: run `python tools/resolve_signals.py` (daily is plenty; `--dry-run` previews). It writes
  `verification_source = candles` rows (R multiple only, no PnL) and leaves undecidable signals for next time.
- If the service restarts while an entry order is still pending, that order is gone. On start the service marks such
  signals `LOST` (`lost_on_restart`) so the same script can still judge them.
- The ledger is saved to `paper_state` after changes, so open positions survive a restart.
- Legacy candle rows are `UNKNOWN` until an authoritative repair verifies them. Use the bounded estimate and resume workflow in `RUNBOOK.md`; do not treat database presence as evidence of verified history.

## Read the results

```sql
SELECT s.symbol, s.direction, o.outcome, o.net_pnl, o.r_multiple, o.fees
FROM signals s JOIN signal_outcomes o USING (signal_id) ORDER BY o.exit_ms DESC LIMIT 20;

SELECT outcome, count(*), round(avg(r_multiple)::numeric, 2) AS avg_r, sum(net_pnl) AS pnl
FROM signal_outcomes WHERE verification_source = 'paper_exchange' GROUP BY outcome;
```

## Limits

- Fills use mark price updates, not the order book, so queue position and depth are not modelled; slippage is a fixed rate.
- One position per symbol and one ledger per network/timeframe. This does not provide multi-account isolation, a transactionally journaled account ledger, or complete restart-safe funding accounting. Funding settlements missed during downtime remain a known defect.
- The strategy is the EMA baseline, which the backtest says has no edge. A paper run proves the plumbing, not profitability.
- Restarts: open positions survive, but funding settlements that pass while the service is down are not charged. Mention
  this in any report that spans a restart.
- The saved ledger is keyed by network and timeframe (`ledger:mainnet:1h`; at most 32 characters, empty or longer keys are rejected at startup rather than truncated). The key tells network and timeframe apart. It does **not** isolate two independent accounts that use the same network and timeframe: they would share one ledger row and the same signals and outcomes. Immutable account and run identity, account-scoped signals, outcomes, fills and funding, an independent ledger identity and one authorized writer per account are still to be built (P2-A, audit F03).
- If saving the ledger fails (`paper_exchange.persist_failed` in the log, `persistence_failures` in the diagnostics), the exchange fails closed. Pending non-reduce-only entry orders are cancelled or rejected (`persistence_degraded`) and new entries are blocked (`persistence_degraded`, or `persistence_pending` while the latest revision is unsaved). Stops, targets, liquidations, expiry and other reduce-only closes keep being processed in memory, so a position can close while its ledger write is still failing. The save is retried with a 15 s to 120 s backoff and a 10 s timeout per attempt. Entries reopen only once the latest ledger revision has been saved, and the other readiness conditions above are also satisfied. Health stays degraded until then. A successful ledger save does not make the whole close atomic: the signal outcome and the ledger snapshot are separate database writes (see Known limitations). Do not read a persistence failure as harmless, and do not assume every exit and accounting write is guaranteed to succeed.
- Memory: it adds a small per-symbol indicator state; watch swap on the 2 GB server.
- Startup recovery covers the prior and current 4h windows. One shared 1,000 Binance request-weight cap includes the initial pass and a 250-unit reserve for the post-socket handoff. Missing observations remain explicit and make market health degraded. The current official USDⓈ-M kline weights are 1 for limits below 100, 2 for limits 100–499, and 5 for limits 500–1,000 ([Binance kline documentation](https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/rest-api/market-data)).
- The bounded replay examines at most 479 closed 1m opens per active symbol and works one symbol at a time. After replay, only constituents for still-forming aggregate bars remain in aggregator memory; the current 4h bucket is naturally retained until it closes or its late-arrival grace expires.
- `tools/backfill_history.py --profile paper-warmup` is distinct from that recent 1m restart reconstruction. It uses `PAPER_TIMEFRAME` and requests the prior 120 closed strategy bars, then reports any symbol with fewer than the EMA baseline's 27 trailing contiguous verified bars.
- Operational entry readiness can be reassessed after targeted verification or post-handoff live coverage. The original historical recovery status and missing/failure counts remain unchanged: a live candle proves a working path, not repaired history. A historical `PARTIAL` report can therefore coexist with eligible symbols. Persisted kline gaps still need separate verified repair.
- A P0-A deployment starts a new paper evidence epoch. Record its UTC start time and compare only outcomes produced after the first full live bar.
- Paper and backtest differ slightly (sizing reference price, tick rounding); the parity test in `tests/test_paper_service.py`
  states the tolerances.

## Known limitations (documented, not fixed)

Each item below describes how the current code behaves. Listing it here does not mean it is fixed. Canonical ownership and acceptance criteria are in [engineering 11 section 6A](engineering/11_RECONCILED_IMPLEMENTATION_PLAN.md) and [engineering 13](engineering/13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md).

| Limitation | Package / finding |
|---|---|
| A close writes the outcome row and the ledger snapshot in separate transactions; a crash between them can leave the two out of step. | P2-A, F01 |
| Funding is charged from consecutive in-memory snapshots, so settlements during downtime or between polls are not reconciled against durable historical exposure. | P2-A, F02/F14 |
| Some invalid strategy intents (unsupported direction, non-storable numbers or expiry) are only logged (`paper_trading.invalid_intent`), not stored in `signals`. | P2-A, F09 |
| Pending orders are in memory; a restart drops them and marks their signals LOST. | P2-A, F11 |
| Unresolved-signal reads take one limited page (default 1,000), so a very large backlog is not traversed in one pass. | P2-A, F08 |
| Two paper accounts on the same network and timeframe are not isolated (see the ledger key above). | P2-A, F03 |
| Healthy operational recovery readiness is not proof that the candle history is complete; historical gap tracking is per process. | F07 |
| Paper and the historical backtester differ in expiry timing, trigger domain and fill prices, so their results are not equivalent. | P3-A, F10 |
| The desktop/web frontend can show mock sample data; it is not actual account data. | P5 |
