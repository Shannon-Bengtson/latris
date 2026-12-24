"""The report's one structure: its major sections in reading order, and every section's place under one.

Everything that lays a report out reads this module: ``render`` groups what the sections wrote by it, a
pack is laid out by it, a caller's chosen sections are checked against it, and ``latris export sections``
(``GET /api/export/sections``) gives it to an app, so nothing keeps a second list. A section is placed
exactly once (``tests/exporters/test_report_structure.py`` fails when one is added without a place).

Two kinds of name:

- a **section** is what a caller chooses: one of the report's own (``SECTION_INFO``), or one of the
  interpretation's (``operations/interpret_registry.py``), each placed on its own;
- a **chunk** is what the renderer moves: a section's lines, or a piece of one that sits somewhere else
  (``packs.PART_CHUNKS``: the person's own expectation, the interpretation in three pieces, the detail a
  reader's pack keeps for its appendix, the scale of probability words).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from latris.exporters.packs import (
    ANALYSIS,
    APPENDIX,
    CONFIDENCE,
    PACKS,
    SCALE_CHUNK,
    SUMMARY,
    THE_MODEL,
    PackConfig,
)
from latris.exporters.report.context import ANSWER_FIRST, READER_PACKS


@dataclass(frozen=True)
class MajorSection:
    """A major section: its name, the heading the report prints (none for the opening), and its chunks."""

    name: str
    heading: str | None
    chunks: tuple[str, ...]


# The major sections in reading order, each with its chunks in the order they are written.
MAJOR_SECTIONS: tuple[MajorSection, ...] = (
    MajorSection("Title and context", None, ("foundation",)),
    MajorSection(SUMMARY, SUMMARY, ("interpretation", "intuition", "structure", "findings")),
    MajorSection(THE_MODEL, THE_MODEL, ("diagram", "history")),
    MajorSection(ANALYSIS, ANALYSIS, ("results", "interpretation_analysis")),
    MajorSection(CONFIDENCE, CONFIDENCE, (
        "testing", "predictions", "interpretation_confidence", "contested", "challenges", "questions",
        "person_input", "assumptions", "exclusions",
    )),
    MajorSection(APPENDIX, APPENDIX, (
        "edges", "nodes", "diagram_detail", "results_detail", "analyses", "evidence", "datasets", "elicitations",
        "decisions", "signoffs", "sessions", "milestones", "person_input_detail", "modelling_approach", "methods",
        SCALE_CHUNK, "references",
    )),
)

# The report's own sections: the label (the heading it prints) and one line on what it holds.
SECTION_INFO: dict[str, tuple[str, str]] = {
    "foundation": ("Title and context", "The title, the question the model answers, who it is for, its background "
                                        "and boundary, and what the person expected before modelling."),
    "structure": ("Model Structure", "The model's structure described in a paragraph."),
    "findings": ("Findings", "The recorded findings, by category, each with how far it has been checked."),
    "diagram": ("Diagram", "A diagram of each model type in use, with its legend."),
    "history": ("Model History", "How the model came to be as it is: the main changes, in a paragraph."),
    "results": ("Results", "The recorded results: simulations, uncertainty runs, queries and scenarios."),
    "testing": ("Model testing", "Which tests were run, what failed and what was done about it, and what "
                                 "was not tested."),
    "predictions": ("Tests against outcomes", "What the model predicted before the outcome was known, and how "
                                              "each prediction turned out."),
    "contested": ("Contested links", "Links with sources both for and against them."),
    "challenges": ("Challenges", "Challenges raised against parts of the model, open and resolved."),
    "questions": ("Open questions", "Questions about the model, open and answered."),
    "person_input": ("What the person reviewed", "For a model an AI built: what the person said at each "
                                                 "checkpoint, and where the AI carried on without them."),
    "assumptions": ("Assumptions", "The assumptions the model rests on."),
    "exclusions": ("Exclusions", "What was deliberately left out of the model, and why."),
    "edges": ("Edges", "Every link, with its kind, reasoning, confidence and evidence."),
    "nodes": ("Nodes", "Every factor, with its kind and description."),
    "analyses": ("Analysis Runs", "The runs of structure learning, validation and other algorithms."),
    "evidence": ("Evidence", "The evidence attached to factors and links, by source."),
    "datasets": ("Datasets", "The registered datasets, the data bound to factors and the steps that prepare it."),
    "elicitations": ("Elicitation Sessions", "The expert elicitation sessions, with their protocol and "
                                             "responses."),
    "decisions": ("Decisions", "The modelling decisions recorded, each with its rationale."),
    "signoffs": ("Sign-offs", "Who signed off which part of the model, and when."),
    "sessions": ("Sessions", "The workshops and modelling sessions held."),
    "milestones": ("Milestones", "The named versions of the model."),
    "modelling_approach": ("Modelling Approach", "Why each model type was chosen."),
    "methods": ("Methods and foundations", "The methods behind the results shown, with their references."),
    "references": ("References", "The sources cited."),
}

# Where each of the interpretation's sections is written: the chunk that carries it. One the registry
# gains needs a place here.
INTERPRETATION_CHUNK: dict[str, str] = {
    "answer_to_question": "interpretation",
    "structural_summary": "interpretation_analysis",
    "key_findings": "interpretation_analysis",
    "sensitivity": "interpretation_analysis",
    "implications": "interpretation_analysis",
    "confidence_assessment": "interpretation_confidence",
    "assumptions_limitations": "interpretation_confidence",
    "evidence_gaps": "interpretation_confidence",
    "evidence_coverage": "interpretation_confidence",
    "open_questions": "interpretation_confidence",
}

# The chunk of an interpretation section the registry holds and this module doesn't know (a plugin's).
UNPLACED_INTERPRETATION = "interpretation_analysis"

# The section each other chunk is a piece of: it is written when its section is.
CHUNK_OF: dict[str, str] = {
    "intuition": "foundation",
    "diagram_detail": "diagram",
    "results_detail": "results",
    "person_input_detail": "person_input",
    SCALE_CHUNK: "results",
}

# The name a caller gives for the whole interpretation: every one of its sections.
INTERPRETATION = "interpretation"

# Names a section has had: the keys the app's report view saved in ``communicate/report_config.yaml``
# before it read this structure. Still read, as the section each means; never written.
FORMER_NAMES: dict[str, str] = {
    "interp_answer": "answer_to_question",
    "interp_structural_summary": "structural_summary",
    "interp_key_findings": "key_findings",
    "interp_sensitivity": "sensitivity",
    "interp_implications": "implications",
    "interp_confidence": "confidence_assessment",
    "interp_assumptions": "assumptions_limitations",
    "interp_evidence_gaps": "evidence_gaps",
    "interp_evidence_coverage": "evidence_coverage",
    "interp_open_questions": "open_questions",
}


def interpretation_sections(*, answer_first: bool = False) -> list[str]:
    """The interpretation's sections in the order a report writes them: the registry's, or for a reader the
    answer and what follows from it first (``ANSWER_FIRST``)."""
    from latris.operations.interpret_registry import INTERPRET_SECTION_REGISTRY

    order = list(INTERPRET_SECTION_REGISTRY)
    if answer_first:
        lead = [t for t in ANSWER_FIRST if t in order]
        order = lead + [t for t in order if t not in lead]
    return order


def section_ids() -> list[str]:
    """Every section a report can have, in the structure's order."""
    return [s.id for major in listing() for s in major.sections]


