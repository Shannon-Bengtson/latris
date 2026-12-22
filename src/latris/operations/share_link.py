"""A link that carries the model: ``latris link``.

Agents in sandboxes often can't reach any server but a package index, yet
they can always write a link into the conversation. ``make_link`` turns the
project into a build spec (the ``latris build --spec`` format), compresses
it, and puts it in the fragment of an app.latris.app URL. Opening the link
loads the model into the Latris app as a hosted report the person can share
and save. Nothing is sent anywhere by this command; the fragment (after
``#``) also isn't sent to a server when the link is merely shared.

The copy carries the model, its citations with the checks made of them,
the source extracts those checks quote, findings (as proposed), open
challenges, and interpretation prose with the claims it was written
against. Opening it re-verifies each carried quote (``build._carry_check``)
and marks prose out of date where the copy's claims differ. Not carried:
the git history, full texts and finding approvals (docs/engineering/SHARE_LINK.md). Closed entries,
sign-offs and the origins that differ from the spec's are carried (``operations/spec_carried.py``).

Payload: JSON ``{"v": 2, "name", "question", "model_type", "spec"}``,
raw-DEFLATE compressed, base64url without padding.
"""

from __future__ import annotations

import base64
import json
import os
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from latris.operations import formalisms
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import load_model, load_model_or_default
from latris.schema import (
    AssumptionLog,
    ChallengeLog,
    ConfidenceSet,
    DecisionLog,
    DescriptionSet,
    EvidenceLog,
    ProjectFoundation,
    QuestionLog,
    ReferenceLibrary,
    Substrate,
)
from latris.schema.build_spec import (
    BuildSpec,
    SpecAssumption,
    SpecChallenge,
    SpecCheck,
    SpecCitation,
    SpecContext,
    SpecDecision,
    SpecFactor,
    SpecFinding,
    SpecInterpretation,
    SpecLink,
    SpecQuestion,
    SpecSource,
)
from latris.schema.project import DEFAULT_PROBABILITY_SCALE
from latris.schema.references import SNAPSHOT_EXTRACT_MAX

APP_URL_ENV = "LATRIS_APP_URL"
DEFAULT_APP_URL = "https://app.latris.app"
PAYLOAD_VERSION = 2  # 2: citations carry their checks, sources their extracts, prose its claims
_READABLE_VERSIONS = (None, 1, 2)
# Links longer than this get unwieldy in chat; past it, suggest `latris sync share`.
COMFORTABLE_LINK_CHARS = 30_000
MAX_PAYLOAD_BYTES = 400_000  # decompressed; the server refuses more


class LinkPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    v: int = PAYLOAD_VERSION
    name: str
    question: str
    # A wire-format default, not a claim about untyped projects: links leave out values equal to their default,
    # so every causal-loop-diagram link already in circulation carries no model_type. ``make_link`` refuses a
    # project with no model type rather than send it under this one.
    model_type: str = "cld"
    # Every model type the project uses, when it's more than ``model_type`` alone (e.g. a bow-tie with
    # its event trees); empty means just ``model_type``, as links made before this field read.
    model_types: list[str] = Field(default_factory=list)
    spec: BuildSpec


@dataclass(frozen=True)
class ShareLink:
    url: str
    chars: int
    factors: int
    links: int
    long: bool  # past COMFORTABLE_LINK_CHARS
    # What the link had to leave out to fit (MAX_PAYLOAD_BYTES), in words; empty when it carries everything.
    left_out: tuple[str, ...] = ()


def spec_data(spec: BuildSpec) -> dict:
    """A build spec as the JSON ``latris build --spec`` reads (aliases, nothing empty or left at its default)."""
    return spec.model_dump(mode="json", by_alias=True, exclude_none=True, exclude_defaults=True)


def _require_unique_labels(substrate: Substrate) -> None:
    """The spec names factors by label, so labels must be unique."""
    seen: set[str] = set()
    for e in substrate.entities:
        if e.label.casefold() in seen:
            raise ValueError(f"two factors are both called {e.label!r}; rename one before making a link")
        seen.add(e.label.casefold())


