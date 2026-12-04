"""A causal DAG's implied independences held against a dataset
(docs/engineering/MODEL_TESTING.md → "Tests against data")."""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from typer.testing import CliRunner

from latris.cli.app import app
from latris.operations import edges as edge_ops
from latris.operations import model_tests, test_kinds
from latris.operations import nodes as node_ops
from latris.operations.datasets import upload_dataset
from latris.operations.init import init_project
from latris.operations.project import update_selected_models
from latris.operations.test_kinds import independence as kind
from latris.repo.layout import ProjectPaths

WHY = "A partial correlation under 0.1 is too small to change which factors we adjust for."


def _data(n: int = 1500, seed: int = 11) -> pd.DataFrame:
    """Age drives exercise, grip strength and heart health; exercise drives heart health. Sleep is drawn
    as depending on age alone, but in the data it depends on exercise as well: the DAG is wrong there."""
    rng = np.random.default_rng(seed)
    age = rng.uniform(20, 80, n)
    exercise = 10 - 0.1 * age + rng.normal(0, 1, n)
    grip = 60 - 0.3 * age + rng.normal(0, 4, n)
    sleep = 8 - 0.01 * age + 0.4 * exercise + rng.normal(0, 0.5, n)
    heart = 50 + 2 * exercise - 0.5 * age + rng.normal(0, 2, n)
    return pd.DataFrame({"Age": age, "exercise_hours": exercise, "Grip strength": grip, "Sleep": sleep,
                         "Heart health": heart,
                         "Smoker": np.where(rng.uniform(size=n) < 0.3, "yes", "no")})


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("dag") / "heart"
    with pytest.MonkeyPatch.context() as mp:
        for who in ("AUTHOR", "COMMITTER"):
            mp.setenv(f"GIT_{who}_NAME", "Test Runner")
            mp.setenv(f"GIT_{who}_EMAIL", "test-runner@example.invalid")
        init_project(root, statement="How much does exercise improve heart health?")
        update_selected_models(["dag"], root=root)
        for label in ("Age", "Exercise", "Grip strength", "Sleep", "Heart health", "Smoker"):
            node_ops.add_node(label, kind="variable", root=root)
        for a, b in (("Age", "Exercise"), ("Age", "Grip strength"), ("Age", "Sleep"), ("Age", "Heart health"),
                     ("Exercise", "Heart health")):
            edge_ops.add_edge(a, b, kind="causal", root=root)
        csv = root.parent / "survey.csv"
        _data().to_csv(csv, index=False)
        upload_dataset(csv, name="survey", root=root)
    return root


@pytest.fixture
def heart(built: Path, tmp_path: Path, git_identity, monkeypatch) -> Path:
    root = tmp_path / "heart"
    shutil.copytree(built, root)
    monkeypatch.chdir(root)
    monkeypatch.setattr(model_tests, "_add_automatic", lambda paths, register: [])
    return root


COLS = {"Exercise": "exercise_hours"}


def _add(root: Path, x: str, y: str, given: list[str] | None = None, *, maximum: float | None = 0.1,
         **kwargs) -> model_tests.ModelTest:
    test, _ = model_tests.add_test(
        "implied-independence", observe={"target": x},
        independence={"dataset": "survey", "of": y, "given": given or [], "columns": COLS},
        maximum=maximum, rationale=kwargs.pop("rationale", WHY), root=root, **kwargs)
    return test


def _run(root: Path, test: model_tests.ModelTest) -> model_tests.ModelTestRun:
    [found], _ = model_tests.run_tests([test.id], root=root)
    assert found.run is not None
    return found.run


def test_partial_correlation_matches_an_independent_calculation() -> None:
    d = _data()
    found = kind.partial_correlation(d, "Grip strength", "exercise_hours", ["Age"])
    # The same number another way: from the three pairwise correlations.
    r = d[["Grip strength", "exercise_hours", "Age"]].corr().to_numpy()
    expected = (r[0, 1] - r[0, 2] * r[1, 2]) / np.sqrt((1 - r[0, 2] ** 2) * (1 - r[1, 2] ** 2))
    assert found.r == pytest.approx(expected, abs=1e-12)
    assert found.rows == 1500 and found.dropped == 0
    assert found.low < found.r < found.high
    # Fisher's z: the interval's half-width on the z scale is 1.96 / sqrt(n - k - 3).
    assert np.arctanh(found.high) - np.arctanh(found.r) == pytest.approx(1.959964 / np.sqrt(1500 - 1 - 3))
    # With nothing held fixed it is the plain correlation.
    plain = kind.partial_correlation(d, "Grip strength", "exercise_hours", [])
    assert plain.r == pytest.approx(r[0, 1], abs=1e-12) and abs(plain.r) > 0.5


