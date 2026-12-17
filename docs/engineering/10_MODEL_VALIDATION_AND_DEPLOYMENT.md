# DaevAI — Model Validation, Governance and Deployment

Date: 2026-11-26 | Proposed extension to W10/W12/W13/W15 and existing Phase 8. Source: repository `docs/MODELING.md` §§6–12, 01–09. No model trained, AWS accessed or deployment performed for this specification.

## 1. Binding research policy

Preserve the existing model plan: chronological splits only, purge and embargo, ≥3 walk-forward folds, evaluation by regime/horizon/liquidity, cost stress (example 1.5x fees/slippage), and ship only if beating both take-every-trade and Phase 3 baseline on matched periods with a positive cost-stressed confidence interval. Prior inspected historical periods are not untouched holdouts. Do not weaken this gate to accommodate a model that looks impressive on accuracy alone. Proposed PF >1.2 and Sharpe >1 in 02 are supplemental screens, not guaranteed thresholds or replacements. Define drawdown and sample requirements before testing. Financial safety and profitability are separate; reject a model even when engineering succeeds. No actual real-capital deployment is authorized.

**Experiment governance:** [12_RESEARCH_PREREGISTRATION_PROTOCOL.md](12_RESEARCH_PREREGISTRATION_PROTOCOL.md) is the canonical approval, trial budget, multiplicity, stopping and prospective-access policy. Register one primary endpoint and a finite confirmatory family, choose dependence-aware inference and adjustment in advance, freeze candidate/threshold and holdout access rules, and archive every attempt. Exploratory scores do not constitute confirmatory evidence. Conditional challengers need separate approval; capital-time is not a primary objective.

## 2. Training pipeline and dataset controls

1. Freeze immutable input snapshot, point-in-time universe (including delisted history where available), execution/label assumptions, horizon, feature manifest and code revision. Report gaps/quality, coverage by asset and feature family. Raw live-only and candle-only datasets have different availability windows.
2. Define chronological fold train/calibration/validation boundaries and untouched final/prospective period; purge any label whose outcome interval overlaps a boundary and apply appropriate embargo. Fit transforms only on train; tune only inside nested training/calibration scheme. Warm-up bars may precede window but no future values. Cross-sectional splits must preserve time groups. Avoid overlapping returns counted twice; define fold position handling.
3. Generate labels from corrected shared simulation; store decision time, entry/exit fill, expiry, label availability, raw outcome, net return, costs, ambiguity, source (actual paper vs hypothetical). Train only on labels available by training cutoff. Use equal assumptions for controls. Missing required features lead to no prediction, not zero-fill. Report class imbalance, coverage and effective sample size.
4. Register hypothesis and search space before evaluation. Record all trials and rejected runs, random seeds, algorithm/library versions, resource usage and trial-selection history. Compare simple baselines and add one model/feature family at a time. Fit probability calibrators on disjoint chronological data; never on final holdout.
5. Freeze candidate and decision threshold before final test. If failed, register rejection; a revised candidate needs new holdout/prospective evidence. No repeated peeking or tuning. If a pretrained model's training cutoff is unclear, use data collected after artifact availability or otherwise establish non-overlap; do not assume zero-shot means no contamination.

## 3. Evaluation matrix

