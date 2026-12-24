"""What every report section reads (``ReportContext``), and the wording helpers the sections share."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from latris.exporters._format import actor_name as _actor_name
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model
from latris.schema import (
    ConfidenceSet,
    DescriptionSet,
    EvidenceLog,
    ProjectFoundation,
    Substrate,
)
from latris.schema.ids import id_timestamp


def stamp(when: datetime) -> str:
    """When something was last updated, with its time and time zone ("11 Dec 2026, 22:10 UTC"): a date
    alone, in UTC, reads as a day behind to a reader whose day has already turned."""
    utc = (when if when.tzinfo else when.replace(tzinfo=UTC)).astimezone(UTC)
    return f"{utc.day} {utc:%b %Y, %H:%M} UTC"


def md_escape(text: str) -> str:
    """Escape pipes and angle brackets so table cells don't break layout."""
    return text.replace("|", "\\|").replace("\n", " ")


# Phrases that mark a "question" as being about the prompt/tooling rather
# than the project. Matching is case-insensitive substring. Keep this
# list narrow — false positives on real domain questions are worse than
# letting a stray meta-question through.
_META_QUESTION_MARKERS = (
    "tier-0",
    "tier 0",
    "source extract",
    "source content was empty",
    "as per instructions",
    "full_text_excerpt",
    "general knowledge of the paper titles",
    "ground your rationale",
    "tier-0 content",
)


def is_meta_question(question: str) -> bool:
    """True if the question is about prompt/tooling internals, not the model."""
    lower = question.lower()
    return any(marker in lower for marker in _META_QUESTION_MARKERS)


# Edge-kind grouping for the rendered Edges section. Mirrors the comment
# at schema/substrate.py:27-34 — causal/temporal/decomposition/conditional
# carry mechanism; decision_rule/governance/definitional are policy or
# identity links and are excluded from loop / centrality analysis.
READER_PACKS = frozenset({"client", "publication"})


# Interpretation sections a reader pack opens with.
# Where a reader pack's interpretation splits: the answer above, the rest
# (after the diagram) below. Never reaches the output.
INTERPRETATION_REST = "<!-- interpretation continues -->"


# Findings before what to do about them (a board reads what was found, then the implications).
ANSWER_FIRST = ("answer_to_question", "key_findings", "implications", "confidence_assessment", "open_questions")


MECHANISM_EDGE_KINDS = frozenset({"relation", "causal", "dependency", "temporal", "decomposition", "conditional"})


POLICY_EDGE_KINDS = frozenset({"decision_rule", "governance", "definitional"})


# Evidence audit axes in words a reader understands (the raw values stay
# in the data and the JSON outputs).
_AUDIT_TEXT = {
    ("by", "human"): "attached by a person",
    ("by", "ai"): "attached by an AI",
    ("source", "title_only"): "from the source's title",
    ("source", "abstract"): "from the abstract",
    ("source", "full_text_chunk"): "from an extract of the text",
    ("source", "full_text"): "from the full text",
    ("verdict", "unverified"): "not yet checked against the source",
    ("verdict", "supports"): "checked: the source supports it",
    ("verdict", "contradicts"): "checked: the source contradicts it",
    ("verdict", "confirmed_against"): "checked: the source does argue against it",
    ("quote", "found"): "quote found in the stored text",
    ("quote", "not_found"): "quote not found in the stored text",
    ("verdict", "orthogonal"): "checked: on topic but doesn't address it",
    ("verdict", "insufficient_extract"): "checked: the extract was too short to tell",
}


def audit_text(key: str, value: str) -> str:
    return _AUDIT_TEXT.get((key, value), f"{key}={value}")


# Columns a table can do without: dropped when every cell is blank, and
# (for "Kind") when every row says the same thing — a column of "causal"
# under "Mechanisms" tells the reader nothing.
_OPTIONAL_COLUMNS = {"Kind", "Polarity", "Why", "Confidence", "Description"}


def md_table(headers: list[str], rows: list[list[str]]) -> list[str]:
    keep = [
        i
        for i, h in enumerate(headers)
        if h not in _OPTIONAL_COLUMNS
        or (any(r[i] for r in rows) and not (h == "Kind" and len({r[i] for r in rows}) == 1))
    ]
    lines = ["| " + " | ".join(headers[i] for i in keep) + " |", "|" + "|".join("---" for _ in keep) + "|"]
    lines.extend("| " + " | ".join(r[i] for i in keep) + " |" for r in rows)
    return lines


