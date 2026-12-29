# F12 engineering acceptance record

**Status on `433a71110fd70239f59a2b936fefb5eab8497ec4` · Open for review**

F12 requires exact retained research inputs beyond a fingerprint, with
bounded consistent extraction, canonical bytes, immutable identities and
scoped offline replay. See the [original finding](../13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md#f12--fingerprints-are-not-immutable-input-snapshots-p1-d).

| Subcase | Evidence and disposition |
| --- | --- |
| Connected identity and one extraction view | The disposable fixture checks database endpoint, schema/relation pins, connected role, rejected substitutions, a writer repair between family reads, and transaction-local statement timeout behavior. |
| Immutable identities and repair | The retained probe distinguishes content, acquisition and manifest identity, keeps the old audit, replays authorized bytes and verifies reordered equal content. |
| Canonical bytes and changes | The retained probe rejects missing, truncated, byte-mutated and substituted shards for each of the seven families, and rejects altered descriptor counts. Earlier independent codec, availability and replay oracles cover normalized byte changes and substituted index offsets. The combined cross-acquisition descriptor cases remain open. |
| Denial before unauthorized file access | Existing evidence covers scope denial, hard links, junctions, protected checksums and cross-acquisition substitutions. The integrated restricted coordinator and complete original symlink, parent and audit cases remain open. |
| Publication and restart | The publication probe verifies flush denial, idempotent recovery after rollback of a pending registry commit, and private-copy verification under mutation. Fresh subprocess exits before preparation or rename leave stale reservations that deny subsequent acquisitions. These recovery defects keep F12 open. |

Keep the normalized source and actual consumer visibility distinct.
Retaining latest-row history cannot establish when a past decision
could consume it. Owner sign-off on F12 engineering scope, source and
retention awaits the remaining mandatory integration evidence. Real or
prospective operation requires its own approvals and deployment-bound
access verification.

[Schema and transaction fixtures](../../../tests/test_p1d_postgres.py) ·
[Snapshot fixtures](../../../tests/test_p1d_snapshots.py) ·
[Retained-shard checks](p1d_optimized_retention.json) ·
[Publication fault results](p1d_snapshot_publication_probe.json) ·
[W10 executed matrix](../P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md)
