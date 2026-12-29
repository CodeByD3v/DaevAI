# 10 — Master Task Board & Execution Sequence

Single consolidated execution plan ordering every `TASK-*` ID from [01](./01_COMPUTE_AND_STORAGE_REALITY.md)–[09](./09_DOCUMENTATION_RECONCILIATION_AND_CLEANUP.md) and [11](./11_EXTERNAL_REFERENCES_AND_MIMIR_BENCHMARK.md) into **Waves 0–5**, respecting dependencies, risk reduction, and hardware capacity. For consolidated architecture diagrams and decision rationale, see [12_SYSTEM_DESIGN_AND_ADR_LOG.md](./12_SYSTEM_DESIGN_AND_ADR_LOG.md) and [13_ML_AND_AI_ARCHITECTURE.md](./13_ML_AND_AI_ARCHITECTURE.md).

---

## 1. Critical Path Flowchart

```mermaid
flowchart LR
    INF01["INF-01..05, INF-16, INF-17, CMP-01 (Wave 0: Stability & Prod Truth)"] --> BIN["BIN-01..05 (Wave 1: Binance Mechanics)"]
    INF01 --> CMP03["CMP-03: Local Parquet + DuckDB/Polars (Wave 2)"]
    BIN --> PPR["PPR-01..06 + RSK-01 (Wave 1: Accounting & Paper Truth)"]
    CMP03 --> BKT08["BKT-08 + ML-02: Vectorized Screen & Features (Wave 2)"]
    PPR --> STA01["STA-01: Power/MDE + Freeze doc 12 (Wave 3)"]
    BKT08 --> STA01
    STA01 --> ML03["STA-02..05 + ML-03..04: E00-E04 (Wave 3)"]
    ML03 --> RSK["RSK-02..06 + ML-05: Phase 5 Risk & E05 (Wave 4)"]
    RSK --> E07["ML-07: Optional GPU E07 (Post-Cutoff Only)"]
    RSK --> LIVE["Phase 6 Testnet -> Small Live Gate"]
```

---

## 2. Wave-by-Wave Task Board

### Wave 0 — Production Stability & Critical Bugfixes *(Target: 1–3 days + 48 h soak)*
| Task | Title | Sev | Machine | Effort | Depends On |
| --- | --- | --- | --- | --- | --- |
| `TASK-CMP-01` | Measure actual 396 GB DB table breakdown & disk runway | `P0-Crit` | `AWS` | S | — |
| `TASK-INF-16` | Diagnose & fix `M01` collector RAM growth (~13 MB/h) | `P0-Crit` | `AWS`+`LOCAL-CPU` | M | — |
| `TASK-INF-17` | Complete `F05` backup verification, off-host restore & ARM64 qual | `P0-Crit` | `AWS`+scratch | M | `CMP-01` |
| `TASK-INF-01` | Fix `backfill_history.py:548` `timeframe=None` + OHLC + delisted flag | `P0-Crit` | `LOCAL-CPU` | S | — |
| `TASK-INF-02` | Fix CRLF endings in `deploy/` + `setup_ec2.sh` password safety | `P0-Crit` | `LOCAL-CPU` | S | — |
| `TASK-INF-03` | Fix `WebSocketManager` `group_id` reuse collision | `P0-Crit` | `LOCAL-CPU` | S–M | — |
| `TASK-INF-04` | Fix `CircuitBreaker` `HALF_OPEN` permanent wedge | `P0-Crit` | `LOCAL-CPU` | S | — |
| `TASK-INF-05` | Move `StorageService.flush()` off WS loop + serialize + poison-row bisect | `P0-Crit` | `LOCAL-CPU` | M | — |
| `TASK-INF-06` | Fix `WebSocketManager.health()` degraded-group blind spot | `P1-High` | `LOCAL-CPU` | S | — |
| `TASK-INF-07` | Fix `audit_gaps.py` `COMPLETE` filter, overlap, network & `--symbols` | `P1-High` | `LOCAL-CPU` | S | — |
| `TASK-INF-08` | Raise kline recovery page cap `500 → 1000` (2× weight efficiency) | `P1-High` | `LOCAL-CPU` | S | — |
| `TASK-INF-09` | Tolerate small clock skew on `!markPrice@arr` + REST validation | `P1-High` | `LOCAL-CPU` | S | — |
| `TASK-INF-10` | Validate live WS OHLCV + clamp global `_expiry_heap` future timestamps | `P1-High` | `LOCAL-CPU` | M | — |
| `TASK-INF-11` | Harden `BinanceRestClient` (`Retry-After`, locked weight sync, API header) | `P1-High` | `LOCAL-CPU` | S | — |
| `TASK-INF-12` | Fix `MarketService` handoff race, OI `NULL`/timestamp, gap check, sessions | `P1-High` | `LOCAL-CPU` | S–M | — |
| `TASK-INF-13` | Fix `RunLog` scoping, intra-batch funding dedup, `stream_gap_stats` | `P1-High` | `LOCAL-CPU` | M | — |
| `TASK-INF-14` | Config validators, `quote_plus(user)`, Scheduler/DB health, `try/finally` | `P1-High` | `LOCAL-CPU` | S–M | — |
| `TASK-INF-15` | Fix `web/` `encodeURIComponent`, timeout/zod, decimal coercion | `P1-High` | `LOCAL-CPU` | S | Uncommitted `web/` lands |
| `TASK-CMP-02` | Add missing DB indexes + `mark_prices`/`open_interest` retention plan | `P1-High` | `LOCAL-CPU`→`AWS` | M | `CMP-01` |

