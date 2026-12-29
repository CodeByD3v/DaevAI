# 09 — Documentation Reconciliation & Cleanup Ledger (`TASK-DOC-*`)

Every cross-document contradiction, stale status table, and outdated parameter discovered across `docs/` and `docs/engineering/` during the 2026-12-27 audit.

---

## 1. Master Contradiction & Drift Ledger

| # | Contradiction / Stale Claim | Conflicting Locations | Ground Truth (`[S]` / `[E]`) | Task |
| --- | --- | --- | --- | --- |
| 1 | Paper fill price: **Last** vs **Mark** | `DESIGN.md §9` L261 ("fills on Last") vs `PAPER_TRADING.md` L60,74 ("fills on Mark") | Code fills on Mark (`paper/exchange.py`); decide canonical parity rule (`TASK-PPR-06`) | `TASK-DOC-01` |
| 2 | Paper fill timing: **~300 ms / next mark** vs **~1 min** | `PAPER_TRADING.md` L18,60 vs `BACKTESTING.md` L328–329 | Next mark update (`~3 s` WS cadence) ≥ `submit + 300 ms`, longer only if delayed | `TASK-DOC-01` |
| 3 | EMA warmup: **27** vs **28** bars | `BACKTESTING.md` L160, `PAPER_TRADING.md` L86 (`27`) vs `RUNBOOK.md` L482 (`28`) | `EmaCrossStrategy.warmup_bars == 27`; `tools/run_backtest.py:258` adds `+1` = **`28`**! | `TASK-DOC-01` |
| 4 | Binance REST limit: **1,200/min** vs **2,400/min** + missing `>1000` weight | `ROADMAP.md` L279 (`1,200/min`) vs `RUNBOOK.md` L424 (`2,400/min`); `PAPER_TRADING.md` L84 omits `>1000→10` | Live Binance (`[E]`): **`2,400/min`** (`ORDERS: 1,200/min`); weights `1/2/5/10` up to `1500` | `TASK-DOC-02` |
| 5 | `DATABASE.mmd` & `ARCHITECTURE.md §7` severely stale | `DATABASE.mmd` (10 tables, monthly vs daily `trades`, stale `stream_gaps` PK, zero-defaults) vs `MEMORY.md` L85 (**15 tables**) | **15 tables** (`signals`, `signal_outcomes`, `paper_state`, `funding_settlements`, `funding_settlement_issues`); `trades` is **daily**; `candles` has quality/provenance cols; "no zero-filling" | `TASK-DOC-03` |
| 6 | Zero-defaults in DB schema vs governance | `DATABASE.mmd` (`quote_volume`, `trade_count`, `index_price`, `open_interest_value` default `0`) vs `MODELING.md §9` ("No zero-filling") | Use `NULL` for unavailable measurements (`TASK-INF-12`) | `TASK-DOC-03` |
| 7 | `funding_settlements` unique key conflict | `03` L47 `(symbol, settlement_ms, source)` vs `04` L128 `(symbol, settlement_ms)` | Code PK is **`(symbol, settlement_ms, source)`** + separate `funding_settlement_issues` | `TASK-DOC-04` |
| 8 | `API_KEYS.md` Demo-only vs mainnet read-only | `API_KEYS.md` L22 ("Demo Trading for all Phases 1–6") vs `ROADMAP.md` L130 (`BINANCE_TESTNET=false`) | Read-only mainnet market collection active; Demo/Testnet required for execution testing | `TASK-DOC-02` |
| 9 | Runtime kline gap repair: active vs "no live repair" | `MEMORY.md` L275–281 (V3 worker active) vs `RUNBOOK.md` L781–783 ("no live repair") | Runtime kline repair worker exists (`P0-A`, 60 s cooldown, 4 passes, 48 h horizon) | `TASK-DOC-02` |
| 10 | `RUNBOOK.md` outdated sections | Title "Phase 1", zip extract steps, `C:\Users\LEGION\...`, AWS "Pending", omits `backtest/paper/risk/portfolio/execution`, omits UTF-8 DB note, `months_ahead=2` on daily `trades` | Prod has run `d20e82d` since Dec 11 (`[O]`); UTF-8 required; `trades` is daily | `TASK-DOC-02` |
| 11 | `DESIGN.md §9` calls working packages "stubs" | `DESIGN.md` L284–286 (`risk/`, `execution/`, `backtest/` "still stubs") | `backtest/` and `risk/` MVP built; only `analytics/`, `models/`, `dashboard/` are empty stubs | `TASK-DOC-04` |
| 12 | `ARCHITECTURE.md` internal drift | §2 omits `core/resilience.py`; §2.3 defers DLQ vs §8 lists DLQ; §5.1 lists `orderbook.py`; §7 says 7 tables | Reconcile to current codebase & dropped order-book decision | `TASK-DOC-03` |
| 13 | `FRONTEND.md` & `DESKTOP.md` drift | `VITE_MOCK` default (`true` vs `false`), phase map F3–F7 clashes, left nav vs bottom dock, `3× sample_interval` mark staleness breaks at `0` or `60`, hardcoded public EC2 IP (`FRONTEND.md` L582, L586) | Scrub/redact public IP from repo docs; unify F0–F7, `VITE_MOCK`, bottom dock, fixed staleness bound | `TASK-DOC-05` |
| 14 | Stale baseline numbers & status tables in `01`–`07`, `13`, `MEMORY.md`, `ROADMAP.md` | `01`/`06` show only Nov 14 (`-36%/-96.6%/-7.3%`); `13` L94 says `F15 Open` vs L274 `CLOSED`; `MEMORY.md` §3 stops at Dec 6 & L240 says `features/` empty; `13` mixes schema v2/v3; `11`/`05`/`06` mix `P0–P5` vs `P1–P3` priority labels | Canonical post-PR #25 snapshot + Nov 24 corrected reruns + link to `F06` mark-mode rerun | `TASK-DOC-04` |
| 15 | `BACKTESTING.md` omissions & dates | Omits starting equity `10,000`, omits `--end` & `--assumed-funding 0` in repro commands, Nov 22 vs Nov 23 date on fix 2, unexplained zero-cost paradox | Fix commands, dates, and link `TASK-BKT-07` reconciliation | `TASK-DOC-01` |
| 16 | `PAPER_SYMBOLS` vs `PAPER_UNIVERSE` & risk units | `PAPER_TRADING.md` implies empty `PAPER_SYMBOLS` = all symbols (actually filtered by `PAPER_UNIVERSE=usdt-perp-crypto`); `0.01` fraction vs `1.0` pct | Clarify universe intersection & unify unit convention (`TASK-RSK-02`) | `TASK-DOC-01` |
| 17 | `t4g.small` co-location contradiction | `07` L76, `10` L77, `11` L253 imply bounded research can share AWS vs `11` L85 & `M01` (`682 MB RSS`, `362 MB swap`) | **Hard rule: zero research/ML jobs on `t4g.small`** | `TASK-DOC-04` |
| 18 | News/sentiment free API ambiguity | `API_KEYS.md` lists free CryptoPanic/Reddit/RSS vs `MODELING.md §7.1` ("No ... news or social API") | Clarify: official Binance announcements first; social/news deferred to optional `E07` | `TASK-DOC-04` |
| 19 | `account_id` vs `portfolio_id` & SQL timeouts | `03`/`04` (`account_id`) vs `06` (`portfolio_id`); `01` (`5s`) vs `03` (`10s`) vs `P1-A` (`30s`) | Standardize on `account_id` and document timeout per workload class | `TASK-DOC-04` |
| 20 | `P1A_ACCEPTANCE.md:163` stray `+` & stale `05`/`06` prompts | Stray diff `+` in markdown table; `05` L124 says "Read all five documents"; `06` omits `07`–`13` from ref list; `13` L68 notes P0-C 716 count quirk | Minor cleanup pass | `TASK-DOC-04` |
| 21 | `P1C_CAUSAL_FEATURE_ENGINEERING_ACCEPTANCE.md:3` stale PR #25 status | Says *"Draft PR #25 contains the implementation and R01–R05 follow-up. P1-C remains open pending final independent review."* on `8032473` | **Already fixed on `origin/main` `36cc63f` (PR #26)** to *"P1-C / W09 is merged and locally verified."* — drop once PR #28 rebases onto `origin/main` | `TASK-DOC-04` |

