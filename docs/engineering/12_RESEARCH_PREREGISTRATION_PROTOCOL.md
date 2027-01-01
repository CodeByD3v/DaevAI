# DaevAI — Research Pre-registration Protocol

Date: 2026-11-27 | Approved documentation direction; no experiment executed, model trained or production change authorized. Applies to W09/W10/W15 and Phase 7 research; supplements MODELING.md and engineering/02, 07, 08, 10, 11. If those documents list a wider model catalogue, this protocol governs experiment priority and approval. No demonstrated net trading edge currently exists.

## 1. Scope and priorities

Mandatory: corrected candle quality/continuity, mark-price liquidation, settled funding coverage, realistic execution costs, point-in-time universe/features/labels, reproducible replay, traceability, registered trials and chronological validation. Financial durability, independent deterministic risk, execution parity and owner approval remain separate mandatory integration gates. Free/local tools only; no paid models/data, live orders, AWS training or autonomous promotion.

Initial research horizon 4h; existing 1h EMA paper control unchanged. Historical Nov 2025–Nov 2026 data already inspected is development only. Reserve Dec 2026 onward as prospective evidence; only unseen observations after candidate/protocol freeze qualify as confirmatory. Recording data is not equivalent to freezing a holdout.

## 2. Sequential programme

These E IDs are experiment families, not new work packages or executed registrations.

| Family | Question and reference | Priority |
|---|---|---|
| E00 | Reproduce corrected EMA/arrival-order control; no-trade and take-every-trade controls with identical costs and risk accounting | Mandatory |
| E01 | Does a small predeclared set of individual causal candle features predict the declared outcome versus an unconditional reference? | Initial |
| E02 | Do transparent trend/momentum/Donchian rules improve matched net economics over E00? | Initial |
| E03 | Does regularized logistic regression improve calibrated barrier probabilities and net decision utility versus empirical/transparent reference? | Initial |
| E04 | Does ridge net-return regression improve net decision utility versus simple reference? | Initial |
| E05 | Does one boosted family add nonlinear value over a credible simpler development reference? | Conditional |
| E06 | Does cross-sectional allocation or capital-time ranking improve matched net portfolio results versus the simpler rank? | Conditional |
| E07 | Does a specific remaining error justify statistical filtering, GARCH/HMM, duration models, foundation forecasts, external features or other advanced methods? | Optional, separately scoped |

E00–E04 may investigate the absence of edge; deterministic profitability is not a prerequisite for simple offline ML. E05/E06 require credible simpler development evidence and a specific incremental hypothesis; neither is automatically next. E07 requires a measured residual deficiency, adequate data and cost/compute case. Model families may remain unbuilt. Social media claims are hypothesis sources only, never evidence or scheduling criteria.

## 3. Registration before any research run

Create an immutable dated registration in version control or the experiment registry; record its commit/hash in every run. The following template is deliberately unfilled: owner and researcher must agree on the exact values before running. An approved protocol is not an approved experiment.

```yaml
experiment_id: null
protocol_version: "2026-11-27"
registered_utc: null
owner_approval: null
research_question: null
hypothesis_and_null: null
stage: null
reference_and_controls: null
dataset_manifest_hash: null
replay_and_cost_model_hash: null
universe_and_eligibility: null
horizon_and_label_availability: null
feature_manifest_hash: null
model_family_and_search_space: null
seeds_and_selection_rule: null
max_candidate_configurations: null
max_total_fits_and_evaluations: null
confirmatory_family_and_max_comparisons: null
primary_endpoint_and_units: null
minimum_economic_effect: null
risk_drawdown_and_coverage_limits: null
cost_stress: null
chronological_folds_calibration_purge_embargo: null
inference_block_length_and_sensitivity: null
alpha_and_multiplicity_method: null
minimum_effective_sample_and_power_basis: null
freeze_timestamp_and_artifact_hash: null
holdout_start_end_access_policy: null
power_and_minimum_detectable_effect: null
placebo_controls_and_replications: null
development_end_ms_and_loader_guard: null
paper_epoch_and_evaluation_rule: null
decision_deadline_and_stopping_rule: null
```

