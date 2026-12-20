"""Decision thresholds: the numbers a decision turns on (operations/thresholds.py).

A threshold is a target like any other, so what says where its number comes from is added with the
ordinary commands and read back with ``provenance``. What is its own is here: adding one (and what is
refused), reading, removing, the gate item for one nothing supports, the framing, the build spec both
ways and the report.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.exporters import markdown
from latris.operations import evidence, maturity, provenance, thresholds
from latris.operations import provenance_view as pv
from latris.operations.build import build_from_spec
from latris.operations.checks import integrity
from latris.operations.errors import NotFoundError
from latris.operations.init import init_project
from latris.operations.nodes import add_node, remove_node
from latris.operations.references import add_reference
from latris.operations.share_link import export_spec, spec_data
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model
from latris.schema import ProjectFoundation
from latris.schema.build_spec import BuildSpec
from latris.schema.provenance import Evidence


@pytest.fixture
def root(tmp_path: Path, git_identity) -> Path:
    r = tmp_path / "fishery"
    init_project(r, statement="How much can be caught without the stock collapsing?")
    add_node("Fish stock", root=r)
    add_reference("council2020", "Fishery management plan", authors=["Council, T"], year=2020, root=r)
    return r


def _subject(root: Path) -> str:
    return git.log_text(root, "%s", limit=1).strip()


def _add(root: Path, **kw):
    return thresholds.add_threshold("Fish stock", "above", 30, units="kt", time=10,
                                    description="The council's minimum stock.", root=root, **kw)[0]


# ── adding, reading, removing ─────────────────────────────────────────


def test_add_stores_it_with_the_project_in_one_commit(root: Path) -> None:
    before = git.head_sha(root)
    made, sha = thresholds.add_threshold("fish stock", "above", 30, units="kt", time=10,
                                         description=" The council's minimum stock. ", root=root)
    stored = load_model(ProjectFoundation, ProjectPaths(root).project_yaml).decision_thresholds
    assert stored == [made]
    assert made.id.startswith("threshold_") and (made.direction, made.value, made.units, made.time) == (
        "above", 30.0, "kt", 10.0)
    assert made.description == "The council's minimum stock."
    assert sha == git.head_sha(root) != before
    assert _subject(root) == "Decision threshold added: Fish stock above 30 kt at time 10"


def test_list_and_show_say_what_it_is_and_what_it_rests_on(root: Path) -> None:
    assert thresholds.list_thresholds(root=root) == []
    made = _add(root)
    row = thresholds.get_threshold(made.id[:16], root=root)
    assert thresholds.list_thresholds(root=root) == [row]
    assert row["statement"] == "Fish stock above 30 kt at time 10"
    assert (row["factor"], row["rung"], row["supported"]) == ("Fish stock", "proposed", False)
    assert (row["evidence"], row["assumptions"], row["decisions"]) == (0, 0, 0)
    provenance.add_entry("assumption", "The 2020 plan still applies.", target=made.id, root=root)
    assert thresholds.get_threshold(made.id, root=root)["supported"] is True
    with pytest.raises(NotFoundError, match="no decision threshold"):
        thresholds.get_threshold("threshold_0000", root=root)


def test_a_threshold_with_no_units_or_time_reads_as_a_number(root: Path) -> None:
    made, _ = thresholds.add_threshold("Fish stock", "below", 2_000_000, root=root)
    assert thresholds.names_of(ProjectPaths(root))[made.id] == "Fish stock below 2,000,000"


def test_add_refuses_a_factor_the_model_does_not_have(root: Path) -> None:
    before = git.head_sha(root)
    with pytest.raises(ValueError, match="'Cod stock' isn't one"):
        thresholds.add_threshold("Cod stock", "above", 30, root=root)
    with pytest.raises(ValueError, match="above or below"):
        thresholds.add_threshold("Fish stock", "over", 30, root=root)
    assert git.head_sha(root) == before and thresholds.list_thresholds(root=root) == []


def test_add_refuses_units_that_do_not_match_the_factors(sd_bathtub_root: Path) -> None:
    """Water is held in litres by the stock-and-flow model: a threshold in a volume converts, one in years
    or in units nobody declared doesn't, and nothing is written for it."""
    root = sd_bathtub_root
    held = thresholds.factor_units(ProjectPaths(root), _id(root, "Water"), ["sd"])
    assert held == {"sd": "liter"}
    with pytest.raises(ValueError, match="Water is in liter, and a threshold in year can't be read against it"):
        thresholds.add_threshold("Water", "below", 80, units="year", root=root)
    with pytest.raises(ValueError, match="a threshold in kt can't be read against it"):
        thresholds.add_threshold("Water", "below", 80, units="kt", root=root)
    assert thresholds.list_thresholds(root=root) == []
    for units in ("liter", "m**3", None):
        thresholds.add_threshold("Water", "below", 80, units=units, root=root)
    assert len(thresholds.list_thresholds(root=root)) == 3


