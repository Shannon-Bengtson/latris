"""An effect estimate put to a refuter, a rank measure of dependence, and a test for every implied
independence at once (docs/engineering/MODEL_TESTING.md → "Tests against data"; #54)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from latris.cli.app import app
from latris.operations import edges as edge_ops
from latris.operations import model_tests
from latris.operations import nodes as node_ops
from latris.operations.datasets import add_dataset
from latris.operations.init import init_project
from latris.operations.project import update_selected_models
from latris.operations.test_kinds import independence as independence_kind
from latris.repo.yaml_io import dump_model, load_model
from latris.schema.model_tests import Independence, ModelTestRegister, Refutation

WHY = "An effect this small would not change the advice."
COLS = {"Exercise": "exercise_hours"}


def _data(n: int = 1500, seed: int = 11) -> pd.DataFrame:
    """Age drives exercise, grip strength and heart health; exercise drives heart health. Sleep is drawn as
    depending on age alone, but in the data it depends on exercise too, and steeply at first then not at all."""
    rng = np.random.default_rng(seed)
    age = rng.uniform(20, 80, n)
    exercise = 10 - 0.1 * age + rng.normal(0, 1, n)
    grip = 60 - 0.3 * age + rng.normal(0, 4, n)
    sleep = 8 - 0.01 * age + 0.4 * exercise + rng.normal(0, 0.5, n)
    heart = 50 + 2 * exercise - 0.5 * age + rng.normal(0, 2, n)
    return pd.DataFrame({"Age": age, "exercise_hours": exercise, "Grip strength": grip, "Sleep": sleep,
                         "Heart health": heart})


@pytest.fixture
def heart(tmp_path: Path, git_identity: tuple[str, str]) -> Path:
    root = tmp_path / "heart"
    init_project(root, statement="How much does exercise improve heart health?")
    update_selected_models(["dag"], root=root)
    for label in ("Age", "Exercise", "Grip strength", "Sleep", "Heart health"):
        node_ops.add_node(label, kind="variable", root=root)
    for a, b in (("Age", "Exercise"), ("Age", "Grip strength"), ("Age", "Sleep"), ("Age", "Heart health"),
                 ("Exercise", "Heart health")):
        edge_ops.add_edge(a, b, kind="causal", root=root)
    csv = tmp_path / "survey.csv"
    _data().to_csv(csv, index=False)
    add_dataset(csv, name="survey", root=root)
    return root


def _refute(root: Path, refuter: str, **more) -> model_tests.Standing:  # noqa: ANN003
    criterion = {k: more.pop(k) for k in ("maximum", "tolerance") if k in more}
    test, _ = model_tests.add_test(
        "refutation", observe={"target": "Heart health"}, rationale=WHY, root=root, **criterion,
        refutation={"dataset": "survey", "treatment": "Exercise", "refuter": refuter, "columns": COLS, **more})
    (standing,), _ = model_tests.run_tests([test.id], root=root)
    return standing


FP = "sha256:" + "0" * 64


def test_the_schema_round_trips(tmp_path: Path) -> None:
    setup = Refutation(dataset_id="ds_1", dataset_fingerprint=FP, treatment="node_1", refuter="subset", seed=3)
    again = Refutation.model_validate(json.loads(setup.model_dump_json()))
    assert again == setup and again.share == 0.8
    with pytest.raises(ValueError, match="negative-control"):
        Refutation(dataset_id="ds_1", dataset_fingerprint=FP, treatment="node_1", refuter="negative-control")
    with pytest.raises(ValueError, match="negative-control"):
        Refutation(dataset_id="ds_1", dataset_fingerprint=FP, treatment="node_1", refuter="placebo", control_column="x")
    claim = Independence(dataset_id="ds_1", dataset_fingerprint=FP, of="node_2", columns={}, measure="rank")
    assert Independence.model_validate(json.loads(claim.model_dump_json())).measure == "rank"
    assert Independence(dataset_id="ds_1", dataset_fingerprint=FP, of="node_2", columns={}).measure == "linear"


def test_a_sound_estimate_survives_each_refuter(heart: Path) -> None:
    placebo = _refute(heart, "placebo")
    assert placebo.state == "passed" and "include zero" in placebo.run.detail and "seed 0" in placebo.run.detail
    assert abs(placebo.run.measured) < 0.3 and placebo.run.baseline == pytest.approx(2.0, abs=0.2)
    noise = _refute(heart, "random-common-cause")
    assert noise.state == "passed" and "inside the original interval" in noise.run.detail
    assert noise.run.measured == pytest.approx(noise.run.baseline, abs=0.05)
    part = _refute(heart, "subset", share=0.5, seed=4, tolerance="10%")
    assert part.state == "passed" and "on 750 rows" in part.run.detail and "move by at most" in part.run.detail
    grip = _refute(heart, "negative-control", control_column="Grip strength", maximum=0.5)
    assert grip.state == "passed" and "at most 0.5 in size" in grip.run.detail
    register = load_model(ModelTestRegister, heart / "tests" / "tests.yaml")
    dump_model(register, heart / "tests" / "again.yaml")
    assert load_model(ModelTestRegister, heart / "tests" / "again.yaml") == register
    assert {t.refutation.refuter for t in register.tests} == {
        "placebo", "random-common-cause", "subset", "negative-control"}


def test_an_effect_on_an_outcome_it_cant_affect_fails(heart: Path) -> None:
    """In the data sleep depends on exercise; the DAG says it can't. The negative control shows it."""
    sleep = _refute(heart, "negative-control", control_column="Sleep")
    assert sleep.state == "failed" and sleep.run.measured == pytest.approx(0.4, abs=0.05)
    tight = _refute(heart, "subset", tolerance=1e-6)
    assert tight.state == "failed"


