"""Soft evidence, explanations and BN Monte Carlo as recorded results: report, claims, link round trip."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from latris.exporters import markdown
from latris.operations import analysis_results as ar
from latris.operations import bn as bn_ops
from latris.operations import ranges, share_link
from latris.operations.build import build_from_spec
from latris.operations.init import init_project
from latris.operations.interpret import extract_claims
from latris.operations.project import update_selected_models
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model
from latris.schema import Substrate
from tests.operations.technical_claims import technical_claims

pytest.importorskip("pgmpy")

FLOOD = {
    "Heavy Rain": ([], [0.3, 0.7]),
    "Levee Holds": ([], [0.9, 0.1]),
    "Flood": (["Heavy Rain", "Levee Holds"], [0.2, 0.8, 0.95, 0.05, 0.02, 0.98, 0.3, 0.7]),
    "Road Closed": (["Flood"], [0.9, 0.1, 0.05, 0.95]),
}


def _flood(root: Path) -> Path:
    from latris.operations import edges as edge_ops
    from latris.operations import nodes as node_ops

    init_project(root, statement="How likely is a flood?")
    update_selected_models(["bn"], root=root)
    ids = {n: node_ops.add_node(n, kind="variable", root=root)[0].id for n in FLOOD}
    for node, (parents, _) in FLOOD.items():
        for parent in parents:
            edge_ops.add_edge(ids[parent], ids[node], kind="causal", root=root)
    for node in FLOOD:
        bn_ops.set_state_space(node, ["yes", "no"], root=root)
    for node, (parents, probs) in FLOOD.items():
        bn_ops.set_cpt(node, parents, probs, root=root)
    return root


@pytest.fixture
def flood(tmp_path: Path, git_identity) -> Path:
    return _flood(tmp_path / "flood")


def _record_all(root: Path) -> None:
    bn_ops.record_query(bn_ops.infer(query=["Flood"], soft={"Heavy Rain": {"yes": 0.8}}, root=root), root=root)
    bn_ops.record_explanation(bn_ops.explain(evidence={"Road Closed": "yes"}, root=root), root=root)
    ranges.set_range("bn", "Flood", "dirichlet", {"n": 10}, rationale="One engineer's estimate", origin="ai-proposed", root=root)
    bn_ops.record_monte_carlo(
        bn_ops.run_monte_carlo("Flood", evidence={"Heavy Rain": "yes"}, runs=120, seed=5, root=root), root=root
    )


def test_table_uncertainty_is_checked(flood: Path) -> None:
    with pytest.raises(ValueError, match="positive"):
        ranges.set_range("bn", "Flood", "dirichlet", {"n": 0}, root=flood)
    with pytest.raises(ValueError, match="not a parent"):
        ranges.set_range("bn", "Flood", "dirichlet", {"n": 5}, row="Road Closed=yes", root=flood)
    with pytest.raises(ValueError, match="missing Levee Holds"):
        ranges.set_range("bn", "Flood", "dirichlet", {"n": 5}, row="Heavy Rain=yes", root=flood)
    entry, _ = ranges.set_range("bn", "Flood", "dirichlet", {"n": 5}, row="Heavy Rain=yes,Levee Holds=no", root=flood)
    assert entry.parameter_cell_id.startswith("bn:cpt:") and entry.params == {"n": 5.0}


def test_reports_and_claims_show_the_new_results(flood: Path) -> None:
    _record_all(flood)
    md = markdown.render(ProjectPaths(flood), pack="client", ai=False, chart_markers=True)
    for heading in ("### Probabilities", "### Most likely explanation", "### How sure the probability is"):
        assert heading in md
    assert "Heavy Rain = yes (80% sure)" in md
    assert "worth about 10 observations — One engineer's estimate (AI-proposed, not yet reviewed)" in md
    assert '"chart": "bn-interval"' in md

    answer = technical_claims("answer_to_question", "bn", root=flood)
    assert any(c.startswith("Given Road Closed = yes, the most likely explanation is") for c in answer)
    sens = technical_claims("sensitivity", "bn", root=flood)
    assert any("in 95% of 120 draws of the uncertain probability tables" in c for c in sens)
    questions = extract_claims("open_questions", "bn", root=flood)
    assert any(c.startswith("How sure are we that Heavy Rain is yes?") for c in questions)
    assert any(c.startswith("How well is Flood's probability table known?") for c in questions)

    shown = {r.run.result_kind for r in ar.report_results(root=flood)}
    assert shown == {"bn-query", "bn-explanation", "bn-monte-carlo"}


def _comparable(root: Path) -> list:
    sub = load_model(Substrate, ProjectPaths(root).conceptual_yaml)
    names = {e.id: e.label for e in sub.entities}
    out = []
    for r in ar.report_results(root=root):
        text = json.dumps({k: v for k, v in r.payload.items() if k != "seconds"}, sort_keys=True)
        for i, label in names.items():
            text = text.replace(i, label)
        out.append((r.run.result_kind, json.loads(text)))
    return out


def test_the_new_analyses_travel_in_a_link(flood: Path, tmp_path: Path) -> None:
    _record_all(flood)
    link = share_link.make_link(root=flood)
    spec = share_link.decode_payload(link.url.split("#", 1)[1]).spec
    assert [a.kind for a in spec.analyses] == ["bn_query", "bn_explain", "bn_monte_carlo"]
    assert spec.bn and spec.bn.uncertainty[0].n == 10
    copy = tmp_path / "copy"
    init_project(copy, statement="How likely is a flood?")
    update_selected_models(["bn"], root=copy)
    result = build_from_spec(spec, verified_by="ai", root=copy)
    assert not result.notes and len(result.analyses) == 3
    assert _comparable(copy) == _comparable(flood)


def test_recorded_labels_are_in_id_order(flood: Path) -> None:
    """The labels a query and an explanation write are sorted: a set's order changes from run to run.

    Four labels, so without the sort they come out sorted by chance once in 24 runs."""
    _, query_run = bn_ops.record_query(bn_ops.infer(query=["Flood", "Road Closed", "Levee Holds"],
                                                    evidence={"Heavy Rain": "yes"}, root=flood), root=flood)
    explanation = bn_ops.explain(evidence={"Road Closed": "yes"}, root=flood)
    _, explain_run = bn_ops.record_explanation(explanation, root=flood)
    assert list(explanation["labels"]) == sorted(explanation["labels"])
    from latris.operations import bn_scenarios

    bn_scenarios.set_scenario("Stronger levee", tables=["Levee Holds=0.99,0.01"], rationale="Upgrade", root=flood)
    compared = bn_ops.run_compare("Road Closed", ["Stronger levee"], state="yes", runs=0,
                                  evidence={"Heavy Rain": "yes", "Levee Holds": "no", "Flood": "yes"}, root=flood)
    assert len(compared["labels"]) == 4 and list(compared["labels"]) == sorted(compared["labels"])
    for run in (query_run, explain_run):
        stored = json.loads((flood / "analysis" / "outputs" / f"{run}.json").read_text(encoding="utf-8"))
        labels = stored["result"]["labels"]
        assert len(labels) == 4 and list(labels) == sorted(labels)


def test_thresholds_through_the_step_report_claims_and_spec(flood: Path, monkeypatch) -> None:
    """`analyse uncertainty --threshold` on a Bayesian network: recorded, in the report's table, in the claims and
    in the analysis's build-spec entry (#121)."""
    from typer.testing import CliRunner

    from latris.cli.app import app
    from latris.operations import formalisms

    monkeypatch.chdir(flood)
    ranges.set_range("bn", "Flood", "dirichlet", {"n": 10}, root=flood)
    r = CliRunner().invoke(app, ["analyse", "uncertainty", "-t", "bn", "--target", "Flood", "--state", "yes",
                                 "-e", "Heavy Rain=yes", "--runs", "200", "--seed", "2",
                                 "--threshold", "Flood < 0.5", "--threshold", "Flood <= 1"])
    assert r.exit_code == 0, r.output
    (row,) = [x for x in ar.list_results(root=flood) if x[0].result_kind == "bn-monte-carlo"]
    run, payload = ar.get_result(row[0].id, root=flood)
    assert run.hyperparameters["thresholds"] == ["Flood < 0.5", "Flood <= 1"]
    half, every = payload["thresholds"]
    assert half["output"] == "P(Flood = yes)" and every["share"] == 1.0 and every["met"] == 200
    kind = next(k for _, k in formalisms._owned() if k.kind == "bn-monte-carlo")
    assert kind.definition(payload).thresholds == ["Flood < 0.5", "Flood <= 1"]
    md = markdown.render(ProjectPaths(flood), model_type="bn", ai=False)
    assert "The share of the runs that meet each threshold" in md and "P(Flood = yes) <= 1" in md
    answer = technical_claims("answer_to_question", "bn", root=flood)
    assert any(c.startswith("Across the sampled runs, P(Flood = yes) < 0.5:") for c in answer)
    # The sections someone deciding reads carry no technical statement and no P(…) notation (#409).
    worded = [c for s in ("answer_to_question", "confidence_assessment", "sensitivity", "implications")
              for c in extract_claims(s, "bn", root=flood)]
    assert worded and not any(c.startswith("Across the sampled runs, P(") or "P(" in c for c in worded)
    bad = CliRunner().invoke(app, ["analyse", "uncertainty", "-t", "bn", "--target", "Flood", "--runs", "20",
                                   "--threshold", "Flood < 50"])
    assert bad.exit_code != 0 and "between 0 and 1" in bad.output


