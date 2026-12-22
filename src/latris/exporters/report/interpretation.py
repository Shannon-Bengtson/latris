"""The written interpretation in a report: its sections, whether each is out of date, and the reader's form."""

from __future__ import annotations

from latris.exporters.report.context import ANSWER_FIRST, INTERPRETATION_REST, md_escape, model_type_name, stamp
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model


def _prose_is_stale(section, paths: ProjectPaths) -> bool:
    """The section's prose rests on claims the model no longer gives (see ``InterpretSection.is_stale``)."""
    if not section.prose.strip():
        return False
    from latris.operations.interpret import extract_claims

    try:
        current = extract_claims(section.section_type, section.model_type, root=paths.root)
    except Exception:  # noqa: BLE001 — a report never fails over a staleness check
        current = None
    return section.is_stale(current)


def _threshold_sentences(paths: ProjectPaths, model_type: str | None, wanted: bool = True) -> list[str]:
    """Where the current results stand against each decision threshold, one sentence each, for a reader's
    answer (``operations/threshold_results.sentences``); nothing when not ``wanted`` or there is none."""
    from latris.operations.analysis_results import base_kind, report_results
    from latris.operations.threshold_base import unrecorded_factors
    from latris.operations.threshold_results import sentences, thresholds

    try:
        if not wanted or not thresholds(paths):
            return []
        current = [r for r in report_results(model_types=[model_type] if model_type else None, root=paths.root)
                   if not r.stale and r.payload]
        said = sentences(paths, [(r.payload, unrecorded_factors(
            paths, r.run.result_kind == base_kind(r.run.target_view or ""), r.run.target_view or "", r.payload))
            for r in current])
    except Exception:  # noqa: BLE001 — a report never fails over a statement against a threshold
        return []
    return [" ".join(md_escape(line) for line in said), ""] if said else []


def _after_answer(section_type: str, pending: list[str]) -> list[str]:
    """The threshold sentences once, after the answer: handed over and emptied the first time it is asked."""
    if section_type != "answer_to_question":
        return []
    lines = list(pending)
    pending.clear()
    return lines


