# P1-C / W09 — Causal feature engineering specification and approval gate

**Status** Proposed on 2026-12-21. Independent review and explicit owner approval are required before application coding.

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
rows reports insufficient point-in-time evidence. Retaining immutable research inputs remains F12.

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
| Prior-reference distance | Conditional | Distance `(C_t−reference)/reference` to a valid Donchian boundary is derivable from the mandatory outputs. A UTC day-open reference needs the correct declared timeframe/boundary and eligible data. A candle VWAP from matching quote/base sums needs verified quote-volume coverage and positive total volume. Submit a separate feature and reference policy before adding any distance column. |
| OI change and resets | Conditional | Need trustworthy per-response availability, network and units, two comparably sampled positive OI quantities, a declared lag and maximum sample age/skew, and known reset or lifecycle boundaries. Missing/stale/reset samples yield null and start a new comparison segment. Current poll-cycle timestamps and default zeros do not meet those conditions. No OI-derived notional, inferred whale positions or repair of historical values. |
| Cross-sectional relative strength | Conditional | Needs registered, as-of membership, synchronized decision grid and explicit per-symbol deadlines, watermark and minimum cohort completeness. Do not join to modern listings or fill late constituents. For a later rank proposal, sort by return and canonical symbol key for reproducible presentation and give equal values equal rank. Freeze tie and completeness rules before adding features. |
| Mark/index/last divergence, funding change/z scores, quote turnover, realized volatility, RSI, broader candle/structure/regime features | Deferred | Candidate families remain in the research catalogue. They need an explicit use case, coverage, causal join and version approval before inclusion. The mandatory feature set contains the latest settled funding rate only. |
| Liquidation clusters, multi-venue basis, depth/BBO, whale/owner identity, wallet, order-book, news and paid feeds | Deferred | Existing capture and permissions do not provide reliable inputs. V1 adds no ingestion service, external feed or dependency. |

## 4. Decision clock, availability and continuity

| Clock | Contract |
| --- | --- |
| Market event `event_ms` | For a candle, its completed interval boundary. For funding, the exchange settlement timestamp. Other samples carry their own event timestamp where evidenced. Event timestamps alone establish ordering in market time. |
| Candle interval | `[open_ms, close_ms)` with `close_ms=open_ms+timeframe_ms` on the UTC grid. Normalize an inclusive venue close-time convention to this boundary. Forming candles are ineligible. |
| Observed `observed_ms` | Evidence of when the source or importer observed a version. Store with its clock/meaning. If required evidence is absent there is no eligibility claim. |
| Available `available_ms` | Earliest proven time that the declared consumer could read this version from the selected source. For a received event this means usable receipt. For a database consumer it includes visible commit or equivalent evidence. Require `event_ms≤observed_ms≤available_ms` on the normalized clock. Future-dated or contradictory evidence fails closed. A later backfill uses its actual proven availability. |
| Decision `D` | Explicitly scheduled at `close_ms + decision_lag_ms`, with a fixed lag for the entire profile and `0≤lag<timeframe_ms`. Default proposal is 0. All observations actually available at exactly `D` may be used only when delivered before the decision seal. Neither processing time nor a later extraction timestamp changes `D`. |
| Availability watermark | Caller provides a nondecreasing frontier confirming that records with availability up to that boundary have been delivered for the declared scope. Drain and resolve the full equal-time group before sealing `D`. A completion watermark for candle market time cannot substitute for this frontier. |

Require both `event_ms≤D` and `available_ms≤D`. The current decision candle is the registered candle
closing at `D−decision_lag_ms`. Consume prior-reference features before
appending the current high/low/volume. Candle-derived values require an eligible current candle. Funding is
reported independently and can remain available during a candle gap, but callers needing a current candle abstain.

Normalize records in availability order, with admitted records at the same time resolved as a group.
Out-of-order market keys are permitted when availability ordering is valid. An older availability claim after
its frontier is sealed is a transport/evidence violation. Abort the affected input stream with a bounded
diagnostic, preserving already emitted snapshots. A replay without a valid ordering/watermark cannot emit a
qualified snapshot. A batch reader may use a bounded ordered merge of authorized streams. It must not sort
or deduplicate a whole history by market keys or use late arrivals to backdate a decision.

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
| `quality_flags`, `input_provenance`, `snapshot_sha256` | Sorted stable flags, registered dataset/cut identity and per-feature dependency descriptors, and a checksum of the canonical snapshot payload. Each descriptor identifies input families, stream and source, first and last dependent key, count/recursive segment and declared availability evidence. |

