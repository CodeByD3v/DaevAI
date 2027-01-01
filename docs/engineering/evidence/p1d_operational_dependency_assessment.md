# P1-D operational dependency assessment

Repository and synthetic review on 2026-12-29 at
`5e5cdeabbcd7a6fcff9d9b4d2f4a64b87bb3e9fd`.
The review used source, retained records and an in-memory Decimal fixture.
The last documented server revision is owner-reported `d20e82d`.

| Issue | Disposition | Evidence and impact |
| --- | --- | --- |
| M01 collector memory | Unresolved separate operational issue | The investigation still has an owner-reported RSS trend, no retained PSS/USS or object series, and no diagnosed cause. The isolated synthetic inference worker does not run the collector. [M01 record](2026-12-14_collector_memory_investigation.md) |
| Historical backfill | Unresolved separate operational issue | The repository implements request caps, fixed-window resume, estimate and repair tooling, with local tests. Actual wide venue coverage and historical consumer availability remain separately qualified. F07 still requires its joined coverage reconciliation. [Backfill tests](../../../tests/test_backfill_history.py) · [F07 engineering record](p1d_f07_engineering_acceptance.md) |
| Partial-close liquidation accounting | Unresolved separate operational issue | The paper ledger reduces remaining margin after a partial exit but includes earlier realized losses in the cap applied at liquidation. The in-memory probe below reproduces an uplift in the liquidation leg. P1-D calls the historical Backtester, whose full modeled exit books the whole retained position through its own accounting method. [Paper ledger](../../../portfolio/ledger.py) · [P1-D replay adapter](../../../research/replay.py) · [Backtester](../../../backtest/engine.py) |
| Venue clearance-fee assumption | Downstream qualification requirement | Both the default historical and paper configurations use a flat 0.005 liquidation-fee fraction. The historical mark specification expressly limits venue fidelity and the W10 cost stress holds liquidation fees fixed. A registered venue fee schedule and separately supported fee sensitivity remain necessary for the relevant empirical claim. [P1-A liquidation model](../P1A_MARK_PRICE_LIQUIDATION_SPECIFICATION.md) · [W10 cost test](../../../tests/test_p1d_replay.py) |
| F06 mark and funding | Downstream qualification requirement | Local F04 mark remediation is merged and verified. The historical F06 three-symbol 1h check is owner-reported and ran on the older deployed revision. Strict historical funding, native mark evidence, full venue and 4h qualification, and registered alternative settlement-price evidence remain open. The synthetic control has its own source assumptions. [F06 three-symbol record](2026-12-14_f06_funding_pipeline_qualification.md) · [Current F06 status](../13_PHASE_4_1_HEAD_AUDIT_AND_REMEDIATION.md#f06--funding-venue-coverage-and-corrected-baseline-p0-c-research-gate) |
| Estimated settlement-price sensitivity | Unresolved P1-D dependency | The coordinator discloses estimates and records insufficient sensitivity when a required alternative-price projection is unregistered. The joined W10-26 coverage and adverse-case fixture remains open. [Report construction](../../../research/runner.py) · [Executed matrix](../P1D_WALK_FORWARD_ROBUSTNESS_RESULTS.md) |

## Paper ledger reproduction

Run from the repository root on the application revision above. Open a
2-unit synthetic long at 100 with 5× leverage, close one unit at 70 and
liquidate the remaining unit at the ledger's 80.5 trigger. Before liquidation,
balance is 970 and remaining margin is 20. The raw liquidation leg including
the configured fee is −19.9025, but the booked balance rises from 970 to 980
and the cumulative trade net is −20. The existing cap combines the earlier
realized loss with the current leg before comparing against remaining margin.

```python
from decimal import Decimal as D

from portfolio.ledger import Ledger
from shared.models import Direction

ledger = Ledger(D(1000))
position = ledger.apply_entry_fill(
    symbol="AAA", direction=Direction.LONG, quantity=D(2), price=D(100),
    fee=D(0), leverage=5, ts_ms=0,
)
assert ledger.apply_exit_fill(
    symbol="AAA", quantity=D(1), price=D(70), fee=D(0), ts_ms=1, reason="fixture",
) is None
before = ledger.balance
margin = position.margin
price = ledger.liquidation_price(position)
trade = ledger.liquidate("AAA", price, 2)
uncapped_leg = price - D(100) - price * D(".005")
assert (before, margin, price, ledger.balance, trade.net_pnl, uncapped_leg) == (
    D(970), D(20), D("80.5"), D(980), D(-20), D("-19.9025"),
)
```

This establishes the paper arithmetic case. Recorded-stream and venue parity
remain with F10 / P3-A and the paper-accounting workstream.
