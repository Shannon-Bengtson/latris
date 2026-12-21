"""What's left before the model is ready to share: the items of the gate into Communicate.

Everything here is already in the project — this only gathers it: links
nobody has sourced, citations nobody has checked against their source,
cited sources with nothing on file showing they were read, checks resting
on a quote that isn't in the source's stored text, the source flags of
``operations/evidence_flags.py`` (a high confidence on news or web sources
alone, a cited source with no year or author, a quote too short to carry a
claim), findings no person has
checked, report sections without prose or with prose the model
has outgrown, descriptions that contradict their link's polarity, and
broken references between files (``checks/integrity``). Each item says how
to fix it. Contested links aren't on the list: showing both sides is the
point, not a gap.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING

from latris.operations.gates.item import GateItem
from latris.repo.yaml_io import load_model

if TYPE_CHECKING:
    from latris.operations.analysis_results import ReportResult
    from latris.repo.layout import ProjectPaths
    from latris.schema import EvidenceLog, Substrate
    from latris.schema.interpretation import InterpretSection


def _item(kind: str, count: int, message: str, **kw) -> GateItem:  # noqa: ANN003
    return GateItem(kind, message, count=count, **kw)


@dataclass
class _Project:
    """What the checks read. Loaded once; the slower reads wait until a check asks for them."""

    paths: ProjectPaths
    types: list[str]  # the model types being checked
    substrate: Substrate
    evidence: EvidenceLog

    @property
    def several(self) -> bool:
        return len(self.types) > 1

    @cached_property
    def element_ids(self) -> set[str]:
        return {e.id for e in self.substrate.entities} | {e.id for e in self.substrate.edges}

    @cached_property
    def sections(self) -> list[InterpretSection]:
        """The report sections of the types checked, and the model-wide ones."""
        from latris.operations.interpret import load_interpretation
        from latris.operations.interpret_registry import MODEL_WIDE

        wanted = (*self.types, MODEL_WIDE)
        return [s for s in load_interpretation(root=self.paths.root).sections if s.model_type in wanted]

    @cached_property
    def results(self) -> list[ReportResult]:
        """The recorded results the report shows."""
        from latris.operations.analysis_results import report_results

        return report_results(model_types=self.types, root=self.paths.root)


def items(paths: ProjectPaths, types: list[str]) -> list[GateItem]:
    """What's left before a board sees the model, for these model types (none: the project is a model map
    and nothing more, and the list says so rather than reading it as a causal loop diagram)."""
    from latris.schema import EvidenceLog, Substrate

    project = _Project(
        paths=paths,
        types=list(types),
        substrate=load_model(Substrate, paths.conceptual_yaml),
        evidence=load_model(EvidenceLog, paths.evidence_yaml) if paths.evidence_yaml.exists() else EvidenceLog(),
    )
    return [item for check in _CHECKS for item in check(project)]


# The checks. Each takes the project and returns the items it found (usually none or one); the report
# lists them in the order of ``_CHECKS``, at the foot of this section.


def _link_claim(project: _Project) -> str:
    """The claim a link's source is cited for: its polarity where a selected type's links carry one, else its
    description."""
    from latris.operations import formalisms

    signed = any((f := formalisms.get(t)) and f.polarity_labels for t in project.types)
    return "polarity" if signed else "description"


def _unsourced_links(project: _Project) -> list[GateItem]:
    from latris.operations.interpret import coverage_ids, element_names, for_ids

    covered, noun = coverage_ids(project.substrate, project.paths)
    unsourced = sorted(covered - for_ids(project.evidence))
    if not unsourced:
        return []
    return [_item(
        "unsourced_links", len(unsourced),
        f"{len(unsourced)} of {len(covered)} {noun} {'has' if len(unsourced) == 1 else 'have'} no source",
        fix="cite a source for each, mark one true by definition, or record it as an assumption",
        command=f"`latris evidence add <link> {_link_claim(project)} <key>`; "
        "`latris attr set <link> confidence by-definition`",
        area="links",
        examples=element_names(project.substrate, unsourced)[:5],
        target_ids=unsourced,
    )]


def _unchecked_citations(project: _Project) -> list[GateItem]:
    from latris.operations.interpret import element_names

    cited = project.evidence.citations
    unchecked = [e for e in cited if e.support_verdict == "unverified"]
    if not unchecked:
        return []
    names = dict(zip(
        [e.target_id for e in unchecked if e.target_id],
        element_names(project.substrate, [e.target_id for e in unchecked if e.target_id]),
        strict=True,
    ))
    return [_item(
        "unchecked_citations", len(unchecked),
        f"{len(unchecked)} of {len(cited)} citations {'hasn' if len(unchecked) == 1 else 'haven'}'t been "
        "checked against their source",
        fix="read each source and say whether it supports the link, argues against it, or is off topic",
        command="`latris evidence check <link> polarity <key> supports|against|off-topic --rationale \"...\"`",
        area="links",  # checked where it's cited: on the link's citations
        examples=[f"{e.bibkey} on {names.get(e.target_id, 'the model')}" for e in unchecked[:5]],
        target_ids=_unique(e.target_id for e in unchecked if e.target_id),
        bibkeys=_unique(e.bibkey for e in unchecked),
    )]


def _unread_sources(project: _Project) -> list[GateItem]:
    from latris.operations._quotes import has_stored_text
    from latris.operations.references import load_library

    cited = project.evidence.citations
    refs = {r.bibkey: r for r in load_library(project.paths)[0].entries}
    unread = sorted(
        k for k in {e.bibkey for e in cited} if k in refs and not has_stored_text(refs[k], project.paths)
    )
    if not unread:
        return []
    return [_item(
        "unread_sources", len(unread),
        f"{len(unread)} cited source{'s have' if len(unread) != 1 else ' has'} nothing on file showing "
        "it was read, or that its DOI or URL leads to it",
        fix="save the passage you read, or fetch the source; correct a wrong DOI or URL, or drop a source "
        "you can't use",
        command="`latris ref snapshot <key> --url <where> --kind abstract --extract \"...\"`; "
        "`latris ref fetch <key>`; `latris ref edit`; `latris ref remove`",
        area="sources",
        examples=[_cite_name(refs[k]) for k in unread[:5]],
        target_ids=_unique(e.target_id for e in cited if e.bibkey in unread and e.target_id),
        bibkeys=unread,
    )]


def _unfound_quotes(project: _Project) -> list[GateItem]:
    unfound = [e for e in project.evidence.citations if e.quote and e.quote_verified is not True]
    if not unfound:
        return []
    return [_item(
        "unfound_quotes", len(unfound),
        f"{len(unfound)} check{'s rest' if len(unfound) != 1 else ' rests'} on a quote that isn't in the "
        "source's stored text (the report says so)",
        fix="save the passage you read, then check again with the quote copied from it; or set the check "
        "back to unchecked",
        command="`latris ref snapshot`; `latris evidence check <link> polarity <key> unchecked -r \"...\"`",
        area="sources",
        examples=[f"{e.bibkey}: \"{e.quote[:60]}\"" for e in unfound[:5]],
        target_ids=_unique(e.target_id for e in unfound if e.target_id),
        bibkeys=_unique(e.bibkey for e in unfound),
    )]


def _high_confidence_on_web(project: _Project) -> list[GateItem]:
    from latris.operations.evidence_flags import high_confidence_on_web
    from latris.operations.interpret import element_names
    from latris.operations.references import load_library
    from latris.repo.yaml_io import load_model_or_default
    from latris.schema import ConfidenceSet

    confidence = {e.target_id: e.value for e in load_model_or_default(ConfidenceSet, project.paths.confidence_yaml)
                  .entries if e.attribute == "confidence"}
    refs = {r.bibkey: r for r in load_library(project.paths)[0].entries}
    flagged = high_confidence_on_web(project.evidence.citations, confidence, refs,
                                     {e.id for e in project.substrate.edges})
    if not flagged:
        return []
    links = list(flagged)
    names = dict(zip(links, element_names(project.substrate, links), strict=True))
    n = len(flagged)
    return [_item(
        "high_confidence_on_web", n,
        f"{n} link{'s are' if n != 1 else ' is'} marked high confidence on news or web sources alone",
        fix="look for a study or report that backs each, or lower its confidence; a news quote is one "
        "person's view",
        command="`latris evidence add <link> polarity <key>`; `latris attr set <link> confidence medium`",
        area="links",
        examples=[f"{names[link]}: {', '.join(keys)}" for link, keys in list(flagged.items())[:5]],
        target_ids=links,
        bibkeys=_unique(k for keys in flagged.values() for k in keys),
    )]


def _undated_or_anonymous_sources(project: _Project) -> list[GateItem]:
    from latris.operations.evidence_flags import missing
    from latris.operations.references import load_library

    cited = {e.bibkey for e in project.evidence.citations}
    lacking = {r.bibkey: gap for r in load_library(project.paths)[0].entries
               if r.bibkey in cited and (gap := missing(r))}
    if not lacking:
        return []
    keys = sorted(lacking)
    n = len(keys)
    return [_item(
        "sources_without_year_or_author", n,
        f"{n} cited source{'s have' if n != 1 else ' has'} no year or no author recorded, so a reader can't "
        "tell how old it is or whose it is",
        fix="record each one's year and author from the source itself",
        command="`latris ref edit <key> --year <year> --author \"Surname, Given\"`",
        area="sources",
        examples=[f"{k} (no {' or '.join(lacking[k])})" for k in keys[:5]],
        target_ids=_unique(e.target_id for e in project.evidence.citations if e.bibkey in lacking and e.target_id),
        bibkeys=keys,
    )]


def _short_quotes(project: _Project) -> list[GateItem]:
    from latris.operations.evidence_flags import MIN_QUOTE_WORDS, short_quote
    from latris.operations.interpret import element_names

    short = [e for e in project.evidence.citations if short_quote(e)]
    if not short:
        return []
    ids = [e.target_id for e in short if e.target_id]
    names = dict(zip(ids, element_names(project.substrate, ids), strict=True))
    n = len(short)
    return [_item(
        "short_quotes", n,
        f"{n} check{'s rest' if n != 1 else ' rests'} on a quote of fewer than {MIN_QUOTE_WORDS} words, "
        "which may be a fragment that doesn't carry the claim",
        fix="check again with the sentence that says it, copied whole, keeping the reading the check "
        "already records (supports, against or off-topic)",
        command="`latris evidence check <link> polarity <key> supports|against|off-topic --quote \"...\" "
        "-r \"...\"`",
        area="sources",
        examples=[f"{e.bibkey} on {names.get(e.target_id or '', 'the model')}: \"{e.quote}\"" for e in short[:5]],
        target_ids=_unique(ids),
        bibkeys=_unique(e.bibkey for e in short),
    )]


def _unapproved_findings(project: _Project) -> list[GateItem]:
    from latris.operations.findings import list_findings
    from latris.operations.maturity import Ladder

    types, several = project.types, project.several
    ladder = Ladder(project.paths)
    waiting = [
        f for f in list_findings(model_type=None if several or not types else types[0], root=project.paths.root)
        if not ladder.accepted(f) and f.model_type in types
    ]
    if not waiting:
        return []
    return [_item(
        "unapproved_findings", len(waiting),
        f"{len(waiting)} finding{'s' if len(waiting) != 1 else ''} waiting for a person to check "
        "(the client report leaves them out)",
        fix="a person reads each and marks it checked (or signs it off), or drops it",
        command="`latris mature review <finding-id>`",
        area="findings",
        examples=[f"{f.statement} ({f.model_type})" if several else f.statement for f in waiting[:5]],
        target_ids=_unique(t for f in waiting for t in f.target_ids if t in project.element_ids),
    )]


def _findings_about_removed(project: _Project) -> list[GateItem]:
    from latris.operations.findings import list_findings

    orphaned = [f for f in list_findings(model_type=None, root=project.paths.root)
                if f.model_type in project.types
                and any(t not in project.element_ids for t in f.target_ids)]
    if not orphaned:
        return []
    return [_item(
        "findings_about_removed", len(orphaned),
        f"{len(orphaned)} finding{'s are' if len(orphaned) != 1 else ' is'} about a factor or link that has "
        "since been removed, so the report may describe something no longer in the model",
        fix="rewrite each as a new finding about what's there now, or drop it",
        command="`latris finding add`",
        area="findings",
        examples=[f.statement for f in orphaned[:5]],
    )]


def _section_name(section: InterpretSection) -> str:
    from latris.operations.interpret_registry import INTERPRET_SECTION_REGISTRY

    if section.section_type in INTERPRET_SECTION_REGISTRY:
        return INTERPRET_SECTION_REGISTRY[section.section_type].display_name
    return section.section_type


def _missing_prose(project: _Project) -> list[GateItem]:
    from latris.operations.interpret_registry import MODEL_WIDE

    sections = project.sections
    if not sections:
        return [_item(
            "missing_prose", 1, "the interpretation (the answer, implications, confidence) hasn't been started",
            fix="start the interpretation and write each section",
            command="`latris interpret initialise`, then `latris interpret show <section>` and "
            "`latris interpret set-prose <section> \"...\" --by ai`",
            area="interpretation",
        )]
    empty = [s for s in sections if not s.prose.strip()]
    if not empty:
        return []
    names = [_section_name(s) for s in empty]
    return [_item(
        "missing_prose", len(empty),
        f"{len(empty)} of {len(sections)} report sections have no prose (readers see raw claims)",
        fix="write each one from its claims",
        command="`latris interpret show <section>`, then "
        "`latris interpret set-prose <section> \"...\" --by ai`",
        area="interpretation",
        examples=[f"{n} ({s.model_type})" if project.several and s.model_type != MODEL_WIDE else n
                  for n, s in zip(names, empty, strict=True)][:5],
    )]


def _stale_prose(project: _Project) -> list[GateItem]:
    from latris.operations.interpret import extract_claims

    root = project.paths.root
    stale = [s for s in project.sections if s.is_stale(extract_claims(s.section_type, s.model_type, root=root))]
    if not stale:
        return []
    return [_item(
        "stale_prose", len(stale),
        f"{len(stale)} report section{'s were' if len(stale) != 1 else ' was'} written before the model "
        f"last changed, and the claims behind {'them' if len(stale) != 1 else 'it'} have changed",
        fix="refresh the claims, then rewrite each section from them",
        command="`latris interpret refresh-claims`, then `latris interpret show <section>` and rewrite it "
        "with `latris interpret set-prose`",
        area="interpretation",
        examples=[_section_name(s) for s in stale[:5]],
    )]


def _contradictions(project: _Project) -> list[GateItem]:
    from latris.operations.analysis import run_coherence_check
    from latris.operations.interpret import element_names

    likely = [c for c in run_coherence_check(root=project.paths.root) if c.severity == "likely"]
    if not likely:
        return []
    return [_item(
        "contradictions", len(likely),
        f"{len(likely)} link{'s' if len(likely) != 1 else ''} whose polarity contradicts its description "
        "or an equation",
        fix="fix the polarity of each, or the description or equation it contradicts",
        command="`latris check coherence` lists them",
        area="links",
        examples=element_names(project.substrate, [c.target_id for c in likely])[:5],
        target_ids=_unique(c.target_id for c in likely if c.target_id),
    )]


def _stale_results(project: _Project) -> list[GateItem]:
    out_of_date = [r for r in project.results if r.stale]
    if not out_of_date:
        return []
    return [_item(
        "stale_results", len(out_of_date),
        f"{len(out_of_date)} result{'s' if len(out_of_date) != 1 else ''} in the report "
        f"{'were' if len(out_of_date) != 1 else 'was'} computed before the model last changed",
        fix="run each analysis again, or leave it out of the report",
        command="re-run it (e.g. `latris sd simulate`, `latris analyse uncertainty`), or `latris results hide <run>`",
        area="results",
        examples=[r.run.output_summary[:120] for r in out_of_date[:5]],
    )]


def _exploratory_results(project: _Project) -> list[GateItem]:
    from latris.operations.sd_scenarios import WHAT_IF

    exploratory = [
        r for r in project.results if r.run.result_kind == "sd-simulation" and f'"{WHAT_IF}' in r.run.analysis_key
    ]
    if not exploratory:
        return []
    return [_item(
        "exploratory_results", len(exploratory),
        f"{len(exploratory)} simulation{'s' if len(exploratory) != 1 else ''} in the report "
        f"{'include' if len(exploratory) != 1 else 'includes'} an unsaved what-if",
        fix="save the values as a scenario and run it again, or leave the run out of the report",
        command="`latris sd set-scenario`, then re-run; or `latris results hide <run>`",
        area="results",
        examples=[r.run.output_summary[:120] for r in exploratory[:5]],
    )]


def _incomplete_models(project: _Project) -> list[GateItem]:
    """One item for each model type that doesn't pass its own check."""
    from latris.operations import formalisms
    from latris.schema import Substrate
    from latris.schema.model_types import get_model_type

    items: list[GateItem] = []
    for mt in project.types:
        plugin = formalisms.get(mt)
        if not (plugin and plugin.spec_field and plugin.structure_problems):
            continue  # the causal types' structure is the gate into Analyse's
        problems = plugin.structure_problems(project.paths.root)
        if not problems:
            continue
        labels = formalisms.problem_labels(load_model(Substrate, project.paths.conceptual_yaml))
        how = f"`latris check structure --type {mt}` lists each gap and how to fix it"
        items.append(_item(
            "model_incomplete", len(problems),
            f"the {get_model_type(mt).display_name} model doesn't pass its check ({len(problems)} gap"
            f"{'s' if len(problems) != 1 else ''})",
            fix="fill each gap its check lists",
            command=how,
            area="model",
            examples=[f"{labels[p.target_id]}: {p.message}" if p.target_id in labels else p.message
                      for p in problems[:5]],
            target_ids=_unique(p.target_id for p in problems if p.target_id in labels),
            model_type=mt,
        ))
    return items