| Output | Statistical metrics | Economic / operational metrics |
|---|---|---|
| Direction / TP-first / meta-label | Brier score, log loss, reliability curves, ROC-AUC and PR-AUC, threshold coverage | Net expectancy, cost-stressed return, reject/accept coverage and regret; compare take-every-trade |
| Expected return | MAE, calibration by prediction bins, rank correlation | Gross/net PnL, turnover, top-k performance, capacity |
| Ranking | Groupwise rank IC, NDCG where relevance defined | Long/short risk-matched net returns, concentration, turnover, slot utilization, missed opportunities and net PnL per margin-hour |
| Holding duration / capital-time | Duration error, survival calibration and censoring coverage, reserve-to-release error | Actual versus expected capital-time, capital utilization, unfilled/cancelled order costs |
| Volatility | QLIKE, realized-variance error | Sizing stability, risk and drawdown behavior |
| Quantiles/tail risk | Pinball loss, coverage, VaR/ES tests | Limit breach, stress losses, liquidation exposure |
| Regime | Stability, posterior uncertainty, state transition diagnostics | Matched downstream strategy benefit, false switching |
| Price/foundation forecast | MAE, quantile loss, interval coverage / CRPS where supported | Incremental value vs baseline, inference cost and latency |
| Anomaly | Precision/recall on labeled incidents, detection lag, false alarms | Correct protective actions and missed failures |
| External events | Entity/event accuracy, evidence verification, latency | Incremental net edge or independently verified risk utility |

Report aligned net portfolio returns, annualization basis, gross PnL, fees, funding, slippage without double counting, max drawdown, PF, Sharpe, trade count, exposure, concentration, MFE/MAE, skipped/rejected signals and data coverage. Apply 07 bootstrap, multiple testing diagnostics and sensitivity. Include uncertainty intervals and failed trials, not only best run. Distinguish forecast calibration from trading success. Evaluate uncertainty and costs at matching horizons; do not average incomparable probabilities. No automatic promotion based on single metric.

### Capital-turnover ablations and acceptance (2026-11-27)

For the relevant approved stage only (not a mandatory sweep), pre-register matched experiments: unchanged EMA/arrival-order and no-trade/take-all controls; deterministic single-factor; logistic probability rank; boosted calibrated probability; net-return rank; capital-time rank; raw/EMA/EWMA/Kalman comparison; risk-constrained allocation. Use the same point-in-time candidates, horizons, decision deadlines, costs, capital, leverage and risk budgets across variants. Test P1-C/D coverage, label availability, prefix invariance, groupwise chronological splits (no same decision cohort split across train/test), censoring, calibration and prospective holdout from Dec 2026 onward. The inspected historical year is development data. Use portfolio-level replay, not independent trade sums, to measure scarce capital and opportunity costs. Report total net PnL divided by total committed capital-time, capital utilization, drawdown, exposure, turnover, fees/funding, ranking stability and net results across liquidity/regime slices. Compare no-trade and existing controls under 1.5x cost stress and dependence-aware confidence intervals. Capital-time ranking must demonstrate positive incremental net portfolio performance versus the simpler ranking reference with uncertainty and cost stress; reject if it only improves turnover or violates predeclared risk limits.

Test deterministic tie-breaks, delayed/absent candidate, expired prediction, non-positive EV, invalid duration/denominator, same-symbol competing intents, pending capital reservation, correlated exposure, partial fill/cancel, no eligible opportunity, replay/paper parity and unchanged protective exits. Shadow decisions do not create real fills; use separate counterfactual labels. Freeze model/calibrator/feature/cohort/cost/risk policies in manifests and report every experiment, including failures. Free/local models only, no paid inference or market-data dependency; benchmark resource requirements before serving. No model promotion or AWS action is authorized.

## 4. Artifact manifest and registry

Use minimal versioned files/PostgreSQL metadata first; evaluate MLflow only if helpful. Separate immutable experiment artifact tracking from approved serving registry, consistent with MODELING.md ship gate. Proposed manifest:

```yaml
model_id: example-not-a-real-artifact
artifact_sha256: null
algorithm: logistic_regression
status: research_candidate
code_commit: null
training_snapshot_id: null
feature_manifest_hash: null
target_version: null
horizon_ms: null
universe_version: null
train_end_ms: null
calibration_end_ms: null
holdout_start_ms: null
cost_model_version: null
risk_policy_version: null
validation_report_id: null
baseline_report_ids: []
pretraining_cutoff: null
runtime_requirements: {}
owner_approval: null
```

