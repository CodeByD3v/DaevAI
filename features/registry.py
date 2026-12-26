"""Versioned feature definitions and declared consumer profiles."""

from dataclasses import dataclass
from typing import NamedTuple

FEATURE_SET_VERSION = "p1c.closed_trade.v1"
WINDOW_CAP = 256
KEY_CAP = 2_000
REVISION_CAP = 4
TIMEFRAMES = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}


class FeatureDefinition(NamedTuple):
    name: str
    units: str
    formula: str
    parameter: str | None


REGISTRY = (
    FeatureDefinition("close_return_1.v1", "fraction", "(close-prev_close)/prev_close", None),
    FeatureDefinition("close_return_6.v1", "fraction", "(close-close_6)/close_6", None),
    FeatureDefinition("atr.v1", "quote_price", "Wilder mean of true range with predecessor", "atr"),
    FeatureDefinition("atr_pct.v1", "percentage_points", "100*atr/close", "atr"),
    FeatureDefinition("ema_slope.v1", "fraction_per_bar", "SMA-seeded EMA, (ema-prev_ema)/prev_ema", "ema"),
    FeatureDefinition("adx.v1", "index_points", "Wilder TR/DM and DX, seed on consecutive defined DX", "adx"),
    FeatureDefinition("relative_volume.v1", "multiple", "volume/prior mean volume", "volume"),
    FeatureDefinition("taker_buy_imbalance.v1", "fraction", "2*(taker_buy/volume)-1", None),
    FeatureDefinition("donchian_upper.v1", "quote_price", "prior maximum high", "donchian"),
    FeatureDefinition("donchian_lower.v1", "quote_price", "prior minimum low", "donchian"),
    FeatureDefinition("settled_funding_rate.v1", "fraction_per_settlement", "latest expected regular rate", None),
)
FEATURE_NAMES = tuple(item.name for item in REGISTRY)
CANDLE_REQUIRED = tuple(FEATURE_NAMES[index] for index in (0, 2, 3, 6))


@dataclass(frozen=True, slots=True)
class Parameters:
    atr: int = 14
    ema: int = 20
    adx: int = 14
    volume: int = 20
    donchian: int = 20

    def __post_init__(self) -> None:
        values = (self.atr, self.ema, self.adx, self.volume, self.donchian)
        if any(type(value) is not int or not 1 <= value <= WINDOW_CAP for value in values):
            raise ValueError("invalid_feature_period")


@dataclass(frozen=True, slots=True)
class FeatureProfile:
    profile_id: str
    required: tuple[str, ...]
    decision_lag_ms: int = 0
    timing_evidence_ref: str | None = None
    require_lifetime: bool = False

    def __post_init__(self) -> None:
        if (not self.profile_id or len(set(self.required)) != len(self.required)
                or any(name not in FEATURE_NAMES for name in self.required)
                or type(self.decision_lag_ms) is not int or self.decision_lag_ms < 0):
            raise ValueError("invalid_feature_profile")
        object.__setattr__(self, "required", tuple(name for name in FEATURE_NAMES if name in self.required))


CANDLE_ONLY = FeatureProfile("candle_only.v1", CANDLE_REQUIRED)
FUNDING_DEPENDENT = FeatureProfile("funding_dependent.v1", (*CANDLE_REQUIRED, FEATURE_NAMES[-1]))
DEFAULT_PARAMETERS = Parameters()
