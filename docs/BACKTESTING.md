# Backtesting (Phase 3)

A deterministic bar-replay backtester over the closed candles stored in Postgres. It exists to answer one
question honestly: *would this strategy have made money after costs?* Every model later has to beat the
baseline measured here.

## Run it

```powershell
python tools/audit_gaps.py                       # first: know whether the data has holes
python tools/run_backtest.py --timeframe 1h --start 2026-11-05 --end 2026-11-07
python tools/run_backtest.py --timeframe 15m --start 2026-11-05 --symbols BTCUSDT,ETHUSDT --out reports/run1
```

Read-only (SELECT only), so it is safe against the live database. `--out DIR` writes `metrics.json`,
`trades.csv` and `equity.csv`. Strategy parameters (`--fast --slow --stop-atr --target-atr --max-bars`) and every
cost assumption (`--taker-fee --maker-fee --slippage --leverage --risk --max-positions --assumed-funding`) are flags.

## Layout

| File | Role |
|---|---|
| `strategy/base.py` | `Bar`, `TradeIntent`, `Strategy` protocol (the contract paper trading and later models reuse) |
| `strategy/ema_cross.py` | Baseline: EMA(12/26) cross, ATR stop 2x, target 3x, expiry 48 bars |
| `backtest/engine.py` | The simulator and its fill model |
| `backtest/funding.py` | Funding settlements: stored rates where they exist, assumed elsewhere |
| `backtest/metrics.py` | PnL, drawdown, Sharpe, win rate, profit factor, breakdowns |
| `backtest/data.py` | Async loaders for candles and funding |
| `tools/run_backtest.py` | Command-line runner and report |

## Fill model (all of it)

- A strategy sees a bar only after it closes. Its intent is filled at the **next** bar's open. No look-ahead.
- Entry: market order, open moved against us by slippage, plus the taker fee.
- Inside a bar the order of events is unknown, so the engine is **pessimistic**:
  a gap through the stop fills at the open; a bar touching both stop and target takes the stop;
  the take-profit is a limit order (maker fee, no slippage) that fills only if price trades *past* it.
- Stops, expiries and the end-of-data close are taker fills with slippage.
- Sizing: risk `risk_per_trade` of equity at the stop distance; scaled down if margin (`notional / leverage`) is short.
- One position per symbol, at most `max_positions`. Competing intents are ranked by confidence, then a fixed hash
  of (symbol, time), so the result is deterministic and not biased toward early alphabet.
- Liquidation: isolated margin; if the bar reaches the liquidation price before the stop, the loss is capped at the
  margin plus a liquidation fee.
- Funding: charged at every settlement the position is held through (a settlement inside the exit bar counts).

## Known limits (read before trusting a number)

1. **Funding history is short.** The `funding_rates` table holds only what the collector saw live. Earlier
   settlements use the assumed rate (default 0.01% per 8 h). The report states how many were stored vs assumed.
2. **Liquidation uses last-price highs/lows**, Binance uses mark price. Mark-price candles exist after the backfill;
   switching is on the Phase 3 checklist.
3. **Bar resolution.** Intrabar order is unknowable from OHLC; the pessimistic rules bias results *down*, not up.
4. **Fees are flat** (no VIP tiers, no BNB discount). Maintenance margin is a flat 0.5%, not Binance's tiers.
5. **No market impact.** Slippage is a fixed fraction; fine for liquid symbols, optimistic for thin ones at size.
6. **Sharpe** needs at least 30 days of equity history; below that the report says so instead of printing a number.
7. Gaps in stored candles are counted and warned about. The engine does not invent bars.

## Reading the result

Compare against doing nothing before celebrating: a positive return on a short window of one market regime
proves little. The baseline's job is to be a *floor*; its number on the full-year backfill is the figure
Phase 7 models must beat after costs.