# DaevAI — External Market Intelligence and Open-Source Integration

Date: 2026-11-26 | Proposed extension to W09/W15; not an existing collector feature. Repository `docs/MODELING.md` §§3,5,9,10,12 defers news/order book and requires point-in-time storage and validated sentiment. No external provider has been connected or tested here. References are evaluation candidates from prior discussion, not a fresh dependency/license/security audit.

## 1. Decision and separation of concerns

The market scanner has two independent layers: numerical Binance market scanning (price, volume, funding, open interest, liquidation, trade flow, volatility, liquidity) and optional external information scanning (official announcements, news, social narratives). Do not replace the first with an LLM. Grok-based open-source trading bots are architectural references, not validated strategies or trusted execution engines. Paid Grok/X and other paid model or data APIs are excluded under the 2026-11-27 free/local-only constraint; Grok-based bots remain architectural references only. Begin with authoritative public exchange announcements and official issuer/security/regulatory sources; add news and social inputs only after timestamped data capture, rights review and evaluation. External sources must never gain exchange keys or order access.

| Provider or approach | Use | Decision |
|---|---|---|
| Official exchange announcements | Listings, delistings, maintenance, contract changes | First candidate; verify actual API/feed terms and coverage |
| Official project/regulator/security notices | Verifiable event risk | Prioritize primary sources; map assets carefully |
| Financial news feed | Broader event coverage | Optional; check licensing, storage and redistribution rights |
| FinBERT | Baseline financial-text sentiment | Evaluate on labeled crypto-specific text; not a price predictor; calibration and language limitations |
| Grok hosted API and X Search | Retrieve/summarize current social discussion and events | Excluded for now; reference only, no purchase or integration authorized |
| Other LLMs / local models | Entity extraction, classification, summaries | Free, locally runnable only; evaluate structured accuracy and hallucinations; verify license and compute |
| Open-source Grok-based bots | Study integration and risk separation | Do not run with credentials or import execution logic unreviewed |

An open-source wrapper may still require a paid hosted API, X access or external credentials. The older open-weight Grok-1 base model is not equivalent to hosted Grok with live X Search. Do not assume self-hosting a large model is affordable on current AWS. Current API/model names, quotas, pricing and licensing are intentionally not asserted as verified in this document.

## 2. Ingestion, provenance and point-in-time contract

Proposed `external_intelligence/providers/` adapters, a common event normalizer, verification, deduplication, entity mapping and feature generator. Use bounded asynchronous queues, independent worker, caching, backoff and circuit breakers. Never block the market collector or risk-reducing exits on external services. Every record retains source URI/identifier, publisher, published time if known, first observed time, retrieved time, normalized availability time, provider/model version, content hash, revision and verification status. Store raw text only when license permits; otherwise approved derived fields and source pointers. Do not retroactively insert today's search results as yesterday's observations. Historical datasets require trustworthy availability timestamps, not just publication timestamps; unknown availability means exclude from historical model training.

Proposed normalized event example (illustrative, not a live event):

```json
{
  "event_id": "example-only",
  "event_type": "exchange_maintenance",
  "affected_symbols": [],
  "published_ms": null,
  "first_observed_ms": null,
  "available_ms": null,
  "source_urls": [],
  "verification_status": "unverified",
  "sentiment_score": null,
  "severity": "unknown",
  "entity_mapping_confidence": null,
  "model_version": null,
  "requires_review": true
}
```

A record with unknown availability, ambiguous entity or unverified claim cannot automatically become a trading feature or event-driven risk decision. Symbols can collide with ordinary words or unrelated assets: resolve by contract/chain identifiers and explicit asset mapping. Separate assertion from verified fact, opinion from announcement, and event time from arrival. Deduplicate syndication and reposts by canonical source/content/event cluster; avoid treating copied reports as independent corroboration. Preserve corrections without altering original as-of history.

## 3. Feature and event research

Candidate features: event type, event count, source diversity, verified event severity, elapsed time since event, asset relevance, sentiment distribution, narrative attention change, contradictory-source flags and missing/stale status. No arbitrary keyword sentiment adjustment or hand-tuned blend, as required by MODELING.md. Treat model confidence as uncalibrated until measured. Test incremental net economic value versus identical numerical-only controls, with chronological splits and event-window embargo. Evaluate entity mapping precision, classification precision/recall by event class, timeliness, false positives and missed critical notices, calibration and cost per verified event. Examine performance across languages, assets and source types. A profitable backtest based on retrospectively retrieved social messages is not valid evidence.

