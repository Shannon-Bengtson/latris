"""Named report pack configurations — section filter sets for different audiences."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class PackConfig:
    """Which sections to include in a report for a given audience."""

    name: str
    sections: list[str] = field(default_factory=list)
    audience: str = ""
    purpose: str = ""
    # Reader packs group their sections into parts, in reading order: (part heading, chunks). The part
    # heading is a ``##`` and each section under it drops a level. ``None`` heads the untitled opening
    # (title and context). A chunk is a section name or one of ``PART_CHUNKS``. Empty: no parts — the
    # report follows ``sections`` and every section is a ``##``.
    parts: tuple[tuple[str | None, tuple[str, ...]], ...] = ()
    # What a parted pack's report opens with, wherever its parts place the "interpretation" chunk:
    # (interpretation section, heading, the line shown while that section is unwritten), in reading order.
    # These sections make up the "interpretation" chunk and are shown nowhere else in the report. Empty:
    # the "interpretation" chunk is the answer alone, and the other sections sit in the later parts.
    opening: tuple[tuple[str, str, str], ...] = ()
    # A parted pack whose reader is not a modeller keeps the modeller's material for its last part: the
    # ``DETAIL_CHUNKS`` hold what would otherwise sit above it (how many routes a loop takes, the network
    # measures, the checkpoints one by one), the opening counts the links an AI proposed that nobody has
    # reviewed, and a link written "From -> To" is put in words. The pack's parts place the chunks.
    modeller_detail_last: bool = False


# Pieces of a section a part can place on its own (see ``PackConfig.parts``): the person's own expectation
# (from "foundation"), and the interpretation after its answer, split into what it found and how sure it is.
# What ``PackConfig.modeller_detail_last`` moves out of a section into a chunk of its own: the loops with
# their route counts (from "diagram"), the results a modeller reads (from "results"), and what was said
# at every checkpoint (from "person_input").
DETAIL_CHUNKS = ("diagram_detail", "results_detail", "person_input_detail")

PART_CHUNKS = ("intuition", "interpretation_analysis", "interpretation_confidence", *DETAIL_CHUNKS)

SUMMARY, THE_MODEL, ANALYSIS, CONFIDENCE, APPENDIX = (
    "Summary",
    "The model",
    "What the analysis shows",
    "How confident we are",
    "Technical appendix",
)


# What the person deciding reads first: the answer, how sure, what would change it, and what to do.
DECISION_OPENING = (
    ("answer_to_question", "The answer", "No answer to the modelling question has been written for this model yet."),
    ("confidence_assessment", "How sure we are", "How sure the answer is has not been written for this model yet."),
    ("sensitivity", "What would change it", "What would change the answer has not been written for this model yet."),
    ("implications", "What to do", "No recommendation has been written for this model yet."),
)


# Section names match the keys of report/assemble.py::SECTIONS
ALL_SECTIONS = [
    "foundation",
    "structure",
    "history",
    "diagram",
    "results",
    "testing",
    "predictions",
    "modelling_approach",
    "methods",
    "nodes",
    "edges",
    "evidence",
    "assumptions",
    "decisions",
    "signoffs",
    "sessions",
    "person_input",
    "questions",
    "exclusions",
    "challenges",
    "contested",
    "references",
    "elicitations",
    "datasets",
    "data_actions",
    "analyses",
    "findings",
    "interpretation",
    "milestones",
]

PACKS: dict[str, PackConfig] = {
    "client": PackConfig(
        name="client",
        audience="people outside the modelling work — a client, board or funder",
        purpose=(
            "answer first: the interpretation, the diagram, results (simulations, uncertainty, queries), "
            "findings, contested links (sources for and against), "
            "then each link with its reasoning and evidence, and sources — without internal IDs or the change log"
        ),
        # Order is the reading order: a board reads the answer before the tables.
        sections=["foundation", "interpretation", "diagram", "results", "testing", "structure", "findings", "contested", "edges", "nodes", "evidence", "assumptions", "exclusions", "decisions", "modelling_approach", "methods", "person_input", "references"],  # noqa: E501
        # The answer and what it rests on first; the tables and the record last.
        parts=(
            (None, ("foundation",)),
            (SUMMARY, ("interpretation", "intuition", "structure", "findings")),
            (THE_MODEL, ("diagram",)),
            (ANALYSIS, ("results", "interpretation_analysis")),
            (CONFIDENCE, ("testing", "interpretation_confidence", "contested", "person_input", "assumptions",
                          "exclusions")),
            (APPENDIX, ("edges", "nodes", "diagram_detail", "results_detail", "evidence", "decisions",
                        "person_input_detail", "modelling_approach", "methods", "references")),
        ),
        opening=DECISION_OPENING,
        modeller_detail_last=True,
    ),
    "audit": PackConfig(
        name="audit",
        audience="an auditor or the modelling team",
        purpose="the complete record — every section, including decisions, sign-offs, sessions and data",
        sections=ALL_SECTIONS,  # everything
    ),
    "review": PackConfig(
        name="review",
        audience="a reviewer checking the model",
        purpose="the model with its evidence, open challenges and questions, and findings",
        sections=["foundation", "structure", "history", "diagram", "results", "testing", "modelling_approach", "methods", "person_input", "nodes", "edges", "contested", "evidence", "challenges", "questions", "findings", "interpretation"],  # noqa: E501
    ),
    "workshop": PackConfig(
        name="workshop",
        audience="a working session with stakeholders",
        purpose="structure, assumptions, open questions and session notes",
        sections=["foundation", "structure", "history", "diagram", "nodes", "edges", "assumptions", "questions", "sessions", "person_input"],  # noqa: E501
    ),
    "publication": PackConfig(
        name="publication",
        audience="a paper or public write-up",
        purpose="the model, evidence, findings, interpretation and full references, without internal IDs",
        sections=["foundation", "interpretation", "diagram", "results", "testing", "structure", "findings", "contested", "modelling_approach", "methods", "person_input", "edges", "nodes", "evidence", "references"],  # noqa: E501
        parts=(
            (None, ("foundation",)),
            (SUMMARY, ("interpretation", "intuition", "structure", "findings")),
            (THE_MODEL, ("diagram",)),
            (ANALYSIS, ("results", "interpretation_analysis")),
            (CONFIDENCE, ("testing", "interpretation_confidence", "contested", "person_input")),
            (APPENDIX, ("modelling_approach", "methods", "edges", "nodes", "evidence", "references")),
        ),
    ),
}


def get_pack(name: str) -> PackConfig:
    """Look up a pack config by name. Raises KeyError if unknown."""
    if name not in PACKS:
        known = ", ".join(sorted(PACKS))
        raise KeyError(f"Unknown pack {name!r}. Known packs: {known}")
    return PACKS[name]