def _namer(substrate: Substrate, labels: dict[str, str], tests: dict[str, str] | None = None
           ) -> Callable[[str | None], str | None]:
    """How the spec names a target: a factor by its label, a link as ``from -> to``, and what else the
    spec carries by its place or name (``tests``: id → ``tests[2]``, ``findings[1]``, ``scenario: Flood``)."""
    edges = {e.id: e for e in substrate.edges}

    def name(target_id: str | None) -> str | None:
        if target_id is None:
            return None
        if target_id in labels:
            return labels[target_id]
        if tests and target_id in tests:
            return tests[target_id]
        edge = edges.get(target_id)
        return f"{labels[edge.from_id]} -> {labels[edge.to_id]}" if edge else None

    return name


def _spec_map(paths: ProjectPaths, substrate: Substrate, labels: dict[str, str], spec_origin: str | None,
              spec_by: str | None) -> tuple[list[SpecFactor], list[SpecLink], list[SpecSource]]:
    """The factors and links with what is said about them, and the sources they cite."""
    descriptions = {e.target_id: e.value
                    for e in load_model_or_default(DescriptionSet, paths.descriptions_yaml).entries}
    confidence = {e.target_id: e.value for e in load_model_or_default(ConfidenceSet, paths.confidence_yaml).entries}
    polarity = {
        e.target_id: e
        for e in formalisms.link_values(paths, "polarity").entries
        if e.attribute == "polarity"
    }
    weights = {e.target_id: e.value for e in formalisms.link_values(paths, "weight").entries}
    evidence = load_model_or_default(EvidenceLog, paths.evidence_yaml).citations

    def own(thing: Any) -> Any:
        """A thing's origin, said only when it isn't the spec's."""
        return thing.origin if thing.origin != spec_origin else None

    def cites(target_id: str, *, against: bool) -> list[str | SpecCitation]:
        """Each source cited on the target, with the check made of it (by its key alone when unchecked)."""
        out: dict[str, str | SpecCitation] = {}
        for e in evidence:
            if e.target_id != target_id or e.is_against != against:
                continue
            by = e.author.name if e.author.name != spec_by else None
            if e.support_verdict != "unverified" and not isinstance(out.get(e.bibkey), SpecCitation):
                out[e.bibkey] = SpecCitation(key=e.bibkey, origin=own(e), by=by,
                                             check=SpecCheck(verdict=e.support_verdict, quote=e.quote,
                                                             checked=formalisms.spec_check_of(e)))
            else:
                out.setdefault(e.bibkey, SpecCitation(key=e.bibkey, origin=own(e), by=by) if own(e) or by
                               else e.bibkey)
        return list(out.values())

    factors = [
        SpecFactor(
            label=e.label, kind=e.kind, description=descriptions.get(e.id),
            sources=cites(e.id, against=False), contradicts=cites(e.id, against=True),
            origin=own(e), checked=formalisms.spec_check_of(e),
        )
        for e in substrate.entities
    ]
    links = []
    for edge in substrate.edges:
        pol = polarity.get(edge.id)
        links.append(SpecLink.model_validate({
            "from": labels[edge.from_id], "to": labels[edge.to_id], "kind": edge.kind,
            "polarity": pol.value if pol and pol.value in ("+", "-") else None,
            "rationale": pol.rationale if pol else None,
            "weight": weights.get(edge.id), "description": descriptions.get(edge.id),
            "confidence": confidence.get(edge.id),
            "sources": cites(edge.id, against=False), "contradicts": cites(edge.id, against=True),
            "origin": own(edge), "checked": formalisms.spec_check_of(edge),
        }))
    sources = [
        SpecSource(
            key=r.bibkey, title=r.title, authors=list(r.authors), year=r.year, container=r.container,
            doi=r.doi, url=r.url, notes=r.notes, cited_via=r.cited_via, origin=own(r),
            checked=formalisms.spec_check_of(r), **_extract(r),
        )
        for r in load_model_or_default(ReferenceLibrary, paths.references_yaml).entries
    ]
    return factors, links, sources


