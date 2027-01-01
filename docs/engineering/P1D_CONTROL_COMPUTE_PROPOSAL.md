# P1-D stochastic control compute proposal

## 2026-12-29 · Schedule-preserving inference checkpoint

The exact application revision is `5e5cdeabbcd7a6fcff9d9b4d2f4a64b87bb3e9fd`.
Three enrolled cold pilots completed in 15.172, 15.531 and 15.359
seconds. The matched baseline median was 19.546 seconds. Every pilot
retained 162 engine calls, nine inferences, three fits and 2,744,516
canonical artifact bytes. All nine canonical artifact bodies matched
across workers at each revision. All 27 index commitments and all nine
inference objects matched across the two source revisions.

| Provisional envelope | Evidence on the optimized revision |
| --- | --- |
| 97,200 engine / 5,400 inference / 1,800 fit calls | Unchanged approved schedule |
| 14,400 s elapsed | Slowest full pilot × 600 gives 9,318.6 s and a 5,081.4 s margin. Startup, transactions and terminal verification are in the pilot interval. |
| 128 MiB process-tree working set | Highest local pilot sample 101,068,800 B. Hard whole-tree working-set enforcement unresolved. |
| 512 MiB Windows Job private commit | Highest local pilot Job report 73,912,320 B. Native kernel denial exercise retained separately. |
| 2 GiB canonical artifacts | 2,744,516 B per pilot projects to 1,646,709,600 B at 600 equivalent pilots. |
| 3 GiB durable registry | Registry was 8,593,408 B after three pilots. Linear total-size projection is about 1.72 GB, subject to full writer and terminal load. |
| 512 MiB transient journal and scratch | Highest pilot journal sample 41,552 B and scratch 0 B. Hard aggregate quota enforcement unresolved. |

Maintain these caps and the original null threshold of 44/600 and
designated-alternative minimum of 454/600. The provisional proposal
requires a qualified isolated host, an exact enforceable envelope,
independent pre-compute review, and explicit owner compute approval.
The current workstation observations cannot satisfy the hard working-set
or storage quota gates. There have been zero official reservations,
seed openings or replications.
[Profiling, equivalence and resource evidence](evidence/p1d_inference_optimization.md)

## Optimized snapshot checkpoint

The complete repeated matrix at `433a71110fd70239f59a2b936fefb5eab8497ec4`
completed both enrolled pilots in 19.125 and 19.813 seconds. Terminal
checks took 2.034 and 2.222 seconds. Both retained 2,744,516 bytes and
matched all nine canonical artifacts. Both retained 162 replay calls,
9 inferences and 3 fits per pilot.

The slower external observation scales to 11,887.8 seconds. The
maximum accounted attempt plus the slower terminal mean projects
11,290.7 seconds. These estimates remain below the 14,400-second
provisional cap. Dedicated host qualification, exact hard memory
and transient storage enforcement, and separate owner compute
approval remain mandatory. No change is made to the proposed caps.
[Latest raw resources](evidence/p1d_optimized_resources.json) ·
[Independent oracle](evidence/p1d_optimized_independent.json)

## 2026-12-29 · Enrolled pilot remeasurement

Measured application `a749df896a97470878c709cc26ae54cf917a800b`.
Two fresh workers completed their exact named authorizations in one
engineering ledger. Each recorded 162 replays, 9 inferences, 3 fits,
and 2,744,516 canonical artifact bytes. Each terminal state had nine
completed scenarios and zero invalid or unfinished attempts. All nine
canonical artifact pairs matched. Three nulls had no rejections.
Five designated alternatives rejected. Cash-base did not reject its
designated hypothesis. These results describe one fixed engineering
replication per scenario.

| Measurement | Observed result |
| --- | --- |
| External elapsed, two workers | 19.828 s and 19.344 s |
| Worker elapsed, two workers | 18.502 s and 18.001 s |
| Dataset generation per replication | 49.66–77.79 ms |
| Fold sealing | 35.40–51.41 ms |
| Training admission / fit | 17.76–54.55 ms / 0.36–0.84 ms per fitted fold |
| Portfolio / inference | 2.55–9.80 ms per arm / 1,355.62–1,566.18 ms per replication |
| Retention / other registry operations | 8.04–41.01 ms per artifact / 99.56 and 112.73 ms per worker |
| Streamed terminal verification | 1.920 s and 1.880 s |
| Sampled tree working set | 96,604,160 and 97,640,448 bytes |
| Windows Job reported peak private commit | 69,935,104 and 70,434,816 bytes |
| Shared durable registry | 3,072,000 bytes after the first pilot and 5,828,608 after both |
| Sampled journal and scratch | 29,240 bytes journal on each. Zero scratch bytes. |

