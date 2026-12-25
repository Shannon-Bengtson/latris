"""Interpret operations — claim extraction, prose management, persistence.

Template-based claim extraction from findings/analysis results, plus
CRUD for interpretation sections (editable AI prose with version history).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from latris.operations import formalisms, reader
from latris.operations.commit import auto_commit
from latris.operations.interpret_registry import (
    INTERPRET_SECTION_REGISTRY,
    MODEL_WIDE,
    MODEL_WIDE_SECTIONS,
    get_section_spec,
    get_sections_for_model_types,
)
from latris.operations.maturity import Ladder
from latris.repo import git
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, load_model, load_model_or_default
from latris.schema.common import HumanActor, now_utc
from latris.schema.events import Surface
from latris.schema.findings import Finding, FindingCategory
from latris.schema.ids import new_id
from latris.schema.interpretation import (
    InterpretationStore,
    InterpretSection,
    InterpretSectionId,
    InterpretTextVersion,
)
from latris.schema.project import ProjectFoundation

# ── Loading / saving ────────────────────────────────────────────────────


def load_interpretation(*, root: Path | None = None) -> InterpretationStore:
    """Load the interpretation store from YAML (empty if file absent)."""
    paths = require_project(root)
    if paths.interpretation_yaml.exists():
        return load_model(InterpretationStore, paths.interpretation_yaml)
    return InterpretationStore()


def save_interpretation(
    store: InterpretationStore,
    *,
    subject: str = "Update interpretation",
    root: Path | None = None,
) -> str:
    """Persist the interpretation store and commit."""
    paths = require_project(root)
    dump_model(store, paths.interpretation_yaml)
    sha = auto_commit(
        paths.root,
        subject=subject,
        paths=[paths.interpretation_yaml],
    )
    return sha


# ── Initialisation ──────────────────────────────────────────────────────


def initialise_sections(
    *, root: Path | None = None
) -> tuple[InterpretationStore, str, list[tuple[str, str]]]:
    """Create interpretation sections for selected model types that pass
    structural readiness.

    Returns ``(store, commit_sha, skipped)`` where ``skipped`` is a list
    of ``(model_type_id, reason)`` pairs for selected model types that
    failed structural readiness (e.g. cycle in DAG, no loops in CLD).

    Selected-but-structurally-failed model types are skipped here rather
    than rendered with stale claims later. Attribute-completeness gaps
    (e.g. some edges missing polarity) do *not* skip section creation —
    those are handled at claim/prose level.

    Idempotent — existing sections are preserved; only missing ones are
    added.
    """
    from latris.operations.checks.structure import structure

    paths = require_project(root)
    foundation = load_model(ProjectFoundation, paths.project_yaml)
    selected = foundation.selected_model_types

    # Filter to structurally-viable model types. The structure check's score
    # collapses any structural-validator failure to 0 (operations/checks/
    # structure.py), so score>0 ↔ structural_ok. Planned types
    # also score 0 — they get skipped here too with their planned
    # status surfaced as the skip reason.
    viable: list[str] = []
    skipped: list[tuple[str, str]] = []
    for mid in selected:
        r = structure(mid, root=paths.root)
        if r.score > 0:
            viable.append(mid)
        else:
            # Prefer the first structural gap message; fall back to
            # the readiness summary if no gaps were named.
            structural_kinds = {"cycle_detected", "no_loops"}
            structural_gaps = [g for g in r.gaps if g.kind in structural_kinds]
            reason = (
                structural_gaps[0].message
                if structural_gaps
                else (r.summary or "structural readiness failed")
            )
            skipped.append((mid, reason))

    specs = get_sections_for_model_types(viable)

    store = load_interpretation(root=paths.root)
    model_wide = len(viable) >= 2
    if model_wide:
        _merge_into_model_wide(store, paths)
    existing = {(s.section_type, s.model_type) for s in store.sections}

    for spec in specs:
        owners = [MODEL_WIDE] if model_wide and spec.section_type in MODEL_WIDE_SECTIONS else [
            mt for mt in viable if mt in spec.applicable_model_types]
        for model_type in owners:
            if (spec.section_type, model_type) in existing:
                continue
            existing.add((spec.section_type, model_type))
            section = InterpretSection(
                id=new_id("interpret-section"),
                section_type=spec.section_type,
                model_type=model_type,
            )
            # New sections start with their claims, so prose can be checked
            # against them straight away (no separate refresh-claims step).
            section.claims = extract_claims(spec.section_type, model_type, root=paths.root)
            section.model_commit = git.head_sha(paths.root)
            section.generation_state = "claims_only"
            store.sections.append(section)

    sha = save_interpretation(
        store,
        subject="Initialise interpretation sections",
        root=paths.root,
    )
    return store, sha, skipped


def _merge_into_model_wide(store: InterpretationStore, paths) -> None:
    """Fold per-type copies of a model-wide section into one (a model that gained a second type).

    The most recently updated prose becomes the section's prose; every other copy's prose is kept in
    its versions, so nothing written is lost.
    """
    for section_type in MODEL_WIDE_SECTIONS:
        per_type = [s for s in store.sections if s.section_type == section_type and s.model_type != MODEL_WIDE]
        if not per_type:
            continue
        merged = next((s for s in store.sections if s.section_type == section_type and s.model_type == MODEL_WIDE),
                      None)
        if merged is None:
            merged = InterpretSection(id=new_id("interpret-section"), section_type=section_type,
                                      model_type=MODEL_WIDE)
            store.sections.append(merged)
        written = sorted((s for s in per_type if s.prose.strip()), key=lambda s: s.updated_at)
        for s in written:
            merged.prose_versions.extend(s.prose_versions)
        if written and not merged.prose.strip():
            latest = written[-1]
            merged.prose, merged.generation_state = latest.prose, latest.generation_state
            # written against one type's claims: against the model's, it shows as stale until rewritten
            merged.claims_at_generation = list(latest.claims_at_generation)
            merged.updated_at = latest.updated_at
        store.sections = [s for s in store.sections if s not in per_type]
        merged.claims = extract_claims(section_type, MODEL_WIDE, root=paths.root)
        merged.model_commit = git.head_sha(paths.root)
        if merged.generation_state == "empty":
            merged.generation_state = "claims_only"


def _model_wide_claims(section_type: InterpretSectionId, paths) -> list[str]:
    """Every selected type's claims for a model-wide section, labelled by source, duplicates dropped."""
    from latris.schema import ProjectFoundation

    selected = load_model(ProjectFoundation, paths.project_yaml).selected_model_types
    placeholders = ("Insufficient model structure", "No open questions, challenges", "Model structure is minimal")
    out: list[str] = []
    seen: set[str] = set()
    for mt in selected:
        for claim in extract_claims(section_type, mt, root=paths.root):
            if claim.startswith(placeholders) or claim in seen:
                continue
            seen.add(claim)
            if claim.startswith("  - "):
                out.append(claim)  # an item of the claim before it
            else:
                out.append(f"{formalisms.label(mt)}: {claim}")
    return out


