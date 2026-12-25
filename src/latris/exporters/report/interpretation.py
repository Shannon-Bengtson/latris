"""The written interpretation in a report: its sections, whether each is out of date, and the reader's form."""

from __future__ import annotations

from latris.exporters.report.context import md_escape, model_type_name, stamp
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


def _threshold_sentences(paths: ProjectPaths, model_type: str | None) -> list[str]:
    """Where the current results stand against each decision threshold, one sentence each, for a reader's
    answer (``operations/threshold_results.sentences``); nothing when there is none."""
    from latris.operations.analysis_results import base_kind, report_results
    from latris.operations.threshold_base import unanswered
    from latris.operations.threshold_results import sentences, thresholds

    try:
        if not thresholds(paths):
            return []
        current = [r for r in report_results(model_types=[model_type] if model_type else None, root=paths.root)
                   if not r.stale and r.payload]
        said = sentences(paths, [(r.payload, unanswered(
            paths, r.run.result_kind == base_kind(r.run.target_view or ""), r.run.target_view or "", r.payload))
            for r in current])
    except Exception:  # noqa: BLE001 — a report never fails over a statement against a threshold
        return []
    return [" ".join(md_escape(line) for line in said), ""] if said else []


def _scoped(paths: ProjectPaths, model_type: str | None, only: frozenset[str] | None) -> list:
    """The interpretation's stored sections a report of ``model_type`` writes (all, or those in ``only``);
    none when nothing is stored."""
    if not paths.interpretation_yaml.exists():
        return []
    from latris.operations.interpret_registry import MODEL_WIDE
    from latris.schema.interpretation import InterpretationStore

    store = load_model(InterpretationStore, paths.interpretation_yaml)
    return [s for s in store.sections if (model_type is None or s.model_type in (model_type, MODEL_WIDE))
            and (only is None or s.section_type in only)]


def _title(section_type: str) -> str:
    from latris.operations.interpret_registry import get_section_spec

    try:
        return get_section_spec(section_type).display_name
    except ValueError:
        return section_type.replace("_", " ").title()


def _technical_body(s, paths: ProjectPaths) -> list[str]:
    """One stored section as a modeller checks it: its prose, whether it is out of date, the claims it
    rests on, and its state."""
    out: list[str] = []
    stale = _prose_is_stale(s, paths)
    if s.prose:
        # Prose is already Markdown — render verbatim, indented paragraphs preserved.
        out += [s.prose.rstrip(), ""]
        if stale:
            out += ["_Out of date: the model has changed since this was written, and what it rests on "
                    "has changed with it._", ""]
    elif s.claims:
        out += ["_AI prose not generated yet — claims only:_", ""]
    else:
        out += ["_Not yet populated._", ""]
    if s.claims:
        out += ["**Claims (from analysis):**", ""]
        # "  - item" claims list the items of the claim before them; nest them under it, not under an
        # empty bullet.
        out += [f"  - {md_escape(c[4:])}" if c.startswith("  - ") else f"- {md_escape(c)}" for c in s.claims]
        out.append("")
    state_marker = {
        "empty": "empty",
        "claims_only": "claims only",
        "generated": "AI-generated",
        "edited": "human-edited",
    }.get(s.generation_state, s.generation_state)
    if stale:
        state_marker += ", out of date"
    return [*out, f"_State: {state_marker} · last updated {stamp(s.updated_at)}_", ""]


def _technical_sections(paths: ProjectPaths, model_type: str | None, only: frozenset[str] | None = None):
    """Each stored section as (section type, heading text, body), in the registry's order (Structural
    Summary → Key Findings → ... → Open Questions) so the report flows logically."""
    from latris.exporters.report.structure import interpretation_sections
    from latris.operations.interpret_registry import MODEL_WIDE

    scoped = _scoped(paths, model_type, only)
    by_type: dict[str, list] = {}
    for s in scoped:
        by_type.setdefault(s.section_type, []).append(s)
    for section_type in interpretation_sections():
        for s in by_type.get(section_type, []):
            # Disambiguate by model only in the aggregate (unscoped) report.
            multi = len(by_type[section_type]) > 1 or len(scoped) > 10
            suffix = f" ({s.model_type.upper()})" if model_type is None and multi and s.model_type != MODEL_WIDE else ""
            yield section_type, f"{_title(section_type)}{suffix}", _technical_body(s, paths)


