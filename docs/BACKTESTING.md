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
`trades.csv` and `equity.csv`. `--universe usdt-perp-crypto` limits trading to USDT-margined crypto perpetuals (see below); `--no-warmup` turns the warm-up off. Strategy parameters (`--fast --slow --stop-atr --target-atr --max-bars`) and every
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
| `backtest/universe.py` | Named symbol-eligibility rules (`all`, `usdt-perp-crypto`) read from the `symbols` table |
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

## Warm-up

An indicator strategy needs bars before it can signal (the EMA baseline needs 27). Without help, the first
day or so of every run is spent warming up and trading nothing. The runner therefore loads the strategy's
`warmup_bars` extra bars **before** `--start` and feeds them to the strategy only: nothing is traded, no
equity is recorded, and intents made on them are discarded, so nothing leaks into the result. The report
shows how many warm-up bars were used. If the database has no bars before `--start`, the warm-up is
shorter and the early part of the window is still partly cold. Use a fresh strategy object per run.

## Universe

`--universe all` (default) trades every symbol with candles in the window. `--universe usdt-perp-crypto`
trades only symbols whose `symbols` row says `contract_type = PERPETUAL`, `quote_asset = USDT`,
`underlying_type = COIN`; it drops delivery contracts, USDC pairs, and equity/commodity/index perpetuals.
Rules:

- They use only facts known in advance, never performance and never "still listed today". Delisted symbols
  keep their row and stay eligible, so the filter adds no survivorship bias.
- A symbol with no `symbols` row cannot be classified and is excluded; the report counts these.
- Paper and live trading must reuse the same rule (`backtest/universe.py`), or a backtest describes a
  different market from the one that trades. Run the baseline both ways to see how much the unusual symbols matter.

To see what the table actually contains before relying on the filter:

```sql
select contract_type, quote_asset, underlying_type, count(*) from symbols group by 1,2,3 order by 4 desc;
```

## Baseline results (recorded Nov 14 2026)

> **Changed Nov 15 2026:** a bar that gaps *through* the target now fills at the target price, not at the (better) open. This removed a small optimism, so the numbers below were recorded before it and will shift slightly. Re-run the year runs on the server and update them.

EMA 12/26 crossover, ATR(14) stop 2x and target 3x, expiry 48 bars. Window 2025-11-15 to 2026-11-14 (364 days), `--universe usdt-perp-crypto`,
15 liquid symbols (BTC, ETH, BNB, SOL, XRP, DOGE, ADA, AVAX, LINK, DOT, LTC, TRX, ATOM, NEAR, SUI; chosen for liquidity, all listed today, so
a mild survivorship bias), default costs (taker 0.05%, maker 0.02%, slippage 0.05%), 3x leverage, 1% risk per trade, max 10 positions.
Funding is almost entirely assumed (about 6,100 of 6,200 settlements at 0.01% per 8 h).

| Run | Return | Trades | Win rate | Profit factor | Max drawdown | Sharpe | Fees |
|---|---|---|---|---|---|---|---|
| 4h, default costs | -36.0% | 739 | 40.7% | 0.88 | 56.7% | -0.53 | 1,256 |
| 1h, default costs | -96.6% | 2,583 | 39.1% | 0.73 | 96.7% | -3.59 | 2,648 |
| 4h, zero costs | -7.3% | 739 | 40.9% | 0.98 | 49.5% | 0.14 | 0 |

What it says:

- **No gross edge.** With zero costs the win rate (40.9%) is at the 40% break-even of a 2 ATR stop against a 3 ATR target, and the
  average R is +0.010. Stops average -0.999 R and targets +1.503 R with costs off, which also confirms the sizing and fill arithmetic.
- **Costs decide the outcome.** Fees and slippage cost about 29 points on 4h (-7% to -36%), roughly 0.05 R per trade, and more on 1h
  because stops are tighter in percentage terms. A signal must earn more than this per trade before it is worth anything.
- **This is a floor, not a target.** A model that merely beats this baseline has not shown an edge: the ship gate also requires a
  positive result after costs with a confidence interval (`docs/MODELING.md`).
- **Do not tune on this year.** Longs lost and shorts won even at zero cost (-4,312 and +3,579). That describes one year in one regime;
  choosing short-only from it would be fitting to the past.

Reproduce (the report now also prints a buy-and-hold line for context):

```bash
python tools/run_backtest.py --timeframe 4h --start 2025-11-15 --end 2026-11-14 --universe usdt-perp-crypto \
  --symbols BTCUSDT,ETHUSDT,BNBUSDT,SOLUSDT,XRPUSDT,DOGEUSDT,ADAUSDT,AVAXUSDT,LINKUSDT,DOTUSDT,LTCUSDT,TRXUSDT,ATOMUSDT,NEARUSDT,SUIUSDT
```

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