**Wave 0 Exit Criteria:** `M01` RSS flat ≥ 48 h, backup restore verified, zero P0 bugs open, `deploy/` clean LF, `pytest` green on PG 16.

---

### Wave 1 — Financial, Exchange & Paper-Trading Truth *(Target: 1.5–2 weeks)*
| Task | Title | Sev | Machine | Effort | Depends On |
| --- | --- | --- | --- | --- | --- |
| `TASK-RSK-01` | Fix `portfolio/ledger.py` partial-close liquidation loss cap bug | `P1-High` | `LOCAL-CPU` | S | — |
| `TASK-BKT-01` | Validate `BacktestConfig` fees/slippage/mmr in trade mode too | `P1-High` | `LOCAL-CPU` | S | — |
| `TASK-BKT-02` | Upgrade `metrics.py` (`ddof=1`, gap-safe calendar, Sortino/Calmar/PSR/DSR) | `P1-High` | `LOCAL-CPU` | S–M | — |
| `TASK-BKT-03` | Fix trade-mode gap-open funding fallback (`bar.close → bar.open`) | `P2-Med` | `LOCAL-CPU` | S | — |
| `TASK-BIN-01` | Raise default `liquidation_fee` (`0.005 → 0.0125+`) & persist per-symbol | `P1-High` | `LOCAL-CPU` | S | — |
| `TASK-BIN-02` | Verify live `lastFundingRate` semantics across real settlements | `P1-High` | `LOCAL-CPU` | S | — |
| `TASK-BIN-03` | Snapshot `/fapi/v1/fundingInfo` & `/fapi/v1/leverageBracket` point-in-time | `P2-Med` | `LOCAL-CPU`→`AWS` | M | — |
| `TASK-BIN-04` | Bankrupt liquidation surplus forfeiture + ±15 s settlement flag | `P2-Med` | `LOCAL-CPU` | S | `BIN-01` |
| `TASK-BIN-05` | Full-universe `F06` funding backfill (active + delisted, separate IP) | `P1-High` | `LOCAL-CPU` | M | `INF-13`, `BIN-02` |
| `TASK-PPR-01` | Reserve pending-entry margin in `PaperExchange._validate_entry()` | `P1-High` | `LOCAL-CPU` | S | — |
| `TASK-PPR-03` | `P2-A` Option A atomic DB transaction + advisory writer lease (`F01`) | `P1-High` | `LOCAL-CPU` | L | — |
| `TASK-PPR-02` | Authoritative `/fapi/v1/fundingRate` reconciliation + bounded `_funding_done` (`F02`/`F14`) | `P1-High` | `LOCAL-CPU` | M | `BIN-02`, `PPR-03` |
| `TASK-PPR-04` | Account/run isolation + fix `main.py` missing `warmup_loader`/config (`F03`) | `P1-High` | `LOCAL-CPU` | M | `PPR-03` |
| `TASK-PPR-05` | Keyset pagination, starvation fix & invalid-intent persistence (`F08`/`F09`) | `P2-Med` | `LOCAL-CPU` | S–M | `PPR-03` |
| `TASK-PPR-06` | Paper gap liquidation fill, durable pending orders, parity harness (`F10`/`F11`) | `P2-Med` | `LOCAL-CPU` | M | `PPR-03`, `BKT-06` |
| `TASK-BKT-05` | Tiered `(MMR, cum)`, dynamic funding-adjusted `liq_price`, isolated equity | `P1-High` | `LOCAL-CPU` | M | `BIN-01`, `BIN-03`, `BIN-04` |
| `TASK-BKT-06` | Optional `tick_size`/`lot_size` rounding + CLI strategy registry | `P2-Med` | `LOCAL-CPU` | S–M | — |
| `TASK-REF-01` | Total-loss-budget sizing (fees + slippage pre-quantity) | `P1-High` | `LOCAL-CPU` | S | `RSK-01` |

