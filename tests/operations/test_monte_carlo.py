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
import shutil
from pathlib import Path

import pytest

from latris.operations import bn, bn_scenarios, bow_tie, library, psa, ranges, sd, sd_scenarios
from latris.operations import decision_tree as dt
from latris.operations import equation_model as em
from latris.operations import monte_carlo as mc
from latris.operations import risk_uncertainty as ru
from latris.operations import uncertainty as unc
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import dump_model, load_model
from latris.schema import Substrate
from latris.testing import build_example

# The fixtures build several projects, seconds each; one worker runs the file, so each is built once in a run.
pytestmark = pytest.mark.xdist_group("monte-carlo")

HERE = Path(__file__).parent / "golden"
GOLDEN = json.loads((HERE / "monte_carlo_risk_eq.json").read_text(encoding="utf-8"))
PSA = json.loads((HERE / "psa.json").read_text(encoding="utf-8"))
BN = json.loads((HERE / "bn_monte_carlo.json").read_text(encoding="utf-8"))
SD = json.loads((HERE / "sd_monte_carlo.json").read_text(encoding="utf-8"))
ULID = re.compile(r"[a-z-]+_[0-9A-HJKMNP-TV-Z]{26}")
RISK = ("fault_tree", "bow_tie", "event_tree")


def _same(a, b, where="", *, rel: float = 1e-9, abs_: float = 1e-15) -> None:
    if isinstance(a, float) or isinstance(b, float):
        assert a is not None and b is not None and math.isclose(a, b, rel_tol=rel, abs_tol=abs_), \
            f"{where}: {a!r} against {b!r}"
    elif isinstance(a, dict):
        assert set(a) == set(b), f"{where}: {sorted(set(a) ^ set(b))}"
        for k in a:
            _same(a[k], b[k], f"{where}.{k}", rel=rel, abs_=abs_)
    elif isinstance(a, list):
        assert len(a) == len(b), where
        for i, (x, y) in enumerate(zip(a, b, strict=True)):
            _same(x, y, f"{where}[{i}]", rel=rel, abs_=abs_)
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
    # The golden was recorded when a degraded barrier kept its PFD in the frequencies; it gets no credit now
    # (latris#192), so the bow-tie example's degraded barrier is put back in place to read the recorded model.
    bow_tie.set_barrier("Corrosion inhibitor", status="in_place", root=roots["bow_tie"])
    # A set of probabilities and a correlation in each PSA type (the golden's ``*_sets`` cases).
    roots["decision_tree_sets"] = r = build_example("decision_tree", base / "decision_tree_sets")
    _drop(r, "decision_tree:probability")
    t = dt.load_tree(root=r)
    chance = next(n for n in t.children if n in t.uncertainty)
    ranges.set_range("decision_tree", chance, "dirichlet", {"n": 40}, quantity="probabilities", root=r)
    ranges.set_correlation("decision_tree", "Launched, high demand", "Launched, low demand", 0.6, root=r)
    roots["markov_sets"] = r = build_example("markov", base / "markov_sets")
    _drop(r, "markov:transition")
    ranges.set_range("markov", "Healthy", "dirichlet", {"n": 60}, quantity="leaving", root=r)
    ranges.set_correlation("markov", "Sick", "Sick", -0.5, quantity="cost", other_quantity="utility", root=r)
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
    """The PSA gives what it gave, to stated tolerances (#188):

    - absolute, 1e-12 of the largest value in the result: EVPI and the CEAC's values are differences of costs
      around 1e4, so summing in another order (a threaded BLAS reduction) moves them by ~1e-12 of the costs,
      where the 1e-15 the other goldens use fails;
    - relative, 1e-6 where the hazard comes from a survival fit (an optimiser run to a gradient tolerance of
      1e-8, whose path, and so its last digits, follows the same rounding), 1e-9 elsewhere;
    - with a survival fit the absolute tolerance is 1e-9 of the largest value, not 1e-12: the fit's last
      digits move every cost, and EVPI is a difference of costs, so a relative tolerance on it is the wrong
      measure. CI gave an EVPI of 2.29026191 against 2.29025802 (3.9e-6 apart, 3.4e-11 of the costs) on a
      commit that touched none of this.

    All are far below any change a code change would make to a result.
    """
    got = psa.run(model_type, runs=300, seed=7, sampling=sampling, root=examples[case])
    want = PSA[f"{case}-{sampling}"]
    scale = max(_magnitudes(want), default=1.0)
    fitted = case == "markov_survival"
    _same(json.loads(json.dumps(got)), want, rel=1e-6 if fitted else 1e-9, abs_=(1e-9 if fitted else 1e-12) * scale)


def _magnitudes(x):
    """Every number's size in a nested result."""
    if isinstance(x, bool):
        return
    if isinstance(x, int | float):
        if math.isfinite(x):
            yield abs(x)
    elif isinstance(x, dict):
        for v in x.values():
            yield from _magnitudes(v)
    elif isinstance(x, list):
        for v in x:
            yield from _magnitudes(v)