def test_a_spec_carries_thresholds_into_the_run_and_back_out(flood: Path, tmp_path: Path) -> None:
    """A build spec's BN Monte Carlo with thresholds round-trips through JSON and YAML, runs with them (they reach
    the run and are recorded), gives them back in its definition, and travels in a link to another project."""
    from latris.operations.analysis_replay import definitions, run_analysis
    from latris.repo.yaml_io import dump_model
    from latris.schema.build_spec import BnMonteCarloAnalysis, make_analysis

    ranges.set_range("bn", "Flood", "dirichlet", {"n": 10}, root=flood)
    spec = make_analysis(kind="bn_monte_carlo", target="Flood", state="yes", evidence={"Heavy Rain": "yes"},
                         runs=100, seed=4, thresholds=["Flood < 0.5", "P(Flood = no) >= 0.2"])
    assert BnMonteCarloAnalysis.model_validate_json(spec.model_dump_json()) == spec
    dump_model(spec, tmp_path / "analysis.yaml")
    assert load_model(BnMonteCarloAnalysis, tmp_path / "analysis.yaml") == spec
    assert BnMonteCarloAnalysis.model_validate({"kind": "bn_monte_carlo", "target": "Flood"}).thresholds == []

    run_analysis(spec, root=flood)
    (row,) = [x for x in ar.list_results(root=flood) if x[0].result_kind == "bn-monte-carlo"]
    run, payload = ar.get_result(row[0].id, root=flood)
    assert run.hyperparameters["thresholds"] == ["Flood < 0.5", "P(Flood = no) >= 0.2"]
    assert [t["output"] for t in payload["thresholds"]] == ["P(Flood = yes)", "P(Flood = no)"]
    (back,) = [d for d in definitions(root=flood) if d.kind == "bn_monte_carlo"]
    assert back.thresholds == ["Flood < 0.5", "P(Flood = no) >= 0.2"]

    link = share_link.make_link(root=flood)
    carried = share_link.decode_payload(link.url.split("#", 1)[1]).spec
    copy = tmp_path / "copy"
    init_project(copy, statement="How likely is a flood?")
    update_selected_models(["bn"], root=copy)
    assert not build_from_spec(carried, verified_by="ai", root=copy).notes
    (copied,) = [r for r in ar.report_results(root=copy) if r.run.result_kind == "bn-monte-carlo"]
    assert copied.payload["thresholds"] == payload["thresholds"]