def resolve(names: Iterable[str]) -> frozenset[str]:
    """The sections ``names`` mean: each a section, ``interpretation`` (all of its sections) or a former
    name. Refuses a name that is none of these, saying which and what the sections are."""
    known = set(section_ids())
    chosen: set[str] = set()
    unknown: list[str] = []
    for name in names:
        name = FORMER_NAMES.get(name, name)
        if name == INTERPRETATION:
            chosen.update(interpretation_sections())
        elif name in known:
            chosen.add(name)
        else:
            unknown.append(name)
    if unknown:
        raise ValueError(
            f"Unknown report section{'s' if len(unknown) > 1 else ''}: {', '.join(sorted(set(unknown)))}. "
            f"The sections are: {', '.join(section_ids())} (or {INTERPRETATION} for all of the interpretation's)."
        )
    return frozenset(chosen)


def pack_sections(config: PackConfig) -> frozenset[str]:
    """The sections a pack holds (``PackConfig.sections`` names the interpretation as one)."""
    return resolve(config.sections)


def to_write(chosen: frozenset[str]) -> tuple[frozenset[str], frozenset[str]]:
    """The chosen sections as the renderer asks for them: the report's own sections to write (with
    ``interpretation`` when any of its sections is chosen), and which of the interpretation's."""
    interpretation = frozenset(s for s in chosen if s not in SECTION_INFO)
    own = set(chosen - interpretation)
    if interpretation:
        own.add(INTERPRETATION)
    return frozenset(own), interpretation


