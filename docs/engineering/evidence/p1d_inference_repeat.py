"""Compare repeated inference on the same fixture in one warmed interpreter."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

from research import robustness
from tools import benchmark_p1d

BASELINE = "4408e03f98400d8c80609277ceb92413e937333e"


def run() -> dict[str, object]:
    source = subprocess.check_output(["git", "show", f"{BASELINE}:research/robustness.py"])
    with TemporaryDirectory(prefix="p1d-inference-reference-") as folder:
        path = Path(folder) / "reference.py"
        path.write_bytes(source)
        module = importlib.util.spec_from_file_location("p1d_reference_inference", path)
        assert module is not None and module.loader is not None
        baseline = importlib.util.module_from_spec(module)
        sys.modules[module.name] = baseline
        try:
            module.loader.exec_module(baseline)
            cases = {"baseline": baseline, "optimized": robustness}
            runs: dict[str, list[dict[str, object]]] = {"baseline": [], "optimized": []}
            for order in (("baseline", "optimized"), ("optimized", "baseline"),
                          ("baseline", "optimized"), ("optimized", "baseline")):
                for name in order:
                    implementation = cases[name]
                    with patch.multiple(benchmark_p1d, infer=implementation.infer,
                                        BootstrapSpec=implementation.BootstrapSpec,
                                        PairedFold=implementation.PairedFold):
                        runs[name].append(benchmark_p1d.run_worker("inference"))
        finally:
            del sys.modules[module.name]
    assert len({row["inference_sha256"] for records in runs.values() for row in records}) == 1
    return {"baseline_revision": BASELINE, "optimized_revision": subprocess.check_output(
                ["git", "rev-parse", "HEAD"], text=True,
            ).strip(), "numpy": np.__version__, "warmup_count_per_revision": 1,
            "warmup": {name: samples[0] for name, samples in runs.items()},
            "measured": {name: samples[1:] for name, samples in runs.items()}}


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, allow_nan=False))