def short_citation(ref) -> str:
    """'Smith & Lee (2021), *Title*' — for headings that would otherwise be a bare key."""
    surnames = [a.split(",")[0].strip() for a in (ref.authors or []) if a.strip()]
    who = (
        surnames[0] if len(surnames) == 1
        else f"{surnames[0]} & {surnames[1]}" if len(surnames) == 2
        else f"{surnames[0]} et al." if surnames
        else ""
    )
    year = f" ({ref.year})" if ref.year else ""
    lead = f"{who}{year}, " if who else (f"{ref.year}, " if ref.year else "")
    return f"{lead}*{md_escape(ref.title)}*"


def load_attr_lookup(paths: ProjectPaths):
    descriptions = {(e.target_id, e.attribute): e for e in load_model(DescriptionSet, paths.descriptions_yaml).entries}
    confidence = {(e.target_id, e.attribute): e for e in load_model(ConfidenceSet, paths.confidence_yaml).entries}
    from latris.operations import formalisms

    pol_set = formalisms.link_values(paths, "polarity")
    polarity = {(e.target_id, e.attribute): e for e in pol_set.entries}
    return descriptions, confidence, polarity


@dataclass
class ReportContext:
    """What every report section reads: the loaded project, the options, and the lines so far."""

    out: list[str]
    include: Callable[[str], bool]
    begin: Callable[[str], None]
    all_findings: list[Any]
    analysis_runs: list[Any]
    app_link: bool
    assumptions: list[Any]
    challenges: list[Any]
    chart_markers: bool
    confidence: Any
    datasets: list[Any]
    decisions: list[Any]
    descriptions: dict[Any, Any]
    elicit_sessions: list[Any]
    evidence: EvidenceLog
    exclusions: list[Any]
    foundation: ProjectFoundation
    labels: dict[str, str]
    milestones: list[Any]
    model_type: str | None
    narrative: Any
    pack: str | None
    paths: ProjectPaths
    polarity: Any
    predictions: list[Any]
    questions: list[Any]
    references: list[Any]
    report_url: str | None
    sessions: list[Any]
    show_ids: bool
    signoffs: list[Any]
    # The one ladder (``operations/maturity.py``): which rung each thing is on, read from the sign-offs.
    ladder: Any
    substrate: Substrate
    # Everything an entry can be about, by ID: what to call it (``operations/targets.names``).
    target_names: dict[str, str]
    # A pack for people outside the modelling work: no internal IDs, bylines or tracking notes.
    reader: bool = False
    # The pack groups its sections into parts (``PackConfig.parts``).
    parted: bool = False
    # The pack keeps the modeller's material for its last part (``PackConfig.modeller_detail_last``).
    detail_last: bool = False
    # How the Results section words each result (``PackConfig.results_form``).
    results_form: str = "technical"


def recorded_about(rep: ReportContext, things: list[Any], kind: str, heading: str) -> None:
    """Each thing's provenance block, beside the things: how it stands, the reason for it and what has
    been said about it, in the order and words ``latris provenance`` uses. A thing nothing has been said
    about is left out, and nothing is said of what is missing. A pack for a reader leaves out the
    entries that have been closed."""
    from latris.operations import provenance_view as pv

    shown = []
    for block in pv.blocks(things, kind, root=rep.paths.root):
        rows = pv.block_rows(block, for_reader=rep.reader)
        if any(label != "Produced by" for label, _ in rows):
            shown.append((block, rows))
    if not shown:
        return
    rep.out += [f"### {heading}", ""]
    for block, rows in shown:
        standing = pv.block_standing(block, for_reader=rep.reader)
        rep.out += [f"**{md_escape(block.name)}**" + (f" ({standing})" if standing else ""), ""]
        label = ""
        for head, text in rows:
            label = head or label
            rep.out.append(f"- {label}: {md_escape(text)}")
        rep.out.append("")


def entry_author(entry: Any) -> str:
    """Who an entry is by, as a reader should hear it: the person, or the AI that proposed it for them."""
    person = _actor_name(entry.author)
    if entry.origin == "ai-proposed":
        return f"proposed by {entry.agent or 'AI'}, for {person}"
    if entry.origin == "computed":
        return "raised by Latris"
    return person


def entry_byline(rep: ReportContext, entry: Any) -> str:
    """Who recorded an entry and when, and how it was closed if it was — tracking a reader pack leaves out."""
    if rep.reader:
        return ""
    by = raised_by(entry, "by")
    closed = ""
    if entry.closed is not None:
        why = f": {entry.closed.rationale}" if entry.closed.rationale else ""
        closed = (f" _({entry.closed.outcome} by {_actor_name(entry.closed.author)}, "
                  f"{entry.closed.at.date().isoformat()}{why})_")
    return f"  _{by}, {id_timestamp(entry.id).date().isoformat()}_{closed}"