def _extract(reference) -> dict[str, Any]:  # noqa: ANN001
    """The passage held for a source, so the copy can look a carried check's quote up in it."""
    snap = reference.source_snapshot
    if snap is None or not (snap.extract or "").strip() or len(snap.extract) > SNAPSHOT_EXTRACT_MAX:
        return {}
    if not (snap.retrieval_url or reference.url or reference.doi):
        return {}  # a build needs to say where an extract came from
    return {"extract": snap.extract, "extract_url": snap.retrieval_url or None, "extract_kind": snap.kind}


def _spec_records(paths: ProjectPaths, model_type: str | None, name: Callable[[str | None], str | None]
                  ) -> dict[str, Any]:
    """Assumptions, open questions, findings, open challenges, decisions and interpretation, as spec fields."""
    from latris.operations.findings import list_findings
    from latris.operations.interpret import load_interpretation
    from latris.operations.spec_carried import spec_closed, spec_signoffs

    return {
        "assumptions": [
            SpecAssumption(text=a.statement, target=name(a.target_id), rationale=a.rationale, origin=a.origin,
                           by=a.author.name, closed=spec_closed(a))
            for a in load_model_or_default(AssumptionLog, paths.assumptions_yaml).entries
        ],
        "questions": [SpecQuestion(text=q.statement, origin=q.origin, by=q.author.name, closed=spec_closed(q))
                      for q in load_model_or_default(QuestionLog, paths.questions_yaml).entries],
        "signoffs": spec_signoffs(paths, name),
        "findings": [
            SpecFinding(
                statement=f.statement, category=f.category, detail=f.detail,
                targets=[n for n in (name(t) for t in f.target_ids) if n],
                origin=f.origin, checked=formalisms.spec_check_of(f),
            )
            for f in (list_findings(model_type=model_type, root=paths.root) if model_type else [])
        ],
        "challenges": [
            SpecChallenge(statement=c.statement, target=name(c.target_id), origin=c.origin, by=c.author.name,
                          closed=spec_closed(c))
            for c in load_model_or_default(ChallengeLog, paths.challenges_yaml).entries
        ],
        "decisions": [
            SpecDecision(statement=d.statement, rationale=d.rationale, target=name(d.target_id), origin=d.origin,
                         by=d.author.name, closed=spec_closed(d))
            for d in load_model_or_default(DecisionLog, paths.decisions_yaml).entries
        ],
        "interpretation": [
            SpecInterpretation(
                section=s.section_type, prose=s.prose, by="human" if s.generation_state == "edited" else "ai",
                written_against=list(s.claims_at_generation),
            )
            for s in load_interpretation(root=paths.root).sections
            if s.model_type == model_type and s.prose.strip()
        ],
    }


def _spec_outcome(paths: ProjectPaths, model_type: str | None, labels: dict[str, str]) -> str | None:
    plugin = formalisms.get(model_type)
    # Only a type that takes an outcome (SD, the causal types, ToC, …) writes one; an event tree's end
    # states are its outcomes but aren't given as a spec's ``outcome``.
    outcome_ids = sorted(plugin.outcome_ids(paths)) if plugin and plugin.outcome_role else []
    return next((labels[i] for i in outcome_ids if i in labels), None)


def _spec_origin(substrate: Substrate):  # noqa: ANN202
    """The spec's own origin, for what states none (roles, gates, settings): the one most of the model's
    factors and links have."""
    from collections import Counter

    counts = Counter(x.origin for x in [*substrate.entities, *substrate.edges])
    return counts.most_common(1)[0][0] if counts else None


def _spec_by(paths: ProjectPaths) -> str | None:
    """The person most of the model's citations were attached by: the one a citation that names nobody is
    taken to be from."""
    from collections import Counter

    counts = Counter(e.author.name for e in load_model_or_default(EvidenceLog, paths.evidence_yaml).citations)
    return counts.most_common(1)[0][0] if counts else None


def _spec_context(foundation: ProjectFoundation) -> SpecContext | None:
    context = SpecContext(
        background=foundation.background or None, audience=foundation.audience or None,
        boundary=foundation.boundary or None, exclusions=foundation.exclusions or None,
        intuition=foundation.predictions or None,
        probability_scale=(foundation.probability_scale
                           if foundation.probability_scale != DEFAULT_PROBABILITY_SCALE else None),
    )
    return context if context.model_dump(exclude_none=True) else None


