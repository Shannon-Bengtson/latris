"""BN parameter learning — estimation accuracy + protect-expert merge."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from latris.operations import analysis_runs as runs_ops
from latris.operations import bn as bn_ops
from latris.operations import bn_learn
from latris.operations.datasets import upload_dataset
from latris.operations.edges import add_edge
from latris.operations.init import init_project
from latris.operations.nodes import add_node
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, load_model
from latris.schema import Substrate
from latris.schema.bn import CPTEntry, CPTRow, CPTSet

pytest.importorskip("pgmpy")


def _write_csv(path: Path) -> None:
    """Deterministic data: P(A=a0)=0.6; P(B=b0|a0)=0.8; P(B=b0|a1)=0.25."""
    rows = (
        [("a0", "b0")] * 480 + [("a0", "b1")] * 120
        + [("a1", "b0")] * 100 + [("a1", "b1")] * 300
    )
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["A", "B"])
        w.writerows(rows)


@pytest.fixture
def project(tmp_path: Path, git_identity):
    """A -> B, both binary, with a registered dataset matching the labels."""
    root = tmp_path / "demo"
    init_project(root, statement="BN learning test")
    a, _ = add_node("A", kind="variable", root=root)
    b, _ = add_node("B", kind="variable", root=root)
    add_edge(a.id, b.id, kind="causal", root=root)
    bn_ops.set_state_space("A", ["a0", "a1"], root=root)
    bn_ops.set_state_space("B", ["b0", "b1"], root=root)
    csv_path = tmp_path / "data.csv"
    _write_csv(csv_path)
    ds, _ = upload_dataset(csv_path, name="obs", root=root)
    return root, a.id, b.id, ds.id


def _cpt_by_node(root):
    return {e.target_id: e for e in bn_ops.get_cpts(root=root).entries}


def test_mle_recovers_generating_distribution(project):
    root, a_id, b_id, ds_id = project
    proposal = bn_learn.learn_cpts("obs", estimator="mle", root=root)
    bn_learn.apply_learned(proposal, root=root)

    cpts = _cpt_by_node(root)
    (a_root_row,) = cpts[a_id].rows
    assert a_root_row.p[0] == pytest.approx(0.6, abs=1e-9)  # P(A=a0)

    b_rows = {r.parent_states[a_id]: r for r in cpts[b_id].rows}
    assert b_rows["a0"].p[0] == pytest.approx(0.8, abs=1e-9)   # P(B=b0|a0)
    assert b_rows["a1"].p[0] == pytest.approx(0.25, abs=1e-9)  # P(B=b0|a1)


def test_learned_rows_are_data_derived_and_sourced(project):
    root, a_id, b_id, ds_id = project
    proposal = bn_learn.learn_cpts("obs", estimator="mle", root=root)
    _, run_id = bn_learn.apply_learned(proposal, root=root)

    cpts = _cpt_by_node(root)
    for row in cpts[b_id].rows:
        assert row.origin == "data-derived"
        assert row.source_id == run_id  # points at the AnalysisRun

    runs = runs_ops.list_runs(root=root)
    assert len(runs) == 1
    assert runs[0].purpose == "parameter-estimation"
    assert runs[0].input_dataset_ids == [ds_id]
    assert runs[0].metrics["rows_used"] == 1000


def test_merge_protects_expert_rows(project):
    root, a_id, b_id, ds_id = project
    # Craft an existing B CPT: a0 row human-elicited (protect), a1 row default.
    paths = require_project(root)
    store = CPTSet(entries=[
        CPTEntry(
            target_id=b_id, parents=[a_id], states=["b0", "b1"],
            rows=[
                CPTRow(parent_states={a_id: "a0"}, p=[0.99, 0.01], origin="human-elicited"),
                CPTRow(parent_states={a_id: "a1"}, p=[0.5, 0.5], origin="human-direct"),
            ],
        )
    ])
    dump_model(store, bn_ops._cpt_path(paths))

    proposal = bn_learn.learn_cpts("obs", nodes=["B"], estimator="mle", root=root)
    bn_learn.apply_learned(proposal, root=root)

    b = _cpt_by_node(root)[b_id]
    rows = {r.parent_states[a_id]: r for r in b.rows}
    # a0 was expert-elicited → kept verbatim (not the 0.8 from data).
    assert rows["a0"].origin == "human-elicited"
    assert rows["a0"].p[0] == pytest.approx(0.99)
    # a1 was a low-provenance default → overwritten with data (0.25).
    assert rows["a1"].origin == "data-derived"
    assert rows["a1"].p[0] == pytest.approx(0.25, abs=1e-9)
    # Blended table → mixed origin.
    assert b.origin == "mixed"


def test_cli_learn_applies_with_yes(project, monkeypatch):
    from typer.testing import CliRunner

    from latris.cli.app import app

    root, a_id, b_id, ds_id = project
    monkeypatch.chdir(root)
    r = CliRunner().invoke(app, ["bn", "learn", "obs", "--estimator", "mle", "--yes"])
    assert r.exit_code == 0, r.stdout
    assert "applied" in r.stdout.lower()
    # CPTs now exist and are data-derived.
    assert _cpt_by_node(root)[b_id].rows[0].origin == "data-derived"


def test_missing_column_errors(project):
    root, a_id, b_id, ds_id = project
    # Add a third BN node with no matching dataset column.
    c, _ = add_node("C", kind="variable", root=root)
    add_edge(b_id, c.id, kind="causal", root=root)
    bn_ops.set_state_space("C", ["c0", "c1"], root=root)
    with pytest.raises(ValueError, match="missing a column"):
        bn_learn.learn_cpts("obs", root=root)


# ── Learning from a build spec (bn.learn) ───────────────────────────────────────────────────────────────────────


def _spec_project(tmp_path: Path, rows: list[tuple[str, str]], header=("Rain", "Wet")):
    root = tmp_path / "spec"
    init_project(root, statement="Does rain wet the grass?")
    csv_path = tmp_path / "weather.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    upload_dataset(csv_path, name="weather", root=root)
    return root


def _rain_spec(**learn):
    from latris.schema.build_spec import BuildSpec

    return BuildSpec.model_validate({
        "model_type": "bn",
        "factors": [{"label": "Rain"}, {"label": "Wet"}],
        "links": [{"from": "Rain", "to": "Wet"}],
        "bn": {"states": [{"node": "Rain", "states": ["TRUE", "FALSE"]},
                          {"node": "Wet", "states": ["TRUE", "FALSE"]}],
               "learn": [{"dataset": "weather", **learn}]},
    })


RAIN = [("TRUE", "TRUE")] * 27 + [("TRUE", "FALSE")] * 3 + [("FALSE", "TRUE")] * 14 + [("FALSE", "FALSE")] * 56


def test_spec_learns_tables_and_matches_states_ignoring_case(tmp_path, git_identity):
    """TRUE / FALSE columns load as booleans ('True' / 'False'); they still match states named TRUE / FALSE."""
    from latris.operations.build import build_from_spec

    root = _spec_project(tmp_path, RAIN)
    result = build_from_spec(_rain_spec(estimator="mle"), root=root)
    assert not result.notes and result.parameters >= 4  # two state spaces, two learned tables
    labels = {e.label: e.id for e in load_model(Substrate, require_project(root).conceptual_yaml).entities}
    cpts = _cpt_by_node(root)
    (rain,) = cpts[labels["Rain"]].rows
    assert rain.p == pytest.approx([0.3, 0.7]) and rain.origin == "data-derived" and rain.source_id
    wet = {r.parent_states[labels["Rain"]]: r.p for r in cpts[labels["Wet"]].rows}
    assert wet["TRUE"] == pytest.approx([0.9, 0.1]) and wet["FALSE"] == pytest.approx([0.2, 0.8])
    assert list(runs_ops.iter_runs(root))[-1].purpose == "parameter-estimation"


def test_spec_learn_bayesian_and_nodes(tmp_path, git_identity):
    from latris.operations.build import build_from_spec

    root = _spec_project(tmp_path, RAIN)
    build_from_spec(_rain_spec(nodes=["Rain"], equivalent_sample_size=10), root=root)
    cpts = _cpt_by_node(root)
    assert len(cpts) == 1  # only Rain's table was written
    (rain,) = next(iter(cpts.values())).rows
    assert rain.p[0] == pytest.approx((30 + 5) / (100 + 10))  # BDeu, ess 10 over two states


def test_spec_learn_refusals_change_nothing(tmp_path, git_identity):
    from latris.operations.build import build_from_spec
    from latris.repo import git

    root = _spec_project(tmp_path, RAIN)
    head = git.head_sha(root)
    spec = _rain_spec()
    spec.bn.learn[0].dataset = "nope"
    with pytest.raises(ValueError, match="no dataset named 'nope'.*latris data add"):
        build_from_spec(spec, root=root)
    bad = _spec_project(tmp_path / "bad", [("TRUE", "maybe")] * 5)
    with pytest.raises(ValueError, match="bn learn from 'weather'.*not in its state space"):
        build_from_spec(_rain_spec(), root=bad)
    assert not _cpt_by_node(bad) and not bn_ops.get_state_spaces(root=bad).entries  # the build was rolled back
    assert git.head_sha(root) == head and not _cpt_by_node(root)
    spec = _rain_spec(nodes=["Snow"])
    with pytest.raises(ValueError, match="bn learn: no factor named 'Snow'"):
        build_from_spec(spec, root=root)


def test_as_states_only_fixes_case():
    import pandas as pd

    fixed = bn_learn._as_states(pd.Series(["True", "False", "TRUE", "maybe"]), ["TRUE", "FALSE"])
    assert list(fixed) == ["TRUE", "FALSE", "TRUE", "maybe"]
    ambiguous = bn_learn._as_states(pd.Series(["yes"]), ["YES", "Yes"])
    assert list(ambiguous) == ["yes"]  # two states match ignoring case: left for the caller to refuse