def test_what_a_refutation_refuses(heart: Path) -> None:
    def add(**said) -> None:  # noqa: ANN003
        criterion = {k: said.pop(k) for k in ("maximum", "tolerance") if k in said}
        model_tests.add_test("refutation", observe={"target": "Heart health"}, rationale=WHY, root=heart,
                             refutation={"dataset": "survey", "treatment": "Exercise", "columns": COLS, **said},
                             **criterion)

    with pytest.raises(ValueError, match="which refuter"):
        add()
    with pytest.raises(ValueError, match="must vanish"):
        add(refuter="placebo", tolerance=0.1)
    with pytest.raises(ValueError, match="must not move"):
        add(refuter="subset", maximum=0.1)
    with pytest.raises(ValueError, match="no column 'Nope'"):
        add(refuter="negative-control", control_column="Nope")
    with pytest.raises(ValueError, match="names the dataset"):
        model_tests.add_test("refutation", observe={"target": "Heart health"}, rationale=WHY, root=heart)
    update_selected_models(["dag", "cld"], root=heart)
    with pytest.raises(ValueError, match="no effect estimates to refute"):
        model_tests.add_test("refutation", observe={"target": "Heart health"}, rationale=WHY, root=heart,
                             model_type="cld", refutation={"dataset": "survey", "treatment": "Exercise",
                                                           "refuter": "placebo"})


def test_a_changed_dataset_makes_it_inconclusive(heart: Path, tmp_path: Path) -> None:
    test, _ = model_tests.add_test(
        "refutation", observe={"target": "Heart health"}, rationale=WHY, root=heart,
        refutation={"dataset": "survey", "treatment": "Exercise", "refuter": "placebo", "columns": COLS})
    from latris.operations import datasets as data_ops
    from latris.repo import store

    was = store.path(heart, data_ops.get_dataset("survey", root=heart).fingerprint).read_text(encoding="utf-8")
    changed = tmp_path / "survey-changed.csv"
    changed.write_text(was + "30,7,50,7,60\n", encoding="utf-8")
    data_ops.add_dataset(changed, name="survey", root=heart)  # a new version of the dataset
    (standing,), _ = model_tests.run_tests([test.id], root=heart)
    assert standing.state == "inconclusive" and "dataset has changed" in standing.run.detail


def test_a_rank_measure_sees_a_curve_a_line_misses() -> None:
    rng = np.random.default_rng(5)
    x = rng.uniform(0, 6, 800)
    frame = pd.DataFrame({"x": x, "y": np.exp(3 * x) + rng.normal(0, 1, 800), "z": rng.normal(size=800)})
    line = independence_kind.partial_correlation(frame, "x", "y", ["z"])
    ranks = independence_kind.partial_correlation(frame, "x", "y", ["z"], rank=True)
    assert abs(ranks.r) > 0.95 > abs(line.r) and ranks.rows == 800