Scaling the slower full-pilot elapsed time gives 11,896.8 seconds.
Scaling the slowest accounted attempt of 2.031 seconds plus .2133
seconds of terminal verification per artifact gives 12,119.2 seconds.
Both bounded projections fall under 14,400 seconds. The previous
over-cap projection below remains retained. The largest artifact
still projects to 1,782,194,400 bytes at 5,400 records. Applying the
two-pilot registry-to-artifact ratio gives approximately 1.89 GB of
durable storage. These projections require confirmation on the
selected execution host under the exact hard limits and with approved
margin. The 97,200 replay, 5,400 inference and 1,800 fit design is unchanged.

On this Windows account, the native Job and interruption exercises
verified allocation denial and termination. NTFS quota inspection
failed with access denied. The account is non-administrative. WSL
inventory was denied, and the local Docker Desktop Linux engine pipe
was absent. There is no identified host with an independently proved
hard transient-storage limit and exact process-tree working-set limit.
The current official reservation path remains closed pending a
qualified host and explicit owner compute approval.

[Raw enrolled workloads](evidence/p1d_enrolled_resources.json) ·
[Independent inference and chronology](evidence/p1d_enrolled_independent.json) ·
[Native host observations](evidence/p1d_enrolled_native_host.json)

## 2026-12-28 · V3 immutable-history follow-up

The experimental thresholds, support and portfolio rules are unchanged.
In the two complete-null comparisons with cash and EMA, the candidate
fills both slots in every eight-period group and has conditional win
probability one-half at each. The priority take-all arm also fills both
slots and has the same payoff law. Random entry is balanced within each
fold. The synthetic-no-edge signal is independent of the payoffs. Under
the permuted-label null, conditioning on all shared training history and
the fold-local permutations only fixes the candidate choice. The
validation shock stream is independent of that history. Switching the
chosen symbol under either fitted slope cannot increase any
conditional validation expectation. The conditional null means are
fixed, so sharing the fit history induces no cross-fold covariance in
returns. The fits can be dependent and higher-order joint quantities
need not factor.

| Scenario | Binding expectation per 4h period | Planning variance for the designated contrast | MDE at 288 periods |
| --- | --- | --- | --- |
| Random entry | Cash/EMA −.000170368873 base, −.000253091323 stress. Take-all zero at both. | — | — |
| Block-permuted labels | Same six conditional null means. | — | — |
| Synthetic no edge | Same six conditional null means. | — | — |
| Candidate vs cash · base | .001077366601 | .0000319307833205 | .001077366601 |
| Candidate vs EMA · base | .001077366601 | .0000319307833205 | .001077366601 |
| Candidate vs take-all · base | .000890560157 | .0000218177056951 | .000890560157 |
| Candidate vs cash · stress | .001051802807 | .0000304334514181 | .001051802807 |
| Candidate vs EMA · stress | .001051802807 | .0000304334514181 | .001051802807 |
| Candidate vs take-all · stress | .000885620136 | .0000215763272964 | .000885620136 |

Disjoint groups use fresh shocks. The active slots two periods apart
share the respective payoff draw. For the cash and EMA contrasts the
within-group payoff covariance between active slots is
`p(1−p)(w−l)²`. For the take-all contrast one slot uses the same priority
symbol in both arms and contributes zero, so the two within-group
differences have zero product. Cross-symbol same-slot covariance of the
Bernoulli hits is `[min(p+,p−)−p+·p−]/2` under the half-shared,
half-independent shock. With equal half probabilities, their correlation
is .5. A fold boundary falls between groups and starts with a fresh
portfolio, so groups do not share validation shocks across folds. The
independent oracle evaluates physical lag pairs, including zero-return
slots, and takes the maximum of the zero-lag and the 4-, 6- and 8-period
weighted variance estimates. It divides the variance by 288 and applies
the unchanged sum of normal quantiles for six one-sided tests and
target power .80. It derives returns from fixed risk, adverse entry and
stop slippage, taker fees and exact zero-rate funding. Missingness affects
warmup and cash slots, preserving 24 requested and filled candidate
positions per fold, 48 requested and 24 filled take-all positions, and
zero EMA positions. The selected exposure and cash path reset at each
fold. These analytical truths do not establish empirical rejection or
detection rates. [Arithmetic and financial oracle](../../tests/test_p1d_controls.py)