Register specific features, sides, horizons, symbols/eligibility, grids, seeds, training and calibration windows, costs, outcome ambiguity/censoring, capital and sizing assumptions. Count every configuration considered (including manual variations, seeds used for selection, feature subsets and retries that expose results), plus actual fits/evaluations across folds. Pure infrastructure retries with no observed result may be classified separately, but logged. No unlimited search. The initial programme needs a finite approved budget across E01–E04, not separate unlimited grids. Controls and implementation sanity checks are logged as such. Changing a hypothesis or budget after results creates a new exploratory registration; it cannot erase previous trials.

## 4. Inference and multiple comparisons

Primary economic evidence: predeclare one net portfolio endpoint (recommended: mean aligned net portfolio return per fixed period under matched capital/risk, with a minimum economically material improvement). Report net expectancy, drawdown, net R, PF, exposure, turnover, costs, concentration and calibration as secondary diagnostics; no metric shopping. No-trade returns zero; take-all and EMA controls use reproducible execution/capacity rules. Pair returns on the same timestamps, including cash periods, not only overlapping accepted trades. Report fixed-period compounding and terminal positions consistently.

Use at least three chronological walk-forward folds, purged label intervals, embargo as justified, disjoint calibration, and nested training/validation selection where needed. Avoid splitting same-time symbol cohorts. Estimate dependence-aware intervals using aligned time-block portfolio resampling (or a justified equivalent); register block length rule/sensitivity and effective sample assumptions. Hundreds of correlated symbols are not hundreds of independent tests. Define the confirmatory family across candidates/endpoints/controls for which a success claim may be selected; recommend family-wise alpha 0.05 with Holm adjustment of valid dependence-aware p-values or simultaneous intervals from a justified procedure. The final method and family must be frozen before access. A single frozen candidate can use a prespecified joint gate against all mandatory controls; any alternative claims must be included in the family. Deflated Sharpe/PBO are supplemental diagnostics, not a substitute for prospective inference. Report unadjusted and adjusted results, uncertainty and all trials. If sample adequacy or inference assumptions fail, mark insufficient, not positive.

## 5. Freeze, prospective access and stopping

Before opening the final holdout, commit the selected artifact/configuration, thresholds, exact comparisons, evaluation code, cutoff, start/end or predeclared fixed stopping rule, sample requirements and access log. No repeatedly peeking at the holdout or adjusting on interim performance. Data observed before freeze, including previously inspected paper outcomes, is development evidence. If prospective data is inspected or used to select a model, record contamination and reserve a new unseen interval. Do not roll the start backwards to improve results. A separate forward paper epoch must be approved and frozen; preserve carried financial state and distinguish pre-epoch positions/outcomes.

At the registered budget/deadline, stop and write PASS / FAIL / INSUFFICIENT. Pass requires positive economic evidence against no-trade, take-every-trade and EMA controls on matched evaluation data, positive cost-stressed confidence bound under the registered multiplicity procedure, predeclared meaningful effect/risk/coverage limits and adequate sample. Use 1.5x fees/slippage stress as the existing proposed baseline unless a stronger registered requirement applies; preserve funding and avoid double counting. Fail/insufficient is not permission to tune on the holdout, extend the sample opportunistically or move to a more complicated model. New experiments need independent justification, approval and fresh confirmatory evidence if the prior holdout was exposed. A valid no-edge conclusion stops the research batch; no forced profitable result.

## 5A. Power, placebo controls and holdout enforcement

**P1-D implementation authorization.** The owner approved the count-gate amendment
below in §1 of the P1-D implementation directive, following the independent review
of `e4c39afb41fead829a39d82d731c6df253eae58a`. The new policy identifier is
`p1d-exact-binomial.v1`. New programmes must pin the coordinator registry's
immutable policy activation and approved specification. The legacy rule is
retained below for historical or unactivated registrations. Approval of the
statistical design is separate from aggregate compute-budget approval and
authorization to execute an experiment or use protected data.