def test_rank_dependence_on_a_test(heart: Path) -> None:
    test, _ = model_tests.add_test(
        "implied-independence", observe={"target": "Sleep"}, maximum=0.1, rationale=WHY, root=heart,
        independence={"dataset": "survey", "of": "Exercise", "given": ["Age"], "columns": COLS, "measure": "rank"})
    assert "partial rank correlation at most 0.1" in test.statement
    (standing,), _ = model_tests.run_tests([test.id], root=heart)
    assert standing.state == "failed" and "Partial rank correlation (Spearman)" in standing.run.detail
    assert "rises and then falls" in standing.run.detail


def test_a_test_for_every_implied_independence_at_once(heart: Path) -> None:
    implied = model_tests.implied_independences(root=heart)
    one, _ = model_tests.add_test(
        "implied-independence", observe={"target": implied[0]["factor"]}, maximum=0.1, rationale=WHY, root=heart,
        independence={"dataset": "survey", "of": implied[0]["of"], "given": implied[0]["given"], "columns": COLS})
    with pytest.raises(ValueError, match="--max"):
        model_tests.add_implied_tests("survey", rationale=WHY, root=heart)
    added, skipped, sha = model_tests.add_implied_tests("survey", maximum=0.1, measure="rank", rationale=WHY,
                                                        root=heart)
    # Without a column named for Exercise, every independence about it is skipped and says why.
    assert sha and skipped and all("Exercise" in s["why"] for s in skipped)
    assert len(added) + len(skipped) == len(implied) - 1 and all(t.independence.measure == "rank" for t in added)
    more, none, sha2 = model_tests.add_implied_tests("survey", maximum=0.1, columns=COLS, rationale=WHY, root=heart)
    assert len(more) == len(skipped) and not none and sha2 != sha
    assert all(r["test_id"] for r in model_tests.implied_independences(root=heart))
    assert model_tests.add_implied_tests("survey", maximum=0.1, rationale=WHY, root=heart) == ([], [], None)


def test_cli_and_routes(heart: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from latris.server.app import create_app

    monkeypatch.chdir(heart)
    runner = CliRunner()
    result = runner.invoke(app, ["--json", "test", "add", "refutation", "--observe", "Heart health", "--treatment", "Exercise",
                                 "--refuter", "subset", "--share", "0.7", "--seed", "2", "--dataset", "survey",
                                 "--column-for", "Exercise=exercise_hours", "--tolerance", "0.2",
                                 "--rationale", WHY])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["result"]["refutation"]["share"] == 0.7
    result = runner.invoke(app, ["test", "add-implied", "--dataset", "survey", "--max", "0.1", "--dependence",
                                 "rank", "--column-for", "Exercise=exercise_hours", "--rationale", WHY])
    assert result.exit_code == 0 and " added, 0 skipped" in result.output, result.output
    assert runner.invoke(app, ["test", "add-implied", "--max", "0.1", "--rationale", WHY]).exit_code != 0

    client = TestClient(create_app(project_root=heart))
    body = {"kind": "refutation", "observe": "Heart health", "rationale": WHY, "dataset": "survey",
            "treatment": "Exercise", "refuter": "negative-control", "control_column": "Grip strength",
            "column_for": [f"{k}={v}" for k, v in COLS.items()]}
    resp = client.post("/api/tests", json=body)
    assert resp.status_code == 200, resp.text
    assert "vanishes" in resp.json()["result"]["criterion_words"]
    ran = client.post("/api/tests/run", json={"tests": [resp.json()["result"]["id"]]})
    assert ran.status_code == 200 and ran.json()["result"]["ran"][0]["state"] == "passed"
    again = client.post("/api/tests/implied", json={"dataset": "survey", "max": 0.1, "rationale": WHY})
    assert again.status_code == 200 and again.json()["result"] == {"added": [], "skipped": []}
    assert client.post("/api/tests/implied", json={"dataset": "survey"}).status_code == 422
