from backtest.data import _BARS_SQL, _SYMBOLS_SQL


def test_backtests_only_load_complete_candles():
    assert "quality = 'COMPLETE'" in str(_BARS_SQL)
    assert "quality = 'COMPLETE'" in str(_SYMBOLS_SQL)