These are design requirements for the P1-D runner and for each registration. They are not implemented, and their numerical values stay unfilled until chosen with the data.

**Power and minimum detectable effect.** Before freezing, estimate the effective number of independent observations (aligned fixed-period portfolio returns, chosen block length, overlapping positions, cross-asset dependence) and the smallest mean net return per period that the registered alpha, multiplicity method and power can detect, using only development-period variance. Register the earliest date the prospective window can reach that sample. If the registered deadline cannot reach adequate power for an economically material effect, record the experiment as underpowered at registration; the owner then extends the deadline before the freeze or does not run it. Never extend the window after seeing prospective results. At a 4h horizon the number of independent periods is small, so a result below the minimum detectable effect is INSUFFICIENT, not FAIL.

**Placebo and negative controls.** Before any confirmatory E01–E04 run, pass the whole pipeline (features, labels, folds, inference) through placebo data: random entries with identical frequency, sizing and costs; block-permuted labels that preserve time dependence; and a synthetic no-edge series. Over a registered number of replications, the false-positive rate must not exceed the nominal rate. Also inject a known edge of the minimum detectable size and confirm it is detected. A failed control blocks the programme until the pipeline is fixed. Controls are logged as controls, not as trials against the budget.

**Holdout enforcement in code.** The collector keeps recording, so the guard lives in the research loader and runner, not in storage. Development runs read only data up to a registered `development_end_ms` and refuse later bars. Prospective data is reachable only through a single logged evaluation entry point that records the requester, registration hash, time and rows read. Exploratory scripts cannot use it. Any bypass is recorded as contamination, and a new unseen interval is reserved.

**Dependencies for a valid prospective interval.** Candles must be verified `COMPLETE` (P0-A) and settled funding history must exist (P0-C) for that interval; otherwise delay the freeze or report INSUFFICIENT. Forward paper evaluation of a candidate needs an account isolated from the 1h EMA control (see 11 §5).

### Proposed P1-D placebo amendment (awaiting owner approval)

This is the historical proposal and decision basis. The later owner authorization
and conditions are recorded at the start of §5A.

Review finding R02 concerns the three acceptance and failure sentences in §5A beginning
“Over a registered number of replications”. At the nominal .05 false-positive rate, a 400-replication exact
binomial screen requiring the empirical rate to be at most .05 accepts a correctly calibrated
generator about 55.9% of the time. Requiring an observed detection rate of .80 at true power
.80 accepts about 53.0%. These empirical checks confound sampling noise with pipeline failure.
The existing §5A policy remains in force pending explicit owner approval.

Proposed replacement for those three sentences:

> Before any confirmatory access, preregister fixed independent control replications, acceptable
> and unacceptable true error and detection rates, limits on rejecting acceptable and accepting
> unacceptable controls, and deterministic acceptance counts derived from exact binomial
> operating characteristics or another justified design. Report observed rates and confidence
> bounds. The nominal family-wise alpha still governs statistical inference. Count family
> false rejections in complete-null controls and test detection of a known MDE-sized alternative
> by rejection of its designated false null after multiplicity adjustment. Evaluate economic and
> full qualification gates separately. Missing, invalid or interrupted replicates block
> confirmation. An unsuccessful screen also blocks confirmation pending investigation.
> Distinguish sampling uncertainty from an independently reproduced pipeline defect.
> Keep all attempts and seeds, and forbid post-result changes or replacements.