**Wave 1 Exit Criteria:** Backtest & paper match Binance clearance fees (1.25%+), pass partial-close liquidation test, pass atomic crash-injection test, pass parity harness, and publish corrected full-universe `F06` mark-mode v3 baseline.

---

### Wave 2 — Compute Unlock & `P1-C` Freeze *(Target: 1–1.5 weeks)*
| Task | Title | Sev | Machine | Effort | Depends On |
| --- | --- | --- | --- | --- | --- |
| `TASK-CMP-06` | Split `requirements-research.txt` (`polars`, `duckdb`, `pyarrow`, `scipy`, `statsmodels`, `lightgbm`) | `P3-Low` | `LOCAL-CPU` | S | — |
| `TASK-CMP-03` | Build local ZSTD Parquet + DuckDB/Polars export layer (+ snapshot manifest) | `P1-High` | `LOCAL-CPU` | M | `INF-01`, `CMP-01` |
| `TASK-CMP-04` | Stream/columnar `backtest` to lift `2M` mark-row cap (< 2 GB RSS for 1 yr 1h) | `P2-Med` | `LOCAL-CPU` | M | `CMP-03` |
| `TASK-ML-01` | **Freeze `P1-C`**; fix only 3 trivial `features/` bugs (due-key cap, schedule check, ADX reset) | `P2-Med` | `LOCAL-CPU` | S | — |
| `TASK-ML-02` | Build vectorized Polars/NumPy feature pipeline with exact `P1-C` parity tests | `P1-High` | `LOCAL-CPU` | M | `CMP-03` |
| `TASK-BKT-04` | Pluggable volatility- & liquidity-scaled slippage + `1×..10×` stress | `P1-High` | `LOCAL-CPU` | M | — |
| `TASK-BKT-08` | Fast vectorized screening engine over Parquet (< 1 s for 519×1 yr 4h) | `P1-High` | `LOCAL-CPU` | L | `CMP-03`, `BKT-04` |
| `TASK-BKT-07` | Coverage-relaxation survivorship sensitivity + `BACKTESTING.md` reconciliation | `P2-Med` | `LOCAL-CPU` | S | `BIN-05` |
| `TASK-BKT-09` | 120-bar warmup recommendation + explicit `DELISTED` exit reason | `P2-Med` | `LOCAL-CPU` | S | `BIN-05` |
| `TASK-REF-03` | 1m stop-vs-target ambiguity verifier + duplicate-session truncation | `P2-Med` | `LOCAL-CPU` | S–M | `CMP-03` |
| `TASK-ML-06` | Official Binance announcements watcher (`ROADMAP.md` Gap 10) | `P2-Med` | `AWS`/`LOCAL-CPU` | S–M | — |

**Wave 2 Exit Criteria:** Entire 519-symbol × 1 yr `4h`+`1h` dataset lives locally in compressed Parquet (< 5 GB); feature build < 3 s; screening backtest < 1 s; zero more `R03-*` churn on `P1-C`.

---

