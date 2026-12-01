"""Shared validation for protection levels on new simulated entries."""

from decimal import Decimal
from math import isfinite

from shared.models import Direction

Price = float | Decimal


def is_finite_price(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return False
    if isinstance(value, Decimal) and not value.is_finite():
        return False
    try:
        return isfinite(value)
    except (OverflowError, ValueError):
        return False


def validate_entry_prices(
    direction: Direction, entry: Price, stop: Price | None, target: Price | None, *,
    require_stop: bool = True, require_target: bool = True,
) -> str | None:
    if direction is not Direction.LONG and direction is not Direction.SHORT:
        return "invalid_direction"
    if not is_finite_price(entry) or entry <= 0:
        return "invalid_entry"
    long = direction is Direction.LONG
    if stop is None:
        if require_stop:
            return "invalid_stop"
    elif not is_finite_price(stop) or stop <= 0 or (stop >= entry if long else stop <= entry):
        return "invalid_stop"
    if target is None:
        if require_target:
            return "invalid_target"
    elif not is_finite_price(target) or target <= 0 or (target <= entry if long else target >= entry):
        return "invalid_target"
    return None


def validate_trade_intent(
    direction: Direction, entry: Price, stop: Price | None, target: Price | None, max_bars: int | None,
) -> str | None:
    reason = validate_entry_prices(direction, entry, stop, target)
    if reason is not None:
        return reason
    # Persisted max_bars is a PostgreSQL INTEGER. bool is an int subclass.
    if type(max_bars) is not int or not 0 < max_bars <= 2_147_483_647:
        return "invalid_expiry"
    return None
