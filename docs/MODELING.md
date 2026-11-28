# Modeling Plan (Phase 7 and what it needs from earlier phases)

Written Nov 2 2026 after reviewing two outside write-ups: an analysis of the open-source **Mimir**
repository's AI/ML stack and a description of the **order-block.com** screener. Neither is verified against its
source; they are used for ideas and cautions, not as evidence. Product-level model choices stay in
`DESIGN.md` §4; this file is the working plan. Roadmap items are in `ROADMAP.md` (Phase 7 and "Known gaps").

## 1. Scope decisions (Nov 2 2026)

| Question | Decision | Consequence |
|---|---|---|
| Horizon | **All horizons**, from minutes to days. Crypto trades 24/7, so there is no session structure. | Keep 1m data for every symbol. Each model states the horizon it was trained for; labels and costs are per horizon. |
| Universe | **All active symbols** (~800), no hand-picked list. | Scanning and training cover everything. Tradability is decided by a **liquidity-based cost model computed from data** (volume, trade count, spread proxy), not by a fixed list. Thin symbols with realistic slippage simply fail the profit test; they are not hidden. Delisted symbols stay in the training data (no survivorship bias). |
| Direction | **Long and short.** | Funding paid or received is part of every label and every backtest. |

Covering everything is a data and compute choice. It does not mean every symbol is tradable: a backtest that ignores
slippage on illiquid symbols will report profits that do not exist.

## 2. Pipeline

```
stored data -> features (point-in-time) -> labels -> model -> validation -> ship gate
            -> registry + shadow mode -> paper trading -> (later) live, behind risk gates
```

Models are advisory. Risk limits and the kill switch (Phases 5 and 6) run before any model output and cannot be
overridden by one.

## 3. Data inventory and caveats

| Data | Feature families | Caveat |
|---|---|---|
| Candles (1m/5m/15m/1h/4h; about a year after backfill) | trend, momentum, volatility, volume spikes, candle shape | The only long history. Higher-timeframe bars around a restart can be partial (ROADMAP gap 2). |
| Taker-buy volume in candles (columns added Nov 12 2026, ROADMAP gap 1) | buy-minus-sell pressure, Kyle's lambda, flow imbalance | NULL means unknown (rows stored before the change); fill with `backfill_history.py --overwrite --start`. Sell volume = volume - taker-buy. |
| Funding rates | crowding, carry cost | Also a real cost in every backtest. |
| Open interest | new money in or out | Sampled about every 16 minutes per symbol, so coarse. |
| Mark prices and mark klines | mark-versus-last gap, liquidation distance | Tick detail cannot be re-fetched; minute history can. |
| Liquidations | forced buying and selling pressure | Lower bound (1 per symbol per second), only from the day collection began, with gaps in `stream_gaps`. |
| Trades | signed-volume order flow, large-trade detection | Retention window only. |
| `symbols` | listing age, status changes, contract type | Needed to avoid survivorship bias. |
| Not collected | order-book depth, long/short ratios, basis, news | Dropped or deferred by decision; see ROADMAP gaps 6 and 10 and section 5 below. |

Features from trades, liquidations and open interest need weeks to months of continuous collection before they
are usable for training. Candle-only features can be trained on the historical year only after P0-A quality rehabilitation and continuity/coverage checks; legacy UNKNOWN data is not verified. The already inspected Nov 2025–Nov 2026 interval is development data, not the prospective holdout.

## 4. Features

Computed once in the Feature Service, identical for backtest, paper and live. Indicators are formulas on stored
candles; they are never downloaded.

- **Trend / momentum / volatility:** RSI, ATR and ATR%, ADX, EMA distances (20/50/200) and alignment, rate of
  change over several windows, Bollinger width, realized volatility over short and long windows, volatility of
  volatility, volume ratio, VWAP distance, candle body, wick and close-location ratios.
- **Relative strength:** return versus **BTC** (and ETH) over several windows, plus a sector or category group
  where known. Cross-sectional ranks across all symbols at each timestamp.
- **Strength score (from the screener write-up):** the move since a reference open divided by the symbol's typical
  daily move (about 50 days), zeroed when the move is two-way (the screener requires the one-sided distance to be
  more than 2x the other side). For crypto the reference is the UTC day open or a rolling 24 hours.
- **Derivatives:** funding level and change, open-interest change, mark-versus-last gap, liquidation pressure
  (per side, per window), distance to estimated liquidation clusters.
- **Order flow:** signed-volume imbalance from trades and from taker-buy volume; Kyle's lambda (price move per
  unit of net buying) estimated per symbol over rolling windows; **cross-impact**: lagged BTC and ETH flow and
  returns as features for other symbols.
