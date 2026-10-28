"""
Symbol registry: fetches Binance USDT-M Futures contract specs and keeps
them refreshed. Only responsibility: know which symbols exist and their
trading rules (tick size, lot size). Never makes trading decisions.
See docs/ARCHITECTURE.md §5.1.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from core.health import HealthStatus
from core.logging import get_logger
from market.rest_client import BinanceRestClient
from shared.models import Symbol

log = get_logger(__name__)

EXCHANGE_INFO_PATH = "/fapi/v1/exchangeInfo"
EXCHANGE_INFO_WEIGHT = 1

# Binance's exchangeInfo response does not include a per-symbol max
# leverage (that's a separate, differently-shaped endpoint -- leverage
# brackets -- fetched and enforced by the Risk Service in Phase 5, not
# here). This is a conservative placeholder used only until then; the
# Risk Engine is what actually gates leverage before an order is placed,
# so a stale value here is never trading-unsafe, only a display default.
_PLACEHOLDER_MAX_LEVERAGE = 20


def _opt_int(value: object) -> int | None:
    """Binance sends dates as ints (ms); treat missing/garbage as unknown, not an error."""
    try:
        return int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return None


def _join_sub_types(value: object) -> str:
    if isinstance(value, (list, tuple)):
        return ",".join(str(v) for v in value)
    return str(value) if value else ""


def _extract_filter(filters: list[dict], filter_type: str) -> dict | None:
    for f in filters:
        if f.get("filterType") == filter_type:
            return f
    return None


def parse_symbols(raw_exchange_info: dict) -> list[Symbol]:
    """Pure function: raw Binance exchangeInfo JSON -> list[Symbol].
    No network calls, no side effects -- fully unit-testable with a
    fixture. Skips (and logs) any entry that doesn't have the fields
    a Symbol requires, rather than failing the whole batch over one
    malformed or unexpected contract type."""
    symbols: list[Symbol] = []

    for entry in raw_exchange_info.get("symbols", []):
        name = entry.get("symbol", "<unknown>")
        try:
            filters = entry.get("filters", [])
            price_filter = _extract_filter(filters, "PRICE_FILTER")
            lot_filter = _extract_filter(filters, "LOT_SIZE")

            if price_filter is None or lot_filter is None:
                log.info("symbols.skip_missing_filters", symbol=name)
                continue

            symbols.append(
                Symbol(
                    name=name,
                    base_asset=entry["baseAsset"],
                    quote_asset=entry["quoteAsset"],
                    tick_size=Decimal(price_filter["tickSize"]),
                    lot_size=Decimal(lot_filter["stepSize"]),
                    max_leverage=_PLACEHOLDER_MAX_LEVERAGE,
                    is_active=(entry.get("status") == "TRADING"),
                    status=str(entry.get("status", "")),
                    contract_type=str(entry.get("contractType", "")),
                    margin_asset=str(entry.get("marginAsset", "")),
                    underlying_type=str(entry.get("underlyingType", "")),
                    underlying_sub_type=_join_sub_types(entry.get("underlyingSubType")),
                    onboard_date_ms=_opt_int(entry.get("onboardDate")),
                    delivery_date_ms=_opt_int(entry.get("deliveryDate")),
                )
            )
        except (KeyError, InvalidOperation, TypeError) as exc:
            log.info("symbols.skip_malformed", symbol=name, error=str(exc))
            continue

    return symbols


class SymbolRegistry:
    """Implements the Service lifecycle protocol. Holds the current
    snapshot of symbols in memory; refresh() re-fetches from Binance.
    Periodic refresh is wired up via core.scheduler once that's built
    (Phase 1 continues) -- for now, start() does one fetch and refresh()
    can be called manually or by the scheduler later."""

    def __init__(self, rest_client: BinanceRestClient) -> None:
        self._rest_client = rest_client
        self._symbols: dict[str, Symbol] = {}

    async def start(self) -> None:
        await self.refresh()

    async def stop(self) -> None:
        pass  # no persistent resource of our own -- rest_client owns the connection

    async def health(self) -> HealthStatus:
        if not self._symbols:
            return HealthStatus(name="symbol_registry", healthy=False, detail="no symbols loaded")
        return HealthStatus(name="symbol_registry", healthy=True, detail=f"{len(self._symbols)} symbols")

    async def ready(self) -> bool:
        return bool(self._symbols)

    async def refresh(self) -> None:
        raw = await self._rest_client.get(EXCHANGE_INFO_PATH, weight=EXCHANGE_INFO_WEIGHT)
        parsed = parse_symbols(raw)
        self._symbols = {s.name: s for s in parsed}
        log.info("symbols.refreshed", count=len(self._symbols))

    def get(self, name: str) -> Symbol | None:
        return self._symbols.get(name)

    def all(self) -> tuple[Symbol, ...]:
        return tuple(self._symbols.values())

    def active(self) -> tuple[Symbol, ...]:
        return tuple(s for s in self._symbols.values() if s.is_active)