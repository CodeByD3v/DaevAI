"""Run retained-history availability checks through the P1-C/P1-D bridge."""

import asyncio
import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from docs.engineering.evidence import p1d_mandatory_cohort_probe as fixture
from features.manifest import snapshot_bytes
from features.registry import FEATURE_NAMES, FeatureProfile
from research.contracts import ActivePolicy, ReadWindow, ScopeGrant, SourceIdentity
from research.registry import Registry
from research.replay import snapshot_decisions
from research.runner import Coordinator
from tests.test_p1d_snapshots import FixtureSource

H = fixture.W
span = fixture.span
RETURN = FEATURE_NAMES.index("close_return_1.v1")
IMBALANCE = FEATURE_NAMES.index("taker_buy_imbalance.v1")


async def verify(root):
    identity = SourceIdentity(name="availability-audit", venue="synthetic", network="testnet", retained_root="audit")
    windows = tuple(ReadWindow(family=family, event=span(0, stop), evidence=span(0, 39))
                    for family, stop in (("lifetime", 1), ("trade", 35), ("mark", 35), ("funding", 37)))
    initial = ScopeGrant(
        grant_id="initial", requester="test-reviewer", purpose="synthetic", source=identity,
        operations=("snapshot",), markets=("AAA", "BBB"), evaluation=span(0, 35), windows=windows,
        development_end_ms=39 * H, closed_through_ms=35 * H, valid_until_ms=50 * H,
    )
    policy = [ActivePolicy(requester=initial.requester, grants=(initial,), protected=())]
    rows = []
    for row in await fixture.source_rows(initial, damage=False):
        if row.family == "trade" and row.event_ms == 8 * H:
            if row.symbol == "AAA":
                row = replace(row, payload=(*row.payload[:6], None, None, *row.payload[8:]))
            else:
                row = replace(row, available_ms=None, availability_ref=None,
                              payload=(*row.payload[:-1], "consumer-clock-unproved"))
        rows.append(row)
    source = FixtureSource(identity, tuple(rows))
    registry = Registry(root / "research.sqlite", clock=lambda: 39 * H)
    coord = Coordinator(registry, root, "audit", lambda: policy[0], quota_bytes=1 << 27,
                        clock=lambda: 39 * H, sources={identity: source})
    acquisition = await coord.snapshot(initial.grant_id, root / "stored")
    replay = initial.model_copy(update={"grant_id": "inspect", "snapshots": (acquisition,),
                                        "operations": ("run-development",)})
    policy[0] = ActivePolicy(requester=initial.requester, grants=(initial, replay), protected=())
    caller = coord._lease(replay, "run-development", acquisition)
    with coord.store.open_snapshot(caller, acquisition) as snapshot:
        missing_rows = [row for row in snapshot.rows() if row.family == "trade" and row.symbol == "BBB"
                        and row.event_ms == 8 * H]
        assert len(missing_rows) == 1
        assert missing_rows[0].received_ms == 9 * H and missing_rows[0].available_ms is None
        reports = {(item["market"], item["window"]["family"]): item
                   for item in snapshot.coverage()["candle_coverage"]}
        assert reports[("AAA", "trade")]["totals"] == {"verified_complete": 35}
        assert reports[("BBB", "trade")]["totals"] == {"verified_complete": 34, "unknown_quality": 1}

        private = root / "private"
        private.mkdir()
        optional = FeatureProfile("optional-taker-buy", ("close_return_1.v1",))
        required = FeatureProfile("required-taker-buy", ("close_return_1.v1", "taker_buy_imbalance.v1"))

        def read(profile, last):
            return {(item.symbol, item.close_ms): item for item in snapshot_decisions(
                snapshot, span(6, last), warmup_start_ms=3 * H, funding_start_ms=0,
                profile=profile, private_root=private)}

        earlier = read(optional, 18)
        extended = read(optional, 33)
        strict = read(required, 33)
        assert len(earlier) == 28
        assert all(snapshot_bytes(item.snapshot) == snapshot_bytes(extended[key].snapshot)
                   for key, item in earlier.items())
        missing_optional = extended["AAA", 9 * H]
        missing_required = strict["AAA", 9 * H]
        assert missing_optional.candle is not None and missing_required.candle is not None
        assert (missing_optional.snapshot.values[RETURN] == missing_required.snapshot.values[RETURN]
                and missing_optional.snapshot.values[RETURN] is not None)
        assert missing_optional.snapshot.values[IMBALANCE] is None
        assert not missing_optional.snapshot.abstain and missing_required.snapshot.abstain
        unproved = extended["BBB", 9 * H]
        assert unproved.candle is None and unproved.snapshot.abstain
        old = extended["AAA", 16 * H]
        assert old.candle is not None and old.candle.bar.close == 103.
        return {"same_snapshot_prefix": len(earlier), "unknown_receipt_ms": missing_rows[0].received_ms,
                "unproved_visibility": None, "observed_previous_close": old.candle.bar.close,
                "valid_candle_return": missing_optional.snapshot.values[RETURN],
                "optional_abstains": missing_optional.snapshot.abstain,
                "required_abstains": missing_required.snapshot.abstain,
                "retained_late_amendment_available": 38 * H}


if __name__ == "__main__":
    with TemporaryDirectory(prefix="p1d-cohort-clock-audit-") as tmp:
        print(json.dumps(asyncio.run(verify(Path(tmp))), indent=2))