def test_units_that_fit_one_model_types_reading_of_the_factor_are_accepted(
        sd_bathtub_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A threshold is about the factor, not one model type's reading of it. Where two types hold it in
    units that don't convert to each other, units that convert to either are accepted (requiring both
    would refuse every threshold on such a factor), and units that convert to neither are refused."""
    root = sd_bathtub_root
    monkeypatch.setattr(thresholds, "factor_units", lambda paths, factor_id: {"sd": "liter", "other": "meter"})
    for units in ("m**3", "km"):
        thresholds.add_threshold("Water", "below", 80, units=units, root=root)
    with pytest.raises(ValueError, match="Water is in liter and meter, and a threshold in year can't be read"):
        thresholds.add_threshold("Water", "below", 80, units="year", root=root)
    assert len(thresholds.list_thresholds(root=root)) == 2


def test_removing_the_last_threshold_leaves_the_project_file_as_it_was(root: Path) -> None:
    file = ProjectPaths(root).project_yaml
    before = file.read_text(encoding="utf-8")
    assert "decision_thresholds" not in before  # a project with none is written as it always was
    made = _add(root)
    assert "decision_thresholds:" in file.read_text(encoding="utf-8")
    thresholds.remove_threshold(made.id, root=root)
    assert file.read_text(encoding="utf-8") == before


def _id(root: Path, label: str) -> str:
    from latris.schema import Substrate

    return next(e.id for e in load_model(Substrate, ProjectPaths(root).conceptual_yaml).entities if e.label == label)


def test_remove_takes_its_evidence_and_keeps_what_was_argued(root: Path) -> None:
    made = _add(root)
    evidence.add_evidence(made.id, "value", "council2020", root=root)
    decision, _ = provenance.add_entry("decision", "Use the council's minimum.", rationale="It is what they act on.",
                                       target=made.id, root=root)
    removed, sha = thresholds.remove_threshold(made.id, root=root)
    assert removed.id == made.id and thresholds.list_thresholds(root=root) == []
    assert provenance.load_entries(ProjectPaths(root), Evidence).entries == []  # it described the threshold
    kept = pv.register("decision", root=root)
    assert [v.id for v in kept] == [decision.id] and kept[0].about == "a decision threshold since removed"
    report = integrity.check_integrity(root=root)
    assert report.errors == [] and [p.kind for p in report.problems] == ["audit_target_removed"]
    assert sha == git.head_sha(root)
    assert _subject(root) == "Decision threshold removed: Fish stock above 30 kt at time 10"


def test_a_threshold_whose_factor_is_removed_is_kept_and_listed(root: Path) -> None:
    made = _add(root)
    remove_node("Fish stock", root=root)
    row = thresholds.get_threshold(made.id, root=root)
    assert row["factor"] is None and row["statement"] == "a factor since removed above 30 kt at time 10"
    problems = integrity.check_integrity(root=root).problems
    assert [(p.severity, p.kind, p.ids) for p in problems] == [("warning", "threshold_factor_removed", [made.id])]


# ── provenance: the same as everything else ───────────────────────────


def test_every_kind_of_entry_attaches_and_reads_back(root: Path) -> None:
    """Evidence from a source, an assumption, a question, a decision and a challenge on one threshold,
    with the operations the existing commands call, read back with ``provenance``."""
    made = _add(root)
    cited, _ = evidence.add_evidence(made.id, "value", "council2020", notes="Table 3.", root=root)
    said = {
        "assumption": "The stock is measured as the plan measures it.",
        "question": "Is 30 kt still the council's figure?",
        "decision": "Hold the model to the council's minimum, not the scientific advice.",
        "challenge": "The advice puts the safe level at 45 kt.",
    }
    added = {kind: provenance.add_entry(kind, text, rationale="Because.", target=made.id, root=root)[0]
             for kind, text in said.items()}

    block = pv.block(made.id, root=root)
    assert (block.kind, block.name) == ("threshold", "Fish stock above 30 kt at time 10")
    assert [v.id for v in block.entries["evidence"]] == [cited.id]
    assert block.entries["evidence"][0].attribute == "value"
    for kind, entry in added.items():
        assert [v.id for v in block.entries[kind]] == [entry.id]
        assert entry.target_id == made.id
    text = "\n".join(pv.block_lines(block))
    assert all(words in text for words in said.values()) and "(value) Council 2020" in text
    # An attribute a threshold doesn't have is refused, as for any target.
    with pytest.raises(ValueError, match="a decision threshold has no attribute 'criterion'"):
        evidence.add_evidence(made.id, "criterion", "council2020", root=root)


def test_its_origin_is_recorded_and_a_persons_check_is_stored(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """As for a factor's value: who or what proposed it, and a person's check, which only a person makes."""
    mine = _add(root)
    assert (mine.origin, mine.agent, mine.author.name, mine.checked) == ("human-direct", None, "Test Runner", None)

    monkeypatch.setenv("LATRIS_DEFAULT_ORIGIN", "ai-proposed")
    monkeypatch.setenv("LATRIS_RECORDED_BY_AGENT", "an-agent")
    theirs, _ = thresholds.add_threshold("Fish stock", "below", 90, units="kt", root=root)
    assert (theirs.origin, theirs.agent, theirs.author.name) == ("ai-proposed", "an-agent", "Test Runner")
    with pytest.raises(ValueError, match="only a person can mark something checked"):
        maturity.mark_checked(theirs.id, root=root)
    monkeypatch.delenv("LATRIS_DEFAULT_ORIGIN")
    monkeypatch.delenv("LATRIS_RECORDED_BY_AGENT")

    rung, _ = maturity.mark_checked(theirs.id, root=root)
    stored = {t.id: t for t in thresholds.load(ProjectPaths(root))}
    assert rung == "checked" and stored[theirs.id].checked.author.name == "Test Runner"
    assert stored[mine.id].checked is None
    assert thresholds.get_threshold(theirs.id, root=root)["rung"] == "checked"
    assert maturity.propose(theirs.id, root=root)[0] == "proposed"


# ── the completeness check and the framing ────────────────────────────


def test_the_completeness_check_lists_a_threshold_nothing_supports(root: Path) -> None:
    from latris.operations import gates
    from latris.operations.completeness import gate_items

    assert gate_items([], root=root) == []
    bare, backed = _add(root), thresholds.add_threshold("Fish stock", "below", 90, units="kt", root=root)[0]
    provenance.add_entry("assumption", "Above 90 kt the fleet can't land it.", target=backed.id, root=root)

    [item] = gate_items([], root=root)
    assert (item.kind, item.count, item.blocks, item.area) == ("unsourced_thresholds", 1, False, "frame")
    assert item.target_ids == [bare.id] and item.examples == ["Fish stock above 30 kt at time 10"]
    assert "no source or reasoning recorded" in item.message
    assert item in gates.gate("interpret", root=root).items  # where the check is read

    question, _ = provenance.add_entry("question", "Where does 30 kt come from?", target=bare.id, root=root)
    assert question and len(gate_items([], root=root)) == 1  # a question is not support
    evidence.add_evidence(bare.id, "value", "council2020", root=root)
    assert gate_items([], root=root) == []


def test_a_closed_assumption_no_longer_supports_it(root: Path) -> None:
    made = _add(root)
    entry, _ = provenance.add_entry("assumption", "The 2020 plan still applies.", target=made.id, root=root)
    assert thresholds.unsupported(ProjectPaths(root)) == []
    provenance.close_entry(entry.id, outcome="withdrawn", rationale="The plan was replaced.", root=root)
    assert [t.id for t in thresholds.unsupported(ProjectPaths(root))] == [made.id]


# ── the build spec, both ways ─────────────────────────────────────────


def test_a_spec_carries_thresholds_both_ways(root: Path, tmp_path: Path) -> None:
    made = _add(root)
    evidence.add_evidence(made.id, "value", "council2020", root=root)
    provenance.add_entry("decision", "Use the council's minimum.", rationale="It is what they act on.",
                         target=made.id, root=root)
    provenance.add_entry("assumption", "The 2020 plan still applies.", target=made.id, root=root)
    maturity.mark_checked(made.id, root=root)
    _, spec = export_spec(root=root)

    [carried] = spec.thresholds
    assert (carried.factor, carried.direction, carried.value, carried.units, carried.time) == (
        "Fish stock", "above", 30.0, "kt", 10.0)
    assert carried.description == "The council's minimum stock." and carried.sources == ["council2020"]
    assert carried.checked is not None and carried.checked.by == "Test Runner"
    assert [d.target for d in spec.decisions] == ["thresholds[1]"]
    assert [a.target for a in spec.assumptions] == ["thresholds[1]"]

    copy = tmp_path / "copy"
    init_project(copy, statement="The same question.")
    result = build_from_spec(BuildSpec.model_validate(spec_data(spec)), root=copy, verified_by="human",
                             checks_from="Fishery")
    assert result.thresholds == 1 and result.notes == []
    [row] = thresholds.list_thresholds(root=copy)
    assert row["statement"] == "Fish stock above 30 kt at time 10"
    assert (row["evidence"], row["assumptions"], row["decisions"]) == (1, 1, 1)
    assert row["rung"] == "checked" and row["checked"]["given_in"] == "Fishery"  # checked there, never here
    assert integrity.check_integrity(root=copy).errors == []
    # … and out again, the same.
    assert export_spec(root=copy)[1].thresholds[0].model_dump(exclude={"checked"}) == carried.model_dump(
        exclude={"checked"})


def test_evidence_from_a_dataset_about_a_threshold_stays_out_of_its_sources(root: Path, tmp_path: Path) -> None:
    """A spec's ``sources`` are sources in the library. Evidence that cites a dataset has no citation key
    and is left out of them, as it is for a factor or a link; the export still succeeds."""
    from latris.operations.datasets import upload_dataset

    csv = tmp_path / "survey.csv"
    csv.write_text("year,stock\n2019,41\n2020,36\n", encoding="utf-8")
    upload_dataset(csv, name="Survey", description="Stock survey.", root=root)
    made = _add(root)
    evidence.add_evidence(made.id, "value", "council2020", root=root)
    evidence.add_data_evidence(made.id, "Survey", attribute="value", column_names=["stock"], statistic="minimum",
                               value="36", root=root)
    assert thresholds.get_threshold(made.id, root=root)["evidence"] == 2
    _, spec = export_spec(root=root)
    assert spec.thresholds[0].sources == ["council2020"]
    BuildSpec.model_validate(spec_data(spec))  # what was exported is a spec a build reads


def test_what_was_argued_about_a_removed_factor_is_exported_the_same_way(root: Path) -> None:
    """The rule a threshold follows when its factor is gone is the one every target follows: a spec can't
    name what it doesn't carry, so what was argued about it is kept, about the model (``_Build._target_id``
    says the same of a test the build couldn't record)."""
    add_node("Catch", root=root)
    provenance.add_entry("decision", "Count landed catch only.", rationale="R", target="Catch", root=root)
    remove_node("Catch", root=root)
    _, spec = export_spec(root=root)
    assert [(d.statement, d.target) for d in spec.decisions] == [("Count landed catch only.", None)]