### V3 resource measurements

Two new Windows workers at `083f9f1e457ebf60c34576f0bf16fd889cfb540f`
used the fixed engineering master seed `20261229`. Both completed all
nine scenario attempts. The nine canonical artifacts matched by bytes
and SHA-256, including commitments, fit and masks, financial and return
ledgers, inference and detection. Each retained 2,744,516 canonical
bytes, used 162 engine calls, nine inference calls and three registered
fits, and ended with zero invalid or unfinished attempts.
The three complete nulls did not reject. Five of the six designated
alternatives rejected. Cash versus candidate at base cost did not
reject its designated hypothesis. These nine attempts are the fixed
engineering replay with one seed per scenario.

| Measurement | Observed range or ordered two-pilot values |
| --- | --- |
| Immutable dataset generation per scenario | 61.27–169.65 ms |
| Other scenario generation | 10.21–17.34 ms |
| Slice commitment and sealing per fold | 42.22–79.57 ms |
| Causal training admission per fitted fold | 18.42–19.04 ms |
| Permutation and fit per fitted fold | 0.39–0.44 ms |
| Replay per arm / inference per scenario | 3.14–8.60 ms / 1,607.89–1,956.46 ms |
| Per-artifact retention transaction | 8.11–15.18 ms |
| Other registry operations | 549.64 / 523.35 ms |
| Streaming terminal semantic verification, including transaction | 2,617.42 / 2,713.47 ms |
| Worker / external wall time | 23.470 / 22.990 s worker and 24.547 / 24.109 s external |
| External overhead including startup and shutdown | 1.077 / 1.119 s |
| Sampled tree working-set peaks | 78,204,928 / 77,885,440 bytes |
| Windows Job reported private-commit peaks | 52,248,576 / 51,040,256 bytes |
| SQLite / sampled rollback journal / scratch | 3,051,520 bytes each / 29,240 and 12,824 bytes / 0 bytes |

The required official budget remains provisional. The 97,200 replay,
5,400 inference and 1,800 fit counts are unchanged. Terminal verification
reconstructs seals, membership and fit arithmetic but does not run an
additional financial replay or 4,999-draw inference. The highest
accounted attempt took 2.423 s. Multiplying that plus the slower
terminal average of .3015 s per artifact by 5,400 projects 14,712 s.
The slower whole-pilot wall time scaled linearly gives 14,728 s.
Both conservative projections exceed 14,400 s. Scaling worker averages
alone gives at most 14,082 s before external overhead, too little margin
for an official qualification claim. Keep the current proposed cap and
qualify a bounded runtime with adequate margin before approval. A
different cap requires an owner decision.

The largest artifact was 330,036 bytes. Its 5,400-fold projection is
1,782,194,400 bytes, under 2 GiB. The observed mix projects
1,646,709,600 bytes. The observed SQLite-to-artifact ratio applied to the
larger projection gives about 1.98 GB, under 3 GiB. These are small-pilot
projections, with a SQLite page ceiling proven separately. The
proposed 512 MiB Windows private-commit cap remains distinct from the
128 MiB working-set cap. Sampled scratch, rollback journals and working
set cannot attest exact hard quotas. Independently qualified exact
process-tree working-set and 512 MiB aggregate transient storage
enforcement are required before any official launch.

[Final raw resources](evidence/p1d_ir27_integrity_resources.json) ·
[Intermediate successful matrix](evidence/p1d_ir27_integrity_intermediate_resources.json) ·
[Archived canonical artifacts](evidence/p1d_ir27_integrity_pilot_artifacts.json.gz) ·
[Native host exercises](evidence/p1d_ir27_integrity_host.json)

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
