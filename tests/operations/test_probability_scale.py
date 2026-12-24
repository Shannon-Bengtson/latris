"""A project chooses its scale of probability words (#412): one per project, recorded in its foundation
(``ProjectFoundation.probability_scale``), and used by everything that words a probability for a reader.
Changing it changes the words and never the numbers, and nothing has to be run again."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.cli.app import app as cli
from latris.operations import reader
from latris.repo.project import require_project
from latris.repo.yaml_io import load_model, load_raw
from latris.schema import ProjectFoundation
from latris.schema.project import DEFAULT_PROBABILITY_SCALE

runner = CliRunner()


# ── the schema ───────────────────────────────────────────────────────


def test_a_foundation_chooses_icd203_when_nothing_was_chosen() -> None:
    assert ProjectFoundation(statement="Why?").probability_scale == "icd203" == reader.DEFAULT_SCALE
    assert DEFAULT_PROBABILITY_SCALE in reader.SCALES


def test_the_scale_round_trips_and_the_default_is_not_written(empty_project_root: Path) -> None:
    from latris.operations.project import set_foundation_field

    paths = require_project(empty_project_root)
    before = paths.project_yaml.read_text(encoding="utf-8")
    assert "probability_scale" not in before  # a project that chose none is written as before the field
    set_foundation_field("probability_scale", "ipcc", root=empty_project_root)
    assert load_raw(paths.project_yaml)["probability_scale"] == "ipcc"
    assert load_model(ProjectFoundation, paths.project_yaml).probability_scale == "ipcc"
    set_foundation_field("probability_scale", "icd203", root=empty_project_root)
    assert "probability_scale" not in load_raw(paths.project_yaml)
    assert paths.project_yaml.read_text(encoding="utf-8") == before
    for scale_id in reader.SCALES:
        f = ProjectFoundation(statement="Why?", probability_scale=scale_id)
        assert ProjectFoundation.model_validate(f.model_dump(mode="json")) == f


# ── setting it ───────────────────────────────────────────────────────


def test_project_set_and_update_set_the_scale_and_refuse_one_the_registry_lacks(
    empty_project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(empty_project_root)
    done = runner.invoke(cli, ["--json", "project", "set", "probability_scale", "ipcc"])
    assert done.exit_code == 0, done.output
    assert json.loads(done.output)["result"]["probability_scale"] == "ipcc"
    done = runner.invoke(cli, ["--json", "project", "update", "--probability-scale", "counts"])
    assert done.exit_code == 0, done.output
    assert json.loads(done.output)["result"]["probability_scale"] == "counts"
    for args in (["project", "set", "probability_scale", "kent"], ["project", "update", "--probability-scale", "kent"]):
        refused = runner.invoke(cli, args)
        assert refused.exit_code != 0
        said = " ".join(refused.output.split())
        assert "no probability scale is called 'kent'" in said
        assert all(s in said for s in reader.SCALES)
    assert reader.for_project(empty_project_root) == "counts"  # nothing refused was written


def test_the_routes_set_the_scale_and_refuse_one_the_registry_lacks(empty_project_root: Path) -> None:
    from fastapi.testclient import TestClient

    from latris.server.app import create_app

    client = TestClient(create_app(project_root=empty_project_root))
    put = client.put("/api/project/field", json={"field": "probability_scale", "value": "ipcc"})
    assert put.status_code == 200, put.text
    assert put.json()["result"]["probability_scale"] == "ipcc"
    patched = client.patch("/api/project", json={"probability_scale": "counts"})
    assert patched.status_code == 200, patched.text
    assert client.get("/api/project").json()["probability_scale"] == "counts"
    refused = client.patch("/api/project", json={"probability_scale": "kent"})
    assert refused.status_code in (400, 422) and "kent" in refused.text


# ── the words change, the numbers don't ──────────────────────────────


_WORD = re.compile(r", [a-z][a-z ]+\)|\b(?:very likely|likely|almost certain|unlikely)\b")


def _numbers(text: str) -> list[str]:
    return re.findall(r"\d[\d,.]*%?", text)


def test_a_bayesian_networks_reader_claims_are_worded_on_the_projects_scale(
    tmp_path: Path, git_identity: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lauritzen & Spiegelhalter's Asia network: bronchitis given a visit to Asia and dyspnoea is 0.81. Its
    reader's claim says "very likely" on ICD 203 (80–95%), "likely" on the IPCC's scale (66–100%; 81% is in
    no narrower band) and no word on the counts scale, with the same numbers on all three."""
    from latris.operations.analysis_results import report_results
    from latris.operations.library import new_project
    from latris.operations.project import set_foundation_field

    root = tmp_path / "asia"
    new_project("asia", root)
    monkeypatch.chdir(root)
    from latris.operations.result_claims import reader_for

    run = next(r for r in report_results(root=root) if r.run.result_kind == "bn-query" and any(
        c.startswith("Where Visit to Asia is yes and Dyspnoea is yes, Bronchitis")
        for c in reader_for("bn-query", r.payload)[1].get("answer_to_question", [])))
    said: dict[str, str] = {}
    for scale_id in ("icd203", "ipcc", "counts"):
        set_foundation_field("probability_scale", scale_id, root=root)
        shown = json.loads(runner.invoke(cli, ["--json", "results", "show", run.run.id]).output)["result"]
        claim = next(c for c in shown["reader_claims"]["answer_to_question"]
                     if c.startswith("Where Visit to Asia is yes and Dyspnoea is yes, Bronchitis"))
        said[scale_id] = claim
        assert shown["result"] == run.payload  # the recorded result is as it was: nothing was run again
    assert "Bronchitis is yes in about 81 in 100 cases like this (81%, very likely)." in said["icd203"]
    assert "Bronchitis is yes in about 81 in 100 cases like this (81%, likely)." in said["ipcc"]
    assert "Bronchitis is yes in about 81 in 100 cases like this (81%)." in said["counts"]
    assert _numbers(said["icd203"]) == _numbers(said["ipcc"]) == _numbers(said["counts"])
    printed = runner.invoke(cli, ["results", "show", run.run.id, "--reader"])
    assert "(81%)" in " ".join(printed.output.split())  # the printed reader's form is the project's too


