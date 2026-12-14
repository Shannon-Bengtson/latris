"""The hand-off of an effect estimate (issue #104): a brief out, an external estimate back."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from latris.operations import edges as edge_ops
from latris.operations import estimation as est
from latris.operations import estimation_brief as eb
from latris.operations import nodes as node_ops
from latris.operations.analysis_results import report_results
from latris.operations.datasets import upload_dataset
from latris.operations.init import init_project


def _data(n=600, seed=3) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    age = rng.uniform(20, 80, n)
    exercise = 10 - 0.1 * age + rng.normal(0, 1, n)
    fitness = exercise + rng.normal(0, 1, n)
    heart = 50 + 2 * fitness - 0.5 * age + rng.normal(0, 2, n)
    return pd.DataFrame({"Age": age, "exercise_hours": exercise, "Fitness": fitness, "Heart health": heart})


def _build_project(base: Path):
    """Age confounds Exercise → Heart health; Fitness mediates it; Gym membership is a collider of two
    unmeasured causes (M-bias), and Sleep is a descendant of Exercise off the causal path."""
    root = base / "heart"
    init_project(root, statement="How much does exercise improve heart health?")
    for label in ("Age", "Exercise", "Fitness", "Heart health", "Gym membership", "Motivation", "Income", "Sleep"):
        node_ops.add_node(label, kind="variable", root=root)
    for a, b in (("Age", "Exercise"), ("Age", "Heart health"), ("Exercise", "Fitness"), ("Fitness", "Heart health"),
                 ("Motivation", "Exercise"), ("Motivation", "Gym membership"), ("Income", "Gym membership"),
                 ("Income", "Heart health"), ("Exercise", "Sleep")):
        edge_ops.add_edge(a, b, kind="causal", root=root)
    csv = base / "survey.csv"
    _data().to_csv(csv, index=False)
    upload_dataset(csv, name="survey", root=root)
    return root


@pytest.fixture
def project(built_once, monkeypatch):
    root = built_once(_build_project)
    monkeypatch.chdir(root)
    return root


def test_brief_says_what_to_adjust_for_and_what_not(project):
    b = eb.brief("Exercise", "Heart health", root=project)
    assert b["estimand"]["treatment"] == "Exercise" and b["estimand"]["outcome"] == "Heart health"
    rec = b["adjustment"]["recommended"]
    assert rec["set"] == ["Age"] and rec["how"] == "the smallest valid set in the DAG"
    blocked = {w["path"]: w["blocked_by"] for w in rec["why_valid"]}
    assert blocked["Exercise ← Age → Heart health"] == "adjusting for Age"
    assert blocked["Exercise ← Motivation → Gym membership ← Income → Heart health"] == \
        "the collider Gym membership, left unadjusted"
    leave = {f["factor"]: f["kind"] for f in b["leave_out"]}
    assert leave == {"Fitness": "mediator", "Sleep": "descendant", "Gym membership": "collider"}
    assert all(f["rationale"] and "reason" not in f for f in b["leave_out"])  # the shared word (#189)
    assert {a["set"][0] for a in b["adjustment"]["alternatives"]} == set()  # {Age} is the only minimal set
    assert b["model"]["fingerprint"] == eb.brief_fingerprint(project) and len(b["model"]["commit"]) == 40
    assert b["question"].startswith("How much does exercise")
    links = {(ln["from"], ln["to"]) for ln in b["links"]}
    assert ("Age", "Exercise") in links and ("Exercise", "Sleep") not in links
    md = eb.render_markdown(b)
    assert "## Don't adjust for" in md and "**Fitness** (mediator)" in md and "## Bringing the estimate back" in md
    assert json.loads(json.dumps(b)) == b  # the agent's format



def _edge_id(root, frm: str, to: str) -> str:
    from latris.repo.layout import ProjectPaths
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    substrate = load_model(Substrate, ProjectPaths(Path(root)).conceptual_yaml)
    labels = {n.label: n.id for n in substrate.entities}
    return next(e.id for e in substrate.edges if (e.from_id, e.to_id) == (labels[frm], labels[to]))


def test_a_rationale_set_with_view_set_reaches_the_brief(project):
    """A link's rationale written the way a person writes one today, with its polarity
    (``view set cld <link> polarity - --rationale``, ``set_view_attribute``), reaches the brief's JSON and its
    Markdown (#304). The project selects no model type: the brief reads the rationale anyway."""
    from latris.operations.view_attributes import set_view_attribute

    why = "older people exercise less"
    set_view_attribute("Age -> Exercise", "cld", "polarity", "-", rationale=why, root=project)
    b = eb.brief("Exercise", "Heart health", root=project)
    link = next(ln for ln in b["links"] if (ln["from"], ln["to"]) == ("Age", "Exercise"))
    assert link["rationale"] == why
    assert all("rationale" not in ln for ln in b["links"] if ln is not link)
    assert f"- Age → Exercise: {why} [no source]" in eb.render_markdown(b)

    # A link's current rationale wins over one left in the older model-map file.
    from latris.repo.layout import ProjectPaths
    from latris.repo.yaml_io import dump_model
    from latris.schema import PolaritySet
    from latris.schema.attributes import PolarityEntry

    old = PolarityEntry(target_id=_edge_id(project, "Age", "Exercise"), value="+", rationale="an old reason")
    dump_model(PolaritySet(entries=[old]), ProjectPaths(Path(project)).polarity_yaml)
    b = eb.brief("Exercise", "Heart health", root=project)
    assert next(ln for ln in b["links"] if (ln["from"], ln["to"]) == ("Age", "Exercise"))["rationale"] == why


def test_the_first_selected_type_with_a_rationale_wins(project, monkeypatch):
    """With several model types carrying a polarity, a link's rationale comes from the project's selected types in
    the project's order, not the registry's (#304). Only one real type carries a polarity, so a second one stands
    in for the registry here; reversing the selection reverses which rationale the brief carries."""
    import dataclasses

    from latris.operations import project as project_ops
    from latris.repo.layout import ProjectPaths
    from latris.repo.yaml_io import dump_model
    from latris.schema import PolaritySet
    from latris.schema import model_types as mt
    from latris.schema.attributes import PolarityEntry

    cld = mt.get_model_type("cld")
    stand_in = dataclasses.replace(cld, id="stand-in")
    monkeypatch.setattr(mt, "list_model_types", lambda **_: [cld, stand_in])
    paths = ProjectPaths(Path(project))
    edge_id = _edge_id(project, "Age", "Exercise")
    for kind, why in (("cld", "the cld reason"), ("stand-in", "the stand-in reason")):
        file = paths.view_attribute_path(kind, "polarity")
        file.parent.mkdir(parents=True, exist_ok=True)
        dump_model(PolaritySet(entries=[PolarityEntry(target_id=edge_id, value="-", rationale=why)]), file)
    real = project_ops.load_foundation

    def rationale_with(selected: list[str]) -> str:
        def load(start=None):
            p, foundation = real(start)
            return p, foundation.model_copy(update={"selected_model_types": selected})
        monkeypatch.setattr(project_ops, "load_foundation", load)
        b = eb.brief("Exercise", "Heart health", root=project)
        return next(ln for ln in b["links"] if (ln["from"], ln["to"]) == ("Age", "Exercise"))["rationale"]

    assert rationale_with(["stand-in", "cld"]) == "the stand-in reason"
    assert rationale_with(["cld", "stand-in"]) == "the cld reason"
    assert rationale_with(["stand-in"]) == "the stand-in reason"  # a selected type before the registry's first
    assert rationale_with([]) == "the cld reason"  # none selected: the registry's order


def test_a_links_rationale_is_carried_as_rationale(project):
    """A link's written rationale reaches the brief under ``rationale`` (#189), and its Markdown says it. An older
    project keeps it in the model map's polarity file (``attributes/polarity.yaml``), which nothing writes any
    more; written here directly, it is still read (#304)."""
    from latris.repo.layout import ProjectPaths
    from latris.repo.yaml_io import dump_model, load_model
    from latris.schema import PolaritySet, Substrate
    from latris.schema.attributes import PolarityEntry

    paths = ProjectPaths(Path(project))
    labels = {n.label: n.id for n in load_model(Substrate, paths.conceptual_yaml).entities}
    edge = next(e for e in load_model(Substrate, paths.conceptual_yaml).edges
                if (e.from_id, e.to_id) == (labels["Age"], labels["Exercise"]))
    why = "older people exercise less"
    dump_model(PolaritySet(entries=[PolarityEntry(target_id=edge.id, value="-", rationale=why)]), paths.polarity_yaml)
    b = eb.brief("Exercise", "Heart health", root=project)
    link = next(ln for ln in b["links"] if (ln["from"], ln["to"]) == ("Age", "Exercise"))
    assert link["rationale"] == why and "reason" not in link
    assert all("rationale" not in ln for ln in b["links"] if ln is not link)  # only a written one is carried
    assert f"- Age → Exercise: {why} [no source]" in eb.render_markdown(b)

def test_brief_with_a_dataset_maps_columns_and_given_sets_are_checked(project):
    b = eb.brief("Exercise", "Heart health", dataset="survey", columns={"Exercise": "exercise_hours"}, root=project)
    assert b["data"]["columns"] == {"Age": "Age", "Exercise": "exercise_hours", "Heart health": "Heart health"}
    assert b["adjustment"]["recommended"]["how"] == "the smallest valid set survey measures"
    given = eb.brief("Exercise", "Heart health", adjust=["Age", "Motivation"], root=project)
    assert given["adjustment"]["recommended"]["set"] == ["Age", "Motivation"]
    with pytest.raises(est.EstimationError, match="isn't valid"):
        eb.brief("Exercise", "Heart health", adjust=["Age", "Gym membership"], root=project)
    with pytest.raises(est.EstimationError, match="no column for Exercise"):
        eb.brief("Exercise", "Heart health", dataset="survey", root=project)
    with pytest.raises(est.EstimationError, match="no directed path"):
        eb.brief("Heart health", "Exercise", root=project)
    with pytest.raises(est.EstimationError, match="same factor"):
        eb.brief("Age", "Age", root=project)


def test_brief_falls_back_to_the_parents_when_the_search_stops(project, monkeypatch):
    from latris.operations import graph_analysis as ga

    monkeypatch.setattr(ga, "find_adjustment_sets", lambda *a, **k: ga.AdjustmentSearch([], False, 1, 1, 1))
    b = eb.brief("Exercise", "Heart health", root=project)
    assert b["adjustment"]["recommended"]["set"] == ["Age", "Motivation"]
    assert "parents" in b["adjustment"]["recommended"]["how"] and not b["adjustment"]["minimal_sets_complete"]
    assert "a larger one may also exist" in eb.render_markdown(b)


def test_record_external_beside_latris_review_and_stale(project):
    own = est.estimate("Exercise", "Heart health", "survey", columns={"Exercise": "exercise_hours"}, root=project)
    est.record(own, root=project)
    b = eb.brief("Exercise", "Heart health", root=project)
    sha, run_id, p = eb.record_external("Exercise", "Heart health", 2.1, ci_low=1.8, ci_high=2.4, estimator="IPW",
                                        software="R 4.4", brief=b, code_ref="https://example.org/run/1",
                                        root=project)
    assert p["external"] and "checked" not in p and p["origin"] == "human-direct"
    assert p["adjustment"] == ["Age"] and p["brief"]["fingerprint"] == b["model"]["fingerprint"]
    assert p["latris_estimate"]["estimate"] == pytest.approx(own["effect"]["estimate"]) and not p["warnings"]
    res = {r.run.result_kind: r for r in report_results(model_types=["dag"], root=project)}
    assert not res["dag-external-estimate"].stale

    from latris.exporters.markdown import render
    from latris.operations.interpret import extract_claims
    from latris.repo.layout import ProjectPaths

    md = render(ProjectPaths(project), model_type="dag", ai=False)
    assert "External effect estimate" in md and "IPW (external)" in md and "Latris: linear regression" in md
    assert "Made outside Latris; not yet checked by a person." in md
    assert any("not yet checked by a person" in c for c in extract_claims("open_questions", "dag", root=project))

    # A person reviews it as they check any result: on the ladder, the check on the run itself.
    from latris.operations import maturity

    rung, _ = maturity.mark_checked(run_id, root=project)
    assert rung == "checked"
    (ext,) = [r for r in report_results(model_types=["dag"], root=project) if r.run.result_kind == eb.KIND]
    assert ext.run.id == run_id and ext.run.origin == "imported" and ext.run.checked.author.name == "Test Runner"
    md = render(ProjectPaths(project), model_type="dag", ai=False)
    assert "Made outside Latris; checked by Test Runner on" in md
    assert not any("not yet checked by a person" in c
                   for c in extract_claims("open_questions", "dag", root=project))
    unreviewed = next(r.run for r in report_results(model_types=["dag"], include_hidden=True, root=project)
                      if r.run.result_kind == "dag-estimate")
    assert (unreviewed.origin, unreviewed.checked) == ("computed", None)

    # The DAG changes after the brief: the estimate answers a DAG that no longer exists.
    edge_ops.add_edge("Income", "Exercise", kind="causal", root=project)
    (ext,) = [r for r in report_results(model_types=["dag"], root=project) if r.run.result_kind == eb.KIND]
    assert ext.stale
    _, _, late = eb.record_external("Exercise", "Heart health", 2.0, estimator="g-formula", brief=b, root=project)
    assert "the DAG has changed since the brief was written" in late["warnings"]
    assert any("adjustment set isn't a valid backdoor set" in w for w in late["warnings"])


def test_record_external_refusals(project, monkeypatch, tmp_path):
    with pytest.raises(est.EstimationError, match="doesn't contain the estimate"):
        eb.record_external("Exercise", "Heart health", 5, ci_low=1, ci_high=2, estimator="IPW", root=project)
    with pytest.raises(est.EstimationError, match="both ends"):
        eb.record_external("Exercise", "Heart health", 5, ci_low=1, estimator="IPW", root=project)
    with pytest.raises(est.EstimationError, match="name the estimator"):
        eb.record_external("Exercise", "Heart health", 5, estimator=" ", root=project)
    with pytest.raises(est.EstimationError, match="finite"):
        eb.record_external("Exercise", "Heart health", float("nan"), estimator="IPW", root=project)
    with pytest.raises(est.EstimationError, match="same factor"):
        eb.record_external("Age", "Age", 1, estimator="IPW", root=project)
    b = eb.brief("Exercise", "Heart health", root=project)
    with pytest.raises(est.EstimationError, match="the brief is for Exercise → Heart health"):
        eb.record_external("Age", "Heart health", 1, estimator="IPW", brief=b, root=project)
    bad = tmp_path / "bad.json"
    bad.write_text("{}", encoding="utf-8")
    with pytest.raises(est.EstimationError, match="isn't an estimation brief"):
        eb.record_external("Exercise", "Heart health", 1, estimator="IPW", brief=bad, root=project)
    bad.write_text("not json", encoding="utf-8")
    with pytest.raises(est.EstimationError, match="couldn't read the brief"):
        eb.record_external("Exercise", "Heart health", 1, estimator="IPW", brief=bad, root=project)
    _, _, p = eb.record_external("Exercise", "Heart health", 2, estimator="IPW", adjust=[], root=project)
    assert p["adjustment"] == [] and p["latris_estimate"] is None
    assert "leaves a backdoor path from the treatment to the outcome open" in p["warnings"][0]
    monkeypatch.setenv("LATRIS_DEFAULT_ORIGIN", "ai-proposed")
    _, _, by_ai = eb.record_external("Exercise", "Heart health", 2, estimator="AIPW", root=project)
    assert by_ai["origin"] == "ai-proposed"


def test_build_spec_records_and_share_link_replays(project, tmp_path):
    from latris.operations.build import build_from_spec, load_spec
    from latris.operations.share_link import export_spec

    spec = load_spec("""
analyses:
  - {kind: dag_external_estimate, treatment: Exercise, outcome: Heart health, estimate: 2.05, ci_low: 1.7,
     ci_high: 2.4, estimator: IPW, software: R, measure: points per hour, sample_size: 600,
     data_source: survey 2024, adjust: [Age], code_ref: abc123, notes: Stabilised weights.}
""")
    result = build_from_spec(spec, root=project)
    assert result.analyses and not result.notes
    _, exported = export_spec(model_type="dag", root=project)
    (a,) = [a for a in exported.analyses if a.kind == "dag_external_estimate"]
    assert (a.estimate, a.estimator, a.sample_size, a.adjust, a.notes) == (2.05, "IPW", 600, ["Age"],
                                                                            "Stabilised weights.")
    copy = tmp_path / "copy"
    init_project(copy, statement="copy")
    for label in ("Age", "Exercise", "Heart health"):
        node_ops.add_node(label, kind="variable", root=copy)
    for x, y in (("Age", "Exercise"), ("Age", "Heart health"), ("Exercise", "Heart health")):
        edge_ops.add_edge(x, y, kind="causal", root=copy)
    out = build_from_spec(load_spec("analyses: [" + json.dumps(a.model_dump(mode="json", exclude_none=True)) + "]"),
                          root=copy)
    assert out.analyses and not out.notes
    with pytest.raises(Exception, match="needs treatment, outcome, estimate and estimator"):
        from latris.operations.formalisms.dag_estimation import _ext_run
        from latris.schema.build_spec import make_analysis

        _ext_run(make_analysis(kind="dag_external_estimate", treatment="Exercise"), project)


def test_hernan_nhefs_round_trip(tmp_path, git_identity):
    """The brief is enough to run IP weighting without Latris: from its column mapping and adjustment set alone,
    Hernán & Robins's IPW estimate (What If, section 12.4: 3.4 kg) comes out, and goes back in beside
    Latris's own outcome regression (3.5)."""
    import statsmodels.api as sm

    from latris.operations import replications as reps

    root = tmp_path / "nhefs"
    reps.build_replication("hernan-nhefs", root)
    spec = json.loads(reps.spec_path("hernan-nhefs").read_text(encoding="utf-8"))["analyses"][0]
    b = eb.brief(spec["treatment"], spec["outcome"], dataset="nhefs", columns=spec["columns"], root=root)
    rec = b["adjustment"]["recommended"]
    assert sorted(rec["set"]) == sorted(spec["adjust"]) and "parents" in rec["how"]
    assert not b["leave_out"] and not b["data"]["unmeasured"]
    assert all(w["blocked_by"].startswith("adjusting for") for w in rec["why_valid"])
    assert {ln["sources"][0]["source"] for ln in b["links"]} == {"hernan2025"}

    # An analyst with only the brief and the data file.
    cols = b["data"]["columns"]
    a, y = cols[b["estimand"]["treatment"]], cols[b["estimand"]["outcome"]]
    df = pd.read_csv(Path(root) / b["data"]["location"]).dropna(subset=[y])  # the book's 1,566
    X = sm.add_constant(df[[cols[f] for f in rec["set"]]])
    ps = sm.Logit(df[a], X).fit(disp=0).predict(X)
    w = np.where(df[a] == 1, 1 / ps, 1 / (1 - ps))
    msm = sm.WLS(df[y], sm.add_constant(df[[a]]), weights=w).fit(cov_type="HC0")
    ipw = float(msm.params[a])
    assert round(ipw, 1) == 3.4  # the book's IP-weighted estimate
    low, high = (float(v) for v in msm.conf_int().loc[a])

    _, _, p = eb.record_external(b["estimand"]["treatment"], b["estimand"]["outcome"], ipw, ci_low=low,
                                 ci_high=high, estimator="IPW", software="statsmodels", measure="kg",
                                 n=len(df), brief=b, root=root)
    assert p["latris_estimate"]["estimate"] == pytest.approx(3.4626, abs=1e-4) and not p["warnings"]


def test_cli_brief_record_review(project, tmp_path):
    from typer.testing import CliRunner

    from latris.cli.app import app

    runner = CliRunner()
    out = runner.invoke(app, ["analyse", "brief", "Exercise", "Heart health"])
    assert out.exit_code == 0 and "Estimation brief" in out.output and "Don't adjust for" in out.output, out.output
    path = tmp_path / "brief.json"  # what `latris --json analyse brief … > brief.json` writes
    out = runner.invoke(app, ["--json", "analyse", "brief", "Exercise", "Heart health", "-d", "survey", "--column",
                              "Exercise=exercise_hours"])
    assert out.exit_code == 0, out.output
    path.write_text(out.output, encoding="utf-8")  # the brief names a backdoor path with an arrow
    assert json.loads(out.output)["result"]["adjustment"]["recommended"]["set"] == ["Age"]
    assert json.loads(path.read_text(encoding="utf-8"))["result"]["data"]["columns"]["Exercise"] == "exercise_hours"
    assert runner.invoke(app, ["analyse", "brief", "Exercise", "Heart health", "--column", "oops"]).exit_code != 0
    runner.invoke(app, ["analyse", "estimate", "Exercise", "Heart health", "-d", "survey", "--column",
                        "Exercise=exercise_hours"])
    out = runner.invoke(app, ["--json", "analyse", "record-estimate", "Exercise", "Heart health", "--estimate", "2",
                              "--ci-low", "1.5", "--ci-high", "2.5", "--estimator", "IPW", "--brief", str(path)])
    assert out.exit_code == 0, out.output
    run_id = json.loads(out.output)["result"]["run_id"]
    out = runner.invoke(app, ["analyse", "record-estimate", "Exercise", "Heart health", "--estimate", "2",
                              "--estimator", "AIPW", "--adjust", "Fitness"])
    assert out.exit_code == 0 and "Latris's own estimate" in out.output and "caution" in out.output, out.output
    out = runner.invoke(app, ["mature", "review", run_id])
    assert out.exit_code == 0, out.output