# ── Claim extraction ────────────────────────────────────────────────────


def extract_claims(
    section_type: InterpretSectionId,
    model_type: str,
    *,
    root: Path | None = None,
) -> list[str]:
    """Extract template-based claims for a section. Pure from project state."""
    paths = require_project(root)
    if model_type == MODEL_WIDE:
        return _model_wide_claims(section_type, paths)
    extractors: dict[str, Callable[..., list[str]]] = {
        "structural_summary": _extract_structural_summary,
        "key_findings": _extract_key_findings,
        "sensitivity": _extract_sensitivity,
        "assumptions_limitations": _extract_assumptions,
        "evidence_gaps": _extract_evidence_gaps,
        "evidence_coverage": _extract_evidence_coverage,
        "answer_to_question": _extract_answer,
        "implications": _extract_implications,
        "confidence_assessment": _extract_confidence,
        "open_questions": _extract_open_questions,
    }
    extractor = extractors.get(section_type)
    if extractor is None:
        return []
    # A section someone deciding reads (``InterpretSectionSpec.reader_form``) takes each result's reader's form,
    # and the claims worked out from the model itself are worded the same way.
    spec = INTERPRET_SECTION_REGISTRY.get(section_type)
    for_reader = bool(spec and spec.reader_form)
    claims = extractor(model_type, paths, for_reader=True) if for_reader else extractor(model_type, paths)
    # What recorded runs show (simulations, scenarios, uncertainty, loops, queries).
    from latris.operations.result_claims import claims_by_section

    extra = claims_by_section(model_type, paths, for_reader=for_reader).get(section_type, [])
    if for_reader:
        extra = _said_once(claims, extra)
    if section_type in ("assumptions_limitations", "open_questions"):
        # A failed test nobody has accepted limits what the results can be used for, and it is open.
        from latris.operations import test_state

        failing = test_state.limits(model_type, paths)
        if failing:
            claims = [c for c in claims if c != "No assumptions recorded."]
            extra = [*extra, *failing]
    if extra:
        placeholders = ("Insufficient model structure", "No open questions, challenges")
        claims = [c for c in claims if not c.startswith(placeholders)] + extra
    return claims



def _blocks(claims: list[str]) -> list[tuple[str, tuple[str, ...]]]:
    """Claims as (claim, its items): an item ("  - …") belongs to the claim before it."""
    out: list[tuple[str, list[str]]] = []
    for c in claims:
        if c.startswith("  - ") and out:
            out[-1][1].append(c)
        else:
            out.append((c, []))
    return [(head, tuple(items)) for head, items in out]


def _said_once(claims: list[str], extra: list[str]) -> list[str]:
    """``extra`` without what is already said. The model's own claim and its recorded result's reader's claim are
    the same sentence where they say the same thing (``formalisms.live_reader``), as are two results' that say
    the same: a claim is said once, and a claim with items once with the same items, each item once."""
    said = {head for head, items in _blocks(claims) if not items}
    blocks = {b for b in _blocks(claims) if b[1]}
    out: list[str] = []
    for head, items in _blocks(extra):
        if items:
            if (head, items) in blocks:
                continue
            blocks.add((head, items))
            out += [head, *dict.fromkeys(items)]
        elif head not in said:
            said.add(head)
            out.append(head)
    return out

def refresh_claims(
    section_id: str,
    *,
    root: Path | None = None,
) -> tuple[InterpretSection, str]:
    """Re-extract claims for a section. Prose then shows as stale if they changed (``is_stale``)."""
    paths = require_project(root)
    store = load_interpretation(root=paths.root)

    section = _find_section(store, section_id)
    new_claims = extract_claims(section.section_type, section.model_type, root=paths.root)

    section.claims = new_claims
    section.model_commit = git.head_sha(paths.root)
    section.updated_at = now_utc()

    if section.generation_state == "empty":
        section.generation_state = "claims_only"

    sha = save_interpretation(
        store,
        subject=f"Refresh claims: {section.section_type}",
        root=paths.root,
    )
    return section, sha


def refresh_all_claims(
    *,
    root: Path | None = None,
) -> tuple[InterpretationStore, str]:
    """Re-extract claims for all sections."""
    paths = require_project(root)
    store = load_interpretation(root=paths.root)

    for section in store.sections:
        new_claims = extract_claims(section.section_type, section.model_type, root=paths.root)
        section.claims = new_claims
        section.model_commit = git.head_sha(paths.root)
        section.updated_at = now_utc()
        if section.generation_state == "empty":
            section.generation_state = "claims_only"

    sha = save_interpretation(
        store,
        subject="Refresh all interpretation claims",
        root=paths.root,
    )
    return store, sha


# ── Prose management ────────────────────────────────────────────────────


def _prose_verb(source: str, written_by_agent: bool) -> str:
    if source != "ai":
        return "Edit"
    return "Write (AI agent)" if written_by_agent else "Generate"


@dataclass
class GeneratedProse:
    """What ``generate_prose`` wrote: the section, its commit (None when the AI returned no prose), and the call."""

    section: InterpretSection
    commit_sha: str | None
    interaction_id: str | None
    cost_usd: float | None


def generate_prose(
    section_id: str,
    *,
    model: str | None = None,
    surface: Surface | None = None,
    root: Path | None = None,
) -> GeneratedProse:
    """Generate a section's prose with its AI prompt and save it: the one path every surface takes.

    The gate into Interpret applies first (``gates.enforce``), so the CLI and the server
    refuse in the same cases. The person approving is the git identity; interpret prompts only read,
    so the call is confirmed without asking.
    """
    from latris.ai.call import run_call
    from latris.ai.render import render as ai_render
    from latris.operations import gates

    paths = require_project(root)
    section = _find_section(load_interpretation(root=paths.root), section_id)
    spec = get_section_spec(section.section_type)
    gates.enforce("interpret", model_type=section.model_type, root=paths.root)

    name, email = git.ensure_identity(paths.root)
    outcome = run_call(
        prompt_name=spec.prompt_name,
        inputs={
            "section_type": section.section_type,
            "model_type": section.model_type,
            "claims": section.claims,
            "_prompt_name": spec.prompt_name,
        },
        model_override=model,
        approver=HumanActor(name=name, email=email),
        confirm=lambda _r, _p: True,
        render=lambda parsed: ai_render(spec.prompt_name, parsed),
        preview_only=False,
        root=paths.root,
        surface=surface,
    )
    prose = outcome.rendered or ""
    sha: str | None = None
    if prose:
        section, sha = update_prose(section_id, prose, source="ai", root=paths.root)
    return GeneratedProse(section, sha, outcome.interaction_id, outcome.cost_usd)


