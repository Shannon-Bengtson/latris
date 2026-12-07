"""Example projects for testing surfaces built on latris — one per model type, shipped in the wheel.

Apps that present latris models (charts, figures, share links, chat connectors) test against these
rather than copies of payloads, so a change in what the library records fails their tests when they
pin the release that makes it, instead of silently breaking a live surface.

``build_example(name, root)`` builds one example project (structure, parameters, datasets and its
analyses, recorded the way a person running them would); ``example_payloads(workdir)`` builds them
all and returns every recorded payload of every result kind. Together the examples record every
result kind the library has: ``tests/testing/test_examples.py`` fails when one is missing.

Builds commit to git, so set a git identity (``GIT_AUTHOR_NAME`` / ``GIT_AUTHOR_EMAIL`` and the
committer pair) first; nothing here needs a network or an AI key.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from latris.schema.findings import FindingCategory

EXAMPLES_DIR = Path(__file__).parent / "examples"


@dataclass(frozen=True)
class Example:
    name: str
    model_types: tuple[str, ...]  # selected for the project, first is the spec's ``model_type``
    question: str
    datasets: dict[str, str] = field(default_factory=dict)  # dataset name → CSV file in ``examples/``

    @property
    def spec_path(self) -> Path:
        return EXAMPLES_DIR / f"{self.name}.json"


EXAMPLES: dict[str, Example] = {e.name: e for e in (
    Example("system", ("sd", "bn", "cld"), "What drives urban air quality and its health effects?"),
    Example("mcda", ("mcda",), "Which site should the new hospital go on?"),
    Example("ach", ("ach",), "Why did the payments service go down on Tuesday?"),
    Example("decision_tree", ("decision_tree",), "Should we launch now or run a pilot first?"),
    Example("markov", ("markov",), "Is the new drug cost-effective?"),
    Example("argument_map", ("argument_map",), "Should the board fund the new drug?"),
    Example("equation_model", ("equation_model",), "How much water can this channel carry?"),
    Example("fault_tree", ("fault_tree",), "How likely is a loss of cooling, and what drives it?"),
    Example("bow_tie", ("bow_tie", "event_tree"), "How well protected are we against a loss of containment?"),
    Example("event_tree", ("event_tree",), "What follows a gas release, and how often?"),
    Example("theory_of_change", ("theory_of_change",), "Does the mentoring programme raise school completion?"),
    Example("toc_impact", ("theory_of_change",), "Did mentoring raise attendance?",
            datasets={"registers": "registers.csv", "schools": "schools.csv"}),
    Example("effect_estimate", ("dag",), "How much does exercise improve heart health?",
            datasets={"survey": "survey.csv"}),
    Example("fcm", ("fcm",), "What happens to congestion when fuel gets dearer?"),
    Example("sd_calibration", ("sd",), "How fast does the membership grow by referral?",
            datasets={"members": "members.csv"}),
    Example("markov_survival", ("markov",), "Is the new drug worth it, once the trial's survival is extrapolated?",
            datasets={"trial": "trial.csv"}),
)}


def example_spec_text(name: str) -> str:
    """The example's build spec (JSON), as ``latris build --spec`` reads it."""
    return EXAMPLES[name].spec_path.read_text(encoding="utf-8")


def build_example(name: str, root: Path) -> Path:
    """Build example ``name`` as a new project at ``root`` and run its analyses; returns ``root``.

    Raises ValueError if any analysis in the spec didn't run, so a broken example fails loudly.
    """
    from latris.operations import datasets
    from latris.operations.build import build_from_spec, load_spec
    from latris.operations.init import init_project
    from latris.operations.project import update_selected_models

    ex = EXAMPLES[name]
    init_project(root, statement=ex.question, name=name)
    update_selected_models(list(ex.model_types), root=root)
    for ds_name, file in ex.datasets.items():
        datasets.upload_dataset(EXAMPLES_DIR / file, name=ds_name, root=root)
    built = build_from_spec(load_spec(example_spec_text(name)), root=root)
    if built.notes:
        raise ValueError(f"example {name!r}: " + "; ".join(built.notes))
    return root


