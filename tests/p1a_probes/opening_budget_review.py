"""Reproduce the independent 200-case P1-A opening-ledger review.

Run from the repository root with:
    python -m tests.p1a_probes.opening_budget_review
"""

import sys
from math import isclose
from pathlib import Path
from random import Random


def main() -> None:
    if not __debug__:
        raise SystemExit("Run this probe with Python assertions enabled.")
    if not __package__:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

    from backtest.engine import Backtester
    from backtest.mark import MarkBar, MarkHistory
    from backtest.models import HOUR_MS as H
    from backtest.models import BacktestConfig
    from shared.models import Direction
    from strategy.base import TradeIntent
    from tests.test_backtest_mark_liquidation import Scripted, candle

    rand = Random(1457)
    passed = 0
    for case in range(200):
        s = rand.choice((-1, 1))
        init = rand.uniform(100, 5000)
        a_open = rand.uniform(20, 400)
        b_open = rand.uniform(20, 400)
        slip = rand.uniform(0, 0.01)
        fee = rand.uniform(0, 0.003)
        l_fee = rand.uniform(.002, .02)
        lev = rand.uniform(2, 8)
        r = rand.uniform(.02, .12)
        ae = a_open * (1 + s * slip)
        be = b_open * (1 - s * slip)
        stopa = a_open * (1 - s * rand.uniform(.01, .05))
        stopb = b_open * (1 + s * rand.uniform(.01, .05))

        def size(B: float, U: float, E: float, d: float, r: float, lev: float) -> float:
            q = B * r / d
            if q * E / lev > B - U:
                q = max(0, (B - U) * lev * .99 / E)
            return q if q * E >= 5 else 0

        qa = size(init, 0, ae, abs(ae - stopa), r, lev)
        if qa == 0:
            continue
        af = qa * ae * fee
        axf = qa * a_open * l_fee
        a_pnl = qa * s * (a_open - ae)
        axnet = max(a_pnl - af - axf, -qa * ae / lev)
        a_remain_delta = axnet + af
        B = init - af + min(0, a_pnl, a_remain_delta)
        qb = size(B, qa * ae / lev, be, abs(be - stopb), r, lev)

        a_side = Direction.LONG if s > 0 else Direction.SHORT
        b_side = Direction.SHORT if s > 0 else Direction.LONG
        bars = {
            "A": [candle(i, a_open, a_open, a_open, a_open) for i in range(3)],
            "B": [candle(i, b_open, b_open, b_open, b_open) for i in range(3)],
        }
        a_mark = a_open * (.2 if s > 0 else 4)
        marks = {
            symbol: [MarkBar(i * H, v, v, v, v) for i in range(3)]
            for symbol, v in [("A", a_mark), ("B", b_open)]
        }
        conf = BacktestConfig(
            liquidation_source="mark",
            initial_equity=init,
            assumed_funding_8h=0,
            risk_per_trade=r,
            leverage=lev,
            slippage=slip,
            liquidation_fee=l_fee,
            taker_fee=fee,
            max_positions=2,
        )
        strategy = Scripted({
            ("A", 0): TradeIntent(a_side, stopa, a_open * (1 + s * .2), 10, confidence=2),
            ("B", 0): TradeIntent(b_side, stopb, b_open * (1 - s * .2), 10, confidence=1),
        })
        result = Backtester(conf, strategy).run(
            bars, mark_history=MarkHistory("1h", 0, 3 * H, marks),
        )
        ca, = [t for t in result.trades if t.symbol == "A"]
        assert ca.exit_reason == "LIQUIDATED" and ca.exit_boundary_ms == H, case
        assert isclose(ca.quantity, qa, abs_tol=1e-9) and isclose(ca.net_pnl, axnet, abs_tol=1e-9), case
        bb = [t.quantity for t in result.trades if t.symbol == "B"]
        assert (bool(bb), len(bb)) == (qb > 0, int(qb > 0)), case
        assert not bb or isclose(bb[0], qb, abs_tol=1e-9), case
        passed += 1

    assert passed == 200, f"Expected 200 checked cases, ran {passed}"
    print(f"{passed} randomized independent opening-ledger cases passed")


if __name__ == "__main__":
    main()