def update_prose(
    section_id: str,
    prose: str,
    *,
    source: str = "human-edit",
    written_by_agent: bool = False,
    written_against: list[str] | None = None,
    root: Path | None = None,
) -> tuple[InterpretSection, str]:
    """Update prose for a section. Appends to version history.

    ``written_by_agent`` marks AI prose an agent wrote and set directly
    (``interpret set-prose --by ai``) rather than prose Latris generated, so
    the commit says "Write", not "Generate".

    ``written_against`` is for prose written elsewhere (a share link's copy):
    the claims it was written against there. Kept in place of this model's
    claims, so the prose shows as out of date wherever they differ.
    """
    paths = require_project(root)
    store = load_interpretation(root=paths.root)
    section = _find_section(store, section_id)
    _write_prose(section, prose, source=source, written_against=written_against, root=paths.root)
    sha = save_interpretation(
        store,
        subject=f"{_prose_verb(source, written_by_agent)} interpretation: {section.section_type}",
        root=paths.root,
    )
    return section, sha


def restore_prose(section_id: str, version: str, *, root: Path | None = None) -> tuple[InterpretSection, str]:
    """Bring back an earlier version of a section's prose, as a new version (so nothing is lost).

    ``version`` is a version ID, or a prefix of one that only one of the section's versions has. The new
    version keeps the earlier one's text and source (who wrote the words) and records which version it
    restores and the person who restored it. Like any prose written now, it is held against the model's
    current claims.
    """
    from latris.operations._actor import author

    paths = require_project(root)
    store = load_interpretation(root=paths.root)
    section = _find_section(store, section_id)
    earlier = _find_version(section, version)
    _write_prose(section, earlier.text, source=earlier.source, root=paths.root,
                 restored_from=earlier.version_id, restored_by=author(paths.root))
    sha = save_interpretation(
        store,
        subject=f"Restore interpretation: {section.section_type} (version {earlier.version_id})",
        root=paths.root,
    )
    return section, sha


def _find_version(section: InterpretSection, query: str) -> InterpretTextVersion:
    """A section's prose version by ID, or by a prefix only one of its versions has."""
    query = query.strip()
    exact = [v for v in section.prose_versions if v.version_id == query]
    if exact:
        return exact[0]
    matches = [v for v in section.prose_versions if query and v.version_id.startswith(query)]
    if len(matches) == 1:
        return matches[0]
    if not section.prose_versions:
        raise ValueError(f"{section.section_type} has no earlier versions of its prose to restore")
    if matches:
        raise ValueError(f"{query!r} matches {len(matches)} versions of {section.section_type}'s prose; "
                         "give more of the ID")
    raise ValueError(f"no version {query!r} of {section.section_type}'s prose "
                     f"(its versions: {', '.join(v.version_id for v in section.prose_versions)})")


def _write_prose(
    section: InterpretSection,
    prose: str,
    *,
    source: str,
    root: Path,
    written_against: list[str] | None = None,
    restored_from: str | None = None,
    restored_by: HumanActor | None = None,
) -> None:
    """Set a section's prose and append it to the section's versions (not saved: the caller commits)."""
    section.prose = prose
    section.updated_at = now_utc()

    # Prose is written against the model as it is now: refresh the claims
    # and keep them, so a later change to the model shows the prose is out
    # of date (``InterpretSection.is_stale``), whoever wrote it.
    section.claims = extract_claims(section.section_type, section.model_type, root=root)
    section.claims_at_generation = list(written_against) if written_against else list(section.claims)
    section.generation_state = "generated" if source == "ai" else "edited"

    # Append to version history
    section.prose_versions.append(InterpretTextVersion(
        version_id=new_id("version"),
        text=prose,
        source=source,  # type: ignore[arg-type]
        model_commit=git.head_sha(root),
        restored_from=restored_from,
        restored_by=restored_by,
    ))


# ── Private claim extractors ────────────────────────────────────────────


def _load_findings(paths, model_type: str | None = None) -> list[Finding]:
    """Load findings, optionally filtered by model_type."""
    from latris.operations.findings import list_findings

    return list_findings(model_type=model_type, root=paths.root)


def _scope_noun(model_type: str | None) -> str | None:
    """What a quantified model type's own factors are called in claims ("12 of 18 simulation links ...")."""
    plugin = formalisms.get(model_type)
    return plugin.scope_noun if plugin else None


def _declares(model_type: str | None, flag: str) -> bool:
    """A formalism's declared treatment (``loop_claims``, ``acyclicity_claims``, …)."""
    plugin = formalisms.get(model_type)
    return bool(plugin and getattr(plugin, flag))


def _scoped_substrate(paths, model_type: str | None):
    """The map restricted to what ``model_type`` is made of (``operations/membership.py``).

    A simulation or network that shares its map with a loop map is described by its own factors and
    links, so its claims don't count — or rank — the loop map's.
    """
    from latris.operations.membership import members
    from latris.schema import Substrate

    substrate = load_model(Substrate, paths.conceptual_yaml)
    scope = members(paths, model_type) if model_type else None
    if scope is None:
        return substrate
    return substrate.model_copy(update={
        "entities": [e for e in substrate.entities if e.id in scope.entity_ids],
        "edges": [e for e in substrate.edges if e.id in scope.edge_ids],
    })


def coverage_ids(substrate, paths=None, model_type: str | None = None) -> tuple[set[str], str]:
    """The elements evidence coverage is measured over, and their name.

    Links are the model's claims, so coverage is "how many links have a
    source". Factors are named things, not claims; counting them too made a
    well-sourced model look thin (11 of 16 links became 11 of 28). Before
    any link exists, factors are all there is to cover. Links marked
    ``by-definition`` (e.g. departures reduce the number of volunteers)
    need no source, so they aren't counted.
    """
    prefix = f"{_scope_noun(model_type)} " if _scope_noun(model_type) and paths is not None and _is_scoped(
        paths, model_type) else ""
    if paths is not None and _parameter_sources(paths, model_type) is not None:
        # The type's claims are its own values and formulas (an equation model), each naming its source.
        return {e.id for e in substrate.entities}, f"{prefix}quantities"
    edge_ids = {e.id for e in substrate.edges}
    if edge_ids:
        return edge_ids - (_by_definition_ids(paths) if paths is not None else set()), f"{prefix}links"
    return {e.id for e in substrate.entities}, f"{prefix}factors"


def _is_scoped(paths, model_type: str) -> bool:
    from latris.operations.membership import members

    return members(paths, model_type) is not None


def _by_definition_ids(paths) -> set[str]:
    from latris.schema import ConfidenceSet

    if not paths.confidence_yaml.exists():
        return set()
    return {e.target_id for e in load_model(ConfidenceSet, paths.confidence_yaml).entries if e.value == "by-definition"}