def test_a_spec_naming_an_unknown_factor_or_source_changes_nothing(root: Path) -> None:
    before = git.head_sha(root)
    spec = BuildSpec.model_validate({"thresholds": [
        {"factor": "Cod stock", "direction": "above", "value": 1, "sources": ["nobody1999"]}],
        "decisions": [{"statement": "S", "rationale": "R", "target": "thresholds[2]"}]})
    with pytest.raises(ValueError) as refused:
        build_from_spec(spec, root=root, verified_by="human")
    assert "thresholds[1]: no factor named 'Cod stock'" in str(refused.value)
    assert "thresholds[1]: no source with key 'nobody1999'" in str(refused.value)
    assert "the spec has no thresholds[2] (it has 1 thresholds)" in str(refused.value)
    assert git.head_sha(root) == before


def test_building_a_spec_again_with_reuse_adds_no_second_threshold(root: Path) -> None:
    spec = BuildSpec.model_validate({
        "thresholds": [{"factor": "Fish stock", "direction": "above", "value": 30, "units": "kt", "time": 10}],
        "assumptions": [{"text": "The 2020 plan still applies.", "target": "thresholds[1]"}]})
    build_from_spec(spec, root=root, verified_by="human", existing="reuse")
    [first] = thresholds.list_thresholds(root=root)
    again = build_from_spec(spec, root=root, verified_by="human", existing="reuse")
    [still] = thresholds.list_thresholds(root=root)
    assert again.thresholds == 0 and still["id"] == first["id"]
    assert still["assumptions"] == 2  # what the spec says about it is about the one already here