def still_standing(rep: ReportContext, entries: list[Any]) -> list[Any]:
    """The entries a pack lists: all of them for the record, only those still standing for a reader."""
    return [e for e in entries if e.closed is None] if rep.reader else list(entries)


def names_of_targets(paths: ProjectPaths, labels: dict[str, str]) -> dict[str, str]:
    from latris.operations.targets import names

    return {**names(paths), **labels}


def about_target(rep: ReportContext, target_id: str | None) -> str:
    """Which part of the model an entry is about (nothing, when it is about the model as a whole)."""
    if not target_id:
        return ""
    from latris.operations.targets import name_of

    return f" (about _{md_escape(name_of(target_id, known=rep.target_names))}_)"


def raised_by(entry: Any, verb: str = "raised by") -> str:
    """"raised by R. Haddad", or the entry's own account of itself when an AI proposed it or Latris raised it."""
    by = entry_author(entry)
    return by if by.startswith(("proposed by", "raised by")) else f"{verb} {by}"


def app_url(paths: ProjectPaths, model_type: str | None) -> str | None:
    """A ``latris link`` for this model as it is now, so the report never points at a stale copy."""
    from latris.operations.share_link import make_link

    try:
        return make_link(model_type=model_type, root=paths.root).url
    except (ValueError, OSError):  # e.g. too large to carry in a link
        return None


_HEADING = re.compile(r"^(#{1,5}) ")


def demote(lines: list[str]) -> list[str]:
    """Every Markdown heading one level down (``##`` → ``###``), leaving fenced blocks alone."""
    out, fenced = [], False
    for line in lines:
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced and _HEADING.match(line):
            line = "#" + line
        out.append(line)
    return out


def links_in_words(lines: list[str], links: list[tuple[str, str]], factors: tuple[str, ...] = ()) -> list[str]:
    """A link named the way a command takes it ("From -> To", as a person or an AI typed it into a
    decision, or as a result lists it) put in words: "the link from From to To". Only the model's own links
    are reworded, by their factors' names; any other arrow in someone's prose is theirs. So a name that is
    only the end of a longer word ("XFrom -> To"), or of a longer factor's name (``factors``: every factor
    of the model; "Long From -> To" where "Long From" is one and has no link to To), is left as typed.
    Fenced blocks (a diagram's source, a chart's marker) are left alone."""
    named = sorted({(a, b) for a, b in links if a and b}, key=lambda ab: -len(ab[0]) - len(ab[1]))
    if not named:
        return lines
    words = {f"{a} -> {b}": (a, b) for a, b in named}
    # Not inside a longer word: a letter or digit straight before or after means another name.
    raw = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(label) for label in words) + r")(?!\w)")

    def said(match: re.Match[str]) -> str:
        a, b = words[match.group(0)]
        upto, onward = match.string[: match.start() + len(a)], match.string[match.end() - len(b):]
        if any(len(f) > len(a) and upto.endswith(f) for f in factors) or any(
                len(f) > len(b) and onward.startswith(f) for f in factors):
            return match.group(0)  # an arrow between other factors, which is not a link of the model
        before = match.string[: match.start()].rstrip("*_ ")
        # A capital where the label opens a line, a list item, a table cell or a sentence.
        opens = before.lstrip() in ("", "-") or before.endswith((".", "|", "“"))
        return f"{'T' if opens else 't'}he link from {a} to {b}"

    out, fenced = [], False
    for line in lines:
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced and " -> " in line:
            line = raw.sub(said, line)
        out.append(line)
    return out


def used_model_types(paths: ProjectPaths) -> list[str]:
    """Formalisms this project genuinely uses, in model-type-registry order.

    Same test as the methods section (`foundations._uses_formalism`): selected in
    project.yaml, present in the mapping registry, or holding stored
    view-attribute content.
    """
    from latris.operations.foundations import _uses_formalism
    from latris.schema.model_types import list_model_types

    return [s.id for s in list_model_types() if _uses_formalism(paths, s.id)]


def model_type_name(model_type: str) -> str:
    from latris.operations.interpret_registry import MODEL_WIDE
    from latris.schema.model_types import get_model_type

    if model_type == MODEL_WIDE:
        return "The whole model"
    try:
        return get_model_type(model_type).display_name
    except (KeyError, ValueError):
        return model_type