Required actual manifests include dependency lock, serializer format, artifact source/license, fit/validation periods, input units/order/types, approved thresholds, expected inference latency/memory, expiry/freshness and rollback pointer. SHA-256 integrity plus trusted provenance and approval, not hash alone. Avoid loading untrusted pickle/joblib or arbitrary model code; use safer formats when possible, signed/allowlisted artifacts and restricted service accounts. Reject mismatched schema, unverified artifacts, missing approval, invalid output or unsupported versions. Retain previous approved model and reproducible training data references; never silently overwrite.

## 5. Promotion lifecycle

`research -> validated candidate -> shadow -> isolated paper -> eligible for owner approval -> approved serving -> suspended/retired`. Failed candidates stay in research artifact history; they are not serving registry entries. Validated research may still fail forward paper. New model shadows alongside incumbent without influencing orders; log same candidate universe, timestamp, features, predictions, abstentions and latency. After historical gate, allow isolated paper benchmark with comparable risk/cost. Require sufficient effective observations and predefined duration/sample targets, not arbitrary days; document coverage, drift, backtest/paper parity, account reconciliation and resource behavior. Compare incumbent/challenger with matched data and conditions. Real-money use is a separate explicit owner decision after Phase 5/6 controls and authorized execution readiness. No automatic live promotion or policy changes. Rollback must stop new exposure from failed candidate but preserve safe existing position management and authoritative exchange reconciliation.

## 6. Runtime and AWS design

Protect collector and PostgreSQL first. Measure instance resources and query budgets before choosing workers. Training and heavy backtests run as separate bounded processes/jobs, using read-only snapshots; consider separate compute only when measured contention warrants it. Inference tiers: cheap features/eligibility for all active assets; statistical models at scheduled candle close; classical ML for candidates; foundation models only on shortlist; external LLM on verified event/scheduled budget. No every-tick heavy inference. Cache by feature snapshot/model/horizon, enforce deadlines and stale expiration; bounded queues, explicit backpressure, no silent dropped financial events. Resource thresholds are set after profiling, not invented here. Track latency p50/p95/p99, memory, CPU, I/O, DB query time, queue age, missed deadlines, API spend, model uptime and collector health. Training must pause/throttle if collector or critical risk path is threatened. Use idempotent deployment steps, scoped credentials and read-only reporting APIs; do not expose secrets or permit LLM tools to execute orders.

## 7. Monitoring and controlled retraining (Phase 8)

Monitor input feature drift (distribution changes and missingness), output distribution/calibration, realized expectancy, drawdown, rejection/abstention, residuals, cost deviations, data quality, and performance by asset/horizon/regime. Delayed labels must be aligned by availability. Distinguish input drift from concept/performance drift and infrastructure faults; use CUSUM/change-point or adaptive drift detectors with validated alert thresholds, not automatic reactions to isolated losses. Alarms: investigate, restrict new exposure according to approved policy or suspend affected strategy. Hard risk limits and exit protection remain independent. Retrain only with documented trigger or approved cadence and new eligible data; preserve incumbent and run complete validation/shadow/paper gates. Do not continuously update live weights from raw outcomes or let an LLM rewrite strategy/risk code. User sees true status (inactive, loaded, shadow, fallback, suspended), active version, latest evaluation, data freshness, model health and reason for decision. No fabricated predictions when unavailable.

## 8. Test matrix and acceptance evidence