def test_a_threshold_whose_factor_is_gone_stays_out_of_a_spec(root: Path) -> None:
    made = _add(root)
    provenance.add_entry("decision", "Use the council's minimum.", rationale="R", target=made.id, root=root)
    remove_node("Fish stock", root=root)
    _, spec = export_spec(root=root)
    assert spec.thresholds == [] and [d.target for d in spec.decisions] == [None]


# ── the report ────────────────────────────────────────────────────────


def _section(report: str) -> str:
    return report.split("## What the decision turns on")[1].split("\n## ")[0]


def test_the_report_states_each_threshold_and_what_it_rests_on(root: Path) -> None:
    backed = _add(root)
    bare, _ = thresholds.add_threshold("Fish stock", "below", 90, units="kt", root=root)
    evidence.add_evidence(backed.id, "value", "council2020", root=root)
    provenance.add_entry("assumption", "The 2020 plan still applies.", target=backed.id, root=root)
    provenance.add_entry("question", "Is 30 kt still the council's figure?", target=backed.id, root=root)
    closed, _ = provenance.add_entry("question", "Is it measured in spring?", target=backed.id, root=root)
    provenance.close_entry(closed.id, outcome="answered", rationale="Yes.", root=root)
    provenance.add_entry("challenge", "The advice says 45 kt.", target=bare.id, root=root)
    paths = ProjectPaths(root)

    client = _section(markdown.render(paths, pack="client", ai=False))
    assert "- **Fish stock above 30 kt at time 10.** The council's minimum stock." in client
    assert "  - Sources: Council 2020" in client
    assert "  - Assumptions: The 2020 plan still applies." in client
    assert "  - Open questions: Is 30 kt still the council's figure?" in client
    assert "Is it measured in spring?" not in client  # answered: no longer open
    after_bare = client.split("- **Fish stock below 90 kt.**")[1]
    assert after_bare.strip().splitlines()[0].strip() == "- No source or reasoning is recorded for this threshold."
    assert client.count("No source or reasoning is recorded for this threshold.") == 1
    assert "What is recorded about" not in client

    audit = _section(markdown.render(paths, pack="audit", ai=False))
    assert "- **Fish stock above 30 kt at time 10.** The council's minimum stock." in audit
    assert audit.count("No source or reasoning is recorded for this threshold.") == 1
    recorded = audit.split("### What is recorded about each decision threshold")[1]
    for words in ("Council 2020", "The 2020 plan still applies.", "Is 30 kt still the council's figure?",
                  "Is it measured in spring?", "The advice says 45 kt."):
        assert words in recorded, words  # every entry about it, the closed one included


def test_a_report_of_a_project_with_no_threshold_says_nothing_about_them(root: Path) -> None:
    assert "What the decision turns on" not in markdown.render(ProjectPaths(root), pack="audit", ai=False)