### Wave 3 — Statistical Preregistration & Lean Alpha (`E00`–`E04`) *(Target: 2 weeks)*
| Task | Title | Sev | Machine | Effort | Depends On |
| --- | --- | --- | --- | --- | --- |
| `TASK-STA-01` | Power/MDE simulation across `15m`/`1h`/`4h` + **freeze `doc 12`** | `P1-High` | `LOCAL-CPU` | M | `CMP-03`, `BIN-05` |
| `TASK-STA-04` | Hard-enforce `development_end_ms` holdout guard + `signed_risk` fix | `P1-High` | `LOCAL-CPU` | S | `CMP-03`, `STA-01` |
| `TASK-STA-02` | Build `analytics/validation.py` (Purged K-Fold, CPCV, SPA/RC, Politis–White bootstrap, `N_eff`, placebo) | `P1-High` | `LOCAL-CPU` | M | `CMP-03`, `CMP-06` |
| `TASK-REF-09` | Vectorize PR #27 `research/robustness.py` `infer()` RNG loop + mirror-dedup/2-way SEs | `P1-High` | `LOCAL-CPU` | S | `STA-02` |
| `TASK-REF-06` | Add RAS/PBO/FDR, HAC-SE IC, no-trade-level-Sharpe guard & perp-funding parity vectors | `P1-High` | `LOCAL-CPU` | M | `STA-02` |
| `TASK-REF-05` | Append-only DuckDB trade/skipped-setup journal & feature-key parity test | `P2-Med` | `LOCAL-CPU` | S–M | `CMP-03`, `ML-02` |
| `TASK-STA-03` | Lean vol/risk/tail estimators (EWMA, HAR-RV, Ledoit–Wolf, ES, ADF/KPSS/Hill) | `P2-Med` | `LOCAL-CPU` | M | `STA-02` |
| `TASK-STA-05` | Run `E00`–`E02` baselines (EMA, single-factor, Donchian, regime trend, CS mom) | `P2-Med` | `LOCAL-CPU` | M | `BKT-08`, `STA-01`, `STA-02` |
| `TASK-ML-03` | Multi-outcome barrier labeler (`TP`/`SL`/`timeout`/`liq`) + sample uniqueness weights | `P1-High` | `LOCAL-CPU` | M | `ML-02`, `BKT-04`, `STA-04` |
| `TASK-ML-04` | `E03` Logistic & `E04` Ridge baselines (Platt calibration, safe JSON/ONNX manifest) | `P1-High` | `LOCAL-CPU` | M | `ML-03`, `STA-02` |

**Wave 3 Exit Criteria:** `doc 12` frozen before touching `Dec 2026+`; placebo FPR ≤ 5%, MDE positive control ≥ 80%; full `E00`–`E04` evidence logged with matched `1×–10×` cost-stressed CIs.

---

### Wave 4 — Phase 5 Risk Engine, Conditional `E05`–`E06` & Optional GPU `E07` *(Target: 2–3 weeks)*
| Task | Title | Sev | Machine | Effort | Depends On |
| --- | --- | --- | --- | --- | --- |
| `TASK-RSK-02` | Reserve pending margin/notional/stop-risk + unify risk config units | `P1-High` | `LOCAL-CPU` | S–M | `PPR-01` |
| `TASK-RSK-03` | Persisted daily-loss / max-DD circuit breaker & cooldown lockout | `P1-High` | `LOCAL-CPU` | M | `PPR-03`, `RSK-02` |
| `TASK-RSK-04` | Gross/net notional, aggregate stop-risk, BTC-beta / correlation-cluster caps | `P1-High` | `LOCAL-CPU` | M | `RSK-02`, `STA-03` |
| `TASK-RSK-05` | Real per-symbol `exchangeInfo` & leverage-bracket filter enforcement | `P2-Med` | `LOCAL-CPU` | M | `BIN-01`, `BIN-03`, `INF-18` |
| `TASK-RSK-06` | Independent degraded-state kill switch + Phase 6 security checklist | `P1-High` | `LOCAL-CPU`+`AWS` | M | `PPR-03`, `RSK-03` |
| `TASK-REF-02` | Hash-chained non-backfilling shadow journal & hard-coded `live_admitted=False` | `P1-High` | `LOCAL-CPU` | M | `PPR-03`, `RSK-06` |
| `TASK-REF-04` | Paper counterparty-quote/spread-blowout/missed-fill guards & one-way risk halving | `P2-Med` | `LOCAL-CPU` | M | `PPR-07`, `RSK-03` |
| `TASK-REF-07` | Supply-chain & indirect prompt-injection opsec policy (`trusted=True` / no untrusted bots) | `P2-Med` | `DOCS`+`LOCAL-CPU` | S | `RSK-06` |
| `TASK-ML-05` | Conditional `E05` LightGBM (+ competing-risks / `E06` ranker) | `P2-Med` | `LOCAL-CPU` | M–L | `ML-04` (if justified) |
| `TASK-CMP-05` | Right-size AWS collector host (`t4g.small` vs `t4g.medium`) | `P2-Med` | `AWS` | S | `INF-16`, `INF-17` |
| `TASK-PPR-07` | Optional lightweight sampled `bookTicker` BBO logging (top 20–30 syms) | `P3-Low` | `AWS` | S–M | `INF-16` |
| `TASK-ML-07` | Optional post-cutoff GPU `E07` (`Kronos-mini/small/base`, `Chronos-Bolt-small`, `FinBERT`) | `P3-Low` | `LOCAL-GPU` | L | `ML-05`, post-cutoff data |
| `TASK-RSK-07` | Optional trailing stops & vol-target sizing (within `doc 12` trial budget) | `P3-Low` | `LOCAL-CPU` | S–M | `BKT-08`, `RSK-04` |

