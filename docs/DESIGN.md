# DaevAI — Design

## 1. Product Vision

> DaevAI is an AI-powered quantitative trading research platform that continuously
> analyzes the entire Binance Futures market, identifies high-probability trading
> opportunities using machine learning and quantitative analysis, validates them
> through a robust risk engine, and executes trades autonomously.

It's called a **research platform**, not a bot, deliberately. The architecture
supports experimentation, backtesting, paper trading, and — only once those are
trusted — live trading. The AI is one interchangeable module in a durable system, not
the center of it.

DaevAI thinks like a portfolio process, not a single-asset predictor:

```
There are 400+ futures pairs
        ↓
Which ones deserve attention right now?
        ↓
Which have unusual activity?
        ↓
Which fit the current strategy set?
        ↓
Which trades have acceptable risk?
        ↓
Which have the highest expected value?
        ↓
Execute
```

It's looking for *opportunity*, not for a specific coin.

## 2. Design Principles

1. **Infrastructure before intelligence.** Data pipeline, storage, backtesting, and
   risk engine are built and proven before any model is trained. A model trained
   without a validated data/execution foundation is not trustworthy, no matter how
   good its backtest looks.
2. **Single responsibility per service.** The Market Service only fetches data. It
   never touches strategy, risk, or the database beyond writing what it observed.
3. **Event-driven communication.** Nothing calls another module's method directly.
   Everything is a published event with subscribers. See `ARCHITECTURE.md` §6.
4. **AI never talks to Binance.** Enforced architecturally: the AI Service has no API
   keys and no execution capability. It receives features, returns predictions.
5. **Every decision is reproducible.** Not `"Bought BTC"` — the full context:

```json
{
  "symbol": "BTCUSDT",
  "time": "2026-07-12T09:14:00Z",
  "features": {
    "trend_score": 0.82,
    "funding_rate": 0.0012,
    "volatility": 0.65,
    "open_interest_change": 0.12
  },
  "prediction": {
    "direction": "LONG",
    "confidence": 0.87
  },
  "risk": {
    "position_size": "2%",
    "stop_loss": "...",
    "take_profit": "..."
  },
  "result": {
    "pnl": "+1.8%"
  }
}
```

This record is what makes retraining, debugging, and post-mortem analysis possible.
It's also literally the training set for every model in the Learning phase.

6. **Free/open data and local models only.** No paid market data vendors, paid news/sentiment APIs or paid model inference.
   See §5 and `API_KEYS.md`.

## 3. Market Intelligence Layer

Rather than handing the AI 400+ raw symbols, a scanner continuously scores every
symbol and produces a ranked shortlist. This is what lets compute (and model
attention) go to the candidates that actually matter.

Example metrics per symbol: trend score, momentum score, volume anomaly, volatility
score, liquidity score, funding rate, open interest change, order book imbalance, and
(later) a sentiment score.

```
1. SOLUSDT   Score: 94
2. ETHUSDT   Score: 91
3. SUIUSDT   Score: 89
4. BTCUSDT   Score: 84
```

The scores above are illustrative, not calibrated probabilities or a prescribed composite. The AI Service evaluates a reproducible shortlist each cycle; compare simultaneous candidates with a bounded decision window, validated economic scores and independent risk reservations. See MODELING.md §7.1 and engineering/08 §6.

## 4. AI / ML Strategy

AI is intentionally boxed into a small, swappable service (see
`ARCHITECTURE.md` §5.4). Within that box, there are five distinct modeling problems —
not one big model:

| Brain              | Problem                                   | Likely approach                                      |
|---------------------|--------------------------------------------|-------------------------------------------------------|
| Regime detection    | What kind of market is this right now?    | HMM / clustering, or a small XGBoost classifier       |
| Opportunity ranking | Which symbols deserve attention?          | Gradient boosting (XGBoost/LightGBM) on tabular features |
| Direction prediction| P(price moves favorably in horizon H)     | Gradient boosting first; LSTM/small Transformer later if data supports it |
| Risk/volatility     | Expected volatility/drawdown for sizing   | GARCH-family or a boosting model on volatility features |
| Learning/meta       | Which models/strategies are working now?  | Performance tracking + ensemble re-weighting; RL only considered much later |

**Working plan (added 2026-11-02):** the concrete Phase 7 plan, with scope decisions (all horizons, all active
symbols, long and short), features, labels, validation rules, the ship gate and model-governance rules, is in
[`MODELING.md`](MODELING.md). This section stays the high-level strategy.

Build order follows MODELING.md and engineering/11: verified data and labels → transparent factors and logistic/ridge baselines → causal statistical context and boosted challengers → calibrated barrier/net-return/duration estimates → validated ranking and risk-constrained allocation → shadow and paper approval. Capital-time efficiency is a ranking challenger, not a fixed hand-weighted score. See engineering/08 §6 for the canonical allocation contract. Model predictions remain advisory; free/local models only.

