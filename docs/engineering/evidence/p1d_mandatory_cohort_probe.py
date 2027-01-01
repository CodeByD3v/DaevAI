"""Exercise repaired historical cohorts and funding sensitivity through registered studies."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from math import fsum, isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from research.contracts import (
    ActivePolicy,
    Budget,
    Fold,
    FoldDesign,
    ReadWindow,
    Registration,
    ScopeGrant,
    SourceIdentity,
    TrialPlan,
)
from research.datasets import SourceRow
from research.funding_sensitivity import FundingPriceRegistration
from research.registry import Registry
from research.robustness import BootstrapSpec
from research.runner import (
    Coordinator,
    StudyDesign,
    StudyQualification,
    _SyntheticSource,
    runtime_identity,
)
from tests.test_p1d_runner import FAMILY, PIN, W, span
from tests.test_p1d_snapshots import FixtureSource

MARKETS = ("AAA", "BBB")
DUE = (*range(0, 19, 2), *range(19, 37))
RATE = .001


async def source_rows(grant: ScopeGrant, *, damage: bool) -> tuple[SourceRow, ...]:
    rows = []
    for window in grant.windows:
        async for row in _SyntheticSource(grant).rows(window):
            period = row.event_ms // W
            if row.family == "funding":
                continue
            if row.family == "mark":
                row = replace(row, payload=tuple(float(str(price)) + .5 for price in row.payload[:4])
                              + row.payload[4:])
            if damage and row.symbol == "BBB":
                if row.family == "lifetime":
                    rows.append(replace(row, record_id="relisted", payload=(18 * W, 35 * W, "g2", "proved", None, None)))
                    row = replace(row, payload=(0, 16 * W, "g1", "proved", None, None))
                if row.family == "trade" and period == 17:
                    continue
                if row.family == "mark" and period == 18:
                    row = replace(row, available_ms=38 * W)
            rows.append(row)
            if row.family == "trade" and row.symbol == "AAA" and period == 15:
                rows.append(row)
                rows.append(replace(
                    row, record_id="late-amendment", observed_ms=38 * W, received_ms=38 * W, available_ms=38 * W,
                    payload=(*row.payload[:3], float(str(row.payload[3])) + .1, *row.payload[4:-2],
                             row.record_id, None),
                ))
            if damage and row.family == "trade" and row.symbol == "BBB" and period == 16:
                rows.append(replace(row, record_id="clock-unproved", available_ms=None, availability_ref=None,
                                    payload=(*row.payload[:-1], "consumer-clock-unproved")))
    for market in MARKETS:
        for index, period in enumerate(DUE[:-1]):
            due, through = period * W, DUE[index + 1] * W
            rows.append(SourceRow("funding", market, due, "schedule", f"schedule-{period}", due, due, due,
                                  "schedule-proof", (None, None, None, "proved_schedule", through, due, None, None)))
            if damage and market == "BBB" and period == 16:
                continue
            estimated = market == "BBB"
            price = None if estimated else 111.
            grade = "estimated" if estimated else "reported"
            row = SourceRow("funding", market, due, "regular", f"rate-{period}", due, due, due, "rate-proof",
                            (RATE, price, grade, "regular_settlement", None, due, None, None))
            rows.append(row)
            if damage and market == "BBB" and period == 18:
                rows.append(replace(row, record_id="equal-clock-conflict", payload=(-RATE, *row.payload[1:])))
            if damage and market == "BBB" and period == 19:
                rows.append(replace(row, kind="special", record_id="special-settlement"))
    return tuple(sorted(rows, key=SourceRow.sort_prefix))


def document(folder: Path, name: str) -> Any:
    return json.loads((folder / name).read_bytes())


def compare_funding(
    financial: list[dict[str, Any]], repriced: list[dict[str, Any]], fixture: tuple[SourceRow, ...],
) -> int:
    lookup = {(item["fold_id"], item["factor"], item["arm"]): item for item in financial}
    closes = {(row.family, row.symbol, row.event_ms + W): float(str(row.payload[3]))
              for row in fixture if row.family in ("trade", "mark") and row.record_id != "late-amendment"}
    compared = 0
    for alternative in repriced:
        identity = (alternative["fold_id"], alternative["factor"], alternative["arm"])
        before = lookup[identity]
        assert alternative["status"] == "AVAILABLE", alternative
        booked_total, revised_total, fees = [], [], []
        counts = {"exact": 0, "estimated": 0}
        for trade in before["trades"]:
            assert trade["exit_reason"] != "LIQUIDATED"
            sign = 1 if trade["direction"] == "LONG" else -1
            cutoff = trade["exit_boundary_ms"] if trade["trigger_kind"] == "open_observation" else trade["exit_time_ms"]
            booked, revised = [], []
            for period in DUE[:-1]:
                due = period * W
                if not trade["entry_time_ms"] < due <= cutoff:
                    continue
                market = trade["symbol"]
                scale = sign * trade["quantity"] * RATE
                if market == "AAA":
                    booked.append(scale * 111.)
                    revised.append(scale * 111.)
                    counts["exact"] += 1
                else:
                    booked.append(scale * closes["trade", market, due])
                    revised.append(scale * closes["mark", market, due])
                    counts["estimated"] += 1
            assert isclose(fsum(booked), trade["funding"], abs_tol=1e-9)
            gross = sign * (trade["exit_price"] - trade["entry_price"]) * trade["quantity"]
            assert isclose(gross - trade["fees"] - fsum(booked), trade["net_pnl"], abs_tol=1e-9)
            fees.append(trade["fees"])
            booked_total.extend(booked)
            revised_total.extend(revised)
            compared += 1
        assert alternative["exact_prices"] == counts["exact"]
        assert alternative["estimated_prices"] == counts["estimated"]
        assert isclose(alternative["booked_funding"], fsum(booked_total), abs_tol=1e-9)
        assert isclose(alternative["alternative_funding"], fsum(revised_total), abs_tol=1e-9)
        assert isclose(alternative["fees"], fsum(fees), abs_tol=1e-9)
        assert isclose(alternative["equity"][-1][1],
                       before["equity"][-1][1] + fsum(booked_total) - fsum(revised_total), abs_tol=1e-8)
    return compared


async def run(root: Path) -> dict[str, object]:
    windows = (
        ReadWindow(family="lifetime", event=span(0, 1), evidence=span(0, 39)),
        ReadWindow(family="trade", event=span(0, 35), evidence=span(0, 39)),
        ReadWindow(family="mark", event=span(0, 35), evidence=span(0, 39)),
        ReadWindow(family="funding", event=span(0, 37), evidence=span(0, 39)),
    )
    identity = SourceIdentity(name="joined-coverage-fixture", venue="synthetic", network="testnet", retained_root="join")
    grant = ScopeGrant(grant_id="original", requester="test-owner", purpose="synthetic", source=identity,
                       operations=("snapshot",), markets=MARKETS, evaluation=span(0, 35), windows=windows,
                       development_end_ms=39 * W, closed_through_ms=35 * W, valid_until_ms=50 * W)
    policy = [ActivePolicy(requester=grant.requester, grants=(grant,), protected=())]
    registry = Registry(root / "research.sqlite", clock=lambda: 38 * W)
    damaged = FixtureSource(identity, await source_rows(grant, damage=True))
    coordinator = Coordinator(registry, root, "join", lambda: policy[0], quota_bytes=1 << 29,
                              clock=lambda: 38 * W, sources={identity: damaged})
    old = await coordinator.snapshot(grant.grant_id, root / "old")
    repair = grant.model_copy(update={"grant_id": "repair", "snapshots": (old,)})
    policy[0] = ActivePolicy(requester=grant.requester, grants=(grant, repair), protected=())
    clean = await source_rows(grant, damage=False)
    healthy = FixtureSource(identity, clean)
    new = await coordinator.store.extract(coordinator._lease(repair, "snapshot", old), healthy, root / "new", parent=old)
    assert (old.content_id, old.manifest_sha256) != (new.content_id, new.manifest_sha256)
    access = tuple(grant.model_copy(update={"grant_id": name, "snapshots": (ref,),
                                            "operations": ("plan", "run-development", "verify")})
                   for name, ref in (("replay-old", old), ("replay-new", new)))
    policy[0] = ActivePolicy(requester=grant.requester, grants=(grant, repair, *access), protected=())
    folders = {}
    audit_keys = {}
    for name, ref, auth, alternate in (
        ("bad", old, access[0], True), ("fixed", new, access[1], True), ("no-price", new, access[1], False),
    ):
        folders[name] = root / name
        price = FundingPriceRegistration(method="native_mark_close_fixed_path.v1", source_sha256=identity.sha256,
                                         evidence_ref="independent-mark-close") if alternate else None
        design = StudyDesign(
            runtime_sha256=runtime_identity(), adjudication_ms=37 * W, profile_id="joined-fixture",
            timing_evidence_ref="verified-fixture-clock", required_features=("taker_buy_imbalance.v1",),
            minimum_effect=.001, target_power=.8, max_report_bytes=8 << 20,
            inference=BootstrapSpec(family=FAMILY, block_lengths=(1,), resamples=999, alpha=.05, seed=11,
                                    plausibility_sha256=PIN),
            qualification=StudyQualification(control_programme_id="unapproved-engineering-fixture",
                                             control_programme_sha256=PIN, max_drawdown=.000001,
                                             funding_price=price),
        )
        folds = FoldDesign(mode="expanding", reuse_validation=False, embargo_ms=0, folds=(
            Fold(fold_id="a", train=span(0, 4), validation=span(6, 12)),
            Fold(fold_id="b", train=span(0, 12), validation=span(14, 20)),
            Fold(fold_id="c", train=span(0, 20), validation=span(22, 28)),
        ))
        record = Registration(
            registration_id=name, owner_approval="synthetic-owner", independent_reviewer="fixture-review",
            hypothesis="coverage and funding audit", registered_ms=0, purpose="synthetic", grant_sha256=auth.sha256,
            dataset_sha256=ref.manifest_sha256, replay_sha256=design.sha256, policy_sha256=policy[0].sha256,
            specification_sha256=PIN, endpoint="paired-return", deadline_ms=40 * W, folds=folds,
            candidate_budget=Budget(configurations=1, fits=0, evaluations=27),
            control_budget=Budget(configurations=0, fits=0, evaluations=0), retry_limit=0,
        )
        registry.register(record)
        registry.enroll_design(name, design.canonical_bytes)
        trial = f"{name}-trial"
        registry.enroll_trial(TrialPlan(trial_id=trial, registration_id=name, configuration_sha256=design.sha256,
                                       kind="candidate", units=record.candidate_budget))
        with coordinator.store.open_snapshot(coordinator._lease(auth, "run-development", ref), ref) as existing:
            audit_keys[name] = existing.manifest.audit_id
            owner = old if ref == new else None
            assert existing.manifest.parent == owner
        result = coordinator.run_development(name, trial, ref.acquisition_id, folders[name])
        coordinator.verify(name, result.run_id)
    bad = document(folders["bad"], "qualification.json")
    outcomes = [document(folders[name], "decision.json")["status"] for name in folders]
    assert outcomes == ["INSUFFICIENT", "RECORDED", "RECORDED"]
    assert not (folders["bad"] / "financial.json").exists()
    parts = bad["historical_coverage"]
    assert len(parts) == 3 and all(row["acquisition_id"] == old.acquisition_id for row in parts)
    principal = parts[1]["exclusions"]
    assert parts[1]["eligible_markets"] == ["AAA"] and "AAA" not in principal
    assert set(principal["BBB"]) >= {
        "lifetime_or_generation_boundary", "trade_projection_mismatch", "mark_projection_mismatch",
        "funding_rate_unproved", "funding_projection_mismatch", "execution_conflict",
    }
    assert audit_keys["bad"] != audit_keys["fixed"] == audit_keys["no-price"]
    assert document(folders["bad"], "coverage.json")["audit_id"] == audit_keys["bad"]
    qualified = document(folders["fixed"], "qualification.json")
    assert qualified["gates"]["coverage"] and qualified["gates"]["risk_veto"]
    assert not qualified["gates"]["controls"] and not qualified["gates"]["power"]
    assert all(row["eligible_markets"] == list(MARKETS) and not row["exclusions"]
               for row in qualified["historical_coverage"])
    finances = document(folders["fixed"], "financial.json")
    assert len(finances) == 36 and all(row["requested_markets"] == row["replayed_markets"] for row in finances)
    assert (folders["fixed"] / "financial.json").read_bytes() == (folders["no-price"] / "financial.json").read_bytes()
    sensitivity = document(folders["fixed"], "sensitivity.json")["funding_price"]
    missing = document(folders["no-price"], "sensitivity.json")["funding_price"]
    assert sensitivity["estimated_settlements"] > 0
    assert len(sensitivity["arms"]) == 18
    assert missing["status"] == "INSUFFICIENT" and missing["reason"] == "estimated_funding_price_sensitivity_unregistered"
    assert damaged.opens == healthy.opens == 1
    checked = compare_funding(finances, sensitivity["arms"], clean)
    assert checked > 0
    return {"statuses": outcomes, "old_audit": audit_keys["bad"], "child_audit": audit_keys["fixed"],
            "old_fold_exclusions": principal, "cohorts": len(finances), "repriced_arms": len(sensitivity["arms"]),
            "reconciled_trades": checked, "missing_price_rule": missing["reason"],
            "qualification_gates": qualified["gates"], "official_seeds": 0}


if __name__ == "__main__":
    with TemporaryDirectory(prefix="p1d-joined-synthetic-") as directory:
        print(json.dumps(asyncio.run(run(Path(directory))), indent=2))