def element_names(substrate, ids: list[str]) -> list[str]:
    """Readable names for factors and links (``A → B``)."""
    labels = {e.id: e.label for e in substrate.entities}
    edges = {e.id: e for e in substrate.edges}
    out = []
    for eid in ids:
        if eid in edges:
            e = edges[eid]
            out.append(f"{labels.get(e.from_id, e.from_id[:12])} → {labels.get(e.to_id, e.to_id[:12])}")
        else:
            out.append(labels.get(eid, eid[:12]))
    return out


def _parameter_sources(paths, model_type: str | None) -> dict[str, bool] | None:
    """Factor id → verified?, for a type whose own values name their sources (``Formalism.parameter_sources``);
    ``None`` for every other type, whose claims are its links."""
    plugin = formalisms.get(model_type)
    return plugin.parameter_sources(paths) if plugin and plugin.parameter_sources else None


def for_ids(evidence, paths=None, model_type: str | None = None) -> set[str]:
    """Targets with at least one source *for* them (contradicting sources don't cover a claim)."""
    own = _parameter_sources(paths, model_type) if paths is not None else None
    return {e.target_id for e in evidence.entries if e.target_id is not None and not e.is_against} | set(own or {})


def _supported_ids(evidence, paths=None, model_type: str | None = None) -> set[str | None]:
    """Targets with a source checked and found to support them."""
    own = _parameter_sources(paths, model_type) if paths is not None else None
    return ({e.target_id for e in evidence.entries if e.support_verdict == "supports" and not e.is_against}
            | {i for i, verified in (own or {}).items() if verified})


def _contested(substrate, evidence) -> list[str]:
    """``"A → B: 2 sources for, 1 against (tuohy2015)"`` for each claim with sources against it."""
    against: dict[str, list[str]] = {}
    for e in evidence.citations:
        if e.target_id and e.is_against:
            against.setdefault(e.target_id, []).append(e.bibkey)
    out = []
    for target_id, keys in against.items():
        n_for = sum(1 for e in evidence.entries if e.target_id == target_id and not e.is_against)
        name = element_names(substrate, [target_id])[0]
        out.append(
            f"{name}: {n_for} source{'s' if n_for != 1 else ''} for, {len(keys)} against ({', '.join(sorted(keys))})"
        )
    return sorted(out)


def _feedback(substrate, paths) -> list:
    """Causal links plus stock-and-flow feedback (loops through stocks count; see operations/feedback.py)."""
    from latris.operations.feedback import feedback_edges

    return feedback_edges(substrate.edges, paths)


def _sd_polarity(substrate, paths) -> dict[str, str]:
    from latris.operations.feedback import link_polarity

    return link_polarity(substrate.edges, paths)


def _outcome_ids(paths, model_type: str) -> set[str]:
    """Factors given the ``outcome`` role in this view (``latris view role``)."""
    plugin = formalisms.get(model_type)
    if plugin:
        return plugin.outcome_ids(paths)
    path = paths.role_path(model_type)
    if not path.exists():
        return set()
    from latris.schema.roles import RoleSet

    return {e.target_id for e in load_model(RoleSet, path).entries if e.value == "outcome"}


def _leverage_candidates(centrality, causal, outcome_ids: set[str]) -> list:
    """Rank factors many causal paths run through, leaving out outcomes.

    The outcome is what the model explains, not a place to intervene, and a
    factor with no outgoing link can't change anything downstream — both
    are dropped even when betweenness ranks them high.
    """
    has_effect = {e.from_id for e in causal}
    ranked = sorted(centrality, key=lambda c: c.betweenness, reverse=True)
    return [
        c for c in ranked if c.betweenness > 0 and c.entity_id not in outcome_ids and c.entity_id in has_effect
    ]


# ── AI interrogation Phase 2b: hedge-mode infrastructure ────────────────


# Below this fraction of element coverage AND with zero accepted findings,
# Interpret* prompts get a hedge instruction that forbids confident
# magnitude claims (centrality decimals, "self-amplifying" prose, etc.).
# Module-level constant — calibrate on real runs before exposing in
# ai_config.yaml.
HEDGE_COVERAGE_THRESHOLD: float = 0.5


def coverage_ratio(model_type: str, paths) -> tuple[int, int, float]:
    """Return ``(cited_count, total_count, ratio)`` for evidence coverage.

    ``ratio`` is ``cited / total`` and ``1.0`` when total is zero (an
    empty model has nothing to be uncited about, so it should not
    auto-trigger hedge mode on coverage grounds alone).
    """
    from latris.schema import EvidenceLog

    substrate = _scoped_substrate(paths, model_type)
    evidence_path = paths.evidence_yaml
    evidence = (
        load_model_or_default(EvidenceLog, evidence_path)
    )

    all_ids, _ = coverage_ids(substrate, paths, model_type)
    total = len(all_ids)
    if total == 0:
        return 0, 0, 1.0

    cited_targets = for_ids(evidence, paths, model_type)
    cited = len(all_ids & cited_targets)
    return cited, total, cited / total


def accepted_findings_count(model_type: str, paths) -> int:
    """Count the findings of a model type that a person has checked (or signed off)."""
    ladder = Ladder(paths)
    return sum(1 for f in _load_findings(paths, model_type) if ladder.accepted(f))


def hedge_mode_active(model_type: str, paths) -> bool:
    """Whether `Interpret*` prompts should be passed a hedge instruction.

    Active iff evidence coverage is below the threshold AND no
    findings have been accepted yet — projects that have done real
    curation (accepted findings) are trusted to speak more
    confidently even if many supplementary nodes remain uncited.
    """
    _cited, _total, ratio = coverage_ratio(model_type, paths)
    return ratio < HEDGE_COVERAGE_THRESHOLD and accepted_findings_count(model_type, paths) == 0



# ── the model's own claims, for a reader (``InterpretSectionSpec.reader_form``) ──