**Note on deep learning vs. gradient boosting:** for tabular/engineered features —
which is most of what this system produces — boosted trees (XGBoost/LightGBM) tend to
outperform deep learning and are far easier to debug and explain. Sequence models
(LSTM/Transformer) are reserved for cases where raw sequence structure genuinely
matters and there's enough data to justify them.

**Sentiment/LLM inputs**, if added, are treated as *one more feature* in the feature
vector — never a standalone decision-maker. An LLM should not be in the direct
probabilistic trading-decision path.

**Foundation-model candidates to benchmark, not commit to (added 2026-07-20,
updated 2026-07-26):**
Three releases are worth including in the Phase 7 model bake-off alongside the
XGBoost/LightGBM baselines above, rather than assumed as replacements for them:

- **Kronos** (github.com/shiyu-coder/Kronos, AAAI 2026, MIT license) as the
  **highest-priority candidate for *Direction prediction***, ranked above TimesFM
  below. Unlike TimesFM, Kronos is pretrained specifically on K-line (candlestick)
  sequences — 12B+ candles across 45 exchanges — rather than a general-purpose time
  series corpus, and its tokenizer/architecture is built around OHLCV specifically.
  It also lists volatility forecasting as a first-class downstream task, making it a
  candidate for *Risk/volatility sizing* too — one model potentially covering two
  brains. `KronosPredictor` takes a DataFrame of `['open','high','low','close']` +
  timestamps, close to this project's own `Candle` domain model.
  Unlike TimesFM/TabFM below, Kronos ships a complete **fine-tuning pipeline** (not
  zero-shot only) — once Phase 2 (Historical Data Store) provides real accumulated
  Binance futures history, the released pretrained weights (family from 4.1M to
  499.2M params, via Hugging Face under NeoQuasar) could be fine-tuned on this
  project's own data rather than relying on zero-shot general-financial performance.
  Two caveats specific to Kronos: (1) the 45-exchange training corpus and the
  officially-documented fine-tuning example both lean equities (Qlib + Chinese
  A-share market) — how well crypto futures specifically is represented in
  pretraining is unverified, an empirical question for this project's own data, not
  an assumption; (2) the provided fine-tuning scripts (`finetune/train_tokenizer.py`,
  `finetune/train_predictor.py`) are launched via `torchrun --nproc_per_node=NUM_GPUS`
  — multi-GPU is the assumed baseline for fine-tuning, not an optimization, which cuts
  against this project's current deferral of GPU infrastructure (see §7). Zero-shot
  inference alone is comparatively lighter and worth trying first, independent of
  whether fine-tuning is pursued.
- **TimesFM** (time-series foundation model) as an additional, lower-priority
  candidate for *Direction prediction*. TimesFM 2.5 produces continuous quantile
  forecasts rather than point estimates, which maps directly onto the probabilistic
  output (`P(price moves favorably in horizon H)`) this brain already needs to hand
  the Risk Service — a closer fit to the required output shape than a plain
  point-forecast model would be.
- **TabFM** (tabular foundation model, released 2026-06-30) as an additional
  candidate for *Regime detection* and *Opportunity ranking*, both of which are
  already tabular classification/regression problems on engineered features — exactly
  TabFM's target shape. Claims zero-shot performance competitive with tuned XGBoost on
  general benchmarks (TabArena).

None of the three should be trusted on the strength of published general-purpose
benchmarks alone:
- TimesFM's pretraining corpus is general time series (web traffic, economics,
  weather-style data), not financial data specifically — crypto futures' fat tails,
  regime shifts, and reflexive dynamics aren't obviously represented in that corpus.
  Zero-shot performance on this project's actual series is an open empirical
  question.
- TabFM is trained entirely on **synthetic** tabular data (structural causal models),
  not real-world tables, as a deliberate choice on Google's part (real industrial
  tabular data is scarce/proprietary at foundation-model scale) — whether that
  generalizes to this project's specific engineered features (funding rate, OI
  change, order book imbalance, ...) is untested. It's also new enough (three weeks
  old as of this note) that an independent researcher already found a real bug
  (multi-GPU inference silently forcing incompatible data sharding) — treat as
  actively still settling, not proven.
- Kronos's caveats are noted inline above (equities-leaning training/example data,
  GPU-dependent fine-tuning).

Consistent with this project's "infra before intelligence" philosophy: zero-shot
inference for all three is cheap to *try* once Phase 7 has real feature/label data to
bake off against, but the XGBoost/LightGBM baselines remain the default assumption
until a benchmark says otherwise. Kronos's fine-tuning path is the one exception worth
flagging separately — it's a genuinely heavier undertaking (real training data volume,
GPU compute, real wall-clock time with no benchmark published by the authors to
estimate against) that depends on Phase 2 existing first, not something to schedule
yet. The AI Service's boundary (features in, prediction out, no Binance access — see
`ARCHITECTURE.md` §5.4) means swapping any of these in later is a contained change,
not a redesign, so there's no cost to deferring the actual decision.

## 5. Free/Open Data Constraint