Under the proposed initial design an observed null rejection fraction above .05 may pass
the control screen. At 600 replications, the accepted cutoff is 44 false rejections and
the chance of passing at a true .10 rate is about 1.46%. This screen limits acceptance of
a specified unacceptable rate. It does not certify exact .05 calibration. The proposed
alternative screen requires at least 454 designated detections in 600. Counts, risk bands,
programme budgets and the distinction between failed screening and supported systematic
miscalibration are specified for review. [P1-D exact control plan](P1D_WALK_FORWARD_ROBUSTNESS_SPECIFICATION.md#r02-exact-monte-carlo-acceptance-proposal)

## 6. Capital-time as a conditional allocation challenger

Primary objective is net portfolio economics at matched risk/capital, not speed of turnover. Positive expected net edge and independent risk gates are mandatory for model-driven entries. Use the canonical ratio in engineering/08 §6.1 only in approved E06 experiments; actual profit per margin-hour can be a diagnostic before a duration model exists. Compare a frozen simpler expected-return/net-utility rank against the challenger on the same candidate cohort, deadlines, costs, leverage, reservation and risk constraints. Register denominator support, uncertainty and invalid-estimate policy; tiny or poorly supported durations can amplify estimation error. Do not choose a duration floor on holdout results. Use paired portfolio replay and dependence-aware incremental inference, include unfilled/cancelled reservations and cash periods, test cost/duration sensitivity, concentration and turnover. Require positive incremental net portfolio performance under stress and no risk-limit violation. More efficient capital use without economic improvement is not sufficient.

## 7. Evidence and decision record

Retain manifests, code/data hashes, registered and actual trials, all outcomes (including failed/rejected/abandoned), fold metrics, calibration, paired cost-stress and uncertainty reports, risk/coverage checks, holdout access log, decision trace including rejected/counterfactual candidates, and signed-off decision. Mark actual fills separately from hypothetical replay. No retroactive orders, fabricated predictions or automatic promotion. Only validated candidates can enter shadow/isolated paper under engineering/10 and active plan 11; no production or live permission follows. The owner may reject all candidates.

## 8. Open decisions

No specific numerical trial cap, search grid, minimum effect, power target, placebo replication count, holdout end, sample requirement or model has yet been registered. Choose these with the data and statistical justification before each batch; the suggested alpha and stress above are protocol defaults to be explicitly frozen, not evidence that any candidate passes. Preserve P0-A release gates and existing P0 work order; this document does not authorize implementation or deployment.

---

## 9. HEAD integration: retained data and qualification evidence (2026-12-13)

The [P1-D proposal](P1D_WALK_FORWARD_ROBUSTNESS_SPECIFICATION.md) specifies how W10 would enforce
these rules. Its fixtures and limits await review, and actual experiment registrations remain unfilled.

This section extends the existing approval/access protocol, not its trial budget, endpoint or stopping rules. [11 §6A](11_RECONCILED_IMPLEMENTATION_PLAN.md#6a-head-audit-integration--canonical-work-ownership-2026-12-13) owns implementation; [13 F04/F06/F07/F12](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md#3-finding-register) provides pinned evidence. P0-D manifest hashes are not immutable row snapshots.

Before a registered run, specify extraction scope, source/network, schema/revision, normalized format, stable ordering, complete input list (trade/mark/funding/metadata/quality), actual availability, consistent read/export strategy, checksum, retention location and access policy. Capture coverage/exclusions and exact-rate vs estimated-price counts/amounts; retain the historical coverage audit and actual replayed universe. Never treat repaired or unavailable data as known earlier. If input cannot be retained or verified, report INSUFFICIENT or explicitly non-confirmatory exploratory evidence; do not silently substitute rows.

Develop and test snapshot loaders using synthetic or approved development intervals; enforce prospective holdout access at loader/export level before any protected data is read. Snapshot creation itself can expose data: access authorization, freeze candidate/protocol and actual uninspected interval first, log every access and preserve denial tests. Nov 2025–Nov 2026 is already inspected; Dec 2026 onward is only eligible if actually uninspected after freeze. Do not export a whole future window as a convenience.

P1-D acceptance: simultaneous repair cannot create mixed inputs; same retained snapshot/config yields equivalent registered output; changed row changes hash; corrupt/missing bytes fail explicitly; no secrets, bounded resource use off collector, stable manifest-last publication. Archive failed/insufficient trials too. Before freeze define price-quality/ambiguity and cost sensitivity, scope rules and primary comparison; do not select tolerances from holdout. Offline work does not authorize paper/live deployment; doc 10 and 11 gates remain. Evidence records follow 13 §7 without modifying prior reports.