def render_interpretation(
    paths: ProjectPaths, *, model_type: str | None = None, answer_first: bool = False
) -> list[str]:
    """Render the Interpret-phase sections (Answer, Confidence, Limitations,
    etc) into Markdown lines. Empty list if interpretation.yaml is missing
    or has no sections — keeps the report quiet for projects that haven't
    reached the Interpret phase yet. When ``model_type`` is given, only that
    formalism's sections are rendered (and the model suffix is dropped)."""
    interp_path = paths.interpretation_yaml
    if not interp_path.exists():
        return []
    from latris.operations.interpret_registry import (
        INTERPRET_SECTION_REGISTRY,
        get_section_spec,
    )
    from latris.schema.interpretation import InterpretationStore

    store = load_model(InterpretationStore, interp_path)
    from latris.operations.interpret_registry import MODEL_WIDE

    scoped_sections = [
        s for s in store.sections if model_type is None or s.model_type in (model_type, MODEL_WIDE)
    ]
    if not scoped_sections:
        return []

    out: list[str] = []
    answer_alone = answer_first and any(s.section_type == "answer_to_question" for s in scoped_sections)
    if not answer_alone:
        out += ["## Interpretation", ""]

    # Render in registry order so the report flows logically
    # (Structural Summary → Key Findings → ... → Open Questions). Reader
    # packs lead with the answer, what to do about it and how sure we are.
    section_order = list(INTERPRET_SECTION_REGISTRY.keys())
    if answer_first:
        lead = [t for t in ANSWER_FIRST if t in section_order]
        section_order = lead + [t for t in section_order if t not in lead]
    by_type: dict[str, list] = {}
    for s in scoped_sections:
        by_type.setdefault(s.section_type, []).append(s)

    pending = _threshold_sentences(paths, model_type, answer_first)
    for section_type in section_order:
        for s in by_type.get(section_type, []):
            try:
                spec = get_section_spec(s.section_type)
                title = spec.display_name
            except ValueError:
                title = s.section_type.replace("_", " ").title()

            # Disambiguate by model only in the aggregate (unscoped) report.
            multi = len(by_type.get(section_type, [])) > 1 or len(scoped_sections) > 10
            heading_suffix = (
                f" ({s.model_type.upper()})" if model_type is None and multi and s.model_type != MODEL_WIDE else ""
            )
            if answer_alone and section_type == "answer_to_question":
                out.append(f"## {title}{heading_suffix}")
            else:
                if answer_alone and INTERPRETATION_REST not in out:
                    out += [INTERPRETATION_REST, "## Interpretation", ""]
                out.append(f"### {title}{heading_suffix}")
            out.append("")

            stale = _prose_is_stale(s, paths)
            if s.prose:
                # Prose is already Markdown — render verbatim, indented
                # paragraphs preserved.
                out.append(s.prose.rstrip())
                out.append("")
                if stale:
                    out.append(
                        "_Out of date: the model has changed since this was written, and what it rests on "
                        "has changed with it._"
                    )
                    out.append("")
            elif s.claims:
                out.append("_AI prose not generated yet — claims only:_")
                out.append("")
            else:
                out.append("_Not yet populated._")
                out.append("")
            # A reader's report follows its answer with where the results stand against each threshold.
            out += _after_answer(section_type, pending)

            # Reader packs: the prose already says it; the claims list is
            # only shown where no prose has been written yet.
            if s.claims and not (answer_first and s.prose):
                out.append("**Claims (from analysis):**")
                out.append("")
                for c in s.claims:
                    # "  - item" claims list the items of the claim before
                    # them; nest them under it, not under an empty bullet.
                    if c.startswith("  - "):
                        out.append(f"  - {md_escape(c[4:])}")
                    else:
                        out.append(f"- {md_escape(c)}")
                out.append("")

            state_marker = {
                "empty": "empty",
                "claims_only": "claims only",
                "generated": "AI-generated",
                "edited": "human-edited",
            }.get(s.generation_state, s.generation_state)
            if stale:
                state_marker += ", out of date"
            out.append(f"_State: {state_marker} · last updated {stamp(s.updated_at)}_")
            out.append("")

    return out


# Where a parted reader pack places each interpretation section (anything else: with the analysis).
_INTERPRETATION_CHUNK = {
    "answer_to_question": "interpretation",
    "confidence_assessment": "interpretation_confidence",
    "assumptions_limitations": "interpretation_confidence",
    "evidence_gaps": "interpretation_confidence",
    "evidence_coverage": "interpretation_confidence",
    "open_questions": "interpretation_confidence",
}


# The opening section that says how sure the answer is: what the report adds about review goes under it.
_HOW_SURE = "confidence_assessment"


def _written_up(sections: list, paths: ProjectPaths) -> list[str]:
    """The prose of one interpretation section as a reader sees it: a paragraph per model type when it was
    written for several, and a line under any that the model has since moved away from."""
    out: list[str] = []
    for s in sections:
        if len(sections) > 1:
            out += [f"**{model_type_name(s.model_type)}**", ""]
        out += [s.prose.rstrip(), ""]
        if _prose_is_stale(s, paths):
            out += [
                "_Out of date: the model has changed since this was written, and what it rests on "
                "has changed with it._",
                "",
            ]
    return out


def _opening(opening: tuple[tuple[str, str, str], ...], by_type: dict[str, list], paths: ProjectPaths,
             how_sure: str, model_type: str | None = None) -> list[str]:
    """A pack's opening: each of its sections under its heading, or the line saying it isn't written. The
    answer is followed by where the results stand against each decision threshold."""
    lead: list[str] = []
    for section_type, heading, unwritten in opening:
        lead += [f"## {heading}", ""]
        sections = by_type.get(section_type)
        lead += _written_up(sections, paths) if sections else [f"_{unwritten}_", ""]
        if section_type == "answer_to_question":
            lead += _threshold_sentences(paths, model_type)
        if how_sure and section_type == _HOW_SURE:
            lead += [how_sure, ""]
    return lead