def _asia(root: Path) -> Path:
    library.new_project("asia", root)
    ranges.set_range("bn", "Lung cancer", "dirichlet", {"n": 20}, root=root)
    ranges.set_range("bn", "Bronchitis", "dirichlet", {"n": 50}, root=root)
    ranges.set_range("bn", "Tuberculosis", "dirichlet", {"n": 5}, row="Visit to Asia=yes", root=root)
    ranges.set_range("bn", "Tuberculosis or cancer", "dirichlet", {"n": 30}, root=root)  # a deterministic OR: rows of 0 and 1
    return root


def _networks(base: Path) -> dict[str, Path]:
    plain = _asia(base / "plain")
    bn_scenarios.set_scenario("pilot", observe=["Visit to Asia=yes"], tables=["Lung cancer[Smoking=yes]=0.2,0.8"],
                              root=plain)
    noisy = _asia(base / "noisy")  # Dyspnoea as a Noisy-OR, then with a leak of 0 and a cause of 1
    paths = ProjectPaths(noisy)
    dys = next(e.id for e in load_model(Substrate, paths.conceptual_yaml).entities if e.label == "Dyspnoea")
    cpts = bn._load_cpts(paths)
    cpts.entries = [e for e in cpts.entries if e.target_id != dys]
    dump_model(cpts, bn._cpt_path(paths))
    bn.set_noisy_or("Dyspnoea", 0.1, [("Tuberculosis or cancer", "yes", 0.8), ("Bronchitis", "yes", 0.7)],
                    active="yes", root=noisy)
    ranges.set_range("bn", "Dyspnoea", "dirichlet", {"n": 25}, root=noisy)
    edges = base / "edges"
    shutil.copytree(noisy, edges)
    bn.set_noisy_or("Dyspnoea", 0.0, [("Tuberculosis or cancer", "yes", 1.0), ("Bronchitis", "yes", 0.7)],
                    active="yes", root=edges)
    return {"plain": plain, "noisy": noisy, "edges": edges}


@pytest.fixture
def networks(built_once) -> dict[str, Path]:
    return built_once(_networks)


def _named(p: dict) -> dict:
    """Node ids differ between builds: name each by its label."""
    p = {k: v for k, v in p.items() if k != "seconds"}
    s = json.dumps(p, sort_keys=True)
    for i, label in p.get("labels", {}).items():
        s = s.replace(i, f"<{label}>")
    return json.loads(s)


BN_CASES = {
    "plain": ("plain", lambda r: bn.run_monte_carlo("Dyspnoea", evidence={"Smoking": "yes"}, runs=200, seed=7, root=r)),
    "plain_state": ("plain", lambda r: bn.run_monte_carlo("Lung cancer", state="no", runs=200, seed=3, root=r)),
    "soft": ("plain", lambda r: bn.run_monte_carlo("Dyspnoea", soft={"Positive X-ray": {"yes": 0.7}},
                                                   likelihood={"Bronchitis": {"yes": 2.0, "no": 1.0}}, runs=200,
                                                   seed=7, root=r)),
    "intervention": ("plain", lambda r: bn.run_monte_carlo("Dyspnoea", interventions={"Smoking": "yes"}, runs=200,
                                                           seed=7, root=r)),
    "scenario": ("plain", lambda r: bn.run_monte_carlo("Dyspnoea", scenario="pilot", runs=200, seed=7, root=r)),
    "compare": ("plain", lambda r: bn.run_compare("Dyspnoea", ["pilot"], evidence={"Smoking": "yes"}, runs=150,
                                                  seed=5, root=r)),
    "noisy": ("noisy", lambda r: bn.run_monte_carlo("Dyspnoea", runs=200, seed=7, root=r)),
    "noisy_edges": ("edges", lambda r: bn.run_monte_carlo("Dyspnoea", runs=200, seed=7, root=r)),
}


@pytest.mark.parametrize("case", BN_CASES)
def test_the_bayesian_network_gives_what_it_gave(networks, case):
    where, run = BN_CASES[case]
    _same(_named(json.loads(json.dumps(run(networks[where])))), BN[case])


def _system(base: Path) -> Path:
    root = build_example("system", base / "system")
    sd_scenarios.set_scenario("cleaner", ["Emission Rate=100"], root=root)
    sd_scenarios.set_scenario("cleaner later", ["Perception Delay=24"], extends="cleaner", root=root)
    return root


@pytest.fixture
def system(built_once) -> Path:
    return built_once(_system)


SD_CASES = {
    "default": lambda r: sd.run_monte_carlo(runs=60, seed=7, root=r),
    "random_vars": lambda r: sd.run_monte_carlo(runs=60, seed=3, sampling="random",
                                                variables=["PM2.5 Load", "Perceived Load", "Emission"], root=r),
    "scenario": lambda r: sd.run_monte_carlo(runs=60, seed=7, scenario="cleaner", root=r),
    "world": lambda r: sd.run_monte_carlo(runs=60, seed=7, apply_to_all=["Reference Load=60"], root=r),
    "compare": lambda r: sd.run_compare(["cleaner", "cleaner later"], "PM2.5 Load", runs=60, seed=5, root=r),
    "compare_peak": lambda r: sd.run_compare(["cleaner"], "PM2.5 Load", metric="peak", runs=40, seed=5,
                                             sampling="random", root=r),
}