Use verified authoritative maintenance/delisting information as input to a deterministic eligibility policy after owner approval; unverified rumors may be displayed or prompt review but cannot alone initiate trades or override risk. External sentiment should be optional and fail independently; if a strategy requires it and the feed is missing, abstain. Numeric-only approved strategies may continue if their own safety policies allow it. No LLM decides position size, order placement, stop changes, kill-switch override or live authorization.

### Cross-venue positioning (conditional research)

The Hyperliquid post suggests wallet-level positioning as a feature, not copy trading. Investigate free official public endpoints only if approved data coverage, terms, rate limits and resources permit. Record venue, instrument mapping, wallet/event observation time, first-known time, position/change semantics, source and missingness; distinguish opening/closing/transfer and do not infer intent from a large trade. Binance aggregate trades do not identify individual trader wallets. Test causal incremental value versus numerical-only controls on synchronized Binance decisions, including latency, common-market moves, selection bias, fees and funding. No direct copying of wallet positions, paid scraping/API, external order access or ingestion expansion without evidence and approval. Polymarket binary-contract payoff and settlement mechanics are not Binance perpetual-futures labels.

## 4. Security, cost and failure controls

Treat external text as untrusted data, including prompt injection and instructions to call tools or disclose secrets. Structured extraction with allowlisted fields; validate schema, numeric bounds, URLs, timestamps and event taxonomy. No arbitrary shell, browser action, database write or exchange tool from model output. Do not send account balances, credentials or confidential strategy details to an external provider. Secret storage with scoped keys, spend limits, request timeout, quotas, per-event deduplication and audit trail. Log sanitized errors, latency, usage/cost and source counts. Respect terms of service, deletion obligations, privacy, rate limits and retention. Detect coordinated social promotion, bots, duplicated sources, manipulation and conflicting claims; do not assume social activity signals market direction. Verify high-consequence events with primary evidence.

## 5. Open-source evaluation shortlist

| Project / reference | What to study | Adoption decision |
|---|---|---|
| [Freqtrade / FreqAI](https://github.com/freqtrade/freqtrade) | Feature pipeline, strategy plugins, retraining, dry-run and backtesting | P0 reference; compare contracts, no wholesale replacement |
| [Qlib](https://github.com/microsoft/qlib) | Dataset, factor research, model training, experiments, portfolio evaluation | P0 reference; check crypto/futures adaptation |
| [NautilusTrader](https://github.com/nautechsystems/nautilus_trader) | Replay, event-driven execution, simulation and parity | P0 reference; compare with existing engines |
| [Kronos](https://github.com/shiyu-coder/Kronos) | Financial candlestick foundation forecasting | P1 benchmark; see 08/10 |
| [FinBERT](https://github.com/ProsusAI/finBERT) | Financial sentiment baseline | P1; verify checkpoint and crypto domain performance |
| [TradingAgents](https://github.com/TauricResearch/TradingAgents) | Separate market, news, research and risk analytical roles | P2 architectural reference; no direct execution authority |
| [Pythia](https://github.com/krzysztofbury/pythia) | Hybrid statistical and LLM-assisted design candidate | P2; verify repository, maintenance and exchange assumptions |
| [GrokBot](https://github.com/joipdev/GrokBot) | Unofficial Grok trading integration candidate | P2; verify repository and API assumptions; do not treat claims as proof |
| [xAI API documentation](https://docs.x.ai/) | Official provider capabilities, pricing and terms | Verify directly before integration |

For each candidate, create `dependency_evaluation.md` entry: exact repository URL, pinned commit/version, license including model/data rights, maintenance, vulnerabilities, dependencies, API/exchange compatibility, test evidence, compute costs, reusable component, alternatives and adopt/reject decision. Inspect source rather than marketing claims; sandbox without secrets or production access. No copying incompatible licensed code. No installation by default. An open-source project may change or disappear; verify links and claims at implementation time. Do not report any of these projects as integrated.

## 6. Staged rollout and acceptance

Stage A: official event adapter in shadow mode; explicit provenance and known-at storage. Stage B: labeled event/sentiment benchmark and optional FinBERT. Stage C: optional free public-data or local-model experiment on shortlisted events with no execution capability; paid providers excluded. Stage D: matched out-of-sample ablation and cost review; integrate only a validated feature into approved strategy. Stage E: optional human-facing news/research explanation UI with linked original sources and freshness. No requirement that external intelligence be used if it provides no improvement.

Acceptance tests: duplicate articles, ticker ambiguity, late arrival, conflicting sources, edited/retracted news, missing timestamps, provider outage, timeout, malformed schema, prompt injection, secrets exclusion, budget exhaustion, stale feature, rate limiting and collector isolation. Evidence: provider evaluation, source-coverage report, security review, labeled classification benchmark, out-of-sample net performance with/without features, resource/cost profile and owner-approved retention policy. Do not enable order execution. See 10 for promotion and rollback.