def example_payloads(workdir: Path) -> dict[str, list[dict[str, Any]]]:
    """Build every example under ``workdir`` and return {result kind: the payloads its reports show}.

    A kind can have several (e.g. ``toc-impact`` as interrupted time series and as
    difference-in-differences), and each may draw different charts.
    """
    from latris.operations.analysis_results import get_result, report_results

    out: dict[str, list[dict[str, Any]]] = {}
    for name in EXAMPLES:
        root = build_example(name, workdir / name)
        for r in report_results(root=root, include_hidden=True):
            _, payload = get_result(r.run.id, root=root)
            if payload is not None:
                out.setdefault(r.run.result_kind, []).append(payload)
    return out


# The findings ``build_full_report`` records: (statement, category, the rung it stands on).
FULL_REPORT_FINDINGS: tuple[tuple[str, FindingCategory, str], ...] = (
    ("Traffic policy acts through emissions.", "structure", "proposed"),
    ("The health loop is slow.", "dynamics", "checked"),
    ("Greening is the cheapest lever.", "sensitivity", "signed-off"),
)


def build_full_report(root: Path) -> Path:
    """The ``system`` example with something in every section of a report; returns ``root``.

    One or more of each kind of record a report writes up (assumptions, decisions, sign-offs, sessions,
    questions, exclusions, predictions, challenges, an elicitation session, a dataset with an action on
    it, a finding on each rung, interpretation prose, a milestone, why a model type was chosen and what
    the person said at a checkpoint), so a test of a report, in any
    format, reaches every section a pack can show. ``tests/exporters/test_pack_coverage.py`` fails when
    a section has nothing here.
    """
    from datetime import date

    from latris.operations import checkpoints, datasets, elicitation, lineage, provenance
    from latris.operations.challenges import open_challenge
    from latris.operations.edges import list_edges
    from latris.operations.findings import record_new_finding
    from latris.operations.interpret import initialise_sections, update_prose
    from latris.operations.maturity import set_rung
    from latris.operations.nodes import list_nodes
    from latris.operations.project import add_model_choice

    build_example("system", root)
    node = list_nodes(root=root)[0]
    edge = list_edges(root=root)[0]

    provenance.add_assumption("Traffic counts stand for emissions.", "No direct measurements.",
                              target_id=node.id, root=root)
    provenance.add_assumption("Weather is left out.", root=root)
    provenance.log_decision("Model one city.", "The data covers one.", target_id=node.id, root=root)
    provenance.record_signoff(target_id=node.id, role="Reviewer", scope="structure", notes="Read in full.",
                              root=root)
    provenance.record_session(date(2026, 3, 2), ["Ada Field", "Sam Okoro"], notes="Walked the loops.", root=root)
    provenance.add_question("Does street greening change exposure?", target_id=edge.id, root=root)
    provenance.add_exclusion("Indoor air.", "Outside the question.", root=root)
    provenance.add_prediction("PM2.5 falls within two years of the policy.", "2 years", root=root)
    open_challenge(edge.id, "The effect may run the other way.", root=root)
    open_challenge(None, "The boundary is drawn too tightly.", root=root)
    elicitation.start_session("shelf", "Ada Field", ["Sam Okoro", "Lin Wei"], [(node.id, "description")],
                              held_at=date(2026, 3, 9), root=root)

    dataset, _ = datasets.upload_dataset(EXAMPLES_DIR / "survey.csv", name="Resident survey",
                                         description="Self-reported symptoms.", root=root)
    column = dataset.columns[0].name
    datasets.apply_operation(dataset.id, "rename_column", {"column": column, "new_name": f"{column}_id"}, root=root)

    for statement, category, rung in FULL_REPORT_FINDINGS:
        finding, _ = record_new_finding(statement, category, "cld", detail=f"Why: {statement}", root=root)
        if rung != "proposed":
            set_rung(finding.id, rung, root=root)

    store, _, _ = initialise_sections(root=root)
    for section in store.sections[:3]:
        update_prose(section.id, f"What {section.section_type} says, in a sentence.", root=root)

    add_model_choice("cld", "The question is about feedback between traffic, air and health.", root=root)
    checkpoints.record_input("structure", "The loops read right. Add wind.", root=root)

    lineage.create_milestone("First review", maturity="checked", notes="Sent to the board.", root=root)
    return root
