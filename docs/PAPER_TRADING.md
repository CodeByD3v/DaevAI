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

1. `alembic upgrade head` (only creates 3 tables; safe while the collector runs).
2. Restart the service just after a 4h boundary (see the runbook). It refuses to start if `ENVIRONMENT=live`.
3. Boot log shows `paper_trading.started` and `paper_trading.warmed_up`.

## What happens

- A closed candle on `PAPER_TIMEFRAME` goes to the strategy. If it proposes a trade, the signal is written to `signals` first.
- Risk sizes it (same `size_position` as the backtester), then the order goes to the paper exchange, which fills at the next mark
  price after the latency, with slippage and fees. Stop, target, expiry and liquidation close it; funding is charged.
- Closing writes a `signal_outcomes` row (`verification_source = paper_exchange`). Signals that were rejected or never traded are
  scored later from candles: run `python tools/resolve_signals.py` (daily is plenty; `--dry-run` previews). It writes
  `verification_source = candles` rows (R multiple only, no PnL) and leaves undecidable signals for next time.
- If the service restarts while an entry order is still pending, that order is gone. On start the service marks such
  signals `LOST` (`lost_on_restart`) so the same script can still judge them.
- The ledger is saved to `paper_state` after changes, so open positions survive a restart.

## Read the results

```sql
SELECT s.symbol, s.direction, o.outcome, o.net_pnl, o.r_multiple, o.fees
FROM signals s JOIN signal_outcomes o USING (signal_id) ORDER BY o.exit_ms DESC LIMIT 20;

SELECT outcome, count(*), round(avg(r_multiple)::numeric, 2) AS avg_r, sum(net_pnl) AS pnl
FROM signal_outcomes WHERE verification_source = 'paper_exchange' GROUP BY outcome;
```

## Limits

- Fills use mark price updates, not the order book, so queue position and depth are not modelled; slippage is a fixed rate.
- One position per symbol; the strategy is the EMA baseline, which the backtest says has no edge. A paper run proves the plumbing,
  not profitability.
- Restarts: open positions survive, but funding settlements that pass while the service is down are not charged. Mention
  this in any report that spans a restart.
- The saved ledger is keyed by network and timeframe (`ledger:mainnet:1h`), so different setups sharing a database do not
  restore each other's positions.
- If saving the ledger fails, the service's health turns red (the trade continues; check the log for `persist_failed`).
- Memory: it adds a small per-symbol indicator state; watch swap on the 2 GB server.
- Paper and backtest differ slightly (sizing reference price, tick rounding); the parity test in `tests/test_paper_service.py`
  states the tolerances.