# Backtesting (Phase 3)

A deterministic bar-replay backtester over the closed candles stored in Postgres. It exists to answer one
question honestly: *would this strategy have made money after costs?* Every model later has to beat the
baseline measured here.

## Run it

```powershell
python tools/audit_gaps.py                       # first: know whether the data has holes
python tools/run_backtest.py --liquidation-source trade --timeframe 1h --start 2026-11-05 --end 2026-11-07
python tools/run_backtest.py --liquidation-source trade --timeframe 15m --start 2026-11-05 --end 2026-11-07 --symbols BTCUSDT,ETHUSDT --out reports/ema-run-001
```

The runner uses SELECT queries. Use a fresh `--out DIR` for each attempt.
The runner reserves the path before replay and refuses existing paths, including
empty directories. `--universe usdt-perp-crypto` limits trading to USDT-margined
crypto perpetuals (see below). `--no-warmup` turns warmup off. Strategy parameters (`--fast --slow --stop-atr --target-atr --max-bars`) and every
cost assumption (`--taker-fee --maker-fee --slippage --leverage --risk --max-positions --assumed-funding`) are flags.

### Mark-price mode and evidence intake

Mark-price liquidation is the CLI default. Use `--liquidation-source trade` to rerun historical CLI examples.
Existing Python callers of `Backtester.run` default to trade compatibility and retain the historical opening-sizing
limitation. In-memory `MarkHistory` is an engineering fixture path. Use the bound intake and replay runner, also
callable as `tools.run_backtest.run(args)` from Python, for venue data or an approved extract in its verified PostgreSQL copy.

For an authorized development interval, point `DAEVAI_P1A_EVIDENCE_DIR` to the owner-managed local registry.
`--history-evidence ID` resolves `<ID>.json` inside that registry. The record identifies the dataset, source kind
and attestation, authorized database target and observed server address, timeframe, universe, symbol scope and
milliseconds for the authorized read interval and close watermark. The authorized read interval includes indicator
warmup and 9h of settlement evidence padding on each side. Mainnet records require a reference to separate venue
verification evidence. Synthetic records are engineering-only and use a disposable loopback database.

Use `--history-network mainnet --history-evidence ID --intake` with the intended backtest arguments to produce the
normalized input and intake-scope digests. This reads data under the authorized scope and produces only a manifest
with coverage and provenance. Review the results before putting `inputs_sha256` and `intake_scope_sha256` in the
approved record. Then run the same arguments without `--intake`, with a fresh output directory. The runner checks
database identity and both pins before the first strategy callback. If the application reads a different dataset or
scope, it rejects the run. A record of attestation or matching contents alone does not prove venue history.

Every executable trade bar of a qualifying symbol needs an aligned, closed, valid mark bar. Indicator-only warmup
needs trade candles only. A missing mark excludes the symbol for the full replay. The mark loader rejects windows
that require more than 2,000,000 expected mark keys before reading history. Funding mode remains an independent choice.

Mark replay allows up to 256 funding candidates per position in each funding window, including stored
settlements and compatibility grid ticks before stored evidence suppresses overlapping ticks. A compatibility
interval must fit that budget over a full replay bar. For example, a 4h bar requires at least 56,250 ms.
Strict funding uses stored exact settlements only and has no assumed grid. A window over the cap fails with
`funding_history_unavailable` before its event list is built. Historical trade mode retains its legacy funding behavior.

`manifest.json` records the attempt status, code provenance, runtime versions,
effective configuration and research scope. New reports use schema version 3 and preserve existing version 2
artifact files and field meanings. Version 3 appends separate trigger and execution fields to the trades CSV,
including a full header for an empty trade list. It is published after the completed
artifact bytes are hashed. Expect `metrics.json`, `coverage.json`, `trades.csv`
and `equity.csv` for a completed replay. Trade compatibility also retains its legacy empty strict-funding artifacts.
When consuming an archived replay, dispatch on `schema_version`. Version 2 retains its original trade fields.
Version 3 adds separate liquidation, mark coverage, binding and sensitivity fields. Reject unsupported versions
explicitly. The [compatibility fixture](../tests/fixtures/p1a_manifest_v2/README.md) retains a v2 report from the approved base.
If selection, coverage, funding or source checks block mark replay, the manifest records the outcome without success
metrics. A directory without a final manifest is incomplete. Use another output path when retrying.