def _no_model_type(project: _Project) -> list[GateItem]:
    if project.types:
        return []
    return [_item(
        "no_model_type", 1,
        "no model type chosen: so far this is a model map (factors and links), with nothing said about how to "
        "read it",
        fix="choose the model type the question needs, and say why",
        command="`latris project select-models <type> ...` (`latris capabilities` lists them), then "
        "`latris project choose <type> --rationale \"...\"`",
        area="approach",
    )]


def _missing_rationale(project: _Project) -> list[GateItem]:
    from latris.operations.project import current_model_choices
    from latris.schema.model_types import get_model_type

    choices = current_model_choices(root=project.paths.root)
    unexplained = [m for m in project.types if not (choices.get(m) and choices[m].rationale.strip())]
    if not unexplained:
        return []
    return [_item(
        "missing_rationale", len(unexplained),
        f"no reason recorded for choosing {len(unexplained)} model type{'s' if len(unexplained) != 1 else ''} "
        "(the report's Modelling Approach section)",
        fix="say why each model type suits the question",
        command="`latris project choose <type> --rationale \"...\"`",
        area="approach",
        examples=[get_model_type(m).display_name for m in unexplained[:5]],
    )]


def _broken_references(project: _Project) -> list[GateItem]:
    from latris.operations.checks.integrity import check_integrity

    broken = check_integrity(root=project.paths.root).errors
    if not broken:
        return []
    return [_item(
        "integrity", len(broken),
        f"{len(broken)} broken reference{'s' if len(broken) != 1 else ''} in the project files "
        "(something points at a node, link, source or dataset that isn't there)",
        fix="remove the rows left behind by deleted factors and links, and correct the rest",
        command="`latris check integrity` lists each one; `latris check fix` removes rows "
        "left behind by deleted nodes and links",
        area="files",
        examples=[f"{p.where}: {p.message}" for p in broken[:5]],
    )]


_CHECKS: tuple[Callable[[_Project], list[GateItem]], ...] = (
    _unsourced_links,
    _unchecked_citations,
    _unread_sources,
    _unfound_quotes,
    _short_quotes,
    _high_confidence_on_web,
    _undated_or_anonymous_sources,
    _unapproved_findings,
    _findings_about_removed,
    _missing_prose,
    _stale_prose,
    _contradictions,
    _stale_results,
    _exploratory_results,
    _incomplete_models,
    _no_model_type,
    _missing_rationale,
    _broken_references,
)


def _unique(ids) -> list[str]:
    return list(dict.fromkeys(ids))


def _cite_name(ref) -> str:
    first = (ref.authors or [""])[0].split(",")[0].strip()
    return f"{ref.bibkey} ({first} {ref.year or ''})".replace(" )", ")").replace("( ", "(") if first else ref.bibkey