- **Structure candidates (smart money concepts):** order blocks, fair value gaps, break of structure, liquidity
  sweeps, premium or discount position. They are rule-based detectors, tested as candidate features. No claim of
  edge is accepted without a backtest (the screener write-up shows none). An open-source implementation exists
  (`smartmoneyconcepts`); check its licence and upkeep before depending on it.
- **Context:** listing age, status, time of day and day of week (24/7 markets still have daily cycles).

A feature that cannot be computed point-in-time from stored data does not go into a model.

## 5. Order-book data: undecided, with a cheap option

True multi-level order-flow imbalance needs the depth stream, which was dropped because raw volume is large. The
option to evaluate later is **aggregate on arrival**: for a subset of symbols, keep per-minute imbalance, spread
and depth summaries instead of raw updates, which is small to store. Do this only if the signed-volume features
(section 4) show order flow matters at our horizons. The strongest published order-book signals act over
milliseconds to seconds, where latency decides the outcome and we are not competitive.

## 6. Labels

Following the best idea in the Mimir write-up: **P(target reached before stop)**, per horizon, per side.

- Replay each candidate trade through an honest fill model: fees, slippage from the liquidity cost model, funding.
- Label 1 = target first; label 0 = stop first **or timeout**. Keep the realised return separately so expectancy
  (average profit per trade) can be evaluated, not only accuracy.
- Entry, stop, target and expiry follow the Phase 4 signal rule (all four are mandatory).
- Only information available at the signal time is used; candles still forming are never used.

Direction models use the same replay, so labels never disagree with the backtester.

## 7. Models: evidence-driven research tiers

The [research pre-registration protocol](engineering/12_RESEARCH_PREREGISTRATION_PROTOCOL.md) governs experiment authorization, trial budgets, stopping and holdout access. No demonstrated edge exists yet; the model list is a capability catalogue, not a build commitment.

1. **Mandatory infrastructure:** corrected replay (mark liquidation, settled funding, realistic costs), causal features, labels, experiment registry and walk-forward validation.
2. **Initial research:** E00 corrected EMA control; E01 single-factor tests; E02 transparent Donchian/trend/momentum hypotheses; E03 logistic barrier classifier; E04 ridge net-return regression. Begin with minimal candle features; calibrate probabilities on disjoint chronological data. Offline ML need not wait for deterministic profitability.
3. **Conditional challengers:** E05 one boosted family (LightGBM or XGBoost), E06 cross-sectional allocation and capital-time ranking. Require a predeclared unresolved research question and credible development evidence from a simpler reference, with a separate incremental trial budget. No mandatory implementation of both libraries or all targets.
4. **Optional research:** E07 statistical context (EWMA/causal rules first; GARCH, HAR, HMM, Kalman, survival models only for specific residual deficiencies), foundation forecasts (Kronos, Chronos-Bolt, TimesFM, TabFM, TabPFN), local external intelligence, sequence models and RL. Each needs incremental benefit, data/compute/license checks and approval. No model is assumed useful; no unrestricted live exploration.

### 7.1 Capital-time opportunity research (2026-11-27)