*(Also clean up local untracked artifacts note: `daevai.tgz`, `daevai.log`, `web/*.log` are gitignored — periodically prune locally.)*

---

## 2. Task Breakdown (`TASK-DOC-*`)

### `TASK-DOC-01` — Reconcile `BACKTESTING.md` & `PAPER_TRADING.md`
- **Severity:** `P2-Med` | **Machine:** `DOCS` | **Effort:** `S` (2 h)
- **Fixes:** Items #1, #2, #3, #15, #16 above (add 10,000 start equity, `--end`/`--assumed-funding 0` flags, 27 vs 28 warmup explanation, mark-fill parity note, `PAPER_UNIVERSE` intersection, risk-unit note).

### `TASK-DOC-02` — Update `RUNBOOK.md`, `ROADMAP.md` & `API_KEYS.md`
- **Severity:** `P2-Med` | **Machine:** `DOCS` | **Effort:** `S–M` (0.5 d)
- **Fixes:** Items #4, #8, #9, #10 above (2,400/min limit, `>1000→10` kline weight, runtime kline repair, UTF-8 DB creation, `trades` daily partition arg, current package list, Demo vs mainnet read-only clarification, remove outdated `LEGION`/zip instructions).

### `TASK-DOC-03` — Regenerate `DATABASE.mmd` & Update `ARCHITECTURE.md`
- **Severity:** `P2-Med` | **Machine:** `DOCS` | **Effort:** `S` (0.5 d)
- **Fixes:** Items #5, #6, #12 above (reflect all **15 tables**, daily `trades`, P0-A `stream_gaps` PK + `candles` cols, `funding_settlements` + `issues`, `core/resilience.py`, drop `orderbook.py` / DLQ contradiction).

### `TASK-DOC-04` — Reconcile `MEMORY.md`, `DESIGN.md` & `docs/engineering/01–13` Status Headers
- **Severity:** `P3-Low` | **Machine:** `DOCS` | **Effort:** `S–M` (0.5 d)
- **Fixes:** Items #7, #11, #14, #17, #18, #19, #20 above (add concise "Current Status Banner" on superseded `01`–`07`, fix `F15` table row, update `MEMORY.md` PR #12–#25 & `features/` status, scrub conflicting AWS-research advice, clarify free announcements vs social APIs, standardize `account_id`, fix stray `+` in `P1A_ACCEPTANCE.md:163`).

### `TASK-DOC-05` — Clean Up `FRONTEND.md` & `DESKTOP.md` (+ Scrub Hardcoded Public IP)
- **Severity:** `P2-Med` *(security hygiene for public IP!)* | **Machine:** `DOCS` | **Effort:** `S` (2 h)
- **Fixes:** Item #13 above (replace hardcoded public EC2 IP in `FRONTEND.md` L582/L586 with `<EC2_HOST>`, unify `VITE_MOCK` default, fix F3–F7 phase table & broken §1.4 ref, remove stale left-nav text, fix mark staleness default when `sample_interval` is `0` or `60`).
