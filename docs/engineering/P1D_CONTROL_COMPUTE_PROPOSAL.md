# P1-D stochastic control compute proposal

## Statistical remediation and model truth

The prior budget and v1 measurements remain below for comparison.
The revised generator uses a causal, permutation-sensitive training fit,
and independently seeded decision availability. The [remediation report](P1D_IR27_FINAL_REMEDIATION.md)
records the implementation and fail-first evidence. Independent generator
review, host quota qualification and separate owner budget approval
are required before opening the official seed schedule.

At each binding cost, let (l) and (w) be the size-normalized stop and
target returns after adverse entry slippage, stop slippage and both fees.
Zero-rate exact settlements leave funding cash zero. On the common active
clock each fold has two opportunities per eight periods. Shared capacity
allows one filled position at each opportunity. The randomized availability
mask leaves all active positions available, and resetting the constant-close
EMA on cash periods cannot introduce an EMA position.

| Scenario | Independent expected effect per 4h period |
| --- | --- |
| Random entry | Conditional on the fixed, balanced selections, both symbols have one-half win probability. Candidate minus cash and EMA is ((l+w)/8<0) at both costs. Candidate minus take-all is zero. |
| Block-permuted labels | Conditional on the fitted slope and any seed-derived masks, both validation symbols have one-half win probability. The training relation and permutation are independent of those shocks. The six means equal the random-entry null means. |
| Synthetic no edge | The pre-cutoff signal is independent of validation payoffs under the null. Each binding mean equals the corresponding random-entry mean. |
| Cash · base | ((p w+(1-p)l)/4), with (p=.7523950761545333). Expected net effect and MDE approximately .001077366601. |
| EMA · base | Same formula and shift as the cash comparator since the EMA holds cash in the generated paths. |
| Take-all · base | (2d(w-l)/8), with (d=.18014475297093951). Expected net effect and MDE approximately .000890560157. |
| Cash · stress | ((p w+(1-p)l)/4) after 1.5× cost, with (p=.765429636450141). Expected net effect and MDE approximately .001051802807. |
| EMA · stress | Same formula and shift as stressed cash under the fixed EMA path. |
| Take-all · stress | (2d(w-l)/8) after 1.5× cost, with (d=.18014475297093951). Expected net effect and MDE approximately .000885620136. |

An independent arithmetic oracle computes the planning variance from the
per-slot first and second moments, accounting for shared versus independent
market shocks and the common serial draw across the two active slots.
The take-all contrast is zero in the slot where both arms pick the priority
symbol. For the other slot the probability of discordance is calculated
from the joint versus independent Bernoulli law. Centering the known means
and applying the original lag weights for lengths 4, 6 and 8 yields the
registered variance and MDE from 288 periods. None of those support counts
or moments change when the seeded mask acts on warmup and cash slots.
[Independent tests](../../tests/test_p1d_controls.py)

The approved 600 replications per scenario, 5,400 programme total, six
binding hypotheses, 4,999 bootstrap draws, Holm correction, primary block
4, family alpha .05 and exact (X ≤ 44), (Y ≥ 454) screens are unchanged.
Analytic generator truths are separate from empirical rejection rates.

### Revised bounded pilot measurements

Two fresh processes at `916d421f3538cd42db805ed54ed66a5314b8773f` each
completed nine engineering scenarios with the fixed pilot master seed
`20261229`. All nine replication hashes matched, including training
memberships, masks, fitted parameters, predictions, trade ledgers, paired
returns and inference. Each used 162 engine calls, nine inferences, three
fits and 2,735,224 canonical artifact bytes. The three nulls were
nonrejections and the six designated alternatives rejected at the pilot
seed. Those individual outcomes do not estimate the official error or
detection rates.

| Measurement | Range or observed peak |
| --- | --- |
| Scenario generation, excluding separately timed sealing/fitting | 11.08–78.52 ms |
| Sealing per fold | 12.73–30.46 ms |
| Training seal, chronological admission, permutation and fit per fold | 17.90–22.78 ms |
| Financial arm / inference per replication | 2.53–7.13 ms / 1,255.35–1,482.15 ms |
| Atomic artifact transaction | 35.89–44.76 ms |
| Other registry operations across each pilot | 181.27 and 191.42 ms |
| Supervisor elapsed / startup and shutdown overhead | 16.59 and 15.97 s / 0.97 and 0.83 s |
| Observed process-tree working set peaks | 75,075,584 and 74,850,304 bytes |
| Kernel Job private-commit peaks | 48,787,456 and 48,869,376 bytes |
| SQLite / sampled journal / sampled scratch | 3,026,944 bytes each / 29,240 and 33,344 bytes / 0 bytes |