def _reader_names(names: list[str]) -> str:
    """"A", "A and B", "A, B and C"."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _reader_confidence(noun: str, total: int, linked: int, supported: int, accepted: int, findings: int,
                       contested: list[str]) -> list[str]:
    """How far the model is backed, said as counts: a reader is given no percentage worked out here."""
    one = noun[:-1] if noun.endswith("s") else noun
    if not total:
        claims = [f"The model has no {noun} to back with a source yet."]
    else:
        claims = [f"{reader.whole(linked)} of the {reader.whole(total)} {noun if total != 1 else one} "
                  f"{'has' if linked == 1 else 'have'} a source, and {reader.whole(supported)} a source someone "
                  "has read and found supports it."]
    claims.append(f"A person has checked {reader.whole(accepted)} of the {reader.whole(findings)} "
                  f"finding{'s' if findings != 1 else ''}." if findings else "No findings are recorded yet.")
    if total and supported * 2 < total:
        claims.append("Most of the model isn't backed by a source someone has read, so treat what it says as "
                      "preliminary.")
    if findings and accepted * 2 < findings:
        claims.append("Most findings are still drafts: have them reviewed before reporting them.")
    if contested:
        claims.append(f"Sources disagree on {reader.whole(len(contested))} {noun if len(contested) != 1 else one}:")
        claims.extend(f"  - {c}" for c in contested[:5])
    return claims

def _centrality_applies(model_type: str) -> bool:
    """Graph-centrality claims mean nothing where links are logic or barrier lines (fault trees, bow-ties, …)."""
    plugin = formalisms.get(model_type)
    return plugin.centrality if plugin else True


def _extract_structural_summary(model_type: str, paths) -> list[str]:
    """Claims from model structure — loops, topology, connectivity."""
    from latris.operations.graph_analysis import (
        causal_edges,
        classify_loop,
        find_loops,
        group_loop_mechanisms,
        loop_mechanism_summary,
    )
    from latris.schema import Substrate

    substrate = _scoped_substrate(paths, model_type)
    claims: list[str] = []

    n_entities = len(substrate.entities)
    n_edges = len(substrate.edges)
    if _scope_noun(model_type) and _is_scoped(paths, model_type):
        whole = load_model(Substrate, paths.conceptual_yaml)
        claims.append(
            f"The {_scope_noun(model_type)} has {n_entities} factors and {n_edges} links "
            f"(the whole map: {len(whole.entities)} and {len(whole.edges)})."
        )
    else:
        claims.append(f"Model contains {n_entities} entities and {n_edges} relationships.")

    # Loop detection runs over causal edges only — non-causal kinds
    # (decision_rule, governance, flow, ...) inflate loop counts and
    # produce the "self-amplifying system" overclaim caught in the
    # 4DWW capability run.
    causal = causal_edges(substrate.edges)
    if _declares(model_type, "loop_claims") and causal:
        # Load polarity for classification
        polarity_path = paths.view_attribute_path(model_type, "polarity")
        polarity_map: dict[str, str] = {}
        if polarity_path.exists():
            from latris.schema import PolaritySet

            pol_set = load_model(PolaritySet, polarity_path)
            polarity_map = {e.target_id: e.value for e in pol_set.entries if e.attribute == "polarity"}
        polarity_map = {**_sd_polarity(substrate, paths), **polarity_map}

        loops = find_loops(_feedback(substrate, paths))
        if loops:
            classified = [classify_loop(loop, polarity_map) for loop in loops]
            n_mech = len(group_loop_mechanisms(classified))
            counted = f"{n_mech} feedback mechanism(s)" + (
                f" ({loops.count_text()} loops; loops that share most of their factors count as one mechanism)"
                if n_mech != len(loops)
                else ""
            )
            claims.append(f"{counted}: {loop_mechanism_summary(classified)}.")
            # Name the longest loop. Always show the full cycle and close
            # back to the start node — truncating with "→ …" creates an
            # apparent node-count mismatch (claim says N nodes, display
            # shows fewer) that erodes reader trust.
            longest = max(classified, key=lambda loop: len(loop.node_ids))
            entity_labels = {e.id: e.label for e in substrate.entities}
            loop_names = [entity_labels.get(nid, nid[:8]) for nid in longest.node_ids]
            claims.append(
                f"Longest loop ({len(longest.node_ids)} nodes, {longest.classification}): "
                f"{' → '.join(loop_names)} → {loop_names[0]}."
            )
        else:
            claims.append("No feedback loops detected (acyclic structure).")

    # DAG-specific: confirm acyclicity, or report cycle-detected
    # readiness failure if the substrate isn't projectable to a DAG.
    if _declares(model_type, "acyclicity_claims"):
        from latris.operations.checks.structure import structure

        cycle_gaps = [g for g in structure(model_type, root=paths.root).gaps if g.kind == "cycle_detected"]
        if cycle_gaps:
            substrate_loops = find_loops(causal_edges(substrate.edges))
            claims.append(
                f"DAG readiness FAILS: substrate contains "
                f"{substrate_loops.count_text()} cycle(s). The substrate is not "
                "projectable to a valid DAG view without dropping or "
                "redirecting edges."
            )
        else:
            claims.append("DAG structure confirmed (acyclic by readiness gate).")

    claims.extend(formalisms.claims(model_type, paths, "structure"))

    # Add any recorded structural findings
    findings = _load_findings(paths, model_type)
    structural = [f for f in findings if f.category == "structure"]
    if structural:
        claims.extend([f.statement for f in structural[:5]])

    return claims


def _key_centrality(model_type: str, paths, substrate, causal, for_reader: bool) -> list[str]:
    """Key findings' claims from graph centrality: where the most causal paths meet, and the best-linked factor."""
    from latris.operations.graph_analysis import compute_centrality

    claims: list[str] = []
    centrality = compute_centrality(substrate.entities, causal)
    # Top 3 by betweenness, outcomes excluded — same ranking as
    # Sensitivity and Implications, so the sections don't disagree.
    entity_labels = {e.id: e.label for e in substrate.entities}
    top = _leverage_candidates(centrality, causal, _outcome_ids(paths, model_type))[:3]
    if top and for_reader:
        claims.append(f"{_reader_names([entity_labels.get(c.entity_id, c.entity_id[:8]) for c in top])} "
                      f"{'is' if len(top) == 1 else 'are'} where the most chains of cause and effect in the "
                      "model meet (leaving out what it explains).")
    elif top:
        top_names = [
            f"{entity_labels.get(c.entity_id, c.entity_id[:8])} (betweenness: {c.betweenness:.2f})" for c in top
        ]
        claims.append(f"Factors the most causal paths run through (outcomes excluded): {', '.join(top_names)}.")

    # Highest degree
    by_degree = sorted(centrality, key=lambda c: c.degree_total, reverse=True)
    if by_degree and for_reader:
        most = by_degree[0].degree_total
        tied = [entity_labels.get(c.entity_id, "") for c in by_degree if c.degree_total == most]
        if len(tied) == 1:
            claims.append(f"{tied[0]} has more links than any other factor ({reader.whole(most)}).")
        else:
            named = tied[:3] + ([f"{reader.whole(len(tied) - 3)} more"] if len(tied) > 3 else [])
            claims.append(f"{_reader_names(named)} each have {reader.whole(most)} links, more than any other "
                          "factor.")
    elif by_degree:
        top_deg = by_degree[0]
        claims.append(
            f"Highest connectivity: {entity_labels.get(top_deg.entity_id, '')} "
            f"({top_deg.degree_total} connections)."
        )
    return claims