def test_the_words_are_the_projects_only_while_it_is_being_read(empty_project_root: Path) -> None:
    from latris.operations.project import set_foundation_field

    set_foundation_field("probability_scale", "ipcc", root=empty_project_root)
    assert reader.current() == "icd203"
    with reader.using(reader.for_project(empty_project_root)):
        assert reader.word(0.97) == "extremely likely"
        with reader.using("counts"):
            assert reader.word(0.97) is None
        assert reader.word(0.97) == "extremely likely"
    assert reader.word(0.97) == "almost certain"
    with pytest.raises(ValueError, match="unknown scale"), reader.using("kent"):
        pass


# ── process tracing and the interpretation ───────────────────────────


@pytest.fixture
def traced(empty_project_root: Path) -> Path:
    from latris.operations import edges, nodes, toc
    from latris.operations import process_tracing as pt
    from latris.operations.project import select_model_types

    root = empty_project_root
    select_model_types(["theory_of_change"], root=root)
    for label, level in (("Mentoring", "activity"), ("Attainment", "impact")):
        nodes.add_node(label, kind="variable", root=root)
        toc.set_level(label, level, root=root)
    edges.add_edge("Mentoring", "Attainment", kind="causal", root=root)
    pt.set_test("Mentoring -> Attainment", "grades rise", p_if_true=0.9, p_if_false=0.1, found=True, root=root)
    pt.trace(root=root)
    return root


def test_process_tracing_words_its_verdict_on_the_projects_scale(traced: Path) -> None:
    from latris.operations import process_tracing as pt
    from latris.operations.project import set_foundation_field

    assert pt.analyse(root=traced)["links"][0]["verdict"] == "very likely"  # 90%
    set_foundation_field("probability_scale", "ipcc", root=traced)
    assert pt.analyse(root=traced)["links"][0]["verdict"] == "very likely"  # 90–100%
    set_foundation_field("probability_scale", "counts", root=traced)
    row = pt.analyse(root=traced)["links"][0]
    assert row["verdict"] is None and row["posterior"] == pytest.approx(0.9)


def test_an_interpretation_written_before_the_scale_changed_is_out_of_date(traced: Path) -> None:
    from latris.operations.interpret import (
        extract_claims,
        initialise_sections,
        load_interpretation,
        refresh_claims,
        update_prose,
    )
    from latris.operations.project import set_foundation_field

    initialise_sections(root=traced)
    section = next(s for s in load_interpretation(root=traced).sections
                   if s.section_type == "confidence_assessment")
    section, _ = refresh_claims(section.id, root=traced)
    # The section someone deciding reads takes the reader's form: the scale's word beside the count (#409).
    assert any("90 in 100 cases (90%, very likely)" in c for c in section.claims)
    section, _ = update_prose(section.id, "Mentoring very likely raises attainment.", root=traced)
    assert not section.is_stale(extract_claims(section.section_type, section.model_type, root=traced))

    set_foundation_field("probability_scale", "counts", root=traced)
    now = extract_claims(section.section_type, section.model_type, root=traced)
    assert any("90 in 100 cases (90%)" in c for c in now) and not any("very likely" in c for c in now)
    assert section.is_stale(now)  # what the report and the gate into Communicate read
    section, _ = refresh_claims(section.id, root=traced)
    assert section.is_stale()  # and what `interpret list` shows once the claims are refreshed


# ── the build spec ───────────────────────────────────────────────────


def test_a_build_spec_carries_the_choice_both_ways(empty_project_root: Path, tmp_path: Path) -> None:
    from latris.operations.build import build_from_spec
    from latris.operations.init import init_project
    from latris.operations.project import set_foundation_field
    from latris.operations.share_link import export_spec
    from latris.schema.build_spec import BuildSpec, SpecContext

    _, spec = export_spec(root=empty_project_root)
    assert spec.context is None or spec.context.probability_scale is None  # the default isn't written
    set_foundation_field("probability_scale", "ipcc", root=empty_project_root)
    _, spec = export_spec(root=empty_project_root)
    assert spec.context is not None and spec.context.probability_scale == "ipcc"

    copy = tmp_path / "copy"
    init_project(copy, statement="Why?")
    build_from_spec(spec, root=copy)
    assert reader.for_project(copy) == "ipcc"

    other = tmp_path / "other"
    init_project(other, statement="Why?")
    with pytest.raises(ValueError, match="no probability scale is called 'kent'"):
        build_from_spec(BuildSpec(context=SpecContext(probability_scale="kent")), root=other)
    assert reader.for_project(other) == "icd203"