A fatal shape, scope, clock, manifest, or integrity error returns no usable vector and raises a typed
`FeatureSnapshotRejected` with a stable reason. An eligible decision with partial evidence may return a
snapshot with named nulls. The declared feature/quality requirements of a downstream caller determine
`ABSTAIN` for any required null or insufficient eligibility. The feature provider never issues a trade or
substitutes a value. Query only the exact decision from the incremental provider's most recent sealed snapshot
per key. A historical caller uses the batch iterator or its own authorized retained output. No unbounded
in-memory snapshot cache or implicit earlier lookup.

The versioned manifest includes registry order, formulas/versions, parameters, clock and quality policy,
required feature mask, timeframe widths, numerical convention, and admitted source/evidence classes. A
scoped dataset reference records the venue/network, development authorization, source identity, provenance
policy and study interval separately. The snapshot digest includes the static manifest and dataset-scope
identity plus accepted dependency proofs and canonical values, nulls and flags. It excludes a whole-file hash
that would change when future rows are appended. Keep raw whole-input checksums separately for provenance.
This scheme cannot reconstruct rows and does not replace the P1-D immutable-input plan.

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
2,000 scoped symbol/timeframe keys per provider. Bound pending normalized input to the current decision
bucket and at most the next adjacent open candle per key. Admitted sources provide sorted, watermarked input.
Collapse identical copies as they arrive. Cap distinct same-key revision candidates at four and reject an
overflow without keeping extra payloads. Funding adapter emits current-due and issue/qualification changes
as bounded updates, consuming them under the same frontier. Any future queue belongs to the ordered input
adapter and its declared limit. All provider memory is O(keys × sum of configured windows), with no growth
in the number of processed bars. Rollback consists of removing the unused feature package from the research
path. No persistent schema, environment defaults, dependencies, collector hooks or operational services
are part of the proposed work.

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

The fractions above were cross-checked with independent rational arithmetic during specification review.
No feature implementation, end-to-end features or resource thresholds have been exercised at this stage.

## 8. Acceptance and traceability plan

The following numbered scenarios are planned assertions. Store the final scenario-to-test links and actual
outcomes in a separate implementation acceptance record.