def test_rows_with_a_missing_value_are_left_out_and_counted() -> None:
    d = _data(200)
    d.loc[:9, "Age"] = np.nan
    found = kind.partial_correlation(d, "Grip strength", "exercise_hours", ["Age"])
    assert (found.rows, found.dropped) == (190, 10)


def test_a_column_that_does_not_vary_cannot_be_measured() -> None:
    d = _data(50).assign(flat=3.0)
    with pytest.raises(ValueError, match="doesn't vary"):
        kind.partial_correlation(d, "flat", "Age", [])
    with pytest.raises(ValueError, match="doesn't vary"):
        kind.partial_correlation(d.assign(twice=d["Age"] * 2), "twice", "Sleep", ["Age"])
    with pytest.raises(ValueError, match="too few"):
        kind.partial_correlation(d.head(3), "Sleep", "Age", ["Heart health"])


def test_an_independence_the_data_bears_out_passes(heart: Path) -> None:
    test = _add(heart, "Grip strength", "Exercise", ["Age"])
    assert test.model_type == "dag" and test.observe.metric is None
    assert test.independence.columns[test.independence.of] == "exercise_hours"
    assert test.statement == ("With survey: Grip strength is independent of Exercise given Age: partial "
                              "correlation at most 0.1 in size")
    run = _run(heart, test)
    assert run.outcome == "passed", run.detail
    assert "95% interval" in run.detail and "on 1500 rows" in run.detail
    assert "requires at most 0.1 in size" in run.detail and "linear measure" in run.detail
    assert run.measured is not None and run.measured < 0.1


def test_a_dependence_the_structure_denies_fails(heart: Path) -> None:
    """Sleep depends on exercise in the data; the DAG says it doesn't once age is held fixed."""
    run = _run(heart, _add(heart, "Sleep", "Exercise", ["Age"]))
    assert run.outcome == "failed", run.detail
    assert run.measured > 0.5


def test_the_marginal_dependence_is_not_the_test(heart: Path) -> None:
    """Grip and exercise are strongly correlated (both follow age): the DAG implies no independence with
    nothing held fixed, so that test can't be written."""
    with pytest.raises(ValueError, match="doesn't imply that Grip strength and Exercise are independent with "
                                         "nothing held fixed"):
        _add(heart, "Grip strength", "Exercise")
    with pytest.raises(ValueError, match="doesn't imply .* given Heart health"):
        _add(heart, "Grip strength", "Exercise", ["Heart health"])  # a collider's descendant opens the path
    with pytest.raises(ValueError, match="doesn't imply"):
        _add(heart, "Exercise", "Heart health", ["Age"])  # linked directly


def test_a_two_valued_column_is_read_as_numbers(heart: Path) -> None:
    run = _run(heart, _add(heart, "Smoker", "Heart health"))
    assert run.outcome == "passed", run.detail


def test_what_a_test_must_say(heart: Path) -> None:
    with pytest.raises(ValueError, match="how large a partial correlation still counts as none"):
        _add(heart, "Grip strength", "Exercise", ["Age"], maximum=None)
    with pytest.raises(ValueError, match="between 0 and 1"):
        _add(heart, "Grip strength", "Exercise", ["Age"], maximum=1.5)
    with pytest.raises(ValueError, match="below a threshold"):
        _add(heart, "Grip strength", "Exercise", ["Age"], minimum=0.1)
    with pytest.raises(ValueError, match="rationale"):
        _add(heart, "Grip strength", "Exercise", ["Age"], rationale=" ")
    with pytest.raises(ValueError, match="each factor is named once"):
        _add(heart, "Grip strength", "Exercise", ["Age", "Age"])
    with pytest.raises(ValueError, match="names the dataset"):
        model_tests.add_test("implied-independence", observe={"target": "Sleep"}, maximum=0.1, rationale=WHY,
                             independence={"of": "Exercise", "given": ["Age"]}, root=heart)
    with pytest.raises(ValueError, match="names the dataset, the other factor"):
        model_tests.add_test("implied-independence", observe={"target": "Sleep"}, maximum=0.1, rationale=WHY,
                             model_type="dag", root=heart)
    with pytest.raises(ValueError, match="no column named like Exercise"):
        model_tests.add_test("implied-independence", observe={"target": "Sleep"}, maximum=0.1, rationale=WHY,
                             independence={"dataset": "survey", "of": "Exercise", "given": ["Age"]}, root=heart)
    assert model_tests.load(ProjectPaths(heart)).tests == []


