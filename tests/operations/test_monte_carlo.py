"""One Monte Carlo for every model type (``operations/monte_carlo.py``; latris#151).

Each type's Monte Carlo, ported onto the shared loop, must give what its own loop gave: the golden
payloads in ``golden/monte_carlo_risk_eq.json`` were recorded from the per-type code before the port
(300 runs, seed 7, on the testing examples), so the same draws must give the same numbers.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from latris.operations import equation_model as em
from latris.operations import monte_carlo as mc
from latris.operations import risk_uncertainty as ru
from latris.testing import build_example

GOLDEN = json.loads((Path(__file__).parent / "golden" / "monte_carlo_risk_eq.json").read_text())
RISK = ("fault_tree", "bow_tie", "event_tree")


def _same(a, b, where="") -> None:
    if isinstance(a, float) or isinstance(b, float):
        assert a is not None and b is not None and math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-15), where
    elif isinstance(a, dict):
        assert set(a) == set(b), f"{where}: {sorted(set(a) ^ set(b))}"
        for k in a:
            _same(a[k], b[k], f"{where}.{k}")
    elif isinstance(a, list):
        assert len(a) == len(b), where
        for i, (x, y) in enumerate(zip(a, b, strict=True)):
            _same(x, y, f"{where}[{i}]")
    else:
        assert a == b, where


def _examples(base: Path) -> dict[str, Path]:
    return {n: build_example(n, base / n) for n in (*RISK, "equation_model")}


@pytest.fixture
def examples(built_once) -> dict[str, Path]:
    return built_once(_examples)


@pytest.mark.parametrize("sampling", ["lhs", "random"])
@pytest.mark.parametrize("model_type", RISK)
def test_the_risk_types_give_what_they_gave(examples, model_type, sampling):
    got = ru.monte_carlo(model_type, runs=300, seed=7, sampling=sampling, root=examples[model_type])
    _same(json.loads(json.dumps(got)), GOLDEN[f"{model_type}-{sampling}"])


@pytest.mark.parametrize("sampling", ["lhs", "random"])
def test_the_equation_model_gives_what_it_gave(examples, sampling):
    got = em.monte_carlo(runs=300, seed=7, sampling=sampling, root=examples["equation_model"])
    _same(json.loads(json.dumps(got)), GOLDEN[f"equation_model-{sampling}"])


def test_runs_outside_the_limits_are_refused():
    with pytest.raises(ValueError, match="runs must be between 10 and 50"):
        mc.check_runs(5, 50)
