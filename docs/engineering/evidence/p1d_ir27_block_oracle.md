# IR27 independent moving-block arithmetic oracle

Passed at `fa8ea62d312523ee26112aca11ab30e5414341a8` with CPython 3.11.9.
The fixture uses 48 aligned periods across separated 15-, 16-, and 17-period
segments. It derives conditional block and truncated-tail means with exact
fractions. It independently regenerates every common PCG64 start and compares
the schedule digest, raw and Holm p-values, and multiplicity-adjusted bounds.
The oracle also checks tied Holm values, an undersized sample and unavailable
adjusted-tail resolution. An initial harness attempt used the dataclass
replacement API on a Pydantic contract. The final run uses the contract's
copy operation and preserves the same numerical assertions.

| Hypothesis | Raw p | Holm p | Lower bound | Upper bound |
| --- | ---: | ---: | ---: | ---: |
| cash | .012 | .024 | 0.00006145901150173623 | 0.001322852240668403 |
| ema | .362 | .362 | -0.00022379557291666668 | 0.0003458658854166667 |

Start schedule SHA-256 `de22c8d1e229745e0156d118a63dcb6bd8faf08d86573e1571d29e9a4f636004`.
Run the code from the repository root with the project interpreter and repository
on `PYTHONPATH`.

```python
"""Independent finite moving-block arithmetic on three separated folds."""

from fractions import Fraction
from hashlib import sha256
import json
from math import ceil
from struct import pack

import numpy as np

from research.contracts import ResearchError
from research.robustness import BAR_MS, BootstrapSpec, PairedFold, holm, infer

family = ("cash", "ema")
length, repeat, seed = 2, 999, 2417
raw = [[(period % 7 - 2, 2 - (period * 3 + fold) % 5) for period in range(n)]
       for fold, n in enumerate((15, 16, 17))]
folds = tuple(PairedFold(f"f{i}", i * 40 * BAR_MS, family,
                         tuple(tuple(x / 1024 for x in row) for row in rows))
              for i, rows in enumerate(raw))
spec = BootstrapSpec(family=family, block_lengths=(length,), resamples=repeat,
                     alpha=.05, seed=seed, plausibility_sha256="a" * 64)
sizes = sum(map(len, raw))
expected_total = [Fraction(0), Fraction(0)]
observed = [sum(row[col] for fold in raw for row in fold) for col in range(2)]
for fold in raw:
    starts = len(fold) - length + 1
    full, tail = divmod(len(fold), length)
    for col in range(2):
        expected_total[col] += Fraction(sum(sum(row[col] for row in fold[start:start+length])
                                            for start in range(starts)) * full, starts)
        expected_total[col] += Fraction(sum(sum(row[col] for row in fold[start:start+tail])
                                            for start in range(starts)), starts)

draws = [[], []]
ordered_starts = sha256()
for index in range(repeat):
    seed_bytes = json.dumps(("daevai.p1d.pcg64.v1", seed, f"block-{length}", index), separators=(",", ":")).encode()
    worker_seed = int.from_bytes(sha256(seed_bytes).digest(), "big")
    rng = np.random.Generator(np.random.PCG64(worker_seed))
    sample = []
    for fold in raw:
        slots = ceil(len(fold) / length)
        positions = rng.integers(0, len(fold) - length + 1, size=slots, dtype=np.int64)
        block = []
        for position in positions:
            ordered_starts.update(pack("<q", int(position)))
            block.extend(fold[int(position):int(position) + length])
        sample.extend(block[:len(fold)])
    for col in range(2):
        draws[col].append(Fraction(sum(row[col] for row in sample)) - expected_total[col])

result = infer(folds, spec).lengths[0]
assert result.index_sha256 == ordered_starts.hexdigest()
rank = ceil((repeat + 1) * (1 - .05 / 2))
ratios = [(1 + sum(d >= observed[col] for d in values)) / (repeat + 1) for col, values in enumerate(draws)]
adjusted = {}
previous = 0.0
for order, col in enumerate(sorted(range(2), key=lambda c: (ratios[c], family[c]))):
    previous = max(previous, min(1.0, (2 - order) * ratios[col]))
    adjusted[col] = previous
for col, item in enumerate(result.comparisons):
    expected_lower = (observed[col] - sorted(draws[col])[rank - 1]) / (1024 * sizes)
    expected_upper = (observed[col] - sorted(draws[col], reverse=True)[rank - 1]) / (1024 * sizes)
    assert abs(item.estimate - observed[col] / (1024 * sizes)) < 1e-15
    assert item.raw_p == ratios[col] and item.adjusted_p == adjusted[col]
    assert abs(item.lower - float(expected_lower)) < 1e-15
    assert abs(item.upper - float(expected_upper)) < 1e-15
    print(item.hypothesis_id, item.raw_p, item.adjusted_p, item.lower, item.upper)
try:
    infer((PairedFold("small", 0, family, ((0.0, 0.0),) * 4),), spec)
except ResearchError as error:
    assert error.reason == "insufficient_blocks"
else:
    raise AssertionError("unsupported toy sample accepted")
print(ordered_starts.hexdigest())

assert holm({"beta": .01, "alpha": .01, "gamma": .04}) == {"alpha": .03, "beta": .03, "gamma": .04}
try:
    infer(folds, spec.model_copy(update={"alpha": .001}))
except ResearchError as error:
    assert error.reason == "insufficient_resample_resolution"
else:
    raise AssertionError("unavailable adjusted tail was accepted")
```
