"""Run once from the project root, locally AND on the server:  python fix_lint_types.py

Two small clean-ups found by mypy/ruff after the cap fixes. Behaviour does not change.
* backtest/engine.py: _open() returns "_Position | None", so its early exits must say `return None`
  (mypy: "Return value expected").
* paper/resolver.py: replace an assigned lambda with a def (ruff E731).
Safe to run twice: a file that is already fixed is left alone. Keeps a .bak3 copy of what it changes.
"""
import shutil
from pathlib import Path

ENGINE = "backtest/engine.py"
RESOLVER = "paper/resolver.py"
KEYS = ("max_positions", "invalid_stop", "invalid_target", "no_margin")


def fix_engine() -> str:
    text = Path(ENGINE).read_text()
    changed = False
    for key in KEYS:
        old = f'self._skipped["{key}"] += 1\n            return\n'
        new = f'self._skipped["{key}"] += 1\n            return None\n'
        if old in text:
            if text.count(old) != 1:
                raise SystemExit(f"{ENGINE}: {key!r} early exit found {text.count(old)} times; nothing written")
            text = text.replace(old, new)
            changed = True
        elif new not in text:
            raise SystemExit(f"{ENGINE}: could not find the {key!r} early exit; nothing written")
    if not changed:
        return f"{ENGINE}: already fixed"
    shutil.copy(ENGINE, ENGINE + ".bak3")
    Path(ENGINE).write_text(text)
    return f"{ENGINE}: patched"


def fix_resolver() -> str:
    text = Path(RESOLVER).read_text()
    old = "    d = lambda v: None if v is None else Decimal(str(v))\n"
    new = (
        "    def d(v: object) -> Decimal | None:\n"
        "        return None if v is None else Decimal(str(v))\n\n"
    )
    if old not in text:
        if "def d(v: object)" in text:
            return f"{RESOLVER}: already fixed"
        raise SystemExit(f"{RESOLVER}: lambda line not found; nothing written")
    if text.count(old) != 1:
        raise SystemExit(f"{RESOLVER}: lambda line found {text.count(old)} times; nothing written")
    shutil.copy(RESOLVER, RESOLVER + ".bak3")
    Path(RESOLVER).write_text(text.replace(old, new))
    return f"{RESOLVER}: patched"


print(fix_engine())
print(fix_resolver())