def _who_wrote_it(written: list) -> list[str]:
    """One note for the whole interpretation: whether an AI drafted it, a person edited it, and when."""
    drafted = any(s.generation_state == "generated" for s in written)
    edited = any(s.generation_state == "edited" for s in written)
    who = {
        (True, False): " was drafted with AI and hasn't yet been edited by a person",
        (True, True): " was drafted with AI; some of it has been edited by a person",
        (False, True): " was written or edited by a person",
    }.get((drafted, edited), "")
    when = max(s.updated_at for s in written)
    return [f"_The interpretation in this report{who}. Last updated {stamp(when)}._", ""]


def render_reader_interpretation(
    paths: ProjectPaths,
    *,
    model_type: str | None = None,
    opening: tuple[tuple[str, str, str], ...] = (),
    how_sure: str = "",
) -> dict[str, list[str]]:
    """The interpretation for a parted reader pack, as lines per chunk (see ``_INTERPRETATION_CHUNK``).

    Only what has been written up is shown: a section with no prose yet (claims only, or empty) is left out,
    and a section written for several model types is one section with a paragraph per type. Instead of a
    state line under every section, one note says who wrote it and when.

    ``opening`` (a pack's ``PackConfig.opening``) makes the "interpretation" chunk those sections, in that
    order and under those headings, and keeps them out of the other chunks, so none is printed twice. One
    that hasn't been written keeps its heading, with its line saying so: nothing is written to fill it.

    ``how_sure`` is a sentence the report itself adds under the opening's confidence heading, after what
    was written there (how many links nobody has reviewed). It is said whatever has been written: with no
    interpretation yet, it stands under that heading alone.
    """
    confidence = next((heading for kind, heading, _ in opening if kind == _HOW_SURE), "")
    how_sure = how_sure if confidence else ""
    alone = {"interpretation": [f"## {confidence}", "", how_sure, ""]} if how_sure else {}
    interp_path = paths.interpretation_yaml
    if not interp_path.exists():
        return alone
    from latris.operations.interpret_registry import INTERPRET_SECTION_REGISTRY, MODEL_WIDE, get_section_spec
    from latris.schema.interpretation import InterpretationStore

    store = load_model(InterpretationStore, interp_path)
    scoped = [s for s in store.sections if model_type is None or s.model_type in (model_type, MODEL_WIDE)]
    if not scoped:
        return alone
    written = [s for s in scoped if s.prose.strip()]
    chunks: dict[str, list[str]] = {}
    if not written:
        chunks["interpretation"] = ["_The interpretation hasn't been written up yet._", "",
                                    *alone.get("interpretation", [])]
        return chunks

    order = list(INTERPRET_SECTION_REGISTRY.keys())
    lead = [t for t in ANSWER_FIRST if t in order]
    order = lead + [t for t in order if t not in lead]
    by_type: dict[str, list] = {}
    for s in written:
        by_type.setdefault(s.section_type, []).append(s)

    if opening:
        chunks["interpretation"] = _opening(opening, by_type, paths, how_sure, model_type)
    in_opening = {section_type for section_type, _, _ in opening}

    for section_type in [*order, *(t for t in by_type if t not in order)]:
        sections = by_type.get(section_type)
        if not sections or section_type in in_opening:
            continue
        try:
            title = get_section_spec(section_type).display_name
        except ValueError:
            title = section_type.replace("_", " ").title()
        out = chunks.setdefault(_INTERPRETATION_CHUNK.get(section_type, "interpretation_analysis"), [])
        out += [f"## {title}", ""]
        out += _written_up(sections, paths)

    note = _who_wrote_it(written)
    # After the answer (or a pack's whole opening) when there is one, else ahead of the first section shown.
    first = next(c for c in ("interpretation", "interpretation_analysis", "interpretation_confidence") if c in chunks)
    chunks[first] = chunks[first] + note if first == "interpretation" else note + chunks[first]
    return chunks