@pytest.mark.parametrize("case", SD_CASES)
def test_system_dynamics_gives_what_it_gave(system, case):
    got = SD_CASES[case](system)
    got.pop("seconds", None)
    # The record names the scipy that ran it, and which scipy is installed goes with the Python version.
    assert got.pop("library_version").startswith("scipy ")
    s = json.dumps(got, sort_keys=True)
    for e in load_model(Substrate, ProjectPaths(system).conceptual_yaml).entities:
        s = s.replace(e.id, f"<{e.label}>")
    _same(json.loads(s), {k: v for k, v in SD[case].items() if k != "library_version"})


def test_runs_outside_the_limits_are_refused():
    with pytest.raises(ValueError, match="runs must be between 10 and 50"):
        mc.check_runs(5, 50)


# ── a run refused as too slow ────────────────────────────────────────────────────────────────────────


class _Clock:
    """Stands in for the clock: nothing waits, each draw moves it on by the next of ``seconds``."""

    def __init__(self, seconds: list[float]) -> None:
        self.now, self._seconds = 0.0, iter(seconds)

    def __call__(self) -> float:
        return self.now

    def draw(self) -> None:
        self.now += next(self._seconds)


def _judged(total: int, limit: float | None, seconds: list[float]) -> tuple[int, float] | None:
    """The draw a run of ``total`` is refused after and the estimate given, or None when it runs to the end."""
    clock = _Clock(seconds)
    pace = mc.Pace(total, limit, clock=clock)
    for n in range(1, total + 1):
        clock.draw()
        estimate = pace.too_slow()
        if estimate is not None:
            return n, estimate
    return None


def test_a_slow_first_draw_does_not_refuse_a_run_whose_other_draws_are_fast():
    """The first draw pays for what happens once. Multiplied by 200 this one said 82 s against a limit of
    60, for a run of 2.4 s."""
    assert _judged(200, 60, [0.41] + [0.01] * 199) is None
    # Nor does one draw that a busy machine held up: the faster of the two timed is the pace.
    assert _judged(200, 60, [0.41, 5.0] + [0.01] * 198) is None
    assert _judged(200, 60, [0.41, 0.01, 5.0] + [0.01] * 197) is None


def test_a_run_that_really_is_too_slow_is_refused_early():
    after, estimate = _judged(200, 60, [1.0] * 200)
    assert after == 3 and estimate == pytest.approx(200)  # 3 s spent, 197 draws of 1 s to come
    # Past the limit already, with draws to come: no estimate is waited for. After two draws the second
    # says what the rest will cost (80 s spent, 198 draws of 40 s to come).
    assert _judged(200, 60, [40.0] * 200) == (2, pytest.approx(80 + 198 * 40))
    # After the first alone there is nothing to project from, and the first is never multiplied: the
    # figure is the time spent, the least the run could take.
    assert _judged(200, 60, [61.0] + [0.01] * 199) == (1, pytest.approx(61))
    assert _judged(1000, 1e-6, [0.001] * 1000) == (1, pytest.approx(0.001))


def test_a_run_is_refused_early_or_not_at_all():
    # Judged once, at the third draw: a run that slows down later is left to finish, not thrown away.
    assert _judged(200, 60, [0.01] * 3 + [10.0] * 197) is None
    # Nothing is refused with no limit, or when no draw is left to save.
    assert _judged(200, None, [100.0] * 200) is None
    assert _judged(3, 60, [10.0, 10.0, 100.0]) is None
    assert _judged(1, 60, [100.0]) is None


class _Costs:
    """A model whose draws take the time given, on a clock that stands in for the real one."""

    def __init__(self, clock: _Clock) -> None:
        self._clock = clock

    def evaluate(self, draw: dict) -> dict:
        self._clock.draw()
        return {"y": draw["x"]}


def test_the_sampling_loop_judges_a_run_this_way(monkeypatch):
    draws = [{"x": float(n)} for n in range(200)]
    clock = _Clock([0.41] + [0.01] * 199)
    monkeypatch.setattr(mc, "_clock", clock)
    kept, outputs = mc.evaluate(_Costs(clock), draws, max_seconds=60)
    assert len(kept) == 200 and outputs["y"][-1] == 199.0
    clock = _Clock([1.0] * 200)
    monkeypatch.setattr(mc, "_clock", clock)
    with pytest.raises(ValueError, match=r"200 draws would take about 200 s \(limit 60 s\); use fewer --runs"):
        mc.evaluate(_Costs(clock), draws, max_seconds=60, too_slow="use fewer --runs")