| Gate | Required evidence |
|---|---|
| G0 Engineering | DAI/W correctness gates, ledger reconciliation, verified deployed revision, data coverage, regression suite |
| G1 Dataset | Feature prefix invariance, batch/live parity, label replay agreement, leakage and split tests, missingness, point-in-time universe |
| G2 Research | All trial logs, ≥3 folds, matched controls, calibration and cost-stressed positive confidence interval, untouched final test, robustness and concentration analysis |
| G3 Artifact | Manifest/hash/provenance validation, schema/order mismatch, invalid values, dependency reproducibility, trusted loading |
| G4 Shadow | No order side effects, deadline/staleness/abstention tests, resource profiling, prediction completeness |
| G5 Paper | Isolated portfolios, matched forward benchmark, crash/restart consistency, parity, costs and risk, enough observations |
| G6 Live readiness | Independently tested hard portfolio limits, exchange reconciliation, kill-switch, failure drills, separate owner authorization; no automatic real-capital launch |
| G7 Learning | Drift alarm/retrain tests, promotion refusal, rollback, retained evidence and safe management of existing positions |

Implementation deliverables: `dataset_manifest`, `experiment_manifest`, fold and cost-stress reports, calibration metrics, model card, artifact integrity record, shadow report, paper benchmark, approval record, rollout/rollback runbook and status dashboard. CI must use deterministic fixtures and no real exchange credentials. Test concurrent risk reservations, duplicate events, stale signals, clock skew, network failure, corrupt artifact and service restart. Do not mark a gate complete without evidence. Report actual AWS runtime separately from code tests; previous 45 backtest tests belong to prior audit, not this extension.

## 9. Decisions pending owner / empirical evidence

Initial horizons, acceptable risk/drawdown and capacity, minimum effective sample, external API budget and retention, exact model providers, training compute and deployment autonomy require explicit approval or measured evidence. All proposed library/model choices remain candidates. No promise of profits; abstention and rejection are valid outcomes. See updated 05/06 for work sequence and references.

---

## 10. HEAD integration: release evidence and promotion prerequisites (2026-12-13)

[11 §6A](11_RECONCILED_IMPLEMENTATION_PLAN.md#6a-head-audit-integration--canonical-work-ownership-2026-12-13) governs sequencing; [13](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md) F01/F02/F03/F05/F06/F09/F10/F11/F12/F13 gives source evidence. Historical P0-D acceptance (744 pass/0 skip) differs from reported exact-HEAD 725 pass/20 skip; fresh exact-HEAD PostgreSQL run is pending. *(Historical as of 2026-12-13: a PostgreSQL-enabled run on `d3745d2` later gave 745 passed / 0 skipped; see the verification ledger in [13 §2.1](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md#21-test-evidence-baseline). That result applies to `d3745d2` only.)* No model or release qualification claimed.

| Stage | Required evidence |
|---|---|
| Offline research | P1 corrected input/label/coverage, retained consistent normalized dataset and checksum, doc 12 registered split/access/trials, matched controls and cost-stressed uncertainty |
| Non-executing shadow | Verified artifact/version and trusted loader, bounded inference resource test, decision/abstention trace, no order side effects |
| Integrated model paper | P2-A atomic accounting, restart funding and pagination even with one account; P2-C deterministic risk/reservations, P3-A parity, resource/economic gates |
| Independent challenger | F03 account/run isolation before creation, separate balance/positions and scoped evidence, unchanged EMA control; explicit activation/evaluation epoch |
| Serving/testnet/live | Approved release provenance, F05 backup/restore and retained-schema rollback, ARM/Linux measured budget, F13 remote reconciliation and testnet controls; separate owner approval for live, not granted here |

Registry must reference retained data manifests, actual artifact bytes/checksums, clean/dirty/unknown release provenance, code/dependency/config versions, exact validation results and limitations. A hash is not a retained dataset or source authenticity; verify expected checksum through trusted source. Record post-commit financial evidence vs provisional telemetry separately. Before promotion, simulate persistence loss, duplicate restart, missing funding evidence, stale marks, wrong-account access and model unavailable: block new exposure where required and preserve exits. Rollback stops new candidate exposure without resetting balances or deleting history; no schema downgrade by default. Record activation UTC and evaluation epoch after verified readiness separately. Evidence packet per 13 §7. Do not conflate local, merged, operational and research acceptance.
