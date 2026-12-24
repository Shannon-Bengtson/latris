"""The client report keeps the modeller's material for its appendix (``PackConfig.modeller_detail_last``).

Above the "Technical appendix" heading a board reads no per-link tag, no network measure, no count of a
loop's routes, no checkpoint-by-checkpoint list, no link written "From -> To" and no method's name. Each
is still in the report, in the appendix; and the links an AI proposed that nobody has reviewed are counted
once, where the report says how sure the answer is. The other packs print what they printed before.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from latris.exporters import markdown as md_exporter
from latris.exporters.packs import APPENDIX, DETAIL_CHUNKS, PACKS
from latris.exporters.report import structure
from latris.exporters.report.context import links_in_words
from latris.operations import checkpoints as cp
from latris.operations import edges as edge_ops
from latris.operations import influence, provenance
from latris.operations import network_measures as nm
from latris.operations import nodes as node_ops
from latris.operations.evidence import add_evidence
from latris.operations.formalisms import network_measures as nm_layer
from latris.operations.init import init_project
from latris.operations.interpret import save_interpretation
from latris.operations.maturity import mark_checked
from latris.operations.project import update_selected_models
from latris.operations.references import add_reference
from latris.operations.view_attributes import set_view_attribute
from latris.repo.layout import ProjectPaths
from latris.schema.interpretation import InterpretationStore, InterpretSection

LINKS = [
    ("Shift length", "Burnout", "+"),
    ("Burnout", "Volunteers", "-"),
    ("Volunteers", "Shift length", "-"),
    ("Shift length", "Travel time", "+"),  # a second way round the first loop: "+1 alternative route"
    ("Travel time", "Burnout", "+"),
    ("Recognition", "Volunteers", "+"),
    ("Volunteers", "Recognition", "+"),
]
COUNT = f"{len(LINKS)} of {len(LINKS)} links were proposed by an AI and have not been reviewed by a person."
# What the task says a board must not meet above the appendix.
MODELLERS = ("proposed by an AI)", "(polarity)", "betweenness", "Betweenness", "alternative route", " -> ",
             "Bradford Hill", "GRADE")


def _build_project(base: Path) -> tuple[Path, dict[str, str]]:
    """A causal loop diagram an AI built and nobody reviewed: loops, a link with a source and a decision
    about it, the network measures recorded, part of the interpretation written, no checkpoint answered."""
    root = base / "food-bank"
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("LATRIS_DEFAULT_ORIGIN", "ai-proposed")
        init_project(root, statement="Why are food bank volunteers leaving?")
        update_selected_models(["cld"], root=root)
        ids = {label: node_ops.add_node(label, kind="variable", root=root)[0].id
               for label in ("Shift length", "Burnout", "Volunteers", "Recognition", "Travel time")}
        edges = {}
        for a, b, sign in LINKS:
            edge, _ = edge_ops.add_edge(ids[a], ids[b], kind="causal", root=root)
            edges[f"{a} -> {b}"] = edge.id
            set_view_attribute(edge.id, "cld", "polarity", sign, rationale=f"{a} moves {b}.", root=root)
        add_reference("smith2020", "Volunteer burnout", authors=["Smith, A"], year=2020, root=root)
        add_evidence(edges["Shift length -> Burnout"], "polarity", "smith2020", notes="Shown in a survey.",
                     root=root)
        provenance.log_decision("Keep Shift length -> Burnout as it is", "The committee doubted it.",
                                target_id=edges["Shift length -> Burnout"], attribute="polarity", root=root)
        nm.record(nm_layer.analyse("cld", root=root), root=root)
        cp.set_pace("just_build", root=root)
        save_interpretation(InterpretationStore(sections=[
            InterpretSection(id="s1", section_type="answer_to_question", model_type="cld",
                             prose="Volunteers leave because shifts are long.", generation_state="generated"),
            InterpretSection(id="s2", section_type="confidence_assessment", model_type="cld",
                             prose="Moderately sure: one source.", generation_state="generated"),
        ]), root=root)
    return root, edges


@pytest.fixture
def project(built_once) -> tuple[Path, dict[str, str]]:
    return built_once(_build_project)


def _render(root: Path, pack: str) -> str:
    return md_exporter.render(ProjectPaths(root), pack=pack, ai=False)


def _split(report: str) -> tuple[str, str]:
    above, appendix = report.split(f"\n## {APPENDIX}\n", 1)
    return above, appendix


def _part(text: str, heading: str) -> str:
    return text.split(f"\n### {heading}\n", 1)[1].split("\n### ", 1)[0]


# ── the report the task describes ──────────────────────────────────────


def test_nothing_of_the_modellers_is_above_the_appendix(project) -> None:
    above, _ = _split(_render(project[0], "client"))
    found = [term for term in MODELLERS if term in above]
    assert not found, f"above the appendix: {found}"
    assert "not asked" not in above.replace("The author was not asked to review", "", 1)
    assert above.count("not asked") == 1


def test_the_unreviewed_links_are_counted_once_under_how_sure_we_are(project) -> None:
    above, _ = _split(_render(project[0], "client"))
    assert above.count(COUNT) == 1
    sure = _part(above, "How sure we are")
    assert sure.index("Moderately sure: one source.") < sure.index(COUNT), "after what was written there"


def test_the_appendix_still_has_what_was_moved(project) -> None:
    _, appendix = _split(_render(project[0], "client"))
    # the tags on each link
    recorded = appendix.split("#### What is recorded about each link", 1)[1]
    assert "**Shift length → Burnout** (proposed by an AI)" in recorded
    assert "- Evidence: (polarity) Smith 2020" in recorded
    # the network measures, as every other pack prints them
    measures = _part(appendix, "Results for the modeller")
    assert "#### Causal Loop Diagram: network measures" in measures
    assert "| Factor | In | Out | Betweenness |" in measures and "Brandes' algorithm" in measures
    # how many routes a loop takes
    assert "(+1 alternative route)" in _part(appendix, "Feedback loops and their routes")
    # every checkpoint, one by one
    checkpoints = _part(appendix, "What the person reviewed, checkpoint by checkpoint")
    assert checkpoints.count("\n- **") == len(cp.CHECKPOINT_ORDER)
    assert checkpoints.count("not asked — the person asked the AI to just build.") >= 1
    assert "Bradford Hill" in appendix and "GRADE" in appendix  # the methods, with their sources


def test_what_is_moved_is_said_in_words_above(project) -> None:
    above, _ = _split(_render(project[0], "client"))
    assert "The author was not asked to review at any of the six checkpoints." in above
    assert "Shift length → Burnout → Volunteers → Shift length (the loop also runs by other routes)" in above
    assert ("The shortest routes from one factor to another most often pass through Volunteers, "
            in _part(above, "Results"))
    assert "network measures" not in above


def test_a_decision_names_its_link_in_words(project) -> None:
    report = _render(project[0], "client")
    assert "- **Keep the link from Shift length to Burnout as it is**" in _split(report)[1]
    assert " -> " not in report.replace("-->", "")  # nowhere in the report, the appendix included


# ── the cases around it ────────────────────────────────────────────────


def test_a_reviewed_link_is_not_counted(project, monkeypatch: pytest.MonkeyPatch) -> None:
    root, edges = project
    monkeypatch.setenv("LATRIS_AGENT", "none")
    mark_checked(edges["Burnout -> Volunteers"], root=root)
    above, _ = _split(_render(root, "client"))
    assert f"{len(LINKS) - 1} of {len(LINKS)} links were proposed by an AI and have not been reviewed" in above


def test_a_model_a_person_built_says_nothing_about_review(tmp_path: Path, git_identity) -> None:
    root = tmp_path / "own"
    init_project(root, statement="Why do volunteers leave?")
    update_selected_models(["cld"], root=root)
    a, _ = node_ops.add_node("Workload", kind="variable", root=root)
    b, _ = node_ops.add_node("Burnout", kind="variable", root=root)
    edge_ops.add_edge(a.id, b.id, kind="causal", root=root)
    report = _render(root, "client")
    assert "proposed by an AI" not in report and "How sure we are" not in report
    assert "What the person reviewed" not in report


def test_with_no_interpretation_the_count_stands_under_its_heading(project) -> None:
    root, _ = project
    ProjectPaths(root).interpretation_yaml.unlink()
    above, _ = _split(_render(root, "client"))
    assert _part(above, "How sure we are").strip() == COUNT
    assert "### The answer" not in above


def test_the_checkpoints_answered_or_skipped_are_named_and_the_rest_counted(project) -> None:
    root, _ = project
    cp.record_input("framing", "We are deciding whether to shorten shifts.", root=root)
    cp.skip_checkpoint("audience", "The committee knows the context.", root=root)
    above, appendix = _split(_render(root, "client"))
    reviewed = _part(above, "What the person reviewed")
    assert "- **Framing — the decision, the reader, the expected answer:** “We are deciding" in reviewed
    assert "- **Audience — who the report is written for:** skipped — The committee knows the context." in reviewed
    assert "The author was not asked to review at the other four checkpoints." in reviewed
    assert reviewed.count("\n- **") == 2 and above.count("not asked") == 1
    full = _part(appendix, "What the person reviewed, checkpoint by checkpoint")
    assert "**Audience — who the report is written for:** not asked — The committee knows the context." in full


@pytest.mark.parametrize("pack", ["audit", "review", "workshop", "publication"])
def test_the_other_packs_keep_everything_where_it_was(project, pack: str) -> None:
    report = _render(project[0], pack)
    assert COUNT not in report and "The author was not asked" not in report
    assert "checkpoint by checkpoint" not in report
    assert "the loop also runs by other routes" not in report
    if "diagram" in PACKS[pack].sections:
        assert "(+1 alternative route)" in report.split("Feedback loops:", 1)[1].split("\n## ", 1)[0]
    table = "| Factor | In | Out | Betweenness |"
    if PACKS[pack].results_form == "technical":
        assert "Results for the modeller" not in report
        if "results" in PACKS[pack].sections:
            assert table in report.split("## Results", 1)[1].split("\n## ", 1)[0]
    elif PACKS[pack].results_form == "reader_then_technical":
        # A pack that words results for a reader keeps their technical form for its appendix (#409).
        above, appendix = _split(report)
        assert table not in above and table in _part(appendix, "Results for the modeller")
    else:
        # The workshop pack words results for a reader throughout: it has no appendix to keep the tables in.
        assert table not in report and "Results for the modeller" not in report
    if "decisions" in PACKS[pack].sections:
        assert "**Keep Shift length -> Burnout as it is**" in report
    if "person_input" in PACKS[pack].sections:
        assert report.count("not asked — the person asked the AI to just build.") >= 2


# The audit report's sections this piece's code writes, as they were before it: written out by the code at
# the commit the piece starts from, for ``_build_project``'s model with a checkpoint answered, one skipped
# and a second structural result recorded. Dates are ``<when>``.
HELD = Path(__file__).with_name("audit_report_held.md")
HELD_SECTIONS = ("Diagram", "Results", "Decisions", "What the person reviewed")


def _sections(report: str, headings: tuple[str, ...]) -> str:
    """The named sections as they were written before every report had major sections: each is now a level
    down under one (``###``), so its headings are raised a level to compare the words."""
    by_heading = {part.split("\n", 1)[0]: re.sub(r"(?m)^#(#{2,} )", r"\1", "### " + part)
                  for part in re.split(r"(?m)^#{2,3} ", report)[1:]}
    return re.sub(r"\d{4}-\d{2}-\d{2}( \d{2}:\d{2} UTC)?", "<when>", "".join(by_heading[h] for h in headings))


def _answered_and_analysed(root: Path) -> None:
    cp.record_input("framing", "We are deciding whether to shorten shifts.", root=root)
    cp.skip_checkpoint("audience", "The committee knows the context.", root=root)
    influence.record(influence.analyse("cld", root=root), root=root)


def test_the_audit_report_is_word_for_word_what_it_was(project) -> None:
    """The diagram and its loops, every result, the decisions and the checkpoints, in full: a change to
    any line of them in a pack that isn't the client's fails here."""
    root, _ = project
    _answered_and_analysed(root)
    assert _sections(_render(root, "audit"), HELD_SECTIONS) == HELD.read_text(encoding="utf-8")


def test_the_review_report_has_the_same_sections_as_the_audit_report(project) -> None:
    """The review pack shows three of the held sections (it has no Decisions); each is the audit pack's."""
    root, _ = project
    _answered_and_analysed(root)
    shared = tuple(h for h in HELD_SECTIONS if h != "Decisions")
    assert _sections(_render(root, "review"), shared) == _sections(_render(root, "audit"), shared)


def test_only_the_client_pack_keeps_the_detail_last_and_places_every_chunk() -> None:
    assert [name for name, pack in PACKS.items() if pack.modeller_detail_last] == ["client"]
    appendix = dict(structure.parts(PACKS["client"]))[APPENDIX]
    assert set(DETAIL_CHUNKS) <= set(appendix), "a chunk the structure doesn't place is left outside the appendix"


def test_a_client_report_of_chosen_sections_keeps_the_detail_for_its_appendix(project) -> None:
    """Sections chosen from the client pack are written as the pack writes them (#480): the reader's part
    above, the modeller's detail in the appendix."""
    report = md_exporter.render(ProjectPaths(project[0]), pack="client", sections=["diagram", "person_input"],
                                ai=False)
    above, appendix = _split(report)
    assert "(+1 alternative route)" not in above and "(+1 alternative route)" in appendix
    assert "checkpoint by checkpoint" in appendix
    assert report.count("not asked — the person asked the AI to just build.") >= 2


# ── a link put in words ────────────────────────────────────────────────


def test_only_the_models_own_links_are_put_in_words() -> None:
    links = [("Shift length", "Burnout"), ("Burnout", "Volunteers"), ("Long Burnout", "Volunteers")]
    assert links_in_words([
        "- **Keep Shift length -> Burnout as positive** — _doubted_",
        "Shift length -> Burnout is the lever. Burnout -> Volunteers follows.",
        "| Long Burnout -> Volunteers | 2 |",
        "more emissions -> worse air",
        "```mermaid",
        "Shift length -> Burnout",
        "```",
        "Shift length → Burnout",
    ], links) == [
        "- **Keep the link from Shift length to Burnout as positive** — _doubted_",
        "The link from Shift length to Burnout is the lever. The link from Burnout to Volunteers follows.",
        "| The link from Long Burnout to Volunteers | 2 |",
        "more emissions -> worse air",  # someone's own arrow, between things that are not this model's link
        "```mermaid",
        "Shift length -> Burnout",
        "```",
        "Shift length → Burnout",
    ]
    assert links_in_words(["A -> B"], []) == ["A -> B"]


def test_an_arrow_that_only_contains_a_links_name_is_left_as_typed() -> None:
    """The name of a link inside a longer word, or inside the names of other factors, is someone else's
    arrow: rewording it would put "the link from" in the middle of a word or a name."""
    links = [("A", "B"), ("Burnout", "Volunteers"), ("Long Burnout", "Recognition")]
    factors = ("A", "B", "Burnout", "Volunteers", "Long Burnout", "Recognition", "Volunteers leaving")
    as_typed = [
        "XA -> B",  # the end of a longer word
        "A -> Bee",  # the start of one
        "DNA -> B12 uptake",
        "Long Burnout -> Volunteers",  # two factors of the model with no link between them
        "Burnout -> Volunteers leaving",
    ]
    assert links_in_words(as_typed, links, factors) == as_typed
    assert links_in_words(["(A -> B)", "A -> B, then Burnout -> Volunteers.", "Long Burnout -> Recognition"],
                          links, factors) == [
        "(the link from A to B)",
        "The link from A to B, then the link from Burnout to Volunteers.",
        "The link from Long Burnout to Recognition",
    ]


def test_a_result_with_nothing_to_say_in_words_is_in_the_appendix_alone() -> None:
    payload = {"by_factor": [{"label": "A", "betweenness": 0.0}, {"label": "B", "betweenness": 0.0}]}
    assert nm_layer._in_words(payload) == ""
    one = {"by_factor": [{"label": "A", "betweenness": 0.5}, {"label": "B", "betweenness": 0.0}]}
    assert nm_layer._in_words(one) == "The shortest routes from one factor to another most often pass through A."