def _extract_key_findings(model_type: str, paths, *, for_reader: bool = False) -> list[str]:
    """Top findings + key structural properties."""
    from latris.operations.graph_analysis import causal_edges, find_loops

    substrate = _scoped_substrate(paths, model_type)
    claims: list[str] = []

    # Centrality and loop participation read causal edges only —
    # non-causal kinds inflate degrees and create phantom loops.
    causal = causal_edges(substrate.edges)
    if substrate.entities and causal and _centrality_applies(model_type):
        claims += _key_centrality(model_type, paths, substrate, causal, for_reader)

    # Loop participation
    if _declares(model_type, "loop_claims") and causal:
        loops = find_loops(_feedback(substrate, paths))
        if loops:
            from latris.operations.graph_analysis import compute_loop_participation

            participation = compute_loop_participation(substrate.entities, loops)
            multi_loop = [p for p in participation if p.loop_count > 1]
            if multi_loop:
                entity_labels = {e.id: e.label for e in substrate.entities}
                top_part = sorted(multi_loop, key=lambda p: p.loop_count, reverse=True)[:3]
                names = [f"{entity_labels.get(p.entity_id, '')} ({p.loop_count} loops)" for p in top_part]
                claims.append(f"Nodes in multiple loops: {', '.join(names)}.")

    # Add recorded findings (ranked)
    findings = _load_findings(paths, model_type)
    if findings:
        plugin = formalisms.get(model_type)
        priority_cats: list[FindingCategory] = list(  # type: ignore[arg-type]
            plugin.findings_priority if plugin and plugin.findings_priority
            else ("inference", "dynamics", "sensitivity", "structure")
        )
        ladder = Ladder(paths)
        accepted = [f for f in findings if ladder.accepted(f)]
        drafts = [f for f in findings if not ladder.accepted(f)]
        ranked = accepted + drafts

        def sort_key(f: Finding) -> int:
            try:
                return priority_cats.index(f.category)
            except ValueError:
                return len(priority_cats)

        ranked.sort(key=sort_key)
        claims.extend([f.statement for f in ranked[:5]])
        if len(ranked) > 5:
            claims.append(f"{len(ranked) - 5} more finding(s) are recorded; see Findings.")

    if not claims:
        claims = ["Model structure is minimal — add more entities and relationships."]
    return claims


def _extract_sensitivity(model_type: str, paths, *, for_reader: bool = False) -> list[str]:
    """Structural sensitivity — centrality, leverage points, loop participation."""
    from latris.operations.graph_analysis import (
        causal_edges,
        compute_centrality,
        has_loop,
    )

    substrate = _scoped_substrate(paths, model_type)
    claims: list[str] = []

    plugin = formalisms.get(model_type)
    if plugin and plugin.sensitivity_fallback is not None:
        # The formalism's own measures (importance, RAW, …), not graph centrality.
        claims = formalisms.claims(model_type, paths, "sensitivity", for_reader=for_reader)
        claims.extend(f.statement for f in _load_findings(paths, model_type) if f.category == "sensitivity")
        return claims or [plugin.sensitivity_fallback]

    causal = causal_edges(substrate.edges)
    if substrate.entities and causal:
        centrality = compute_centrality(substrate.entities, causal)
        entity_labels = {e.id: e.label for e in substrate.entities}

        # Frame the betweenness ranking differently depending on whether
        # the graph has loops. On an acyclic graph, betweenness ranks the
        # mediating layer between source(s) and sink(s) — that's topology,
        # not dynamic leverage. Capability-run reviewers correctly flagged
        # the "highest leverage" framing as overclaim on DAGs.
        # SD feedback runs through stocks (flow edges), so it never shows as a causal-edge cycle.
        has_loops = has_loop(_feedback(substrate, paths)) or _declares(model_type, "feedback_via_stocks")

        top = _leverage_candidates(centrality, causal, _outcome_ids(paths, model_type))[:3]
        if top and for_reader:
            names = _reader_names([entity_labels.get(c.entity_id, c.entity_id[:8]) for c in top])
            claims.append(f"The most chains of cause and effect in the model run through {names}. That is the shape "
                          "of the model, not a measured effect: "
                          + ("it says where a change could spread furthest, not how far it would."
                             if has_loops else "with no feedback in it, it mostly marks the steps between causes "
                             "and what they lead to."))
        elif top:
            if has_loops:
                claims.append(
                    "Factors the most causal paths run through (betweenness centrality; "
                    "structural, not a measured effect size; outcomes excluded):"
                )
            else:
                claims.append(
                    "Top structural mediators (by betweenness centrality; "
                    "graph is acyclic, so this primarily reflects topology):"
                )
            for c in top:
                claims.append(f"  - {entity_labels.get(c.entity_id, c.entity_id[:8])}: {c.betweenness:.3f}")

        # Degree distribution — are there bottlenecks?
        degrees = [c.degree_total for c in centrality]
        if degrees:
            avg_degree = sum(degrees) / len(degrees)
            max_degree = max(degrees)
            if max_degree > avg_degree * 2 and for_reader:
                hub = max(centrality, key=lambda c: c.degree_total)
                claims.append(f"{entity_labels.get(hub.entity_id, '')} has {reader.whole(hub.degree_total)} links, "
                              f"against {reader.rounded(avg_degree)} for a factor on average: much of the model "
                              "passes through it.")
            elif max_degree > avg_degree * 2:
                hub = max(centrality, key=lambda c: c.degree_total)
                claims.append(
                    f"Structural bottleneck: {entity_labels.get(hub.entity_id, '')} "
                    f"has {hub.degree_total} connections (avg: {avg_degree:.1f})."
                )

    # Add recorded sensitivity findings
    findings = _load_findings(paths, model_type)
    sensitivity = [f for f in findings if f.category == "sensitivity"]
    if sensitivity:
        claims.extend([f.statement for f in sensitivity[:5]])

    if not claims:
        claims = ["Insufficient model structure for sensitivity analysis."]
    return claims


def _extract_assumptions(model_type: str, paths) -> list[str]:
    """Claims from the assumptions log."""
    from latris.schema import AssumptionLog

    assumptions_path = paths.assumptions_yaml
    if not assumptions_path.exists():
        return ["No assumptions recorded."]
    log = load_model(AssumptionLog, assumptions_path)
    if not log.entries:
        return ["No assumptions recorded."]
    claims = [a.statement for a in log.entries[:10]]
    # Also check for limitation-related findings
    findings = _load_findings(paths, model_type)
    diagnostics = [f for f in findings if f.category == "diagnostics"]
    if diagnostics:
        claims.extend([f"Diagnostic: {f.statement}" for f in diagnostics[:5]])
    return claims


