"""Survival extrapolation (#51): fits recover known distributions, the exponential matches its closed form,
Kaplan-Meier and the medians by hand, and a fit becomes a Markov hazard with ratios and correlated ranges."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from latris.operations import datasets, markov, psa, survival
from latris.operations import edges as edge_ops
from latris.operations import nodes as node_ops
from latris.operations import ranges as rg
from latris.operations.init import init_project


def _trial(n: int = 4000, seed: int = 7) -> pd.DataFrame:
    """Two arms, Weibull times (rate 0.05, shape 1.4; the treated arm's hazard ratio 0.6), censored at 6 years
    and at random."""
    rng = np.random.default_rng(seed)
    arm = np.where(rng.random(n) < 0.5, "control", "treated")
    hr = np.where(arm == "treated", 0.6, 1.0)
    t = (-np.log(rng.random(n)) / (0.05 * hr)) ** (1 / 1.4)  # S(t) = exp(-HR λ t^γ)
    c = np.minimum(rng.exponential(15, n), 6.0)
    return pd.DataFrame({"years": np.minimum(t, c), "event": (t <= c).astype(int), "arm": arm})


def _build_project(base: Path):
    root = base / "trial"
    init_project(root, statement="How long do people stay well?")
    for n in ("Well", "Ill", "Control", "Treatment"):
        node_ops.add_node(n, root=root)
    edge_ops.add_edge("Well", "Ill", root=root)
    for s in ("Well", "Ill"):
        markov.set_element(s, "state", root=root)
    for s in ("Control", "Treatment"):
        markov.set_element(s, "strategy", root=root)
    markov.set_reward("Well", cost=0, utility=1, root=root)
    markov.set_reward("Ill", cost=0, utility=0, root=root)
    markov.set_start("Well", 1, root=root)
    markov.set_settings(num_cycles=10, discount_rate=0, half_cycle_correction=False, root=root)
    csv = base / "trial.csv"
    _trial().to_csv(csv, index=False)
    datasets.upload_dataset(csv, name="trial", root=root)
    return root


@pytest.fixture
def project(built_once, monkeypatch):
    root = built_once(_build_project)
    monkeypatch.chdir(root)
    return root


def test_the_weibull_fit_recovers_the_truth(project):
    p = survival.fit_survival("trial", time="years", event="event", group="arm", root=project)
    w = next(f for f in p["fits"] if f["distribution"] == "weibull")
    assert p["best"] == "weibull" and p["reference"] == "control"
    assert w["rate"] == pytest.approx(0.05, rel=0.15) and w["shape"] == pytest.approx(1.4, rel=0.06)
    hr = w["hazard_ratios"]["treated"]
    assert hr["ci_low"] < 0.6 < hr["ci_high"]
    assert w["aft"]["scale"] == pytest.approx(w["rate"] ** (-1 / w["shape"]))
    assert [f["aic"] for f in p["fits"]] == sorted(f["aic"] for f in p["fits"]) and p["fits"][0]["delta_aic"] == 0
    assert w["bic"] == pytest.approx(w["k"] * math.log(p["n"]) - 2 * w["loglik"])


def test_the_exponential_matches_its_closed_form(project):
    """With one rate per group the exponential MLE is events / time at risk in each group."""
    df = _trial()
    p = survival.fit_survival("trial", time="years", event="event", group="arm", distributions=["exponential"],
                              root=project)
    f = p["fits"][0]
    by = {g: (d["event"].sum(), d["years"].sum()) for g, d in df.groupby("arm")}
    rate = {g: e / t for g, (e, t) in by.items()}
    assert f["rate"] == pytest.approx(rate["control"], rel=1e-6)
    assert f["hazard_ratios"]["treated"]["estimate"] == pytest.approx(rate["treated"] / rate["control"], rel=1e-6)
    ll = sum(e * math.log(rate[g]) - rate[g] * t for g, (e, t) in by.items())
    assert f["loglik"] == pytest.approx(ll, rel=1e-9)
    se = math.sqrt(1 / by["control"][0])  # the information for log λ is the number of events
    assert f["se"][0] == pytest.approx(se, rel=1e-3)


def test_kaplan_meier_and_the_medians_by_hand(project):
    df = _trial()
    p = survival.fit_survival("trial", time="years", event="event", group="arm", root=project)
    control = next(g for g in p["by_group"] if g["group"] == "control")
    d = df[df["arm"] == "control"]
    s, km = 1.0, []
    for u in sorted(d.loc[d["event"] == 1, "years"].unique()):
        s *= 1 - ((d["years"] == u) & (d["event"] == 1)).sum() / (d["years"] >= u).sum()
        km.append(s)
    assert [x["survival"] for x in control["km"]] == pytest.approx(km, rel=1e-12)
    w = next(f for f in p["fits"] if f["distribution"] == "weibull")
    median = control["fits"]["weibull"]["median"]
    assert math.exp(-w["rate"] * median ** w["shape"]) == pytest.approx(0.5)
    assert control["fits"]["weibull"]["max_gap"] < 0.03  # it is the true model
    assert p["checkpoints"][-1] == pytest.approx(4 * p["follow_up"])


def test_bad_inputs_are_refused_with_reasons(project, tmp_path):
    with pytest.raises(survival.SurvivalError, match="no column"):
        survival.fit_survival("trial", time="nope", event="event", root=project)
    with pytest.raises(survival.SurvivalError, match="1 .the event"):
        survival.fit_survival("trial", time="years", event="arm", root=project)
    with pytest.raises(survival.SurvivalError, match="different columns"):
        survival.fit_survival("trial", time="years", event="years", root=project)
    with pytest.raises(survival.SurvivalError, match="no group is called"):
        survival.fit_survival("trial", time="years", event="event", group="arm", reference="x", root=project)
    with pytest.raises(survival.SurvivalError, match="distribution"):
        survival.fit_survival("trial", time="years", event="event", distributions=["lognormal"], root=project)
    few = tmp_path / "few.csv"
    pd.DataFrame({"t": [1.0, 2.0, 3.0, 0.0], "e": [1, 0, 1, 1]}).to_csv(few, index=False)
    datasets.upload_dataset(few, name="few", root=project)
    p = survival.fit_survival("few", time="t", event="e", distributions=["exponential"], root=project)
    assert any("left out" in w for w in p["warnings"]) and any("only 2 events" in w for w in p["warnings"])


def test_applying_a_fit_writes_the_hazard_ratios_and_correlated_ranges(project):
    p = survival.fit_survival("trial", time="years", event="event", group="arm", root=project)
    _, run_id = survival.record(p, root=project)
    with pytest.raises(survival.SurvivalError, match="reference group"):
        survival.apply_fit(p, run_id, "Well -> Ill", strategies={"control": "Control"}, root=project)
    survival.apply_fit(p, run_id, "Well -> Ill", strategies={"treated": "Treatment"}, ranges=True, root=project)
    m = markov.load(root=project)
    edge = next(iter(m.edges))
    treat = next(s for s in m.strategies if m.labels[s] == "Treatment")
    w = next(f for f in p["fits"] if f["distribution"] == "weibull")
    base, ratio = m.hazard(edge, treat)
    assert (base.distribution, base.rate, base.shape) == ("weibull", w["rate"], w["shape"])
    assert ratio == w["hazard_ratios"]["treated"]["estimate"]
    assert base.origin == "data-derived" and base.source_id == run_id
    by = {r["strategy"]: r for r in markov.analyse(root=project)["results"]}
    for name, hr in (("Control", 1.0), ("Treatment", ratio)):
        years = sum(math.exp(-hr * w["rate"] * k ** w["shape"]) for k in range(10))
        assert by[name]["outcome"] == pytest.approx(years, rel=1e-12)
    from latris.repo.layout import ProjectPaths

    cells = {r.parameter_cell_id.split(":")[1] for r in rg.entries("markov", ProjectPaths(project))}
    assert cells == {"rate", "shape", "hazard_ratio"}
    corr = rg.correlations("markov", paths=ProjectPaths(project))
    assert corr and all(-1 < r < 1 for r in corr.values())
    # The lognormal on log λ keeps its median at the estimate.
    out = psa.run("markov", runs=300, seed=1, root=project)
    assert {s["strategy"] for s in out["strategies"]} == {"Control", "Treatment"}


def test_build_spec_reruns_and_applies_the_fit(project, tmp_path, git_identity):
    from latris.operations.build import build_from_spec
    from latris.operations.formalisms import result_kind

    p = survival.fit_survival("trial", time="years", event="event", group="arm", root=project)
    a = result_kind("markov-survival")[1].definition(p)
    assert (a.kind, a.dataset, a.group, a.reference_group) == ("markov_fit_survival", "trial", "arm", "control")
    survival.record(p, root=project)
    from latris.exporters.markdown import render
    from latris.repo.layout import ProjectPaths

    assert "survival fitted to data" in render(ProjectPaths(project))
    copy = tmp_path / "copy"
    init_project(copy, statement="copy")
    from latris.operations.share_link import export_spec

    _, s = export_spec(model_type="markov", root=project)
    datasets.upload_dataset(tmp_path / "trial.csv", name="trial", root=copy)
    s = s.model_copy(update={"analyses": [a.model_copy(update={"link": "Well -> Ill",
                                                                "strategies": {"treated": "Treatment"}})]})
    result = build_from_spec(s, root=copy)
    assert result.analyses and not result.notes
    assert markov.load(root=copy).hazards


def test_cli_and_route(project):
    from fastapi.testclient import TestClient
    from typer.testing import CliRunner

    from latris.cli.app import app
    from latris.server.app import create_app

    runner = CliRunner()
    out = runner.invoke(app, ["markov", "fit-survival", "trial", "--time", "years", "--event", "event", "--group",
                              "arm", "--link", "Well -> Ill", "--strategy", "treated=Treatment", "--ranges"])
    assert out.exit_code == 0, out.output
    assert "best by AIC weibull" in out.output and "Survival implied" in out.output
    assert runner.invoke(app, ["markov", "fit-survival", "trial", "--time", "years", "--event", "event",
                               "--ranges"]).exit_code != 0  # --ranges needs --link
    c = TestClient(create_app(project_root=project))
    r = c.post("/api/markov/fit-survival", json={"dataset": "trial", "time": "years", "event": "event",
                                                  "distributions": ["exponential"], "record": False})
    assert r.status_code == 200 and r.json()["result"]["best"] == "exponential" and r.json()["commit_sha"] is None
    r = c.post("/api/markov/fit-survival", json={"dataset": "trial", "time": "years", "event": "event",
                                                  "link": "Well -> Ill", "record": False})
    assert r.status_code == 422


# ── Edge cases found in review (#109) ─────────────────────────────────────────────────────────────────────────


def test_a_fit_that_cannot_all_be_written_writes_nothing(project):
    from latris.operations.analysis_results import report_results

    for how, match in (({"strategies": {"treated": "Nobody"}}, "Nobody"),
                       ({"strategies": {"treated": "Well"}}, "not a strategy"),
                       ({"distribution": "lognormal"}, "no lognormal fit"),
                       ({"clock": "sideways"}, "clock")):
        with pytest.raises((ValueError, LookupError), match=match):
            survival.run("trial", time="years", event="event", group="arm", link="Well -> Ill", root=project, **how)
    assert not markov.load(root=project).hazards and not report_results(root=project)
    p = survival.fit_survival("trial", time="years", event="event", group="arm", root=project)
    _, run_id = survival.record(p, root=project)
    with pytest.raises((ValueError, LookupError)):  # the old order wrote the shared hazard before failing here
        survival.apply_fit(p, run_id, "Well -> Ill", strategies={"treated": "Nobody"}, root=project)
    assert not markov.load(root=project).hazards
    with pytest.raises(survival.SurvivalError, match="give the link"):
        survival.run("trial", time="years", event="event", ranges=True, root=project)
    with pytest.raises(survival.SurvivalError, match="must be recorded"):
        survival.run("trial", time="years", event="event", link="Well -> Ill", record_it=False, root=project)


def test_times_all_equal_fit_the_exponential_only(project, tmp_path):
    same = pd.DataFrame({"years": [2.0] * 40, "event": [1] * 30 + [0] * 10})
    csv = tmp_path / "same.csv"
    same.to_csv(csv, index=False)
    datasets.upload_dataset(csv, name="same", root=project)
    p, _ = survival.run("same", time="years", event="event", link="Well -> Ill", ranges=True, root=project)
    assert [f["distribution"] for f in p["fits"]] == ["exponential"] and p["applied"]
    assert p["fits"][0]["rate"] == pytest.approx(30 / 80) and any("only the exponential" in w for w in p["warnings"])
    with pytest.raises(survival.SurvivalError, match="shape can't be estimated"):
        survival.fit_survival("same", time="years", event="event", distributions=["weibull"], root=project)
    # A fit without standard errors can't give ranges, and says so before anything is written.
    markov.remove_hazard("Well -> Ill", root=project)
    broken = {**p, "fits": [{**p["fits"][0], "se": [float("nan")]}]}
    with pytest.raises(survival.SurvivalError, match="no usable standard errors"):
        survival.apply_fit(broken, p["run_id"], "Well -> Ill", ranges=True, root=project)
    assert not markov.load(root=project).hazards


def test_a_fit_can_count_time_in_the_state_and_travels_in_a_spec(project, tmp_path, git_identity):
    from typer.testing import CliRunner

    from latris.cli.app import app
    from latris.operations.build import build_from_spec
    from latris.operations.formalisms import result_kind
    from latris.operations.share_link import export_spec

    p, sha = survival.run("trial", time="years", event="event", group="arm", link="Well -> Ill",
                          strategies={"treated": "Treatment"}, ranges=True, clock="state", root=project)
    assert sha and len(p["applied"]) >= 3
    (shared,) = [h for h in markov.get_hazards(root=project).entries if h.strategy is None]
    assert shared.clock == "state" and shared.source_id == p["run_id"]
    # The recorded result says what it was written onto, so a rebuilt project applies its own run.
    a = result_kind("markov-survival")[1].definition(p)
    assert (a.link, a.strategies, a.ranges, a.clock) == ("Well -> Ill", {"treated": "Treatment"}, True, "state")
    _, spec = export_spec(model_type="markov", root=project)
    spec = spec.model_copy(update={"analyses": [a]})
    copy = tmp_path / "copy"
    init_project(copy, statement="copy")
    datasets.upload_dataset(tmp_path / "trial.csv", name="trial", root=copy)
    result = build_from_spec(spec, root=copy)
    assert result.analyses and not result.notes
    from latris.operations.analysis_results import report_results

    runs = {r.run.id for r in report_results(root=copy)}
    hazards = markov.get_hazards(root=copy).entries
    assert hazards and all(h.source_id in runs and h.clock == "state" for h in hazards if not h.relative)
    assert all(h.source_id in runs for h in hazards)

    out = CliRunner().invoke(app, ["markov", "fit-survival", "trial", "--time", "years", "--event", "event",
                                   "--link", "Well -> Ill", "--clock", "state"])
    assert out.exit_code == 0, out.output
    assert CliRunner().invoke(app, ["markov", "fit-survival", "trial", "--time", "years", "--event", "event",
                                    "--clock", "state"]).exit_code != 0  # --clock needs --link


def test_writing_the_fit_onto_a_link_doesnt_make_it_out_of_date(project):
    """#119: the hazards written onto the link (the reference group's and each strategy's ratio) are what the
    fit fits, so they don't age it; a value it didn't write does."""
    from latris.operations.analysis_replay import definitions
    from latris.operations.analysis_results import is_stale
    from latris.operations.analysis_runs import iter_runs
    from latris.repo.project import require_project

    p, _ = survival.run("trial", time="years", event="event", group="arm", link="Well -> Ill",
                        strategies={"treated": "Treatment"}, root=project)
    run = next(r for r in iter_runs(root=project) if r.id == p["run_id"])
    paths = require_project(project)
    assert not is_stale(run, paths)
    assert [a.kind for a in definitions(root=project)] == ["markov_fit_survival"]
    markov.set_hazard("Well -> Ill", "exponential", 0.5, root=project)  # a hand edit of the fitted hazard
    assert not is_stale(run, paths)
    markov.set_reward("Ill", cost=100, root=project)
    assert is_stale(run, paths)


def test_a_singular_fit_answers_null_not_nan(project, monkeypatch):
    """A fit whose information matrix is singular has no standard errors: the CLI's --json and the route send
    null for them and for the intervals that need them, not NaN, which JSON can't carry (#190)."""
    import json

    from fastapi.testclient import TestClient
    from typer.testing import CliRunner

    from latris.cli.app import app
    from latris.server.app import create_app

    def singular(_a):
        raise np.linalg.LinAlgError("singular matrix")

    monkeypatch.setattr(np.linalg, "inv", singular)

    def strict(text: str):
        return json.loads(text, parse_constant=lambda c: pytest.fail(f"{c} in the JSON"))

    r = CliRunner().invoke(app, ["--json", "markov", "fit-survival", "trial", "--time", "years", "--event", "event",
                                 "--group", "arm", "--no-record"])
    assert r.exit_code == 0, r.output
    for f in strict(r.output)["result"]["fits"]:
        assert all(v is None for v in f["se"]) and f["rate_ci"] == [None, None]
        assert all(v is None for row in f["covariance"] for v in row)
        assert f["hazard_ratios"]["treated"]["estimate"] > 0
        assert f["hazard_ratios"]["treated"]["ci_low"] is None
        if f["distribution"] != "exponential":
            assert f["shape_ci"] == [None, None]

    res = TestClient(create_app(project_root=project)).post(
        "/api/markov/fit-survival", json={"dataset": "trial", "time": "years", "event": "event", "group": "arm",
                                          "record": False})
    assert res.status_code == 200, res.text
    assert strict(res.text)["result"]["fits"][0]["se"][0] is None