The X posts describing a Hyperliquid self-ranking desk ([user-supplied post](https://x.com/x_insider4/status/2125878284705525818)) and a Polymarket Quant Tree Turnover desk (user-supplied description, account pspspsps5) are historical sources of an allocation hypothesis, not a proven strategy or a reason to prioritize implementation. Reported wallet profits, model authorship, trade attribution and claimed tree counts are not independently established. The binary-contract payoff formula is not interchangeable with perpetual-futures PnL. Do not copy the bot, leverage, 132 trees, learning rate, trading cadence or advertised returns.

- Predict side-specific barrier outcomes, net return, downside and expected holding time using logistic/ridge and empirical baselines before boosted challengers; calibrate on disjoint chronological data. Retain TP/SL/timeout/liquidation outcomes separately; unresolved/ambiguous labels are not fabricated wins or losses.
- Primary selection and evaluation use net economic performance under matched risk and capital. Capital-time efficiency is a secondary diagnostic and conditional allocation challenger; compare only preregistered variants against a simpler reference. A model-driven entry with non-positive or unavailable expected net edge abstains. The canonical score, cost accounting, bounded candidate cohorts, capital recycling and decision trace are specified in [08 §6](engineering/08_AI_ML_INTELLIGENCE_ARCHITECTURE.md#6-scanner-ranking-and-orchestration).
- Only if an approved residual problem warrants a filtering experiment, compare raw scores, EMA/EWMA and causal Kalman estimates; never use future-aware smoothing. Recalibrate transformed probabilities. Research OI reset and reference-distance features using recorded timestamps and coverage; BBO/depth and cross-venue wallet features remain conditional.
- First research horizon is 4h; existing 1h EMA paper control remains unchanged. Shorter horizons need execution evidence, not advertised holding times.
- Free/local only: scikit-learn, NumPy, SciPy, statsmodels, LightGBM/XGBoost are candidates; verify licenses and hardware. No paid LLM/model inference, paid data, news or social API. Train offline; no production service dependency or model deployment until approved. See 07–10 and the active work packages in 11.

## 8. Validation rules

The protocol in engineering/12 is binding: freeze primary endpoint, trial cap, statistical family, adjustment, selection rule and prospective evaluation before access. Record failed and abandoned trials. A failed or insufficient result does not authorize an automatic escalation to a more complex model. Power / minimum detectable effect, placebo controls and loader-enforced holdout access are required before any confirmatory run (engineering/12 §5A).

- Chronological splits only (train, calibration, test). Random splits are not allowed.
- **Purge and embargo** around split boundaries so outcome windows of nearby samples cannot leak.
- At least three walk-forward folds; report results per fold, not only the average.
- Metrics: AUC and Brier score for probabilities; expectancy, profit factor, drawdown and trade count after costs.
- **Cost stress:** results must stay positive with fees and slippage raised (for example 1.5x).
- Report results by regime, by horizon and by liquidity bucket, so a profit made only on thin symbols is visible.
- **Ship gate:** a new model is eligible for the approved serving registry only if it beats (a) the take-every-trade baseline and
  (b) the Phase 3 baseline strategy and (c) no-trade on the same period, with a positive cost-stressed confidence interval. A model
  that fails the gate is rejected even if its accuracy looks good. (Mimir's own latest retrain was refused this
  way, per its write-up.)

## 9. Model governance (rules from the Mimir review)

- A **feature manifest** is the single contract between training and serving; a model refuses vectors that do not
  match it.
- **No zero-filling** of missing features. Incomplete input means "no prediction".
- **Abstain, never fabricate:** if a model cannot run, its output is null. Fallbacks are labelled as fallbacks.
- Model files carry a validation record and an integrity hash (SHA-256); the loader refuses anything unverified.
- **Honest status:** a health report lists each model as loaded, inactive or fallback, and which ones actually
  contribute to decisions. A dashboard must not show "AI mode on" because a rule engine is running.
- **Shadow mode:** new models score beside the live one and are promoted only after the gate and a paper-trading
  period.
- Deterministic parts (indicators, setup detectors, regime rules, risk gates) are not called "AI" in reports.
- **Point-in-time storage** for anything that changes (symbol status, and news or sentiment if ever added).

## 10. What we deliberately avoid

- Hand-weighted composite scores (for example a fixed 50/30/15/5 point blend). Weights are learned and validated,
  or the score is not used.
- Model layers with no trained artifact, or trained on a tiny sample (Mimir's reinforcement agent is described as
  trained for 20,000 steps on 5 stocks with no costs in its reward).
- Keyword-adjusted sentiment on top of a classifier (ad hoc, not validated).
- Reporting accuracy without costs, or on a random split.

## 11. Prerequisites and order of work

1. Taker-buy columns are built (ROADMAP gap 1). Candle history is usable for research only after P0-A quality rehabilitation (`COMPLETE` candles with
   continuity and coverage checks; legacy `UNKNOWN` rows are unverified). Settled funding history (P0-C) is needed before any funding-sensitive result.
2. Keep the collector running (cloud setup in `RUNBOOK.md`); live-only features need weeks of history.
3. Phase 3 backtester with the label replay and the baseline strategy.
4. Backfill repair option and `tools/audit_gaps.py` (ROADMAP gaps 2 and 3), so training data is trustworthy.
5. Phase 4 and 5 (signals, paper trading, risk limits).
6. Offline research follows section 7 and engineering/12 once applicable corrected data/label gates pass. Integration requires the separate financial durability, risk, parity, resource and promotion gates. Conditional/optional models may remain unbuilt.

## 12. Open questions

- Initial 4h research and 1h paper control are distinct; which shorter horizons justify additional data and execution research?
- Pooled model across all symbols or one per liquidity group? (Start pooled with symbol and liquidity features,
  compare against groups.)
- Whether order-book aggregates (section 5) are worth collecting, once order-flow features can be tested.
- Whether an exchange announcements watcher (ROADMAP gap 10) is needed for the first models.