def render_interpretation(paths: ProjectPaths, *, model_type: str | None = None) -> list[str]:
    """Render the Interpret-phase sections (Answer, Confidence, Limitations,
    etc) into Markdown lines, as one section of a report with no major sections. Empty list if
    interpretation.yaml is missing or has no sections — keeps the report quiet for projects that haven't
    reached the Interpret phase yet. When ``model_type`` is given, only that
    formalism's sections are rendered (and the model suffix is dropped)."""
    out: list[str] = []
    for _, heading, body in _technical_sections(paths, model_type):
        out += [f"### {heading}", "", *body]
    return ["## Interpretation", "", *out] if out else []


def render_interpretation_chunks(
    paths: ProjectPaths, *, model_type: str | None = None, only: frozenset[str] | None = None
) -> dict[str, list[str]]:
    """The same sections, as a modeller checks them, as lines per chunk: each where the report's structure
    places it (``structure.INTERPRETATION_CHUNK``), under its own heading."""
    from latris.exporters.report.structure import INTERPRETATION_CHUNK, UNPLACED_INTERPRETATION

    chunks: dict[str, list[str]] = {}
    for section_type, heading, body in _technical_sections(paths, model_type, only):
        chunk = INTERPRETATION_CHUNK.get(section_type, UNPLACED_INTERPRETATION)
        chunks.setdefault(chunk, []).extend([f"## {heading}", "", *body])
    return chunks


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
    only: frozenset[str] | None = None,
) -> dict[str, list[str]]:
    """The interpretation for a reader's pack, as lines per chunk (``structure.INTERPRETATION_CHUNK``).

    Only what has been written up is shown: a section with no prose yet (claims only, or empty) is left out,
    and a section written for several model types is one section with a paragraph per type. Instead of a
    state line under every section, one note says who wrote it and when.

    ``opening`` (a pack's ``PackConfig.opening``) makes the "interpretation" chunk those sections, in that
    order and under those headings, and keeps them out of the other chunks, so none is printed twice. One
    that hasn't been written keeps its heading, with its line saying so: nothing is written to fill it.

    ``how_sure`` is a sentence the report itself adds under the opening's confidence heading, after what
    was written there (how many links nobody has reviewed). It is said whatever has been written: with no
    interpretation yet, it stands under that heading alone.

    ``only`` keeps those sections and leaves the others out altogether, an opening's heading included.
    """
    from latris.exporters.report.structure import (
        INTERPRETATION_CHUNK,
        UNPLACED_INTERPRETATION,
        interpretation_sections,
    )

    opening = tuple(o for o in opening if only is None or o[0] in only)
    confidence = next((heading for kind, heading, _ in opening if kind == _HOW_SURE), "")
    how_sure = how_sure if confidence else ""
    alone = {"interpretation": [f"## {confidence}", "", how_sure, ""]} if how_sure else {}
    scoped = _scoped(paths, model_type, only)
    if not scoped:
        return alone
    written = [s for s in scoped if s.prose.strip()]
    chunks: dict[str, list[str]] = {}
    if not written:
        chunks["interpretation"] = ["_The interpretation hasn't been written up yet._", "",
                                    *alone.get("interpretation", [])]
        return chunks

    order = interpretation_sections(answer_first=True)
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
        out = chunks.setdefault(INTERPRETATION_CHUNK.get(section_type, UNPLACED_INTERPRETATION), [])
        out += [f"## {_title(section_type)}", ""]
        out += _written_up(sections, paths)

    note = _who_wrote_it(written)
    # After the answer (or a pack's whole opening) when there is one, else ahead of the first section shown.
    first = next(c for c in ("interpretation", "interpretation_analysis", "interpretation_confidence") if c in chunks)
    chunks[first] = chunks[first] + note if first == "interpretation" else note + chunks[first]
    return chunks
