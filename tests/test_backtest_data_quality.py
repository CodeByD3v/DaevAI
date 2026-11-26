import pytest

from backtest.data import _BARS_SQL, _SYMBOLS_SQL
from strategy.base import Bar, BarContinuityError, validate_contiguous_bars


def test_backtests_only_load_complete_candles():
    assert "quality = 'COMPLETE'" in str(_BARS_SQL)
    assert "quality = 'COMPLETE'" not in str(_SYMBOLS_SQL)


def test_research_input_must_be_ordered_and_contiguous():
    bars = [Bar(0, 1, 1, 1, 1, 1), Bar(60_000, 1, 1, 1, 1, 1)]
    validate_contiguous_bars(bars, 60_000, symbol="BTCUSDT")
    with pytest.raises(BarContinuityError, match="BTCUSDT"):
        validate_contiguous_bars([bars[0], Bar(180_000, 1, 1, 1, 1, 1)], 60_000, symbol="BTCUSDT")
    with pytest.raises(BarContinuityError, match="observed 0ms"):
        validate_contiguous_bars([bars[0], bars[0]], 60_000, symbol="BTCUSDT")
