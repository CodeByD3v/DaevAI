# P1-C / W09 — Causal feature engineering specification and approval gate

**2026-12-26 repository status.** The owner approved the specification at
`b978c17e51c148e380311bd98f5f65f2ecea22bf`. PR #25 merged the implementation at
`803247334741b919ddedb011ec29e726bec4b1fa`. The original planning checkpoint and decisions follow.
[Merge and local evidence](P1C_CAUSAL_FEATURE_ENGINEERING_ACCEPTANCE.md#repository-merge)

**Status** Proposed on 2026-12-21. Independent review accepted the architecture, audit, definitions and fixtures in
`e7440c21236ddb0d762a18993ad4ab796e517a0b`. Clarifications C01–C05 are incorporated below. Application coding
requires final owner approval of the amended decisions.

## 1. Checkpoint and scope

GitHub `origin/main` was verified at `d076cceb6ab38268f739bb61ca225272976d398e`. PR #24 merged on
2026-12-20 at 13:45:36 UTC. Its final head `7770be050853fdb46974728c12c04485390c2652` has the same tree as the
merge. The accepted replay and tests were verified at `6fbd5d6e6ddffc95fd037ee2fedd3381a681673e`. That revision
passed 950 tests on disposable PostgreSQL with zero skips and 926 standard tests with 24 opt-in skips.
All four frozen trade and mark projections matched audited main. The acceptance record retains both
the initial disabled stress-trade timing overage and the passing isolated repeat. [PR #24](https://github.com/CodeByD3v/DaevAI/pull/24) · [P1-B evidence](P1B_PER_TRADE_DIAGNOSTICS_ACCEPTANCE.md#independent-review-follow-up)

On the pinned main checkout, the standard suite passed 926 tests with 24 PostgreSQL-only skips. A separate
run of the four frozen projections passed. These are baseline checks. The implementation fixtures and
performance gates below are proposals.

Provide one deterministic, versioned computation layer for event-time features on closed candles and
as-of funding evidence. Historical and incremental callers process the same observations by the same rules.
The proposed application acceptance concerns feature correctness and resource use on synthetic and separately
authorized development inputs. The initial research profile is 4h. The existing 1h EMA paper control,
`Bar`, entry/exit rules, P1-A replay and P1-B diagnostics retain their existing behavior and artifacts.

[Quantitative research design](02_QUANTITATIVE_RESEARCH_ENGINE.md#3-feature-engine-specification) defines the
provider concept. [Plan 11](11_RECONCILED_IMPLEMENTATION_PLAN.md) sets the minimum feature families.
[MODELING](../MODELING.md) and the [roadmap](../ROADMAP.md) contain a broader candidate catalogue.
[Protocol 12](12_RESEARCH_PREREGISTRATION_PROTOCOL.md) governs data access and future experiments.
[Audit 13](13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md#3-finding-register) owns outstanding findings.

## 2. Repository and source audit

| Current surface | Verified from source | Consequence for P1-C |
| --- | --- | --- |
| `features/`, `strategy.base.Bar`, `Strategy` | `features/` has only an empty initializer. `Bar` carries an opening timestamp, float OHLCV and nullable base taker-buy volume. Timeframe, network, quality, observation time and version are outside `Bar`. Continuity validation checks exact deltas and raises for any gap or duplicate. | Wrap or project `Bar` in a separate feature observation envelope. Keep the strategy contract. The engine needs stateful gap recovery and explicit clock eligibility at this separate boundary. [Feature package](../../features/__init__.py) · [Strategy contract](../../strategy/base.py) |
| Existing indicators | `EmaCrossStrategy` keeps isolated per-symbol state. It seeds EMA from the first close, initializes ATR using the first `n` true ranges after a predecessor, then applies Wilder smoothing. There is no standalone reusable indicator kernel or ADX in the audited production source. | Implement shared feature kernels once for batch and incremental. Reuse the true range and Wilder definitions. The proposed SMA seed for feature EMA is an explicit feature convention. Existing control indicators remain intact. [Control](../../strategy/ema_cross.py) |
| Stored trade candles and loaders | `candles` stores OHLC, base/quote volume, trade count, nullable taker-buy volumes, quality, contributing counts, provenance and recovered flag. Conflict upserts can replace the same key. No row-level ingress/availability or revision history is retained. Research SQL reads `COMPLETE`, projects into `Bar` and checks aligned coverage and symbol lifetime. | Historical close and `COMPLETE` describe the market interval and latest recorded quality. Neither proves when that version was available. By default the current table and replay loader alone cannot supply strict historical features. [Models](../../storage/models.py) · [Upserts](../../storage/repository.py) · [Replay loaders](../../backtest/data.py) |
| Market candles, repairs and aggregation | Forming updates and closed events are separate. The aggregator propagates quality and nullable taker-buy data from base bars. Recovered aggregates and REST backfill can produce complete bars after the fact. Persistence projects the latest row with no stored commit/availability clock. | A later recovery can be admitted by a later eligible decision or prospective run under the policy in §4. The repaired payload cannot be treated as the version known at its original close by inference from its provenance. [Events](../../market/events.py) · [Aggregation](../../market/candles.py) · [Backfill source](../../tools/backfill_history.py) |
| Exact funding and issues | `funding_settlements` keys include source/network and event `settlement_ms`. Regular rows carry rate, optional settlement mark and importer `observed_ms`. Conflict/Special issue rows also carry `observed_ms`. The importer timestamps observations while processing the fetched page. The existing replay loader selects by event time and discards observation times, and its compatibility mode can use snapshots or assumptions. | Eligibility needs evidence of when the selected consumer had the regular rate, any issue and knowledge of the currently due settlement. Import time is an earliest possible local time for that observation, with no proof of commit or venue first publication. Old event times, live indicative/snapshot rows and assumed funding cannot supply this feature. [Importer](../../tools/backfill_funding.py) · [Settlement persistence](../../storage/repository.py) · [Replay loader](../../backtest/data.py) |
| Open interest | `open_interest` stores symbol, timestamp, quantity and a notional column. The rotating poll stamps the cycle's time before sequential REST responses. The current path defaults absent quantity to zero and stores zero for unsupported notional. Persisted rows lack receipt time, network identity and revision history. Poll spacing varies. | Conditional only. Cycle times and default zeros cannot establish the availability or validity of historical OI samples. Coverage, units, reset evidence and later receipt must be qualified before a delta can be enabled. [Poller](../../market/market_service.py#L930) · [Models](../../storage/models.py) |
| Universe and instrument lifetime | `symbols` keeps mutable latest status/classification, nullable onboard/delivery dates, first and last seen. Existing coverage clips by stored onboarding/delivery values and does not infer delisting from last seen. The loader selects dates directly, so it supplies no independent check against a delivery placeholder. `collection_runs` tracks network at run level, while candle, mark, OI and symbol keys omit network. | Use an explicitly bound dataset and timestamped lifetime/eligibility evidence where available. There is no reconstructible all-symbol historical membership timeline or per-row network proof from the current tables. [Models](../../storage/models.py) · [Coverage](../../backtest/data.py) · [Universe](../../backtest/universe.py) |
| Mark, trade and other research inputs | Historical mark klines are separate from trade candles. Point mark/index and trades are stored separately, with different cadence, timestamps and retention. Public research docs also describe incomplete liquidation coverage and absent order-book history. | These inputs cannot stand in for trade candles, availability metadata, BBO/depth, or exact venue or ownership evidence. [Models](../../storage/models.py) · [Modeling inventory](../MODELING.md#3-data-inventory-and-caveats) |

This is a source audit. It sampled no production or protected data and measured no venue coverage or historical
latency. Synthetic fixtures provide complete availability envelopes. An approved development source needs
an observable receipt/visibility boundary and explicit dataset binding. A historical cut with only latest
rows reports insufficient point-in-time evidence.

### C01. Historical availability and research qualification

Latest-row historical tables retain the version visible at extraction. For a repaired or revised row, the
original version, its delivery time and the time each consumer could have read it may all be unknown.
Freezing those rows in an immutable snapshot makes the extraction reproducible. Missing historical availability
remains unknown after the freeze. Event time, closure status, import time and extraction time each retain their
own meaning. Assign consumer availability only from evidence of visibility at the declared reader.

| Evidence and use | Admission and reporting |
| --- | --- |
| Strict point-in-time research | Each required observation, revision and eligibility fact has admissible consumer-availability evidence as of the profile's cutoff. Unknown times yield missing features or insufficient coverage. Strict feature qualification is one prerequisite. Confirmatory use also requires the registered dataset, hypothesis, holdout and review gates in protocol 12. |
| Authorized non-confirmatory exploration | Register the purpose, source, allowed development bounds and limitations separately. A latest-row availability audit or retrospective event-time calculation belongs to that authorized exploratory record and carries a non-confirmatory label. P1-C applies the same strict feature engine to any admitted subset with real availability evidence. Rows lacking proof remain unavailable to the feature provider. There is no fallback clock, automatic downgrade or compatibility path that assigns artificial historical timestamps. |
| Synthetic development | A fixture can declare event, observation, receipt and visibility times by construction. Its outputs carry the synthetic evidence class and serve engineering tests. |

The follow-up below registers evidence work against existing packages. Each package needs its own approval
before instrumentation or qualified research. P1-C changes no production schema or collector.

| Follow-up owner | Evidence to deliver | Acceptance of that later work |
| --- | --- | --- |
| F06 and F07 data qualification | Propose an authorized prospective capture that distinguishes source event and observation, receipt time, version identity and supersession, and consumer-visible time for each selected record. Cover repairs, funding issues, clock source and uncertainty, restart and venue/network binding. | Trace selected candle and funding versions across these clocks. Report who could read each version and when. Retain discrepancies, missing evidence and unqualified sources explicitly. |
| F12 / P1-D snapshot retention | Retain the exact normalized observations, availability and revision evidence, authorization and pins in a bounded immutable research snapshot. Include a separate exploratory designation when applicable. | Reproduce strict as-of cuts from retained evidence. Verify that a snapshot of latest rows alone continues to lack historical availability qualification. Enforce holdout authorization at the actual loader/export boundary under protocol 12. |
| F10 / P3-A and later integration | Measure receipt-to-consumer latency and availability at the eventual replay or paper interface on authorized evidence. Register the decision lag, deadline, consumer clock and late-data policy against those observations. | Demonstrate parity and abstention at documented cutoffs, including restart and late arrival. Any paper integration requires its separate gate. |

[Research access protocol](12_RESEARCH_PREREGISTRATION_PROTOCOL.md#5a-power-placebo-controls-and-holdout-enforcement) · [Package ownership](11_RECONCILED_IMPLEMENTATION_PLAN.md#p1-c-follow-up-evidence)

## 3. Proposed versioned feature inventory

The proposed feature set is `p1c.closed_trade.v1`. An identifier below ends in `.v1`. Parameter sets and
the exact ordered feature registry are part of the manifest. `t` denotes the current eligible closed candle,
`C/H/L/V/B` refer to close/high/low/base volume/base taker-buy volume, `n` is a period and `k` is a lag.
Continuity is on exact UTC candle keys. Timeframes map to the existing 1m, 5m, 15m, 1h and 4h widths.

| # | Mandatory feature | Formula and units | Input, warm-up and validity | Compute / state |
| --- | --- | --- | --- | --- |
| 1 | `close_return_1.v1` | `(C_t - C_(t-1)) / C_(t-1)`, signed fraction | 2 consecutive closed trade candles, finite positive closes. Current candle eligible. | O(1) / shared close ring |
| 2 | `close_return_6.v1` | `(C_t - C_(t-6)) / C_(t-6)`, signed fraction | 7 consecutive closed trade candles. Six bars are 24h only in the 4h profile. | O(1) / O(k) close ring |
| 3 | `atr.v1` | Wilder mean of `TR_t = max(H_t-L_t, abs(H_t-C_(t-1)), abs(L_t-C_(t-1)))`, quote price units | Default `n=14`. Seed the first `n` transitions by arithmetic mean, first available after `n+1` bars. Valid flat history can yield 0. | O(1) / O(1) |
| 4 | `atr_pct.v1` | `100 × ATR_t / C_t`, percentage points | Same ATR state, finite positive current close. | O(1) / shares ATR |
| 5 | `ema_slope.v1` | `(EMA_t - EMA_(t-1)) / EMA_(t-1)`, signed fraction per bar. `EMA_t = EMA_(t-1) + [2/(n+1)] × (C_t - EMA_(t-1))`. | Default `n=20`. Seed EMA with mean of first `n` closes. First slope after `n+1` candles. Positive finite reference. | O(1) / O(1) |
| 6 | `adx.v1` | Wilder-smoothed directional strength, 0–100 index points. See below. | Default `n=14`. At least `2n` valid contiguous candles, including `n` consecutive defined DX samples after directional smoothing initializes. | O(1) / O(1) |
| 7 | `relative_volume.v1` | `V_t / mean(V_(t-n) … V_(t-1))`, dimensionless multiple | Default `n=20`, `n+1` valid volume samples. Prior-only denominator must be positive. A zero current volume is measured zero if the reference is positive. | O(1) amortized / O(n) |
| 8 | `taker_buy_imbalance.v1` | `(2 × B_t - V_t)/V_t`, signed fraction in [−1, 1]. Evaluate as `2 × (B_t/V_t) - 1`. | One eligible closed candle. Require finite `V_t>0` and `0≤B_t≤V_t`. Null buy volume or zero total volume gives unavailable. Equal buy and sell volumes give measured zero. | O(1) / O(1) |
| 9 | `donchian_upper.v1` | `max(H_(t-n) … H_(t-1))`, quote price units | Default `n=20`. Require `n` valid prior bars and an eligible current decision candle. Exclude the current bar even when it breaks the prior range. | O(1) amortized / O(n) |
| 10 | `donchian_lower.v1` | `min(L_(t-n) … L_(t-1))`, quote price units | Same prior-only semantics as upper bound. | O(1) amortized / O(n) |
| 11 | `settled_funding_rate.v1` | Rate of the latest regular expected settlement due at or before `D`, signed fractional rate per settlement | One source-bound regular rate plus as-of schedule/issue coverage for the current due key. Require finite rate and verified availability `≤D`. Price is optional because this feature uses only rate. Missing expected settlement, unknown schedule or known issue yields null. | O(1) for an ordered admitted due stream / O(1) per symbol |

For ADX, `up=H_t−H_(t-1)` and `down=L_(t-1)−L_t`. Use `+DM=up` when `up>max(down,0)` and
`−DM=down` when `down>max(up,0)`. Set the corresponding term to zero in every other case. Equal
positive moves yield zero in both directions. Seed the smoothed TR and DM with arithmetic means of their first `n` transitions.
For Wilder updates use `x_t=x_(t-1)+(sample−x_(t-1))/n`. If smoothed TR and the directional sum are
positive, `DI± = 100 × smoothed_DM± / smoothed_TR` and
`DX=100 × abs(DI+−DI−)/(DI++DI−)`. Seed ADX as the mean of the first `n` consecutive defined DX samples.
Then apply the same Wilder recurrence to DX. An undefined DX clears the ADX seed and smooth value.
Direction and TR smoothing may continue on valid price inputs. An equal positive pair of DI values yields a
measured DX of 0. Flat zero-denominator input yields null ADX, with reason `zero_denominator`.

The simple return convention is proposed for v1. Doc 02 also lists log returns and ROC as candidates.
The v1 EMA seed, ATR scale, ADX undefined-denominator behavior, prior-only volume window and funding
freshness are explicit approval decisions. Use a new feature version for incompatible formula, scale,
initialization or availability changes. Distinct approved parameter profiles retain distinct manifest digests.

| Candidate family | Classification | Conditions or disposition |
| --- | --- | --- |
| Prior-reference distance | Conditional W09 follow-up | Donchian distance can use the v1 prior bounds and an eligible current close. UTC day open needs a registered timeframe/boundary. Candle VWAP needs matching base and quote observations, qualified quote-volume coverage and positive total volume. Register the reference and tolerance under W09 before a separate version proposal. |
| OI change and resets | Conditional W09 follow-up | Require F07 availability/coverage evidence, trustworthy per-response receipt, source/network and units, a declared lag and maximum sample age/skew, and reset/lifecycle evidence. Missing/stale/reset samples yield null and start a new comparison segment. Add a separate versioned W09 design after qualification. |
| Cross-sectional relative strength | Conditional W09 input to P1-E / W10 | Require F07 as-of membership and synchronized eligible observations, and F12 retention of the evaluated cohort. Register deadlines, minimum completeness and equal-value ties before including a versioned cross-sectional feature or running the P1-E hypothesis. |
| Funding change and z scores, mark/index/last divergence, quote turnover or signed-flow extensions | Deferred research candidates | Funding extensions require F06 and qualified settlement sequences. Divergence and flow extensions require F07 evidence of comparable clocks, units and coverage. Exact source/feature contracts require separate approval. |
| Realized volatility, RSI, broader trend, structure and regime families | Deferred research candidates | Retained under the doc 02 catalogue. Require a preregistered research use case and a versioned causal formula. V1 delivers only the registered ATR, EMA slope, ADX, returns, volume and Donchian measures. |
| Liquidation clusters, multi-venue basis, depth/BBO, whale/owner identity, wallet, order-book, news and paid feeds | Deferred or out of scope | Depth/BBO and order-book research remain separately conditional on a supported collection design. The existing limitations on liquidations, whale/ownership evidence and basis remain. The v1 scope excludes new feeds, paid data and collection design. |

This disposition carries forward doc 02 and doc 11. The v1 registry contains the same 11 mandatory implemented
features. A feature's schema presence is independent of its availability on a given decision or its inclusion
in a consumer's required mask. [Research catalogue](02_QUANTITATIVE_RESEARCH_ENGINE.md#3-feature-engine-specification) · [Sequencing](11_RECONCILED_IMPLEMENTATION_PLAN.md)

## 4. Decision clock, availability and continuity

### C02. Cutoffs, transport watermarks and profiles

| Clock | Contract |
| --- | --- |
| Market event `event_ms` | For a candle, its completed interval boundary. For funding, the exchange settlement timestamp. Other samples carry their own event timestamp where evidenced. Event timestamps alone establish ordering in market time. |
| Candle interval | `[open_ms, close_ms)` with `close_ms=open_ms+timeframe_ms` on the UTC grid. Normalize an inclusive venue close-time convention to this boundary. Forming candles are ineligible. |
| Observed `observed_ms` | Evidence of when the source or importer observed a version. Store with its clock/meaning. If required evidence is absent there is no eligibility claim. |
| Available `available_ms` | Earliest proven time that the declared consumer could read this version from the selected source. For a received event this means usable receipt. For a database consumer it includes visible commit or equivalent evidence. Require `event_ms≤observed_ms≤available_ms` on the normalized clock. Future-dated or contradictory evidence fails closed. A later backfill uses its actual proven availability. |
| Decision cutoff `D` | Scheduled at `close_ms + decision_lag_ms`, with a fixed lag and `0≤lag<timeframe_ms` for each timeframe in the profile. An observation available exactly at `D` is eligible if delivered before the seal. Processing and extraction times leave `D` fixed. |
| Replay transport watermark `W` | Inclusive frontier asserting delivery of all availability-ordered envelopes through `W` for the declared scope and stream. `W≥D` and resolved equal-time groups are required before sealing `D`. The frontier may advance well beyond the historical decision during replay. All value and eligibility joins still filter by `available_ms≤D` and `event_ms≤D`. The watermark records transport progress separately from historical observations and candle closure. |

Require both `event_ms≤D` and `available_ms≤D`. The current decision candle is the registered candle
closing at `D−decision_lag_ms`. Consume prior-reference features before
appending the current high/low/volume. Candle-derived values require an eligible current candle. Funding is
reported independently and can remain available during a candle gap, but callers needing a current candle abstain.

Zero lag is the approved synthetic/default computation convention. It supplies no live timing evidence.
Real research and eventual paper integration must preregister and justify the lag, reader visibility
evidence, timestamp precision, late/equal-time handling and watermark policy for the declared source. A
later replay watermark can show that delivery of the earlier slice is complete. The earlier eligibility
cutoff stays fixed, including for market events with old timestamps, funding issues and repaired candles.

The v1 registry always computes or explicitly marks each of its 11 features unavailable. A consumer profile
has its own ID and version, required-feature mask and quality gates. Use registry order when serializing the
mask. When a required value or quality gate is missing, produce `ABSTAIN` and its named causes. A consumer
can inspect the otherwise valid snapshot, including unaffected values. A fatal input rejection produces no
usable snapshot and takes precedence over mask evaluation.

| Acceptance profile | Required mask | Expected behavior on eligible synthetic fixtures |
| --- | --- | --- |
| `candle_only.v1` | `close_return_1.v1`, `atr.v1`, `atr_pct.v1`, `relative_volume.v1` | After warm-up, optional missing funding and taker buy yield two nulls. The required candle results remain valid and the profile is eligible. Missing required volume or an invalid OHLC candle causes abstention. |
| `funding_dependent.v1` | The same four candle features plus `settled_funding_rate.v1` | With the same candle outputs and a missing regular settlement, abstain with that feature and its reason. When the qualified rate arrives at or before an eligible cutoff, a valid rate of zero satisfies the mask. Missing optional taker buy still affects only imbalance. |

These masks are acceptance control cases, with no implied model or trading profile.

### C03. Ingestion and failure boundaries

Normalize records in availability order, with admitted records at the same time resolved as a group.
Out-of-order market keys are permitted when availability ordering is valid. An older availability claim after
its frontier is sealed is a transport/evidence violation. Resolve identical duplicates deterministically
and use only versions whose selection evidence passes the current cutoff. A batch reader may use a bounded
ordered merge of authorized streams. Sort or group only bounded input buckets. A record between a decision
and the watermark remains pending for a later eligible decision or is consumed as a late notice.

For a candle identity, identical duplicate payloads and scope/dataset identity collapse to the same admitted
version, with earliest proven availability and a stable evidence-identity tie-break at equal times. Conflicting candidates for the same key require an explicit
same-source revision chain or attested selection with its own availability, otherwise the key is unusable.
Apply an evidenced repair offered before the key's decision seal if it is the selected eligible version.
After a key is sealed, later copies, repairs and conflicts never rewrite its outputs or silently splice new
history into the live recursive state. A missed candle is a gap for that feature stream. Recovery starts with
the next eligible current candle. A separate later evaluation may use records that were actually available by
its own cutoffs under a separately recorded stream configuration. Retain after-seal repair notices outside
earlier snapshot fingerprints.

For funding, an authorized availability envelope must identify the latest expected due key using schedule and
coverage evidence already known at `D`. A later settlement cannot supply the expected key retrospectively.
For irregular venue intervals use the eligible schedule transitions, with no implicit 8h grid. When the current
due key changes, invalidate the prior value until the new regular rate and coverage are eligible. A conflict or
Special issue visible at `D` blocks that key from that decision forward. A later-learned issue leaves earlier
snapshots frozen. If the due schedule or coverage is unknown, or the expected key is absent, report null.

| Condition | Value and recovery contract |
| --- | --- |
| Insufficient warm-up | Null affected values with `warmup`. Count accepted contiguous bars or transitions for the feature's own window. A previous valid value is not forwarded. |
| Missing, incomplete or legacy UNKNOWN candle, invalid price or OHLC relation | `missing_candle`, `incomplete_candle`, `unknown_candle_quality` or `invalid_ohlc`. Require finite positive OHLC and `L≤min(O,C)≤max(O,C)≤H`. An unusable core candle resets candle feature state at the seal. Rewarm from the next valid bar. |
| Missing/invalid volume or missing/invalid taker buys | Missing/negative/nonfinite base volume invalidates volume features and restarts the relative-volume window. Unknown/invalid taker-buy volume affects only imbalance. A real zero volume stays in valid volume history. A zero denominator emits null with a named reason. |
| Conflicts and repairs | Unresolved same-key conflict makes that key unavailable with `conflicting_observation`. Qualified selected versions record provenance and `recovered` where present. After-seal evidence is handled as above. Revisions never modify earlier artifacts. |
| Non-finite computation | Reject non-finite input at its field boundary. A non-finite derived value emits `nonfinite_arithmetic` and preserves unaffected finite outputs. Clear only damaged recursive/rolling state and reacquire its documented warm-up. A final finite-value validation prevents invalid serialization. |
| Listing and delivery | Enforce an attested interval `[listed_from, tradable_until)` when known at `D`. Accept a candle only if its entire interval belongs to the listing window and its decision is eligible. Use only attested terminal times for delivery eligibility. Report `lifetime_unverified` when unknown. A caller requiring membership evidence abstains. Reset state between attested instrument generations. |
| Network and source | A provider binds one approved venue/network and dataset namespace. Reject cross-network/source substitutions and incompatible instrument identity, stamps, manifest or decisions. Never merge testnet and mainnet observation state. Synthetic fixtures have a distinct evidence class and no research qualification. |
| Conditional OI | A future OI feature must reject a stale, missing, conflicting or reset sample and refrain from stale carry-forward. V1 consumes no OI values. |

| Failure boundary | Required disposition |
| --- | --- |
| Invalid isolated field on a valid candle key | Emit null for dependent features and retain unaffected features and keys. Missing or invalid base volume resets the volume window and disables imbalance for that candle. Invalid taker-buy data disables only imbalance for that candle. Invalid funding rate or missing as-of funding evidence affects the funding feature for that symbol. |
| Unusable candle key within an admitted stream | If a candle identity and slot can be determined inside the approved scope, treat a malformed core observation, missing key, invalid quality or unresolved active-key conflict as a gap at that key's seal. Reset candle state for that symbol/timeframe and keep independent funding and other candle keys usable. An off-grid timestamp cannot be snapped to a valid key. Its expected slot follows the missing-candle rule if no valid candle arrives. |
| Timely revision or late/conflicting observation | A timely, evidenced revision may replace a candidate for the unsealed key. Unresolved conflict yields `conflicting_observation` local to that key. A genuinely late candle version, whose proven availability exceeds its own decision cutoff, records a bounded notice and never mutates sealed state. A funding issue observed late affects the attributable due key only at eligible future decisions. |
| Stream-fatal ordering, watermarks or bounded-buffer integrity | Abort the offending input stream if availability regresses, an observation arrives behind an inclusive watermark, its normalized envelope cannot be ordered safely, or the source breaches its permitted lookahead/aggregate buffer. Preserve already emitted snapshots. Dependent later features report `input_stream_failed` or the request returns a typed rejection if a usable decision cannot be sealed. Independently bound healthy streams may continue. Report the failed stream and cutoff with bounded diagnostics. |
| Provider-wide authorization or identity failure | Reject the requested scope before opening or iterating its source if purpose, interval, symbols, timeframe, dataset pin or network/source claims disagree with the authorization. A provider-wide identity contradiction discovered after opening aborts the whole provider and prevents qualification of that run. Previously emitted bytes can be retained as failure evidence. |

Validate the request and immutable authorization metadata, including the full warm-up and any funding
read bounds, before invoking the source factory, opening a cursor or pulling an iterator. Use a fail-closed
allowlist for synthetic and separately approved development scopes. Requests reaching a protected interval
are rejected before any callback or read. Feature-envelope checks cover this proposed feature boundary.
F12 / P1-D remains responsible for enforcing holdout access across the actual database, snapshot and export
loaders. Later contradictions receive defense-in-depth rejection even if preflight metadata had matched.

## 5. Public interface and provenance

Keep the doc 02 `FeatureProvider.snapshot(symbol, timeframe, decision_ms)` lookup shape. A provider instance
is bound to one manifest, venue/network and authorized scope. The proposed `FeatureSnapshot` is immutable and
has the following contract.

| Field | Proposed type and rule |
| --- | --- |
| `symbol`, `timeframe`, `network` | Canonical strings. Identical symbols on different networks have distinct provider namespaces. |
| `decision_ms`, `feature_set_version`, `manifest_sha256` | Integer UTC ms, version string, and digest of the ordered feature manifest. |
| `values` and `status` | Ordered immutable tuples in registry order. Values are finite binary64 or null. Per-feature status contains `valid` or `unavailable`, stable reason codes and an optional feature dependency reference. Zero is distinct from null. An ordered name-to-value view can be exposed without letting callers change registry order. |
| `max_available_ms` | Maximum availability of the actual admitted evidence used for value and quality decisions, including effective boundary/issue evidence. Null means no admitted evidence. Sanity-check `≤decision_ms` before returning. Preserve feature-level maxima as applicable. |
| `quality_flags`, `input_provenance`, `snapshot_sha256` | Sorted stable flags, registered dataset-scope identity, decision cutoff and per-feature dependency descriptors, and a checksum of the canonical snapshot payload. Each descriptor identifies input families, stream and source, first and last dependent key, count/recursive segment and declared availability evidence. |

A fatal shape, scope, clock, manifest, or integrity error returns no usable vector and raises a typed
`FeatureSnapshotRejected` with a stable reason. An eligible decision with partial evidence may return a
snapshot with named nulls. The declared feature/quality requirements of a downstream caller determine
`ABSTAIN` for any required null or insufficient eligibility. The feature provider never issues a trade or
substitutes a value. Query only the exact decision from the incremental provider's most recent sealed snapshot
per key. A historical caller uses the batch iterator or its own authorized retained output. No unbounded
in-memory snapshot cache or implicit earlier lookup.

### C03. Ordering and stable identity

Emit decisions in ascending order by `(decision_ms, canonical_symbol, timeframe_ms, canonical_timeframe)`
within the bound provider. Compare canonical symbols and timeframe labels by UTF-8 byte order. For example,
`A/1h`, `A/4h`, `B/1h` is the canonical order at a common cutoff. Wait until all relevant healthy streams can
seal that cutoff, resolve equal-time records by their stable evidence identities, and drain the group before
emitting a later decision. Preserve the same order for recorded key-local rejections, when applicable. Cross-network
outputs belong to separate provider namespaces.

The versioned manifest includes registry order, formulas/versions, parameters, clock and quality policy,
required feature mask, timeframe widths, numerical convention, and admitted source/evidence classes. A
dataset-scope ID hashes a canonical descriptor of the registered dataset ID, evidence class, venue/network,
source identity, authorization ID, allowed symbols/timeframes and fixed authorized intervals, and provenance
policy version. These are declared independently of rows seen, latest event time, runtime extraction bounds
or transport watermark. Appending future observations inside the same authorized scope preserves the ID.
Changing the registered scope or authorization creates a distinct scope ID.

The snapshot digest includes the static manifest and dataset-scope ID, the decision identity and its as-of
dependency proofs, values, nulls and flags. Include only evidence that could affect this decision under
the applicable cutoff. Whole-input hashes, transport watermarks and future/late-feed notices belong to
separate run provenance. Appending future-available observations inside the same scope preserves historical
snapshot bytes and hashes. F12 remains the package for retaining the actual rows and evidence.

Canonical serialization is UTF-8 JSON with fixed registry array order, sorted object keys, compact separators,
normalized positive zero and `allow_nan=False`. Normalize float conversion at one boundary and use Python's
round-trip binary64 JSON representation on the pinned runtime. Retain an explicit version for the encoding.
Do not round features for computation or compare them by display precision. Batch and incremental output
must be byte-identical on the accepted runtime, and independently computed fixtures use
`abs≤1e−12` or `relative≤1e−12` for ordinary finite values. Measure finite overflow behavior explicitly.

## 6. Proposed architecture and file boundaries

| Proposed file or area | Responsibility |
| --- | --- |
| `features/contracts.py` | Immutable envelopes, decision clock, snapshot/provider protocol, typed rejection and reason codes. Accept `Bar` as value data without changing it. |
| `features/registry.py` | Ordered approved definitions, defaults, config validation, required-feature profiles and versioned manifest identity. |
| `features/indicators.py` | Shared rolling/recursive arithmetic and reset primitives. Same update order for all callers. No EMA strategy callbacks or import of its mutable `_SymbolState`. |
| `features/engine.py` | Bounded incremental state keyed by admitted symbol/timeframe inside one bound provider, per-decision sealing and optional family missingness. Emit completed snapshots as a stream. |
| `features/inputs.py` | Common availability/scope validation and bounded merge of normalized sources. Synthetic and authorized inputs must arrive with evidence already attached. No existing DB loader, production writer or collector changes. |
| `features/manifest.py` | Deterministic manifest and snapshot encoding, bounded provenance digests and version dispatch. |
| `tests/test_p1c_*.py`, a synthetic development benchmark, and separate acceptance/traceability docs | Exercise the matrix below and retain exact revision, seed, parameters, timings and hashes. |

The incremental path executes one shared observation update and one seal per decision. The historical path
adapts a bounded ordered input iterator to the same functions and yields snapshots without retaining prior
outputs. State uses finite binary64 at the feature boundary, fixed rings for close and volume, monotone
deques for Donchian values/availability where needed, and scalar accumulators for EMA, ATR and ADX.
Initialize means using bounded normalized accumulation. Use one deterministic update order thereafter.
Use positive-denominator and finiteness guards before publishing values. Use monotone max tracking for
bounded availability windows and scalar maxima for recursive segments. Provide per-stream rolling SHA-256
commitments over accepted evidence in causal order, with segment or window boundary references and counts.
A prefix commitment covers the admitted stream through its declared cutoff. It complements the descriptor of
the dependent window. Avoid rescanning an entire prefix per snapshot.

The proposed parameter cap is 256 bars per rolling period/lag, one active generation per key and up to
2,000 scoped symbol/timeframe keys per provider. Admitted sources provide sorted, watermarked input.
Bound retained input before storage as follows.

- **Candle input.** Two slots per key, for the unsealed decision candle and at most the next adjacent
  candle. Consume the current slot before advancing. Collapse identical copies on arrival. Retain at most
  four distinct candidate versions per candle identity, including any active candidate required to resolve
  a replacement. A fifth distinct candidate marks the routed key `revision_limit_exceeded` and discards
  its candidate payloads. That key then follows the continuity gap policy.
- **Funding input.** Per symbol/timeframe state retains the current expected due key and at most one next
  due key evidenced by the available schedule. Retain at most four distinct rate candidates per due key and
  bounded current/next schedule, coverage and issue state. Repeated issue notices collapse to fixed flags
  and evidence references. An overflow of distinct rate candidates marks the affected due rate unavailable
  and discards those candidates. Release obsolete due-key state as the schedule advances. An issue for a
  superseded key can be recorded as a bounded notice outside active feature state.
- **Ordered input.** Pull at most one lookahead envelope per authorized source iterator plus the declared
  slots. Apply backpressure by leaving later records in the source. If a source requires more buffering
  than the permitted envelope contract can support, fail that stream with `input_buffer_limit` before
  retaining excess payloads. Cap registered iterators by the provider's admitted key/family count. No
  unbounded repair, revision, funding or quarantine lists.

Provider memory is O(keys × sum of configured windows), with fixed per-key admission overhead and no growth
in the processed bar count. Rollback consists of removing the unused feature package from the research path.
The proposal covers application-local feature computation, with no persistent schema, environment defaults,
dependencies, collector hooks or operational services.

### C04. Numerical stability within the existing resource limits

Normalize valid inputs to binary64 once and protect every denominator. Evaluate mathematically equivalent
ratios with scaled operands where the direct evaluation could overflow or underflow at an intermediate step.
For ATR percentage, evaluate the final scaled ratio with exponent-scaled arithmetic or an equivalent
range-safe calculation. For example, use `frexp` mantissas and exponent differences, then apply the final
exponent with `ldexp`. Preserve representable results when an eager `100 × ATR` would overflow or when an
unscaled ratio could underflow before multiplication by 100. Apply the same principle to intermediate
mean, range, directional and recurrence calculations used by the registry. Check finiteness of
the final result and each retained accumulator. Use the original formulas and tolerances. Do not clip values
or insert numerical sentinels into the series.

Use the bounded prior-volume ring with a reversible accumulator so adding and removing a dominant member
cannot erase smaller valid members. The proposed implementation uses the exact integer sum of admitted
binary64 volumes in units of `2^−1074`, updating by the exact departing and arriving contributions. With
at most 256 finite nonnegative binary64 samples the sum is bounded to 2,106 bits. The output ratio is
`(current_volume_units × window_count) / prior_sum_units`, rounded to binary64 at the end. Convert the
integer ratio without individually converting its potentially huge operands to float. A zero integer sum
identifies an actual zero reference. The design retains an O(n) ring and fixed-width arithmetic for the
registered cap. Arithmetic implementation and rebuild costs must meet §9.

Distinguish a detected damaged accumulator from a valid zero denominator. If its bounded ring is intact,
rebuild in deterministic order and use the resulting valid value. If required retained evidence is damaged,
clear only the affected family, emit null with `nonfinite_arithmetic` for overflow or an explicit
`damaged_feature_state` reason for inconsistent state, and warm up again from verified inputs. Leave other
features and keys available. A genuine final overflow remains unavailable. The fixtures compare against
independent exact or high-precision reference arithmetic using the approved tolerance and verify that
positive representable results remain positive.

## 7. Numerical fixtures

Use reduced periods for hand calculations and test the production defaults separately at both sides of the
first eligible step. Each fixture uses approved synthetic source envelopes. Fix all dates, grids and event
order. For the recursive fixture below, use `n=3` and contiguous closed candles with valid volumes and all
availability times at the declared decision. Opens may equal closes for this calculation.

| t | H / L / C | TR | +DM | −DM | ATR | Smoothed +DM / −DM | DX | ADX |
| ---: | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| 0 | 101 / 99 / 100 | — | — | — | — | — | — | — |
| 1 | 104 / 100 / 103 | 4 | 3 | 0 | — | — | — | — |
| 2 | 106 / 102 / 105 | 4 | 2 | 0 | — | — | — | — |
| 3 | 105 / 100 / 101 | 5 | 0 | 2 | 13/3 | 5/3 / 2/3 | 300/7 | — |
| 4 | 104 / 98 / 99 | 6 | 0 | 2 | 44/9 | 10/9 / 10/9 | 0 | — |
| 5 | 105 / 99 / 104 | 6 | 1 | 0 | 142/27 | 29/27 / 20/27 | 900/49 | 1000/49 |
| 6 | 108 / 102 / 107 | 6 | 3 | 0 | 446/81 | 139/81 / 40/81 | 9900/179 | 843100/26313 |

At t=3, ATR percentage is `1300/303` percentage points. At t=2 the seeded EMA of closes 100, 103 and 105
is `308/3`. At t=3 the EMA is `611/6` and slope is `−5/616`. At t=4 the EMA is `1205/12` and slope is
`−17/1222`. The first ADX is about 20.40816, and the first post-seed update is about 32.04120. The DX of 0
at t=4 is measured equality of positive directional indicators, while a completely flat sequence yields
ATR zero and unsupported ADX. [Existing control test location](../../tests/test_backtest_metrics.py)

| Fixture | Inputs | Expected outputs |
| --- | --- | --- |
| N01, returns | 100 → 110. Seven contiguous closes starting at 100 and ending at 110, with 110 also as penultimate close. | One-bar return 0.10 in the first sequence. In the seven-bar sequence six-bar return 0.10 and one-bar return 0. |
| N02, ATR and ATR percentage | The recursive table, a flat positive-price segment and an adjacent bar with previous close 100 and current range [95, 97]. | First TR requires the predecessor. First ATR at t=3 and expected Wilder values thereafter. ATR% at t=3 is `1300/303`. Flat supported ATR and ATR% are 0. The jump in price gives TR 5 even though the current high-low range is 2. |
| N03, EMA slope | The recursive table, including intermediate EMA states, and four equal closes. | First slope t=3 then the negative update at t=4. Supported flat slope is 0. |
| N04, ADX | The recursive table plus a flat path. In a separate DM fixture, previous range [99,101] and next range [97,103]. | First ADX at t=5, update at t=6. Equal DM expansions select neither direction. Zero TR or zero directional sum yields null and clears the ADX seed. |
| N05, volume | Prior `n=3` volumes 80, 110, 110 and current 150. Replace current with 0, then use three prior zero volumes. | 1.5, then measured 0, then null from unsupported reference. Changing current volume does not change the prior average. |
| N06, buy imbalance | Total 100 and buys 70, 50, 0, null, then 110. Separately use total 0. | 0.4, 0, −1, null `missing_taker_buy_volume`, null `invalid_taker_buy_volume`, and null `zero_denominator`. |
| N07, prior Donchian | Prior highs 101, 104, 103 and lows 97, 99, 98. Current high 110 and low 95. | Current references 104 and 97. After appending the current bar, next decision sees 110 and 95. |
| N08, as-of funding | One expected settlement at 14,399,000 ms. The 0.0001 regular rate becomes available at 14,400,001 ms. Seal decisions at 14,400,000 and 28,800,000 ms with no later expected key in that interval. Another test shifts availability to exactly the first cutoff. | First decision has null `missing_funding_settlement`, next has 0.0001. Exact-boundary case uses the rate if delivered before the seal. A newer missing expected key prevents stale carry. Known issues block the associated key from their availability boundary. |
| N09, gap and recovery | Replace t=3 with missing, incomplete or UNKNOWN. Admit t=4 onward. Replay a repair of t=3 after its decision seal. | Original t=3 and subsequent warm-up snapshots remain unchanged. With `n=3` the next ATR and EMA slope first become valid at t=7 if t=4…7 are valid. ADX first eligible at t=9 with defined DX. One-bar return can recover at t=5 and one-bar imbalance at t=4. |
| N10, required masks | Warm both acceptance profiles with valid closes, ATR and base volume. At one seal omit funding and taker buy. At the next seal deliver a valid zero rate for the current due key. Separately drop required base volume. | The candle-only profile remains eligible at the first seal, the funding-dependent profile abstains and common candle values agree. The funding profile becomes eligible with measured rate zero even if taker buy is still null. Both abstain for missing required relative volume without losing valid price features. |
| N11, later transport watermark | Use N08 with `D=14,400,000` and funding availability `D+1`. Replay with `W=D` and with `W=28,800,000` at the seal. Supply a repaired candle at `D+1` and add a funding issue at `D+1` in a separate variant. | All earlier snapshots have identical values, flags, maximum availability and fingerprints. At the later eligible decision the funding rate is valid in the no-issue case and blocked in the issue case. The candle repair beyond its own cutoff follows the late-notice policy. |
| N12, ATR normalization | With `n=1`, previous close `1e308` and a valid candle with H `1.6e308`, L `4e307`, O=C `1e308`. Separately use positive close and low `1e−300` with the same high and the same small previous close. | First ATR ≈ `1.2e308` and ATR% ≈ 120. A multiply-first implementation would overflow. In the second candle the normalized result truly exceeds binary64, so ATR remains finite, ATR% is null and the valid zero close return is retained. For the ratio helper, a minimum positive subnormal scaled by `100/100` remains that subnormal. |
| N13, volume expiry and large sums | With prior window `n=3`, consecutive volumes `1e308, 1, 2, 3, 4, 5`. Separately use three prior volumes and one current volume each `1e308`. | At current volume 3 the ratio is positive and near `9e−308`. When the large observation leaves the prior window, the reference mean is 2 and the ratio is 2 at volume 4. Then mean 3 gives `5/3`. The all-large window yields exactly 1 despite a binary64 sum overflowing. |
| N14, damaged state | Inject a detected inconsistent volume accumulator after a transported outlier expires, first with an intact bounded ring and then with irrecoverable ring evidence. Test damaged recursive state separately. | Rebuild the intact ring to reproduce N13. Unrecoverable damage emits the feature-local reason and restarts only that warm-up. On sufficient new valid inputs the feature recovers. Other snapshot values and unaffected symbol/timeframe outputs match the control. |

The fractions above were cross-checked with independent rational arithmetic during specification review.
No feature implementation, end-to-end features or resource thresholds have been exercised at this stage.

## 8. Acceptance and traceability plan

The following numbered scenarios are planned assertions. Store the final scenario-to-test links and actual
outcomes in a separate implementation acceptance record.

| ID | Requirement | Planned assertion and entry point |
| --- | --- | --- |
| A01 | Mathematical correctness | `test_p1c_indicators.py`, N01–N07. Assert every derived value independently, initialization and first update for both reduced and default periods. Check scale, direction and observed zero. |
| A02 | Historical and incremental equivalence | `test_p1c_equivalence.py`. Compare exact snapshot values, masks, provenance timestamps and digests for the same synthetic envelope stream under batch and incremental chunking changes. Cover asynchronous funding and multiple keys. |
| A03 | Prefix invariance | `test_p1c_equivalence.py`. Freeze each historical prefix by decision and bytes. Append arbitrary future bar, funding, issue, listing and revision envelopes with availability after the cutoff, including old market timestamps reported late. Extend the read within the same authorized scope, change its whole-input hash and advance the watermark. Assert exact dataset-scope ID and historical snapshot bytes, status, order and hashes. A different registered scope must produce a different ID. Repeat with retained seeded timelines and varying cutoffs. |
| A04 | Future-data poisoning | `test_p1c_equivalence.py`. Include enormous future values, future closed/ongoing bars, future funding with early event times and later as-of metadata. A future revision cannot change earlier features, eligibility or provenance. The current candle affects trailing/current features only after it is eligible and leaves prior Donchian unchanged. |
| A05 | Availability and clock boundaries | `test_p1c_inputs.py`, N08 and N11. Test `D−1`, `D`, and `D+1`. Evidence delivered after the seal despite a claimed equal timestamp is rejected by the input ordering contract. Compare two replay watermarks spanning the same historical cutoff. Reject event/observe/available contradictions and open/future candle payloads. |
| A06 | Warm-up and continuity | `test_p1c_engine.py`. Check gap at first decision, invalid/unknown core bar, UTC grid/timeframe mismatch, exact default windows and first eligible recursive indicators. |
| A07 | Gap, repair and recovery | `test_p1c_engine.py`, N09. Rewarm by affected family, preserve valid funding during candle gaps, prohibit after-seal splicing, and compare the as-of result against a timely evidenced revision before the seal. |
| A08 | Missing versus zero | `test_p1c_indicators.py` and `test_p1c_engine.py`, N02–N06. Test optional volume/taker fields, zero volume, zero funding, zero denominator, false zero from unsupported observations, and positive reference. |
| A09 | Duplicate, out-of-order and conflicting inputs | `test_p1c_inputs.py`. Shuffle equivalent equal-time arrivals and verify identical snapshots, early deduplication and explicit conflict reasons. Try unproved supersession, a valid prior-dated event arriving after its seal, and an arrival behind an asserted watermark. Check the separate field, candle, stream and whole-provider failure outcomes against a healthy control. |
| A10 | Funding staleness and irregular coverage | `test_p1c_funding.py`, N08. Use known irregular schedules, unknown schedule, trailing missing settlement, conflict/Special during and after cutoffs, and nullable settlement prices. Reject snapshot/assumed rates as sources. Conditional OI is outside the feature registry. |
| A11 | Symbol, timeframe, lifetime and network isolation | `test_p1c_inputs.py` and `test_p1c_engine.py`. Replay the same symbol across timeframes and separate mainnet/testnet scopes, try a source substitution, and cover listing/delivery boundaries and unknown lifetime. Mutating one key leaves all others unchanged. |
| A12 | Stable manifest, canonical ordering and abstention | `test_p1c_manifest.py`, N10. Assert exact 11-feature registry for both masks, unchanged slot order and values across profiles, and abstention only for missing required values or quality evidence. Compare simultaneous decisions across symbols and timeframes under different arrival/chunk orders and process hash seeds. Change a formula version, parameter, mask and consumed record separately and check digest behavior. Reject mismatched manifests and a max availability above `D`. |
| A13 | Numerical stability and nonfinite arithmetic | `test_p1c_indicators.py`, N12–N14. Assert representable normalization despite avoidable intermediate overflow or underflow, large prior sums and volume expiry without cancellation, and recovery after damaged state. Compare to an independent oracle at the approved tolerance. Include malformed/nonfinite inputs, genuine final overflow, preserved unaffected features and strict finite serialization. |
| A14 | Bounded resources and buffer failures | Synthetic performance matrix and long stream in §9. Cross the candle/funding lookahead and revision caps independently with lazy iterators. Verify no excess retention, local revision-limit versus stream-fatal buffer handling, and progress for a healthy control stream. Measure resident state, peak RSS, throughput and latency against the existing limits. |
| A15 | Historical API and replay compatibility | Run original `Bar` and strategy tests, all four P1-B frozen projections, P1-A admission/artifact suite, and full standard/disposable PostgreSQL suites. Compare base report fixtures and mark/trade artifacts to pinned main on approved synthetic input. Application work adds no legacy import requirement or CLI behavior. |
| A16 | Authorization and historical qualification | `test_p1c_inputs.py`. Use a source-open/iterator spy and reject denied purpose, protected and out-of-bounds windows, including warm-up or funding reads, and mismatched provider identity before reading. Use a malicious iterator to exercise whole-provider rejection after an identity substitution. Verify freezing latest-row records without clock evidence keeps strict features unavailable and the separately authorized exploratory profile stays non-confirmatory. The tested boundary belongs to P1-C. |

| Clarification | Traceability additions |
| --- | --- |
| C01 | A16, qualification and absence of historical availability for immutable latest-row input. The prospective evidence handoff is registered in §2. |
| C02 | A05 and A12, N10 and N11. Verify separate profiles, optionality/abstention and the decision cutoff under later replay watermarks. |
| C03 | A03, A09, A11, A12, A14 and A16. Verify canonical order, append-stable identity and hashes, failure isolation and pre-read scope validation. |
| C04 | A13 and A14, N12–N14. Verify stable arithmetic, bounded state, recovery and unchanged performance limits. |
| C05 | A12 and A15 plus source review of the doc 02/doc 11 links. Verify the registry contains the same 11 outputs and excludes the conditional and deferred families. |

## 9. Proposed performance limits

Use deterministic synthetic OHLCV, explicit timing provenance, funding and issue examples. Reuse the P1-B
shape definitions of 15 × 720 hourly, 519 × 2,190 4h and 817 × 2,190 4h. Replay every registered decision
with the same envelopes, fixture seed, declared windows and exclusions through each path. Use a streaming
no-op driver over identical normalized input as the incremental peak-RSS reference. Separately time the
computation-only path and canonical artifact encoding/hashing into a bounded sink. Report fixture setup and any
load timings independently. One warm-up and five fresh measured workers per shape/path, with rotated order and
no simultaneous workload during timing. Record exact revisions, CPU/OS/Python, fixture seed, raw samples,
observations/decisions, throughput and output digests. These are proposed thresholds for approval.

| Measurement | Proposed gate |
| --- | --- |
| Historical batch throughput | On representative and stress, median ≥12,000 sealed symbol decisions/s for feature computation without serialization, and ≥6,000/s with canonical encoding and hashing. Small compute median ≤0.90 s after streaming startup. Verify every output, including null-valued snapshots. |
| Incremental decision latency | On representative and stress, median worker p95 ≤250 μs and p99 ≤1 ms for a single symbol decision, including the sealed candle's update and computation, excluding external I/O and output encoding. Report total timestamp-batch wall time separately. |
| Peak memory | Maximum process RSS uplift over the matched streaming driver ≤64 MiB representative and ≤96 MiB stress. Output batches and sorting are subject to the same measured limit. |
| Retained state | ≤64 KiB per active symbol/timeframe, including input slots and the most recent snapshot, measured at the 256-bar parameter cap. Confirm input cap behavior at 2,000 keys with a separate state stress test. |
| Long-history growth | Run 15 symbol/timeframe keys for 100,000 decisions per key with fixed dimensions and no retained outputs. Compare post-warmup samples at 10,000 and 100,000 decisions per key. Retained engine heap growth ≤1 MiB and maximum worker peak RSS uplift over the matched driver ≤16 MiB. Counts grow while ring/state sizes remain bounded. |
| Serialization and scaling | Equivalent paths and fresh reruns produce identical ordered bytes and digests. Doubling key count with per-key history fixed gives ≤2.5× elapsed feature compute time and ≤2.25× retained heap after subtracting fixed driver cost. Record actual numbers and any failed gate. |

P1-B measured local Windows results under its own replay/loading budget. That evidence provides workload sizes
and memory context only. P1-C adds no application path to the existing runner, so established P1-A/P1-B
limits still apply to any later integration change. Desktop measurements confer no ARM qualification.
[P1-B resource results](P1B_PER_TRADE_DIAGNOSTICS_ACCEPTANCE.md#resource-results)

## 10. Dependencies, owner decisions and implementation order

P1-C can address feature-level missingness and DAI-09's propagation of unknown data into feature eligibility.
It cannot create missing history. F06 still gates real settlement and venue qualification, F07 owns durable
historical coverage, and F12 / P1-D owns retained, immutable inputs. F01–F03 and other P2-A financial
durability and account-isolation items, M01 collector memory, F05 release/ARM/restore, F10 / P3-A paper parity,
ASTSUSDT coverage and economic/prospective qualification remain assigned open work. No action is proposed
on production, protected holdout data, deployments, backfills, model training, profitability tuning or paid feeds.

| ID | Owner decision requiring approval |
| --- | --- |
| D1 · Qualification and access | Approve strict consumer-availability evidence and pre-read authorization. Latest-row inputs with unknown visibility remain insufficient for strict replay, including under immutable retention. Separately register explicitly authorized, non-confirmatory exploration. Route prospective visibility evidence through F06/F07, F12 and F10. [C01](#c01-historical-availability-and-research-qualification) |
| D2 · Feature definitions and numerical behavior | Approve the existing 11-feature registry, versions, defaults and 4h research profile. Preserve formula and tolerance contracts with range-safe normalization, an exact bounded prior-volume accumulator and feature-local recovery. [Registry](#3-proposed-versioned-feature-inventory) · [C04](#c04-numerical-stability-within-the-existing-resource-limits) |
| D3 · Clock and recovery | Approve zero lag as the synthetic/default computation convention, mandatory registration of a justified real decision lag and availability policy, independent transport watermark, equality-before-seal and forward-only repair. Retain the latest expected funding policy. [C02](#c02-cutoffs-transport-watermarks-and-profiles) |
| D4 · Consumer and provider contract | Approve the mask and abstention contract, canonical output order, stable scope IDs and historical fingerprints, typed failure boundaries and immutable snapshots. The case profiles are candle-only and funding-dependent. [Profiles](#c02-cutoffs-transport-watermarks-and-profiles) · [C03](#c03-ordering-and-stable-identity) |
| D5 · Limits and verification | Approve the original quantitative resource limits and benchmark matrix, bounded candle/funding/revision slots, strict serialization, and the amended acceptance assertions. Review any measured breach before changing limits. [Resource limits](#9-proposed-performance-limits) · [Traceability](#8-acceptance-and-traceability-plan) |
| D6 · Scope and roadmap | Approve the registered conditional and deferred dispositions. Reference distance, OI change/reset and cross-sectional relative strength stay tracked under W09 and downstream owners with explicit evidence dependencies and a separate feature gate. [Inventory and dependencies](#3-proposed-versioned-feature-inventory) |

After approval, pin the final specification and exact main revision. First implement independent oracle and
clock/availability fixtures. Then add the contracts, registry and shared kernels, followed by the incremental
state machine and streamed historical adapter. Add manifest serialization and rejection/abstention coverage.
Run A01–A16, full tests, static and documentation checks, and the resource matrix. Record actual results,
unverified paths and exact revisions. Prepare one scoped implementation review after those gates. Stop with
this specification for independent review and owner approval before editing application code.