---

### Wave 5 — Remaining Hygiene & Documentation Reconciliation *(Parallelizable anytime)*
| Task | Title | Sev | Machine | Effort |
| --- | --- | --- | --- | --- |
| `TASK-INF-18` | Harden `market/symbols.py` & `UNSUBSCRIBE` delist blast radius | `P2-Med` | `LOCAL-CPU` | S–M |
| `TASK-INF-19` | Fix `backtest_report.py`, `check_database.py`, `monitor_run.py`, `daevai-status.sh` | `P2-Med` | `LOCAL-CPU` | S |
| `TASK-INF-20` | `core/events.py` structlog, `partitions.py` schema, manual test move, timeframe SSOT | `P3-Low` | `LOCAL-CPU` | S |
| `TASK-CMP-07` | Explain extra mark-mode SQL queries & benchmark jitter | `P3-Low` | `LOCAL-CPU` | S |
| `TASK-DOC-01` | Reconcile `BACKTESTING.md` & `PAPER_TRADING.md` (warmup 27/28, fill domain, universe) | `P2-Med` | `DOCS` | S |
| `TASK-DOC-02` | Update `RUNBOOK.md`, `ROADMAP.md` & `API_KEYS.md` (2,400/min, weights, live repair) | `P2-Med` | `DOCS` | S–M |
| `TASK-DOC-03` | Regenerate `DATABASE.mmd` (15 tables) & update `ARCHITECTURE.md` | `P2-Med` | `DOCS` | S |
| `TASK-DOC-04` | Reconcile `MEMORY.md`, `DESIGN.md` & `docs/engineering/01–13` status headers | `P3-Low` | `DOCS` | S–M |
| `TASK-DOC-05` | Clean up `FRONTEND.md` & `DESKTOP.md` (scrub hardcoded EC2 IP, `VITE_MOCK`, F3–F7) | `P2-Med` | `DOCS` | S |
| `TASK-REF-08` | Deferred `ccxt`, `NautilusTrader` & `FinRL-X` build-vs-adopt memo (post-Wave-3) | `P3-Low` | `DOCS` | S |

---

## 3. Explicit "Do NOT Build Yet" List *(Protect Focus & Compute)*

1. **Do NOT run backtests, ML, or unthrottled SQL audits on the 2 GB `t4g.small` server.**
2. **Do NOT spend more review cycles perfecting `P1-C` synthetic attestation edge cases (`R03-G+`).**
3. **Do NOT deploy Feast, MLflow, Kafka, Redis, TimescaleDB, or microservices** — Parquet + DuckDB + JSON manifests + single Postgres suffice at current scale.
4. **Do NOT collect full L2 order-book depth across all symbols** (storage/RAM explosion; start with 10–60 s sampled `bookTicker` on top 20–30 symbols after `M01`).
5. **Do NOT run `DCC-GARCH` or 134,421-pair cointegration across all 519 symbols.**
6. **Do NOT attempt full fine-tuning of `Kronos-large` (499.2M), multi-GPU `TabFM`, hosted paid LLMs/Grok, or live RL** — either exceeds your RTX 4060 8 GB VRAM, violates the free/local constraint, or leaks pretraining cutoffs.
7. **Do NOT scrape social media / X / Reddit sentiment** before core price/derivatives models prove net cost-stressed edge (start with official Binance announcements only).
8. **Do NOT enable live execution** until Wave 0, Wave 1, `TASK-RSK-01..06`, and an independent degraded kill-switch drill all pass.