def export_spec(*, model_type: str | None = None, root: Path | None = None) -> tuple[ProjectFoundation, BuildSpec]:
    """The project as a build spec — the inverse of ``latris build``."""
    paths = require_project(root)
    foundation = load_model(ProjectFoundation, paths.project_yaml)
    if model_type and formalisms.get(model_type) is None:
        known = ", ".join(sorted(f.model_type for f in formalisms.all_formalisms()))
        raise ValueError(f"unknown model type {model_type[:60]!r}. Model types: {known}")
    # No model type chosen: the spec is the model map alone (factors, links, sources), not read as any type.
    model_type = model_type or next(iter(foundation.selected_model_types), None)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    labels = {e.id: e.label for e in substrate.entities}
    _require_unique_labels(substrate)
    spec_origin, spec_by = _spec_origin(substrate), _spec_by(paths)
    factors, links, sources = _spec_map(paths, substrate, labels, spec_origin, spec_by)
    blocks = {f.spec_field: f.spec_export(paths, labels)
              for f in formalisms.all_formalisms() if f.spec_field and f.spec_export is not None}
    carried: list[str] = []  # the ids of the tests the spec carries, in its order
    tests = _export_tests(paths, model_type, labels, carried)
    kept: list[str] = []  # the ids of the decision thresholds it carries, in its order
    thresholds = _export_thresholds(paths, foundation, labels, spec_origin, spec_by, kept)
    from latris.operations.spec_carried import stated_origins

    spec = BuildSpec(
        model_type=model_type, made_in=foundation.name or paths.root.name, origin=spec_origin, by=spec_by,
        context=_spec_context(foundation),
        outcome=_spec_outcome(paths, model_type, labels), factors=factors, links=links, sources=sources,
        **_spec_records(paths, model_type, _namer(substrate, labels, {
            **{t: f"tests[{i}]" for i, t in enumerate(carried, 1)},
            **{t: f"thresholds[{i}]" for i, t in enumerate(kept, 1)}, **_carried_names(paths, model_type)})),
        thresholds=thresholds, tests=tests, origins=stated_origins(paths, _namer(substrate, labels), spec_origin),
        analyses=_export_analyses(paths), carried_results=_export_carried(paths),
        **blocks,
    )
    return foundation, spec


def _export_thresholds(paths: ProjectPaths, foundation: ProjectFoundation, labels: dict[str, str],
                       spec_origin: str | None, spec_by: str | None, kept: list[str]) -> list[Any]:
    """The decision thresholds, naming each one's factor by its label, with the sources cited for it. One
    whose factor is no longer in the model stays behind: a spec has no factor to say it is about."""
    from latris.schema.build_spec import SpecThreshold

    evidence = load_model_or_default(EvidenceLog, paths.evidence_yaml).citations

    def cites(target_id: str, *, against: bool) -> list[str | SpecCitation]:
        out: dict[str, str | SpecCitation] = {}
        for e in evidence:
            if e.target_id != target_id or e.is_against != against:
                continue
            origin = e.origin if e.origin != spec_origin else None
            by = e.author.name if e.author.name != spec_by else None
            if e.support_verdict != "unverified":
                out[e.bibkey] = SpecCitation(key=e.bibkey, origin=origin, by=by,
                                             check=SpecCheck(verdict=e.support_verdict, quote=e.quote))
            else:
                out.setdefault(e.bibkey, SpecCitation(key=e.bibkey, origin=origin, by=by) if origin or by
                               else e.bibkey)
        return list(out.values())

    out = []
    for t in foundation.decision_thresholds:
        if t.factor_id not in labels:
            continue
        out.append(SpecThreshold(
            factor=labels[t.factor_id], direction=t.direction, value=t.value, units=t.units or None, time=t.time,
            description=t.description or None, sources=cites(t.id, against=False),
            contradicts=cites(t.id, against=True), origin=t.origin, by=t.author.name, **formalisms.spec_checks(t),
        ))
        kept.append(t.id)
    return out