Specify a fixed `--end` for repeatable CLI windows. Compare the input,
configuration and research-scope fingerprints and retain the source and data
needed to reproduce the run. The full manifest also contains a unique run ID
and UTC start time. See the [P0-D reproducibility report](engineering/P0D_PROVENANCE_AND_REPRODUCIBILITY.md).

### Opt-in trade diagnostics

Add `--trade-diagnostics` to an executing replay with a fresh `--out DIR`. This works in explicit trade
compatibility and in a pinned mark replay. Intake produces its existing manifest without diagnostics.

```powershell
python tools/run_backtest.py --liquidation-source trade --timeframe 1h --start 2026-11-05 --end 2026-11-07 --symbols BTCUSDT,ETHUSDT --trade-diagnostics --out reports/ema-diagnostics-001
```

The v3 manifest includes an optional `trade_diagnostics` descriptor with independent version 1, status,
reasons, row count and policy digest. Use the hashes in `artifacts` to verify both sidecars. Join
`trade_diagnostics.csv` to `trades.csv` by one-based `trade_row` in close order. Check symbol, direction and
entry timestamp across the two files. `diagnostics.json` reports opportunity counts, observation support,
portfolio and group totals, and the reconciliation from initial equity through booked net to final equity.
Existing metrics and trade CSV columns retain their format.

The sidecars separate protection thresholds, OHLC observations, execution references and executed prices.
The adverse or favorable trade-candle movement is measured only during modeled holdings. An inferred
intrabar exit contributes bounds, and uncertain attainment times remain empty. Trade compatibility can infer
an entry-bar barrier exit even if the opening observation already crossed the barrier. The observation
establishes a candle-bound condition and supplies no exact intrabar sequence. An opening exit ends economic
holding at the modeled open, while the position can reserve margin and a slot through the allocation batch.
For a portfolio's net per reserved margin-hour, divide total booked net by total reserved margin-hours.