def _extract_evidence_gaps(model_type: str, paths) -> list[str]:
    """Cross-reference evidence coverage against entities.

    Reports linked vs supported separately. A "linked" element has at least
    one Evidence; a "supported" element has at least one link with
    ``support_verdict == "supports"``. Conflating these inflates apparent
    coverage when most links are unverified title-only inferences.
    """
    from latris.schema import EvidenceLog

    substrate = _scoped_substrate(paths, model_type)
    evidence_path = paths.evidence_yaml
    evidence = load_model_or_default(EvidenceLog, evidence_path)

    linked_ids = for_ids(evidence, paths, model_type)
    supported_ids = _supported_ids(evidence, paths, model_type)
    all_ids, noun = coverage_ids(substrate, paths, model_type)

    total = len(all_ids)
    linked = len(all_ids & linked_ids)
    supported = len(all_ids & supported_ids)
    uncited = all_ids - linked_ids

    claims = [
        f"Evidence coverage: {linked}/{total} {noun} have at least one source "
        f"({supported}/{total} verified as supporting)."
    ]
    if uncited:
        names = element_names(substrate, sorted(uncited))
        claims.append(
            f"{noun.capitalize()} without a source: {', '.join(names[:5])}"
            + (f" (+{len(names) - 5} more)" if len(names) > 5 else "")
        )
    claims.extend(formalisms.claims(model_type, paths, "gaps"))
    return claims


def _extract_evidence_coverage(model_type: str, paths) -> list[str]:
    """Cross-reference audit: uncited elements AND unused references."""
    from latris.schema import EvidenceLog, ReferenceLibrary

    substrate = _scoped_substrate(paths, model_type)
    evidence_path = paths.evidence_yaml
    evidence = load_model_or_default(EvidenceLog, evidence_path)
    refs = load_model_or_default(ReferenceLibrary, paths.references_yaml)

    all_ids, noun = coverage_ids(substrate, paths, model_type)

    # Elements without evidence — split linked vs supported (verified). A
    # link with support_verdict != "supports" is a proposed citation, not
    # verified backing; report the two figures separately so the partner
    # reviewer knows what proportion of the model is actually grounded.
    evidence_target_ids = for_ids(evidence, paths, model_type)
    supported_target_ids = _supported_ids(evidence, paths, model_type)
    uncited_ids = all_ids - evidence_target_ids
    cited_count = len(all_ids) - len(uncited_ids)
    supported_count = len(all_ids & supported_target_ids)

    claims = [
        f"Coverage: {cited_count}/{len(all_ids)} {noun} have a source "
        f"({supported_count} verified as supporting; {cited_count - supported_count} unverified)."
    ]

    if uncited_ids:
        names = element_names(substrate, sorted(uncited_ids))
        claims.append(
            f"Uncited {noun}: {', '.join(names[:5])}"
            + (f" (+{len(names) - 5} more)" if len(names) > 5 else "")
        )

    contested = _contested(substrate, evidence)
    if contested:
        claims.append(f"Contested ({len(contested)}): " + "; ".join(contested[:5]))

    # References not linked to any element. Evidence joins to References
    # via `bibkey`, not by Reference.id — comparing the two means joining on
    # bibkey on both sides.
    bibkeys_used = {e.bibkey for e in evidence.citations}
    all_bibkeys = {r.bibkey for r in refs.entries} if refs.entries else set()
    unused_bibkeys = all_bibkeys - bibkeys_used
    if refs.entries:
        claims.append(
            f"Reference usage: {len(all_bibkeys) - len(unused_bibkeys)}/{len(all_bibkeys)} "
            "references linked to model elements."
        )
    if unused_bibkeys:
        unused_titles = [r.title for r in refs.entries if r.bibkey in unused_bibkeys and r.title][:3]
        if unused_titles:
            claims.append(
                f"Unused references: {'; '.join(unused_titles)}"
                + (f" (+{len(unused_bibkeys) - 3} more)" if len(unused_bibkeys) > 3 else "")
            )

    return claims


def _extract_answer(model_type: str, paths, *, for_reader: bool = False) -> list[str]:
    """Claims grounding the answer: modelling question + structural insights + findings."""
    from latris.operations.graph_analysis import (
        causal_edges,
        classify_loop,
        compute_centrality,
        find_loops,
        group_loop_mechanisms,
    )

    foundation = load_model(ProjectFoundation, paths.project_yaml)
    substrate = _scoped_substrate(paths, model_type)
    claims = [f"Modelling question: {foundation.statement}"]

    entity_labels = {e.id: e.label for e in substrate.entities}
    # Structural analytics must use causal edges only — decision_rule /
    # governance edges represent policy structure, not feedback mechanism,
    # and including them inflates loop counts (capability-run inflation bug).
    causal = causal_edges(substrate.edges)

    # Key structural insights relevant to answering the question
    if _declares(model_type, "loop_claims") and causal:
        polarity_path = paths.view_attribute_path(model_type, "polarity")
        polarity_map: dict[str, str] = {}
        if polarity_path.exists():
            from latris.schema import PolaritySet

            pol_set = load_model(PolaritySet, polarity_path)
            polarity_map = {e.target_id: e.value for e in pol_set.entries if e.attribute == "polarity"}
        polarity_map = {**_sd_polarity(substrate, paths), **polarity_map}

        loops = find_loops(_feedback(substrate, paths))
        if loops:
            classified = [classify_loop(loop, polarity_map) for loop in loops]
            groups = group_loop_mechanisms(classified)
            r_groups = sum(1 for g in groups if g[0].classification == "R")
            b_groups = sum(1 for g in groups if g[0].classification == "B")
            if r_groups:
                claims.append(f"{r_groups} reinforcing feedback mechanism(s) may drive escalation or growth.")
            if b_groups:
                claims.append(f"{b_groups} balancing feedback mechanism(s) provide natural stabilisation.")

    # Most central nodes as key factors
    if substrate.entities and causal and _centrality_applies(model_type):
        centrality = compute_centrality(substrate.entities, causal)
        top_3 = _leverage_candidates(centrality, causal, _outcome_ids(paths, model_type))[:3]
        if top_3:
            names = [entity_labels.get(c.entity_id, "") for c in top_3]
            claims.append(f"Key factors in the system: {', '.join(names)}.")

    claims.extend(formalisms.claims(model_type, paths, "answer", for_reader=for_reader))

    # Recorded inference findings
    findings = _load_findings(paths, model_type)
    inference = [f for f in findings if f.category == "inference"]
    if inference:
        claims.extend([f.statement for f in inference[:5]])

    return claims