The earlier 128 MiB and 512 MiB kernel-commit startup probes failed
with the default OpenBLAS pool. Both initial matrix pilots failed at
startup as well. The final bounded runtime fixes BLAS/OpenMP to one thread
before resuming the Job-assigned launcher. The failed attempts remain
in the evidence. [Final raw matrix](evidence/p1d_stat_resources.json) ·
[Earlier startup-failed matrix](evidence/p1d_stat_resources_before_blas.json) ·
[Archived pilot payloads](evidence/p1d_stat_pilot_artifacts.json.gz) ·
[Startup limit probe](evidence/p1d_stat_job_smoke.json)

### Revised proposed caps and launch conditions

| Surface | Proposed limit and measured basis |
| --- | --- |
| Engine, inference and fit calls | 97,200, 5,400 and 1,800. The one permuted-label fit per fold remains the only counted fit. Missingness has no effect on the arm count. |
| Whole execution elapsed | 14,400 s. The maximum accounted replication time was 1,766 ms. Multiplying by 5,400 gives 9,536.40 s before long-run overhead, leaving about 51% margin. |
| Process-tree memory | Retain the proposed 128 MiB working-set ceiling and separately enforce the tested 512 MiB Windows Job private-commit ceiling if using that runtime. Observed working-set peaks are sampled. Exact working-set enforcement on the final host remains unqualified. |
| Canonical artifacts | 2 GiB. The largest retained replication was 329,803 bytes. Multiplying by 5,400 gives a conservative 1,780,936,200-byte projection. |
| Durable SQLite | 3 GiB. The measured registry-to-artifact ratio projects about 1.97 GB from the conservative artifact estimate. SQLite enforces a page count limit. |
| Transient journal and scratch | 512 MiB proposed aggregate host allocation. The pilot independently supervises the sidecar and designated scratch, with observed peaks above. Enforce a hard host quota and prove it during a representative interruption before official execution. |

This proposal awaits owner approval. Requalify registry growth, total
wall time and the host's exact memory and storage limits under the same
credentials and startup configuration to be used for execution. An
interrupted or partial ledger cannot qualify. Zero official attempts
or replications have been made.

## Previous v1 proposal

**Approval pending.** The 5,400-replication programme has executed zero official
replications. This proposal preserves three complete-null scenarios, six
designated alternatives, 600 replications per scenario, family-wise alpha
`.05`, null count `X ≤ 44` and alternative count `Y ≥ 454`. The engineering
pilot cannot create an official control result. Independent review of the
generator, scope and budget must precede schedule consumption.

## Generator and independent truth

The [generator source](../../research/control_generator.py) pins its exact
runtime, design, hypothesis, analytic calibration, seed domains and costs.
Three ordered 96-period 4h validation folds use 32 causal warmup periods.
Two symbols share one portfolio slot and identical sizing and cost rules.
Each eight-period group has two disjoint executable periods and six cash
periods. A pre-cutoff candle encodes eligibility and the selection signal.
Exact scheduled zero-rate funding removes funding drift. Each booked trade
has a single reachable stop or target and closes in its own period. Price
opens and closes are constant, so the existing EMA never emits a trade.
Joint shocks are shared with probability one half, otherwise drawn per
market. Shocks persist across the two opportunities within the group.
The fitting fixture preserves label masks and whole-block chronology and
admits only training labels before each fit.

- **Random entry.** Choose a seeded balanced selection over the two fixed
  opportunities in each group. Per-fold market/side counts are fixed before
  replay. No realized fill or outcome selects the sample.
- **Permuted labels.** Permute prior, jointly indexed training labels in
  whole same-mask blocks. One counted fit per fold uses only admitted labels.
  Their relation to the next fold's outcomes is independent under the null.
- **Synthetic null.** Select the contemporaneously available signal from a
  separate seed domain. Under the null both markets have the same one-half
  win probability, irrespective of the signal.

At either binding cost, the random selected market and the fixed-priority
take-all fill have the same expected return under each null. One shared risk
slot gives the same number of fills per cohort; the ledger records the
different requested intent counts. The average of a winning and losing
trade is strictly negative after fees and adverse slippage. This puts both
cash and the idle EMA under the one-sided economic null while the candidate
minus take-all expectation is zero. Optional volume microstructure values
and masked training labels are not imputed.