def _carried_names(paths: ProjectPaths, model_type: str | None) -> dict[str, str]:
    """How an entry names a finding or a saved scenario the spec carries, by its ID."""
    from latris.operations.findings import list_findings
    from latris.operations.scenarios import saved
    from latris.schema.build_spec import SPEC_SCENARIO

    if not model_type:
        return {}
    out = {f.id: f"findings[{i}]" for i, f in enumerate(list_findings(model_type=model_type, root=paths.root), 1)}
    out.update({s.id: SPEC_SCENARIO + s.name for mt, s in saved(paths) if mt == model_type})
    return out


def _stays_behind(t, labels: dict[str, str], scenario_names: dict[str, str]) -> bool:  # noqa: ANN001
    """Whether a spec leaves this test out."""
    from latris.operations.predictors import MODEL

    if t.retired is not None or t.origin == "computed" or t.other is not None or t.data is not None \
            or t.independence is not None or t.refutation is not None or t.library is not None:
        # A retired test stays behind, Latris's own checks are made afresh on the copy, a test of two
        # model types has nothing to run on in a spec, which carries one, and a test against data reads
        # a dataset the copy may not hold. A library model's check reads results the copy hasn't run.
        return True
    if any(x.target_id != MODEL and x.target_id not in labels
           for x in (t.observe, t.criterion.than, t.setup.sweep, *t.setup.changes) if x is not None):
        return True  # it names a factor the model no longer has
    return bool(t.setup.scenario) and t.setup.scenario not in scenario_names  # its scenario is no longer saved


def _export_tests(paths: ProjectPaths, model_type: str | None, labels: dict[str, str],
                  carried: list[str] | None = None) -> list[Any]:
    """The active tests of this model type, naming factors by label. Their runs stay behind: the copy runs
    them on the model it builds."""
    from latris.operations import model_tests
    from latris.operations.predictors import MODEL
    from latris.schema.build_spec import SpecTest

    def named(part: Any) -> dict[str, Any] | None:
        if part is None:
            return None
        said = part.model_dump(exclude_none=True)
        target = said.pop("target_id")
        return {"target": target if target == MODEL else labels[target], **said}

    from latris.operations import provenance as entries
    from latris.schema.provenance import Evidence

    cited = {e.target_id: e.bibkey for e in reversed(entries.load_entries(paths, Evidence).entries)
             if e.attribute == "criterion" and e.stance == "for"}
    from latris.operations.scenarios import saved

    scenario_names = {s.id: s.name for mt, s in saved(paths) if mt == model_type}
    out = []
    for t in model_tests.load(paths).tests:
        c = t.criterion
        if t.model_type != model_type or _stays_behind(t, labels, scenario_names):
            continue
        tolerance = (f"{c.tolerance * 100:g}%" if c.tolerance_relative else c.tolerance) \
            if c.tolerance is not None else None
        out.append(SpecTest.model_validate({k: v for k, v in {
            "kind": t.kind, "statement": None if model_tests.written_for_them(t, paths) else t.statement,
            "observe": named(t.observe), "scenario": scenario_names.get(t.setup.scenario or ""),
            "changes": [named(x) for x in t.setup.changes], "sweep": named(t.setup.sweep),
            "expect": c.expect, "min": c.min, "max": c.max, "equals": c.equals, "tolerance": tolerance,
            "rank": c.rank, "than": named(c.than), "choice": c.choice, "source": cited.get(t.id),
            "rationale": t.rationale or "", "origin": t.origin, "by": t.author.name, **formalisms.spec_checks(t),
        }.items() if v is not None}))
        if carried is not None:
            carried.append(t.id)
    return out


def _export_analyses(paths):  # noqa: ANN001, ANN202
    """Analyses the link re-runs when it opens — all but those reading a dataset (carried instead)."""
    from latris.operations.analysis_replay import definitions
    from latris.operations.analysis_results import result_surfaces

    dataset_kinds = {r.analysis for r in result_surfaces() if r.needs_dataset}
    return [a for a in definitions(root=paths.root) if a.kind not in dataset_kinds]


