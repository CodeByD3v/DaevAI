from decimal import Decimal

from market.events import CandleClosedEvent, CandleQuality


def test_candle_without_quality_metadata_is_not_eligible():
    candle = CandleClosedEvent(
        symbol="BTCUSDT", timeframe="1m", open_time_ms=0,
        open=Decimal(1), high=Decimal(2), low=Decimal(1), close=Decimal(2),
        volume=Decimal(1), quote_volume=Decimal(2), trade_count=1, timestamp_ms=60_000,
    )
    assert candle.quality is CandleQuality.UNKNOWN
    assert not candle.complete
    assert candle.model_copy(update={"quality": CandleQuality.COMPLETE}).complete