At the four cash/EMA alternatives, the win probability moves from one-half
to the prespecified analytic root. At each take-all alternative, market
selection receives the higher conditional probability `.5 + d` and the
paired alternative receives `.5 - d`. The priority reference gets each
probability once per group. Against its own size-normalized baseline, the
candidate consequently earns `2d` times the win/loss cash-return spread in
one of the eight group periods. The oracle independently calculates fees,
slippage, booked return, lagged covariance and the planning variance. The
calibration solves expected net effect equal to the registered MDE using
fixed arithmetic and no fitted official outcomes. At three folds the target
effects per 4h period are approximately .00107737 for base cash/EMA,
.00105180 for stressed cash/EMA, .00089056 for base take-all and .00088562
for stressed take-all.

The engine, not the oracle, supplies the returned portfolios. Every pilot
used the actual P1-C ATR profile, chronology and label membership, existing
mark-mode portfolio replay, both binding costs and 4,999 paired bootstrap
draws at lengths 4, 6 and 8. The prespecified primary length 4 supplies the
family null or designated Holm rejection, and the other lengths are
retained. The independent tests reconcile each booked trade with rational
cash arithmetic. These are local synthetic truth and integration checks.
They establish expected shifts and support under the specified distribution.
Actual error and power rates require the separately approved programme.
[Independent fixture](../../tests/test_p1d_controls.py) · [Archived pilot artifacts](evidence/p1d_ir27_stochastic_pilot_artifacts.json.gz)

## Measured pilot

Two fresh processes at `5ff43942b6269492286f2e650582d99ca5a05d60` each ran
one engineering replication per scenario, with master seed `20261227`
and pilot-only seed domains. All nine canonical payloads matched across the
repeats. The maximum observed per-replication accounted elapsed time was
1,796 ms. Generation including fit took 59.91–138.16 ms per scenario.
An individual replay arm took at most 8.35 ms, inference took
1,351.93–1,603.88 ms per replication, and the longest measured fit took
11.38 ms. Registry operations took 384.89 and 400.75 ms per nine-scenario
run. Both used 162 real replay calls, nine inference calls and three fits.

| Surface | Measured |
| --- | --- |
| Process-tree peak RSS | 73,613,312 and 72,970,240 bytes |
| Canonical artifacts | 2,696,853 bytes per run, maximum 300,260 bytes per replication |
| Final SQLite ledger | 2,981,888 bytes per run, including artifacts |
| Generator scratch index | Zero bytes; the generated paths and label index inputs are in memory |
| Outside-observed runtime | 17.91 and 17.34 s, including startup and supervision |
| Recovery | Invalid artifact work durably consumes its attempt. The joined interruption fixture records an unfinished attempt and a consumed interrupted programme. A second invocation is denied. |

Five designated alternatives rejected and one did not at the pilot seed.
All three null cases retained nonrejections. Pilot outcomes are retained
individually and do not qualify a screen or justify changing a generator.
SQLite's transient journal peak was not sampled, and a completed test-ledger
size does not bound long-run operating and filesystem overhead.

## Proposed caps for explicit owner approval

| Resource | Proposed maximum | Basis |
| --- | --- | --- |
| Engine calls | 97,200 | `5,400 × 3 folds × 3 noncash arms × 2 binding costs`. Cash is a verified aligned series. |
| Inference calls | 5,400 | One full family inference per replication. |
| Fit calls | 1,800 | `600 × 3` for the permuted-label scenario. MDE calibration is analytic. |
| Elapsed | 14,400 s | Worst measured replicate × 5,400 gives 9,698.40 s before long-run overhead. The proposed limit adds 48% for host and registry variation. |
| Peak worker RSS | 128 MiB | About 82% above the measured process-tree maximum. |
| Canonical retained artifacts | 2 GiB | 300,260 × 5,400 gives 1,621,404,000 bytes. |
| Durable registry storage | 3 GiB | The observed SQLite-to-canonical ratio gives roughly 1.79 GB before long-run overhead. Reserve this outside the artifact-byte meter. |
| Temporary storage | 512 MiB | Proposed separate operating allowance for the disposable SQLite journal and working files. The generator used no on-disk availability index. Confirm and enforce the scratch quota at the execution host before approving a launch. |

Use a fresh owner-provisioned local registry, preserve every attempted seed,
and retain invalid, failed and interrupted records. At resource exhaustion,
terminal failure bars screening. A crash remains consumed and requires
interruption reconciliation. Another programme requires a separately approved
new registration. Review the measured resource and storage envelopes before
enrolling an approval. No official schedule has been opened.