def _export_carried(paths):  # noqa: ANN001, ANN202
    from latris.operations.carried_results import export_carried

    return export_carried(root=paths.root)


def encode_payload(payload: LinkPayload) -> str:
    raw = payload.model_dump_json(exclude_none=True, exclude_defaults=True, by_alias=True).encode("utf-8")
    comp = zlib.compressobj(level=9, wbits=-15)
    packed = comp.compress(raw) + comp.flush()
    return base64.urlsafe_b64encode(packed).rstrip(b"=").decode("ascii")


def decode_payload(text: str, *, max_bytes: int = MAX_PAYLOAD_BYTES) -> LinkPayload:
    """Unpack a link fragment; ValueError on anything malformed or oversized."""
    text = text.strip().lstrip("#")
    try:
        packed = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
        dec = zlib.decompressobj(wbits=-15)
        raw = dec.decompress(packed, max_bytes + 1)
    except (ValueError, zlib.error) as exc:
        raise ValueError("this isn't a Latris model link") from exc
    if len(raw) > max_bytes or dec.unconsumed_tail:
        raise ValueError("the model in this link is too large")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ValueError("this isn't a Latris model link") from exc
    if not isinstance(data, dict) or data.get("v") not in _READABLE_VERSIONS:
        raise ValueError("this link was made by a newer Latris; update the app")
    return LinkPayload.model_validate(data)


def make_link(
    *, model_type: str | None = None, app_url: str | None = None, root: Path | None = None
) -> ShareLink:
    foundation, spec = export_spec(model_type=model_type, root=root)
    paths = require_project(root)
    primary = spec.model_type
    if not primary:
        # The app draws a shared report by its model type; a model map with none isn't sent as a causal loop
        # diagram it never claimed to be.
        raise ValueError("this project has no model type yet, and a shared report is drawn by its model type: "
                         "choose one first (`latris project select-models <type>`; `latris capabilities` "
                         "lists them)")
    others = [mt for mt in foundation.selected_model_types if mt != primary]
    payload = LinkPayload(
        name=foundation.name or paths.root.name, question=foundation.statement,
        model_type=primary, model_types=[primary, *others] if others else [], spec=spec,
    )
    left_out: tuple[str, ...] = ()
    if _raw_size(payload) > MAX_PAYLOAD_BYTES:
        # The source texts are the bulk; without them a carried check couldn't be confirmed, so both go,
        # and the copy's prose shows as out of date wherever it relied on them.
        payload = payload.model_copy(update={"spec": _without_extracts(spec)})
        left_out = ("the source texts and the checks of sources made against them",)
        if _raw_size(payload) > MAX_PAYLOAD_BYTES:
            raise ValueError("this model is too large for a link, even without its source texts; share the "
                             "project itself with `latris sync share`")
    base = (app_url or os.environ.get(APP_URL_ENV) or DEFAULT_APP_URL).rstrip("/")
    url = f"{base}/open#{encode_payload(payload)}"
    return ShareLink(
        url=url, chars=len(url), factors=len(spec.factors), links=len(spec.links),
        long=len(url) > COMFORTABLE_LINK_CHARS, left_out=left_out,
    )


def _raw_size(payload: LinkPayload) -> int:
    return len(payload.model_dump_json(exclude_none=True, exclude_defaults=True, by_alias=True).encode("utf-8"))


def _without_extracts(spec: BuildSpec) -> BuildSpec:
    def bare(items: list[str | SpecCitation]) -> list[str | SpecCitation]:
        return [c.key if isinstance(c, SpecCitation) and c.notes is None else
                c.model_copy(update={"check": None}) if isinstance(c, SpecCitation) else c for c in items]

    return spec.model_copy(update={
        "sources": [s.model_copy(update={"extract": None, "extract_url": None}) for s in spec.sources],
        "factors": [f.model_copy(update={"sources": bare(f.sources), "contradicts": bare(f.contradicts)})
                    for f in spec.factors],
        "links": [k.model_copy(update={"sources": bare(k.sources), "contradicts": bare(k.contradicts)})
                  for k in spec.links],
    })