In `complete` or `partial` reports the manifest references both sidecars. Partial reports carry explicit
reasons, observation support and nullable fields. A valid zero-fill window carries a CSV header and zero
measured turnover and utilization. `unavailable` and `rejected` carry reasons in the descriptor and no valid
sidecars. Missing final manifests still indicate incomplete publication. An optional diagnostic failure
preserves successfully published base artifacts. These observations explain the booked path under the specified
model. Venue fill evidence, post-exit prices and outcomes under alternative sizing or fee policies require
separate evidence. [Field and status contract](engineering/P1B_PER_TRADE_DIAGNOSTICS_SPECIFICATION.md#b04-exact-v1-json-contract)

**Memory:** a year of 1h bars for the whole universe is too much for the 2 GB server while the collector and the paper
trader are running. Use `--symbols`, a shorter `--start`, or a bigger machine for those runs.

## Layout

| File | Role |
|---|---|
| `strategy/base.py` | `Bar`, `TradeIntent`, `Strategy` protocol (the contract paper trading and later models reuse) |
| `strategy/ema_cross.py` | Baseline: EMA(12/26) cross, ATR stop 2x, target 3x, expiry 48 bars |
| `backtest/engine.py` | The simulator and its fill model |
| `backtest/funding.py` | Funding settlements: stored rates where they exist, assumed elsewhere |
| `backtest/metrics.py` | PnL, drawdown, Sharpe, win rate, profit factor, breakdowns |
| `backtest/data.py` | Async loaders for candles and funding |
| `backtest/universe.py` | Named symbol-eligibility rules (`all`, `usdt-perp-crypto`) read from the `symbols` table; also used by paper trading (`universe_members`) |
| `tools/run_backtest.py` | Command-line runner and report |

## Fill model (all of it)

Conservative mark-mode liquidation rules govern individual exit decisions. They can also change entry sizes,
subsequent exposure, fees and the sequence of portfolio outcomes. Aggregate mark-mode returns may be higher,
lower or unchanged relative to trade compatibility on a paired fixture. [Differential evidence](engineering/evidence/2026-12-18_p1a_differential_review.md)

- A strategy sees a bar only after it closes. Its intent is filled at the **next** bar's open. No look-ahead.
- Entry: market order, open moved against us by slippage, plus the taker fee.
- Inside a bar the order of events is unknown, so the engine is **pessimistic**:
  a gap through the stop fills at the open; a bar touching both stop and target takes the stop;
  the take-profit is a limit order (maker fee, no slippage) that fills only if price trades *past* it.
  A bar that gaps through the target fills at the target price, with no credit for the better open.
- Stops, expiries and the end-of-data close are taker fills with slippage.
- Sizing: risk `risk_per_trade` of equity at the stop distance; scaled down if margin (`notional / leverage`) is short.
  The same `size_position` / `RiskLimits` code is used by the paper trader.
- One position per symbol, at most `max_positions` **at every instant** (see the slot rule below). Competing intents
  are ranked by confidence, then a fixed hash of (symbol, time), so the result is deterministic and not biased toward
  early alphabet.
- Mark liquidation triggers on mark OHLC. Stops, targets, entries and close references use trade candles. Known
  opening exits precede bar-range inference. At a simultaneous open, choose the least raw cash outcome from eligible
  exits. For inferred intrabar exits, choose the more adverse cash outcome among stop and liquidation candidates
  before considering a target. Execution proxies are the trade open or the adverse trade extreme. The isolated
  loss cap includes fees and signed funding. A valid fill whose mark already breaches its threshold closes at the open.
- Mark mode bounds opening equity using carried prior closes, current trade opens and any adverse known opening
  cash outcome. Later ranked orders also reflect earlier entry fees, adverse opening slippage and immediate liquidation
  losses and exit fees once. Slots and margin remain reserved through that batch.
- Funding uses settlements through a known exit open for carried positions. An entry at that boundary has zero
  prior exposure. Inferred intrabar exits keep the bar-end cutoff because OHLC does not establish settlement chronology.

### The slot rule

A bar's entries are all made at that bar's open, so a position holds its slot for the whole bar:

1. **Entries of the same bar:** every entry is opened first; exits that happen inside the entry bar are processed
   only after all of them are in. An entry that stops out in its own bar does not free a slot for the next entry.
2. **Positions carried into the bar:** one that exits *during* the bar was still open at the open, so it still counts
   against the cap (and its margin is still held) for that bar's entries.

Until Nov 23 2026 the engine broke both rules and could hold far more than `max_positions` positions at once (see
"History of the numbers"). `tests/test_position_cap.py` guards both.

## Warm-up

An indicator strategy needs bars before it can signal (the EMA baseline needs 27). Without help, the first
day or so of every run is spent warming up and trading nothing. The runner therefore loads the strategy's
`warmup_bars` extra bars **before** `--start` and feeds them to the strategy only: nothing is traded, no
equity is recorded, and intents made on them are discarded, so nothing leaks into the result. The report
shows how many warm-up bars were used. A research run now excludes a symbol when its verified warm-up,
requested window, or internal continuity is insufficient; it does not silently begin cold. Use a fresh
strategy object per run.

## Coverage and boundaries

The runner reports each candidate's requested and actual start/end, expected and observed verified bars,
missing internal intervals, and known listing/delivery boundaries. It permits an on-board boundary without
requiring bars before a known listing date. Conversely, a symbol whose known delivery date truncates the
requested window is excluded rather than being force-closed at the apparent end of data and represented as
a complete research run. The console summary and `coverage.json` list every exclusion and reason.

Replay receives only full candles inside those validated data bounds. A non-aligned data start rounds
up; a non-aligned end rounds down. Verified pre-trading warmup remains included, while observations
before a known listing or candles closing beyond the evaluation end are removed before strategy,
benchmark and portfolio evaluation. For example, a 1h run ending at 12:30 may use the 11:00–12:00
candle, but never the 12:00–13:00 candle.

## Universe

`--universe all` (default) trades every symbol with candles in the window. `--universe usdt-perp-crypto`
trades only symbols whose `symbols` row says `contract_type = PERPETUAL`, `quote_asset = USDT`,
`underlying_type = COIN`; it drops delivery contracts, USDC pairs, and equity/commodity/index perpetuals
(Binance labels those `TRADIFI_PERPETUAL`, with underlying types such as `EQUITY`, `COMMODITY`, `INDEX`).
Rules:

- They use only facts known in advance, never performance and never "still listed today". Delisted symbols
  keep their row and stay eligible, so the filter adds no survivorship bias.
- A symbol with no `symbols` row cannot be classified and is excluded; the report counts these.
- Paper trading reuses the same rule (`PAPER_UNIVERSE`, default `usdt-perp-crypto`, resolved with
  `backtest/universe.py::universe_members` when the service starts), so a backtest describes the market that
  paper trades. New listings join paper trading at the next restart.

To see what the table actually contains before relying on the filter:

```sql
select contract_type, quote_asset, underlying_type, count(*) from symbols group by 1,2,3 order by 4 desc;
```

(Nov 23 2026: 655 `PERPETUAL`/`USDT`/`COIN` symbols are eligible; about 250 `TRADIFI_PERPETUAL` equity, commodity and
FX contracts, 41 USDC-margined, and a few delivery contracts are not.)

## Baseline results (re-recorded Nov 24 2026 on the corrected engine)

EMA 12/26 crossover, ATR(14) stop 2x and target 3x, expiry 48 bars, `--universe usdt-perp-crypto`, default costs
(taker 0.05%, maker 0.02%, slippage 0.05%), 3x leverage, 1% risk per trade, max 10 positions. Funding is almost
entirely assumed (0.01% per 8 h; see limit 1).

**15 liquid symbols** (BTC, ETH, BNB, SOL, XRP, DOGE, ADA, AVAX, LINK, DOT, LTC, TRX, ATOM, NEAR, SUI; chosen for
liquidity, all listed today, so a mild survivorship bias). Window 2025-11-15 to 2026-11-14 (364 days).
Buy-and-hold over the same window, for context: equal-weight -37.8%, BTC -27.8%.

| Run | Return | Trades | Win rate | Profit factor | Max drawdown | Sharpe | Fees |
|---|---|---|---|---|---|---|---|
| 4h, default costs | -30.9% | 740 | 41.1% | 0.90 | 55.2% | -0.39 | 1,301 |
| 1h, default costs | -96.9% | 2,503 | 39.1% | 0.68 | 97.0% | -3.92 | 2,204 |
| 4h, zero costs | -1.4% | 740 | 41.2% | 1.00 | 48.7% | 0.25 | 0 |

**Whole universe** (519 symbols with candles in the window), 4h, default costs. Window 2025-11-15 to 2026-11-22
(372 days; the run of Nov 22 2026): **-0.9%**, 1,269 trades, win rate 43.4%, profit factor 1.00, max drawdown 34.1%,
Sharpe 0.26, fees 1,653. Longs +1,496 (578 trades) and shorts -1,585 (691 trades). Targets were hit on 40.3% of the
trades that ended at a stop or target (454 of 1,127), against about 40% for chance with these distances.

What it says:

- **No gross edge.** With zero costs the 15-symbol 4h run is flat (-1.4%, profit factor 1.00, average R +0.018), and the
  win rate (41.2%) is at the 40% break-even of a 2 ATR stop against a 3 ATR target. Stops average -0.999 R and targets
  +1.502 R with costs off, which also confirms the sizing and fill arithmetic.
- **Costs decide the outcome on the liquid symbols.** Fees and slippage move 4h from -1.4% to -30.9%, about 0.05 R per
  trade, and cost more on 1h because stops are tighter in percentage terms (-96.9%). A signal must earn more than this
  per trade before it is worth anything.
- **The whole universe loses far less at the same costs (-0.9%)** because volatile altcoins have wider stops in
  percent, so the same fees and slippage are a smaller share of each unit of risk. That is a cost effect, not skill:
  profit factor is still 1.00 and the hit rate is at chance.
- **This is a floor, not a target.** A model that merely beats this baseline has not shown an edge: the ship gate also
  requires a positive result after costs with a confidence interval (`docs/MODELING.md`).
- **Do not tune on this year.** Longs lost and shorts won even at zero cost (-3,929 and +3,789 on 15 symbols). That
  describes one year in one regime (the benchmarks fell 28% to 38%); choosing short-only from it would be fitting to
  the past.

Reproduce:

```bash
SYMS=BTCUSDT,ETHUSDT,BNBUSDT,SOLUSDT,XRPUSDT,DOGEUSDT,ADAUSDT,AVAXUSDT,LINKUSDT,DOTUSDT,LTCUSDT,TRXUSDT,ATOMUSDT,NEARUSDT,SUIUSDT
python tools/run_backtest.py --liquidation-source trade --timeframe 4h --start 2025-11-15 --end 2026-11-14 --universe usdt-perp-crypto --symbols $SYMS
python tools/run_backtest.py --liquidation-source trade --timeframe 1h --start 2025-11-15 --end 2026-11-14 --universe usdt-perp-crypto --symbols $SYMS
python tools/run_backtest.py --liquidation-source trade --timeframe 4h --start 2025-11-15 --end 2026-11-14 --universe usdt-perp-crypto --symbols $SYMS \
  --taker-fee 0 --maker-fee 0 --slippage 0
python tools/run_backtest.py --liquidation-source trade --timeframe 4h --start 2025-11-15 --universe usdt-perp-crypto
```

### History of the numbers (why earlier figures were wrong)

| Date | Run | 4h result | Max concurrent positions |
|---|---|---|---|
| Nov 14 | 15 symbols, original engine | -36.0% (1h -96.6%, zero costs -7.3%) | not measured |
| Nov 22 | whole universe, original engine | **+505.7%** | 64 |
| Nov 22 | whole universe, after fix 1 | +135.8% | 18 |
| Nov 23 | whole universe, after fix 2 | **-0.9%** | 10 |
| Nov 24 | 15 symbols, corrected engine | -30.9% (1h -96.9%, zero costs -1.4%) | n/a |

The +506% was not real. A single crash bar (2026-01-19 00:00 UTC) opened 54 positions with a cap of 10, mostly shorts
that hit their target within the bar, and that one day produced about a fifth of the year's profit. Two leaks of the
cap caused it:

1. A position that stopped out or hit its target inside its own entry bar was closed before the next entry of the same
   bar was made, which freed its slot. Fixed by opening all of a bar's entries first.
2. Positions carried into a bar that exit during it freed their slots for entries made at that bar's open, although they
   were still open then. Fixed by holding their slot and margin for the bar.

The paper trader had a third form of the same flaw: orders waiting out the latency window were not counted, so a burst
of signals from one candle close all saw an empty book. `RiskEngine.assess` now counts pending entries
(`PaperExchange.pending_entry_count`). Regression tests: `tests/test_position_cap.py` and two end-to-end tests in
`tests/test_paper_service.py`.

The 15-symbol numbers moved only a little between Nov 14 and Nov 24 (-36.0% to -30.9%, zero cost -7.3% to -1.4%): with
only 15 symbols a crowded bar is rare, and the other change since Nov 14 is the target-gap fill noted above.

### Sanity checks for any new result

Cheap checks that would have caught the leaks:

```python
# max concurrent positions must not exceed --max-positions
import csv
ev = []
for r in csv.DictReader(open("trades.csv")):
    ev += [(int(r["entry_time_ms"]), 1), (int(r["exit_time_ms"]), -1)]
ev.sort(key=lambda e: (e[0], e[1]))
cur = mx = 0
for _, d in ev:
    cur += d
    mx = max(mx, cur)
print("max concurrent positions:", mx)
```

- With costs off, stops should average about -1 R and targets about +1.5 R (2 ATR stop, 3 ATR target).
- A result far from the +-5% range on a year of a no-edge strategy deserves a hunt for the cause before it deserves a
  celebration; look at the best day or bar first.
- Profit concentrated in one bar or one day is a red flag.

## Known limits (read before trusting a number)

1. **Funding history must be qualified separately.** Strict funding uses exact settlement evidence and excludes
   unsupported windows. An exact rate can still use an estimated settlement price when the settlement mark is absent.
   The historical 15-symbol 4h and whole-universe results used the older mixture of collected snapshots and assumed
   rates. Keep those baselines labelled and use strict funding for an eligible research run.
2. **Liquidation fill evidence.** Mark-triggered closes use trade-price execution proxies. The report preserves raw
   proxy PnL and shows separate price, fee and joint sensitivities on the same trades. Positive raw proxy price or
   net liquidation PnL blocks the run from qualifying a research candidate. A historical trade replay remains a
   labelled comparison and retains its original sizing chronology.
3. **Bar resolution.** An OHLC bar leaves intrabar order and exact execution time unknown. The deterministic rules
   explicitly identify competing exits and retain timing uncertainty in the report.
4. **Fees are flat** (no VIP tiers, no BNB discount). Maintenance margin is a flat 0.5%, not Binance's tiers.
5. **No market impact.** Slippage is a fixed fraction; fine for liquid symbols, optimistic for thin ones at size.
6. **Sharpe** needs at least 30 days of equity history; below that the report says so instead of printing a number.
7. Gaps in stored candles are counted and warned about. The engine does not invent bars.
8. **Correlated positions.** Ten simultaneous altcoin positions behave much like one large bet on the market's direction.
   Per-group exposure limits belong to Phase 5.
9. **Backtest versus paper.** The paper trader fills about a minute after a bar closes (it is driven by mark-price events
   and a 300 ms latency), not at the next bar's open, and approximates funding from the funding polls.

## Reading the result

Compare against doing nothing before celebrating: a positive return on a short window of one market regime
proves little. The baseline's job is to be a *floor*; its number on the full-year backfill is the figure
Phase 7 models must beat after costs.