def test_a_changed_dataset_or_structure_makes_the_run_inconclusive(heart: Path) -> None:
    test = _add(heart, "Grip strength", "Exercise", ["Age"])
    assert _run(heart, test).outcome == "passed"
    edge_ops.add_edge("Grip strength", "Exercise", kind="causal", root=heart)
    assert model_tests.standing(test.id, root=heart).stale  # the model changed under the run
    run = _run(heart, test)
    assert run.outcome == "inconclusive" and "doesn't imply" in run.detail

    other = _add(heart, "Sleep", "Heart health", ["Age", "Exercise"])
    from latris.operations import datasets as data_ops

    location = heart / data_ops.get_dataset("survey", root=heart).location
    _data(300, seed=2).to_csv(location, index=False) if location.suffix == ".csv" else \
        _data(300, seed=2).to_parquet(location)
    run = _run(heart, other)
    assert run.outcome == "inconclusive" and "dataset has changed" in run.detail


def test_only_a_model_type_read_as_a_causal_dag_has_them(heart: Path) -> None:
    k = test_kinds.kind("implied-independence")
    assert k.step == "test.data" and k.unable("dag") is None
    for model_type in ("cld", "sd", "bn", "mcda"):
        assert "causal DAG" in k.unable(model_type)


def test_it_does_not_travel_in_a_share_link(heart: Path) -> None:
    from latris.operations import share_link

    _add(heart, "Grip strength", "Exercise", ["Age"])
    assert share_link._export_tests(ProjectPaths(heart), "dag", {}) == []


def test_the_cli_and_the_report(heart: Path) -> None:
    runner = CliRunner()
    added = runner.invoke(app, ["test", "add", "implied-independence", "--observe", "Sleep", "--independent-of",
                                "Exercise", "--given", "Age", "--dataset", "survey", "--column-for",
                                "Exercise=exercise_hours", "--max", "0.1", "--rationale", WHY])
    assert added.exit_code == 0, added.output
    ran = runner.invoke(app, ["test", "run"])
    assert "failed" in ran.output, ran.output
    refused = runner.invoke(app, ["test", "add", "implied-independence", "--observe", "Sleep", "--given", "Age",
                                  "--dataset", "survey", "--max", "0.1", "--rationale", WHY])
    assert refused.exit_code != 0 and "--independent-of" in refused.output
    from latris.exporters import markdown

    report = markdown.render(ProjectPaths(heart), pack="audit", ai=False)
    assert "Sleep is independent of Exercise given Age" in report
    assert "Partial correlation" in report


def test_what_the_structure_implies_is_listed(heart: Path) -> None:
    found = model_tests.implied_independences(root=heart)
    said = {r["statement"] for r in found}
    assert "Grip strength is independent of Exercise given Age" in said \
        or "Exercise is independent of Grip strength given Age" in said
    assert not any("Heart health is independent of Exercise" in s or "Exercise is independent of Age" in s
                   for s in said)
    # Every one listed is implied (d-separation), and none is listed twice.
    paths = ProjectPaths(heart)
    assert all(kind.implied(paths, r["factor"], r["of"], r["given"]) for r in found)
    assert len({(frozenset((r["factor"], r["of"]))) for r in found}) == len(found)
    assert all(r["test_id"] is None for r in found)
    test = _add(heart, "Exercise", "Grip strength", ["Age"])  # either way round is the same independence
    after = model_tests.implied_independences(root=heart)
    assert [r["test_id"] for r in after if {r["factor"], r["of"]} == {test.observe.target_id,
                                                                      test.independence.of}] == [test.id]
    listed = CliRunner().invoke(app, ["test", "implied"])
    assert listed.exit_code == 0 and "not tested" in listed.output and "tested by" in listed.output
    with pytest.raises(ValueError, match="causal DAG"):
        model_tests.implied_independences("cld", root=heart)


def test_the_route(heart: Path) -> None:
    from fastapi.testclient import TestClient

    from latris.server.app import create_app

    client = TestClient(create_app(project_root=heart))
    body = {"kind": "implied-independence", "observe": {"target": "Grip strength"}, "max": 0.1, "rationale": WHY,
            "independence": {"dataset": "survey", "of": "Exercise", "given": ["Age"], "columns": COLS}}
    resp = client.post("/api/tests", json=body)
    assert resp.status_code == 201, resp.text
    added = resp.json()["result"]
    assert added["independence"]["given"] and added["criterion_words"].startswith("Grip strength is independent")
    ran = client.post("/api/tests/run", json={"tests": [added["id"]]})
    assert ran.status_code == 200, ran.text
    assert client.get("/api/tests").json()["result"]["tests"][0]["state"] == "passed"
    body["independence"]["given"] = []
    assert client.post("/api/tests", json=body).status_code == 422
    kinds = client.get("/api/tests/kinds", params={"model_type": "dag"}).json()["result"]
    assert next(k for k in kinds if k["kind"] == "implied-independence")["unable"] is None
    listed = client.get("/api/tests/implied").json()["result"]
    assert [r["test_id"] for r in listed].count(added["id"]) == 1
    assert client.get("/api/tests/implied", params={"model_type": "sd"}).status_code == 422