| ID | Requirement | Planned assertion and entry point |
| --- | --- | --- |
| A01 | Mathematical correctness | `test_p1c_indicators.py`, N01–N07. Assert every derived value independently, initialization and first update for both reduced and default periods. Check scale, direction and observed zero. |
| A02 | Historical and incremental equivalence | `test_p1c_equivalence.py`. Compare exact snapshot values, masks, provenance timestamps and digests for the same synthetic envelope stream under batch and incremental chunking changes. Cover asynchronous funding and multiple keys. |
| A03 | Prefix invariance | `test_p1c_equivalence.py`. Freeze each valid historical prefix by decision and bytes. Append arbitrary future bar, funding, issue, listing and revision envelopes with availability after the cutoff, including old market timestamps reported late. Previously valid snapshots must have identical bytes, status, order and hashes. Also compare incomplete/rejected cases wherever a snapshot exists. Repeat with retained seeded timelines and varying cutoffs. |
| A04 | Future-data poisoning | `test_p1c_equivalence.py`. Include enormous future values, future closed/ongoing bars, future funding with early event times and later as-of metadata. A future revision cannot change earlier features, eligibility or provenance. The current candle affects trailing/current features only after it is eligible and leaves prior Donchian unchanged. |
| A05 | Availability and clock boundaries | `test_p1c_inputs.py`, N08. Test `D−1`, `D`, and `D+1`. Evidence delivered after the seal despite a claimed equal timestamp is rejected by the input ordering contract. Scope block before consumption. Reject event/observe/available contradictions and open/future candle payloads. |
| A06 | Warm-up and continuity | `test_p1c_engine.py`. Check gap at first decision, invalid/unknown core bar, UTC grid/timeframe mismatch, exact default windows and first eligible recursive indicators. |
| A07 | Gap, repair and recovery | `test_p1c_engine.py`, N09. Rewarm by affected family, preserve valid funding during candle gaps, prohibit after-seal splicing, and compare the as-of result against a timely evidenced revision before the seal. |
| A08 | Missing versus zero | `test_p1c_indicators.py` and `test_p1c_engine.py`, N02–N06. Test optional volume/taker fields, zero volume, zero funding, zero denominator, false zero from unsupported observations, and positive reference. |
| A09 | Duplicate, out-of-order and conflicting inputs | `test_p1c_inputs.py`. Shuffle equivalent equal-time arrivals and verify identical snapshots, early deduplication and explicit conflict reasons. Try contradictory identities, unproved supersession, more than four versions and out-of-order availability. |
| A10 | Funding staleness and irregular coverage | `test_p1c_funding.py`, N08. Use known irregular schedules, unknown schedule, trailing missing settlement, conflict/Special during and after cutoffs, and nullable settlement prices. Reject snapshot/assumed rates as sources. Conditional OI is outside the feature registry. |
| A11 | Symbol, timeframe, lifetime and network isolation | `test_p1c_inputs.py` and `test_p1c_engine.py`. Replay the same symbol across timeframes and separate mainnet/testnet scopes, try a source substitution, and cover listing/delivery boundaries and unknown lifetime. Mutating one key leaves all others unchanged. |
| A12 | Stable manifest, quality masks and abstention | `test_p1c_manifest.py`. Compare order and bytes across equivalent chunking, insertion order and process hash seed. Change a formula version, a parameter and a consumed record separately. Check the proper digest changes. Unsupported versions, mismatched required masks or a max availability above `D` fail closed. |
| A13 | Non-finite arithmetic | `test_p1c_indicators.py`. Include nonpositive/nonfinite prices, malformed OHLC, nonfinite settlement/volume, intermediate and final overflow. Preserve unaffected values, enforce null rather than NaN/Inf, and verify recovery after a damaged accumulator. |
| A14 | Bounded resources | Synthetic performance matrix and long stream in §9. Assert queue/iterator caps before retained growth, complexity with wider windows, measured resident state, peak RSS, throughput and latency. |
| A15 | Historical API and replay compatibility | Run original `Bar` and strategy tests, all four P1-B frozen projections, P1-A admission/artifact suite, and full standard/disposable PostgreSQL suites. Compare base report fixtures and mark/trade artifacts to pinned main on approved synthetic input. Application work adds no legacy import requirement or CLI behavior. |
| A16 | Authorization and provenance | `test_p1c_inputs.py`. Reject unapproved sources and authorization bounds before protected reads. Ensure fixture development never inspects prospective or production data. Demonstrate existing raw DB rows lack the evidence for an actual earlier availability claim. |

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
| D1 | Approve strict consumer-availability evidence, synthetic and explicitly authorized development scope, and an insufficient-data result for bare latest-row historical inputs. Authorize a specific development source separately if it can prove the required clocks and scope. |
| D2 | Approve the mandatory registry, simple 1/6-bar returns, ATR and ATR percentage scale, EMA(20) SMA seed and one-bar slope, ADX(14) Wilder denominator policy, prior 20-bar relative volume and Donchian, and the 4h research profile. |
| D3 | Approve the fixed decision-lag convention, equality-before-seal rule, forward-only gap/revision recovery, and latest-expected-settlement funding policy with as-of schedule and issue evidence. Default feature decision lag is zero. Any actual research profile requiring a positive lag must register it before use. |
| D4 | Approve the provider and immutable snapshot/provenance contract, manifest versioning, per-feature nulls and abstention policy. Preserve all existing strategy, replay, paper and collector interfaces. |
| D5 | Approve the proposed memory, throughput, latency, configuration and stream limits, exact serialization convention, and synthetic benchmark matrix. A measured breach requires review before changing limits. |
| D6 | Approve the conditional/deferred inventory and stopping point. Keep reference-distance, OI and cross-sectional features out of v1 until evidence, formulas and separate approval are available. |

After approval, pin the final specification and exact main revision. First implement independent oracle and
clock/availability fixtures. Then add the contracts, registry and shared kernels, followed by the incremental
state machine and streamed historical adapter. Add manifest serialization and rejection/abstention coverage.
Run A01–A16, full tests, static and documentation checks, and the resource matrix. Record actual results,
unverified paths and exact revisions. Prepare one scoped implementation review after those gates. Stop with
this specification for independent review and owner approval before editing application code.
