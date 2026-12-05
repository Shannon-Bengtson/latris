"""One Monte Carlo for every model type (``operations/monte_carlo.py``; latris#151).

Each type's Monte Carlo, ported onto the shared loop, must give what its own loop gave: the golden
payloads in ``golden/`` were recorded from the per-type code before the port (300 runs, seed 7, on the
testing examples; the PSA's also with a set of probabilities and a correlation), so the same draws must
give the same numbers.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest

from latris.operations import decision_tree as dt
from latris.operations import equation_model as em
from latris.operations import monte_carlo as mc
from latris.operations import psa
from latris.operations import risk_uncertainty as ru
from latris.operations import uncertainty as unc
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import dump_model
from latris.testing import build_example

HERE = Path(__file__).parent / "golden"
GOLDEN = json.loads((HERE / "monte_carlo_risk_eq.json").read_text())
PSA = json.loads((HERE / "psa.json").read_text())
ULID = re.compile(r"[a-z-]+_[0-9A-HJKMNP-TV-Z]{26}")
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
    elif isinstance(a, str) and ULID.fullmatch(a):  # an ID the example's build made (a fitted range's run)
        assert isinstance(b, str) and ULID.fullmatch(b) and a.split("_")[0] == b.split("_")[0], where
    else:
        assert a == b, where


def _drop(root: Path, cell: str) -> None:
    store = unc.load(ProjectPaths(root))
    store.entries = [e for e in store.entries if e.parameter_cell_id != cell]
    dump_model(store, ProjectPaths(root).parameter_uncertainty_yaml)


def _examples(base: Path) -> dict[str, Path]:
    roots = {n: build_example(n, base / n) for n in (*RISK, "equation_model", "decision_tree", "markov",
                                                      "markov_survival")}
    # A set of probabilities and a correlation in each PSA type (the golden's ``*_sets`` cases).
    roots["decision_tree_sets"] = r = build_example("decision_tree", base / "decision_tree_sets")
    _drop(r, "decision_tree:probability")
    t = dt.load_tree(root=r)
    chance = next(n for n in t.children if n in t.uncertainty)
    psa.set_range("decision_tree", chance, "dirichlet", {"n": 40}, quantity="probabilities", root=r)
    psa.set_correlation("decision_tree", "Launched, high demand", "Launched, low demand", 0.6, root=r)
    roots["markov_sets"] = r = build_example("markov", base / "markov_sets")
    _drop(r, "markov:transition")
    psa.set_range("markov", "Healthy", "dirichlet", {"n": 60}, quantity="leaving", root=r)
    psa.set_correlation("markov", "Sick", "Sick", -0.5, quantity="cost", other_quantity="utility", root=r)
    return roots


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


@pytest.mark.parametrize("sampling", ["lhs", "random"])
@pytest.mark.parametrize(("case", "model_type"), [("decision_tree", "decision_tree"), ("markov", "markov"),
                                                  ("markov_survival", "markov"),
                                                  ("decision_tree_sets", "decision_tree"),
                                                  ("markov_sets", "markov")])
def test_the_psa_gives_what_it_gave(examples, case, model_type, sampling):
    got = psa.run(model_type, runs=300, seed=7, sampling=sampling, root=examples[case])
    _same(json.loads(json.dumps(got)), PSA[f"{case}-{sampling}"])


def test_runs_outside_the_limits_are_refused():
    with pytest.raises(ValueError, match="runs must be between 10 and 50"):
        mc.check_runs(5, 50)