def _extract_implications(model_type: str, paths, *, for_reader: bool = False) -> list[str]:
    """Claims about intervention points — leverage nodes + recommendation findings."""
    from latris.operations.graph_analysis import causal_edges, compute_centrality

    substrate = _scoped_substrate(paths, model_type)
    claims: list[str] = []

    # Centrality is a structural metric — restrict to causal edges so
    # decision_rule / governance edges don't inflate betweenness.
    causal = causal_edges(substrate.edges)

    # In a theory of change the intervention is its activities; what matters is which steps to test.
    plugin = formalisms.get(model_type)
    if plugin and plugin.own_implications:
        claims.extend(formalisms.claims(model_type, paths, "implications", for_reader=for_reader))
    # High-betweenness nodes are intervention leverage points
    elif substrate.entities and causal:
        centrality = compute_centrality(substrate.entities, causal)
        entity_labels = {e.id: e.label for e in substrate.entities}
        top = _leverage_candidates(centrality, causal, _outcome_ids(paths, model_type))[:3]
        if top:
            claims.append(
                "Places to consider acting on: factors many chains of cause and effect run through (leaving out "
                "what the model explains):" if for_reader else
                "Candidate intervention points — factors many causal paths run through "
                "(betweenness; outcomes excluded):"
            )
            for c in top:
                claims.append(f"  - {entity_labels.get(c.entity_id, c.entity_id[:8])}")

    # Recorded recommendation findings
    findings = _load_findings(paths, model_type)
    recs = [f for f in findings if f.category == "recommendations"]
    if recs:
        claims.extend([f.statement for f in recs[:5]])

    if not claims:
        claims = ["Nothing in the model's structure points to a place to act yet." if for_reader else
                  "Model structure identified — interpret centrality and loops to identify intervention points."]
    return claims


def _extract_confidence(model_type: str, paths, *, for_reader: bool = False) -> list[str]:
    """Compute confidence indicators from evidence density and finding maturity."""
    from latris.schema import EvidenceLog

    substrate = _scoped_substrate(paths, model_type)
    evidence_path = paths.evidence_yaml
    evidence = load_model_or_default(EvidenceLog, evidence_path)

    all_ids, noun = coverage_ids(substrate, paths, model_type)
    total_elements = len(all_ids)
    # Links cover an element if at least one Evidence targets it.
    # Supported coverage requires support_verdict == "supports" — i.e. the
    # source was actually read and the claim was backed. Reporting only the
    # linked-percentage rewards title-only citation stuffing.
    linked_elements = len(all_ids & for_ids(evidence, paths, model_type))
    supported_elements = len(all_ids & _supported_ids(evidence, paths, model_type))
    linked_pct = int(100 * linked_elements / max(total_elements, 1))
    supported_pct = int(100 * supported_elements / max(total_elements, 1))

    findings = _load_findings(paths, model_type)
    ladder = Ladder(paths)
    accepted = len([f for f in findings if ladder.accepted(f)])
    total_findings = len(findings)
    maturity_pct = int(100 * accepted / max(total_findings, 1)) if total_findings else 0

    if for_reader:
        return _reader_confidence(noun, total_elements, linked_elements, supported_elements, accepted,
                                  total_findings, _contested(substrate, evidence))
    claims = [
        f"Evidence coverage: {linked_pct}% of {noun} have a source "
        f"({supported_pct}% verified as supporting; "
        f"{linked_pct - supported_pct}% unverified or proposed).",
        f"Findings checked: {accepted}/{total_findings} checked by a person ({maturity_pct}%).",
    ]

    if supported_pct < 50:
        claims.append(
            "Low verified-support coverage — interpretation rests largely on "
            "unverified proposed links and should be treated as preliminary."
        )
    if maturity_pct < 50 and total_findings > 0:
        claims.append("Most findings are still in draft — peer review recommended before reporting.")
    contested = _contested(substrate, evidence)
    if contested:
        claims.append(f"Contested — sources disagree on {len(contested)} {noun if len(contested) != 1 else noun[:-1]}:")
        claims.extend(f"  - {c}" for c in contested[:5])

    return claims


def _extract_open_questions(model_type: str, paths) -> list[str]:
    """Claims from open questions and diagnostic findings."""
    from latris.schema import QuestionLog

    questions_path = paths.questions_yaml
    claims: list[str] = []

    if questions_path.exists():
        log = load_model(QuestionLog, questions_path)
        open_qs = [q for q in log.entries if q.stands]
        if open_qs:
            claims.extend([f"Open question: {q.statement}" for q in open_qs[:6]])

    from latris.schema import ChallengeLog, EvidenceLog

    substrate = _scoped_substrate(paths, model_type)
    if paths.challenges_yaml.exists():
        open_challenges = [c for c in load_model(ChallengeLog, paths.challenges_yaml).entries if c.state == "open"]
        for c in open_challenges[:4]:
            on = f" ({element_names(substrate, [c.target_id])[0]})" if c.target_id else ""
            claims.append(f"Open challenge{on}: {c.statement}")
    if paths.evidence_yaml.exists():
        for contested in _contested(substrate, load_model(EvidenceLog, paths.evidence_yaml))[:4]:
            claims.append(f"Sources disagree — {contested}")

    findings = _load_findings(paths, model_type)
    diagnostics = [f for f in findings if f.category == "diagnostics"]
    if diagnostics:
        claims.extend([f"Diagnostic: {f.statement}" for f in diagnostics[:4]])

    if not claims:
        claims = ["No open questions, challenges or diagnostic issues recorded."]
    return claims


# ── Helpers ─────────────────────────────────────────────────────────────


def _find_section(store: InterpretationStore, section_id: str) -> InterpretSection:
    """Find a section by ID or raise ValueError."""
    for section in store.sections:
        if section.id == section_id:
            return section
    raise ValueError(f"Interpretation section not found: {section_id!r}")


def resolve_section(
    query: str, *, model_type: str | None = None, root: Path | None = None
) -> InterpretSection:
    """Find a section by ID, ID prefix, or section type (e.g. ``answer_to_question``).

    A section type is ambiguous when several model types have one; pass
    ``model_type`` to pick.
    """
    store = load_interpretation(root=root)
    if not store.sections:
        raise ValueError("no interpretation sections — run `latris interpret initialise` first")
    candidates = [s for s in store.sections if model_type is None or s.model_type == model_type]
    if model_type is not None and not any(s.section_type == query or s.id == query for s in candidates):
        # A model-wide section answers for every type ("answer_to_question" with --model-type sd).
        candidates = [s for s in store.sections if s.model_type == MODEL_WIDE] or candidates
    for s in candidates:
        if s.id == query:
            return s
    by_type = [s for s in candidates if s.section_type == query]
    by_prefix = [s for s in candidates if len(query) >= 8 and s.id.startswith(query)]
    matches = by_type or by_prefix
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        kinds = ", ".join(sorted({s.model_type for s in matches}))
        raise ValueError(f"{query!r} matches sections for several model types ({kinds}) — pass --model-type")
    known = ", ".join(sorted({s.section_type for s in candidates}))
    raise ValueError(f"no interpretation section {query!r}. Sections: {known}")