def parts(config: PackConfig | None = None) -> tuple[tuple[str | None, tuple[str, ...]], ...]:
    """The major sections as the renderer groups by them: (heading, chunks), in reading order. A pack may
    order the chunks of a major section its own way (``PackConfig.order``); it never moves one to another."""
    own = config.order if config else {}
    out = []
    for major in MAJOR_SECTIONS:
        first = tuple(c for c in own.get(major.name, ()) if c in major.chunks)
        out.append((major.heading, first + tuple(c for c in major.chunks if c not in first)))
    return tuple(out)


@dataclass(frozen=True)
class Section:
    """A section as ``latris export sections`` lists it."""

    id: str
    label: str
    description: str
    packs: tuple[str, ...]
    applies: bool
    former_ids: tuple[str, ...]


@dataclass(frozen=True)
class Major:
    """A major section as ``latris export sections`` lists it: ``heading`` is what the report prints."""

    name: str
    heading: str | None
    sections: tuple[Section, ...]


def _interpretation_in(chunk: str, config: PackConfig | None, reader: bool) -> list[tuple[str, str]]:
    """The interpretation's sections written in ``chunk``, as (id, label), in order. A pack's opening
    (``PackConfig.opening``) is written in the first chunk, under the opening's own headings."""
    from latris.operations.interpret_registry import INTERPRET_SECTION_REGISTRY as REGISTRY

    opening = {kind: heading for kind, heading, _ in (config.opening if config else ())}
    found = [(kind, opening[kind]) for kind in opening] if chunk == INTERPRETATION else []
    found += [(kind, REGISTRY[kind].display_name) for kind in interpretation_sections(answer_first=reader)
              if kind not in opening and INTERPRETATION_CHUNK.get(kind, UNPLACED_INTERPRETATION) == chunk]
    return found


def listing(*, pack: str | None = None, model_type: str | None = None) -> tuple[Major, ...]:
    """The structure for an app or a person to choose from: each major section with its sections.

    With ``pack``, as that pack lays its report out: its opening's sections where and as it heads them, and
    its own order within a major section. With ``model_type``, ``applies`` is false for a section that
    model type's report can't have.
    """
    from latris.exporters.packs import get_pack
    from latris.operations.interpret_registry import INTERPRET_SECTION_REGISTRY as REGISTRY

    config = get_pack(pack) if pack else None
    held = {name: _held(p) for name, p in PACKS.items()}
    former: dict[str, list[str]] = {}
    for old, new in FORMER_NAMES.items():
        former.setdefault(new, []).append(old)

    def section(sid: str, label: str, description: str, applies: bool = True) -> Section:
        return Section(id=sid, label=label, description=description, applies=applies,
                       packs=tuple(name for name, ids in held.items() if sid in ids),
                       former_ids=tuple(former.get(sid, ())))

    majors = []
    for major, (_, chunks) in zip(MAJOR_SECTIONS, parts(config), strict=True):
        sections: list[Section] = []
        for chunk in chunks:
            if chunk in SECTION_INFO:
                sections.append(section(chunk, *SECTION_INFO[chunk]))
            for kind, label in _interpretation_in(chunk, config, pack in READER_PACKS):
                spec = REGISTRY[kind]
                sections.append(section(kind, label, spec.description,
                                        model_type is None or model_type in spec.applicable_model_types))
        majors.append(Major(name=major.name, heading=major.heading, sections=tuple(sections)))
    return tuple(majors)


def _held(config: PackConfig) -> frozenset[str]:
    """``pack_sections`` without going through ``listing`` (which asks this of every pack)."""
    own = {s for s in config.sections if s != INTERPRETATION}
    return frozenset(own | (set(interpretation_sections()) if INTERPRETATION in config.sections else set()))