Per project constraint: **Binance API keys only, plus other open-source/free-tier
APIs — no paid data providers.** This shapes the design:

- **Market data**: Binance REST + WebSocket (free, no tier limits beyond Binance's own
  rate limits) is the primary and sufficient source for price, volume, funding rate,
  open interest, and order book data. No paid market-data vendor is needed for phases 1–6.
- **Sentiment/news** (optional, later phase): only free-tier or open sources —
  e.g. public RSS feeds, free-tier crypto news APIs, free-tier Reddit API, and public
  Fear & Greed Index style endpoints. If a source's free tier is too limited to be
  useful, it's deferred rather than paid for. See `API_KEYS.md`.
- **Backtesting data**: built from Binance historical klines/data pulled and stored
  ourselves (Binance provides historical data for free), not a paid historical
  data vendor.

This constraint pushes AI value toward well-engineered features from free data rather
than exotic paid alternative-data sources — which is consistent with the "infra first"
philosophy anyway.

## 6. Roadmap

See [`ROADMAP.md`](ROADMAP.md) for the phase-by-phase build order and exit criteria
for each phase.

## 7. Non-Goals (for now)

- Multi-exchange support (Binance only, until the platform is proven).
- Market making / arbitrage strategies (different latency and infra requirements).
- Reinforcement learning in the live trading path (considered only after the Learning
  Service exists and there's a large, trusted trade history).
- Paid data vendors of any kind.
- Kubernetes/Kafka/microservices (see `ARCHITECTURE.md` §10).

## 8. Risk & Safety Notes

- Always start on **Binance Futures Testnet**, then paper trade against real market
  data, then move to live with small size.
- The Risk Service's limits (max risk per trade, max daily loss, max concurrent
  positions) are non-negotiable gates — no signal reaches Execution without passing
  through Risk, regardless of model confidence.
- A global kill switch exists outside the normal event flow specifically so it still
  works if something else is degraded (see `ARCHITECTURE.md` §8).

## 9. Last Price vs. Mark Price

Binance Futures exposes two different "prices" for a contract, and conflating them is a
real safety bug, not a cosmetic one:

- **Last Price** — the price of the most recent trade. Moves with every print, so a
  thin-book wick or flash crash moves it instantly.
- **Mark Price** — Binance's fair-value estimate, derived from the Index Price (spot
  across several exchanges) plus a funding-basis term. It is deliberately resistant to
  single-venue manipulation and wicks. **Margin ratio, unrealized PnL and liquidation on
  Binance Futures are driven by Mark Price, not Last Price.**

A system that evaluates risk on Last Price can declare a position "in danger" (and fire
defensive routines) during a wick Binance itself ignores — or fail to see danger that
Mark Price already reflects.

### What each module must use

| Module | Price | Why |
|---|---|---|
| Portfolio (Phase 5) | **Mark** | Margin ratio, free margin, unrealized PnL |
| Risk (Phase 5) | **Mark** | Distance to liquidation; liquidation is mark-triggered |
| Execution (Phase 6) | **Both** | Fills happen at traded/market price; stop triggers should use Binance's mark-price working type to avoid wick stop-outs |
| Feature Service (Phase 7) | **Both** | Basis (`Last − Mark`) and `Mark − Index` are candidate signals for crowded positioning |
| Backtest / Paper (Phases 3–4) | **Both** | Simulate fills on Last; check margin calls and liquidations on Mark |

### What is collected (Phase 2)

- `mark_prices` — live snapshots of mark/index/estimated-settle price. Two sources into
  one event type (`MarkPriceUpdateEvent`): the 60s `premiumIndex` REST poll (the same call
  that yields funding rate; previously `markPrice`/`indexPrice` were fetched and
  discarded) and the all-symbols `!markPrice@arr` WebSocket stream (~3s cadence; one
  stream for every symbol rather than ~400 per-symbol `@markPrice` streams, to stay
  inside the per-connection stream budget).
- `mark_price_klines` — historical Mark Price OHLC via
  `python tools/backfill_history.py --data-type mark_price`. Unlike funding rate and open
  interest, Binance serves this retroactively, so backtests are not limited to "since
  we started recording".

### Deliberately deferred (decide when the phase is built)

Not implemented now, recorded so the decision isn't lost: an `Order.trigger_type`
(mark vs. contract price) field, splitting `Position.unrealized_pnl` into mark-based and
last-based variants, and the margin/liquidation logic in `risk/`. `risk/engine.py`,
`execution/` and `backtest/` are still stubs; shaping those fields before their real
consumers exist would be guesswork. What *could not* wait was the data: Mark Price
history cannot be recovered for a period in which it was never stored.

### Verified: mark-price stream route

The `!markPrice@arr` stream connects on the routed `/market` path (same as
`aggTrade`/`kline`); confirmed on a real testnet run (`mark_price_stream.connected`, rows
landing in `mark_prices`). `tools/smoke_test_binance.py` still probes `/public` as a
fallback and prints an ACTION line if only that route works. The REST poll and the
backfill do not depend on the stream.