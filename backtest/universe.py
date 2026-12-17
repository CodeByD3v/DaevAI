"""Which symbols a backtest may trade.

The ``candles`` table holds every symbol the collector saw, including things the
simple EMA baseline should not treat as 24/7 crypto: equity and commodity
perpetuals, delivery contracts that expire, USDC-margined pairs. A *universe*
is a named, rule-based eligibility filter over the ``symbols`` reference table.

Rules use only facts known in advance (contract type, quote asset, underlying
type), never performance and never "is it still listed today", so a filtered
backtest has no survivorship or look-ahead bias. Delisted symbols keep their
``symbols`` row and are NOT excluded for being delisted.

The same rule must be reused by paper and live trading: if the backtest
trades one set of symbols and production another, the backtest result does not
describe what runs. Keep the definition in this one place.

* ``all``              every symbol that has candles in the window (the default).
* ``usdt-perp-crypto`` contract_type PERPETUAL, quote USDT, underlying COIN.
  A symbol with no ``symbols`` row cannot be classified and is excluded (and
  counted as ``unclassified`` in the report).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from sqlalchemy import bindparam, text

from core.database import SessionProvider

UNIVERSES = ("all", "usdt-perp-crypto")

_SYMBOLS_SQL = text(
    "SELECT symbol, contract_type, quote_asset, underlying_type FROM symbols WHERE symbol IN :symbols"
).bindparams(bindparam("symbols", expanding=True))


@dataclass(frozen=True, slots=True)
class UniverseSelection:
    universe: str
    selected: list[str]
    excluded: list[str] = field(default_factory=list)
    unclassified: list[str] = field(default_factory=list)  # no row in ``symbols``; also in ``excluded``


def is_usdt_perp_crypto(contract_type: str, quote_asset: str, underlying_type: str) -> bool:
    return contract_type == "PERPETUAL" and quote_asset == "USDT" and underlying_type == "COIN"


def partition_symbols(
    wanted: Iterable[str], rows: Iterable[tuple[str, str, str, str]], universe: str,
) -> UniverseSelection:
    """Pure core of :func:`select_universe`. ``rows`` = (symbol, contract_type, quote_asset, underlying_type)."""
    if universe not in UNIVERSES:
        raise ValueError(f"unknown universe {universe!r}; use one of {list(UNIVERSES)}")
    names = sorted(set(wanted))
    if universe == "all":
        return UniverseSelection(universe, names)
    info = {r[0]: (r[1], r[2], r[3]) for r in rows}
    selected: list[str] = []
    excluded: list[str] = []
    unclassified: list[str] = []
    for name in names:
        if name not in info:
            unclassified.append(name)
            excluded.append(name)
        elif is_usdt_perp_crypto(*info[name]):
            selected.append(name)
        else:
            excluded.append(name)
    return UniverseSelection(universe, selected, excluded, unclassified)


async def select_universe(db: SessionProvider, wanted: Iterable[str], universe: str) -> UniverseSelection:
    names = sorted(set(wanted))
    if universe == "all" or not names:
        return partition_symbols(names, [], universe)
    rows: list[tuple[str, str, str, str]] = []
    for i in range(0, len(names), 200):
        async with db.session() as session:
            res = await session.execute(_SYMBOLS_SQL, {"symbols": names[i : i + 200]})
            rows.extend((r[0], r[1], r[2], r[3]) for r in res.all())
    return partition_symbols(names, rows, universe)


_ALL_SQL = text("SELECT symbol, contract_type, quote_asset, underlying_type FROM symbols")


async def universe_members(db: SessionProvider, universe: str) -> list[str]:
    """Every symbol in the ``symbols`` table that belongs to ``universe`` (sorted).

    Paper and live trading use this so they trade the same set the backtest was run on.
    """
    async with db.session() as session:
        rows = [(r[0], r[1], r[2], r[3]) for r in (await session.execute(_ALL_SQL)).all()]
    return partition_symbols([r[0] for r in rows], rows, universe).selected
