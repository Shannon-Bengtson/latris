"""Build a model from a spec file in one commit (``latris build --spec``).

The spec is checked in full before anything is written — every link end,
citation, target and the outcome must name a factor, link or source that
exists in the project or in the spec — so a mistake leaves the project
untouched. The writes then run through the normal operations inside one
``batch()``, so the result is identical to issuing the commands one by one,
as one commit.

Links are named by their ends, ``"From -> To"``, wherever a spec entry
targets one (assumptions, findings, challenges).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import ConfigDict, with_config

from latris.diff.semantic import SemanticEvent
from latris.operations import formalisms
from latris.operations.batch import batch
from latris.repo import git
from latris.repo.project import require_project
from latris.repo.yaml_io import load_model, load_model_from_string, load_model_or_default
from latris.schema import ProjectFoundation, ReferenceLibrary, Substrate
from latris.schema.build_spec import (
    LINK_ARROWS,
    BuildSpec,
    SpecAssumption,
    SpecCheck,
    SpecCitation,
    SpecQuestion,
    spec_place,
    spec_scenario,
)
from latris.schema.common import stamped_as
from latris.schema.model_types import default_edge_kind
from latris.schema.references import SNAPSHOT_EXTRACT_MAX

if TYPE_CHECKING:
    from latris.repo.layout import ProjectPaths
    from latris.schema.build_spec import SpecLink
    from latris.schema.imports import ImportKind


@with_config(ConfigDict(json_schema_serialization_defaults_required=True))  # every field is sent
@dataclass
class BuildResult:
    factors: int = 0
    # With existing="reuse": what was already in the project and used as it is (not added again)
    reused_factors: int = 0
    reused_links: int = 0
    reused_sources: int = 0
    links: list[dict[str, str]] = field(default_factory=list)
    sources: int = 0
    citations: int = 0
    assumptions: int = 0
    questions: int = 0
    findings: int = 0
    challenges: int = 0
    decisions: int = 0
    signoffs: int = 0
    thresholds: int = 0  # decision thresholds recorded
    tests: list[str] = field(default_factory=list)  # ids of the tests recorded
    tests_summary: str = ""  # where they stand once run: "3 tests: 2 passed, 1 failed."
    interpretation: int = 0
    parameters: int = 0  # SD/BN roles, values, equations, tables, uncertainty ranges, scenarios
    analyses: list[str] = field(default_factory=list)  # run ids of the analyses replayed after building
    carried: list[str] = field(default_factory=list)  # run ids of results carried as the sender's
    # Checks of citations a share link carried from the original model: kept, and dropped (back to
    # unchecked) because the quote they rest on isn't in the text this build holds for the source.
    carried_checks: int = 0
    dropped_checks: int = 0
    outcome: str | None = None
    notes: list[str] = field(default_factory=list)  # parts that couldn't be applied, and why
    info: list[str] = field(default_factory=list)  # what applying the values tells you (formalisms' spec_info)
    missing_extras: bool = False  # an analysis couldn't run because an optional part isn't installed
    commit_sha: str = ""


CARRIED_CHECK_NOTE = "carried over from the original model by a share link"
CARRIED_QUOTE_NOTE = "; its quote was found in the source text this copy holds"


def load_spec(text: str) -> BuildSpec:
    """Parse a YAML or JSON spec (JSON is valid YAML)."""
    return load_model_from_string(BuildSpec, text)


def _citations(items: list[str | SpecCitation]) -> list[SpecCitation]:
    return [SpecCitation(key=c) if isinstance(c, str) else c for c in items]


def _assumptions(items: list[str | SpecAssumption]) -> list[SpecAssumption]:
    return [SpecAssumption(text=a) if isinstance(a, str) else a for a in items]


def split_link(name: str) -> tuple[str, str] | None:
    """``"A -> B"`` → ``("A", "B")``; None when ``name`` isn't a link."""
    for arrow in LINK_ARROWS:
        if arrow in name:
            a, b = name.split(arrow, 1)
            return a.strip(), b.strip()
    return None


def _check(
    spec: BuildSpec, substrate: Substrate, ref_keys: set[str], model_type: str | None, *, reuse: bool = False
) -> None:
    """Raise ValueError listing every reference the spec can't resolve. With ``reuse``, a factor, link or
    source already in the project is fine (it is used as it is); otherwise it is refused."""
    check = _SpecCheck(spec, substrate, ref_keys, reuse)
    check.sources()
    check.factors()
    check.links()
    check.citations()
    check.context()
    check.outcome(model_type)
    for plugin in formalisms.all_formalisms():
        block = getattr(spec, plugin.spec_field) if plugin.spec_field else None
        if block is not None:
            check.problems += plugin.spec_check(block, check.known_factor, spec.outcome)
    check.targets()
    check.interpretation()
    if check.problems:
        raise ValueError("the spec has problems, nothing was changed:\n- " + "\n- ".join(check.problems))


class _SpecCheck:
    """The checks of a spec against the project, each adding to ``problems`` in the order it is run."""

    def __init__(self, spec: BuildSpec, substrate: Substrate, ref_keys: set[str], reuse: bool) -> None:
        self.spec = spec
        self.substrate = substrate
        self.ref_keys = ref_keys
        self.reuse = reuse
        self.problems: list[str] = []
        self.existing = {e.label.casefold() for e in substrate.entities} | {e.id for e in substrate.entities}
        self.spec_labels = [f.label for f in spec.factors]
        self._known = self.existing | {label.casefold() for label in self.spec_labels}
        self.keys = ref_keys | {s.key for s in spec.sources}
        self.labels = {e.id: e.label.casefold() for e in substrate.entities}
        self.link_pairs = {(self.labels.get(e.from_id), self.labels.get(e.to_id)) for e in substrate.edges} | {
            (link.from_.casefold(), link.to.casefold()) for link in spec.links
        }

    def known_factor(self, name: str) -> bool:
        """Is *name* a factor in the project or the spec (by label, any case, or by id)?"""
        return name.casefold() in self._known or name in self._known

    def _target(self, where: str, name: str | None) -> None:
        """*name* must be a factor, or a link written ``A -> B``."""
        if name is None:
            return
        place = spec_place(name)
        if place is not None:
            have = len(getattr(self.spec, place[0]))
            if not 1 <= place[1] <= have:
                self.problems.append(f"{where}: the spec has no {name} (it has {have} {place[0]})")
            return
        if spec_scenario(name) is not None:
            return  # found when the entry is recorded, once the model's scenarios are saved
        ends = split_link(name)
        if ends is None:
            if not self.known_factor(name):
                self.problems.append(f"{where}: no factor named {name!r}")
        elif (ends[0].casefold(), ends[1].casefold()) not in self.link_pairs:
            self.problems.append(f"{where}: no link {name!r}")

    def sources(self) -> None:
        from latris.operations.references import _clean_doi

        problems = self.problems
        for s in self.spec.sources:
            if s.extract and len(s.extract) > SNAPSHOT_EXTRACT_MAX:
                problems.append(
                    f"source {s.key!r}: extract is {len(s.extract)} characters (limit {SNAPSHOT_EXTRACT_MAX}); "
                    "keep the passage that bears on the claim"
                )
            if s.extract and not (s.extract_url or s.url or s.doi):
                problems.append(f"source {s.key!r}: an extract needs extract_url (or the source's url or doi)")
            if s.cited_via and (s.cited_via == s.key or s.cited_via not in self.keys):
                problems.append(f"source {s.key!r}: cited_via {s.cited_via!r} isn't another source")
            try:
                _clean_doi(s.doi)
            except ValueError as exc:
                problems.append(f"source {s.key!r}: {exc}")

    def factors(self) -> None:
        """Factors listed twice, and factors and sources the project already has."""
        spec_labels = self.spec_labels
        dupes = sorted({x for x in spec_labels if spec_labels.count(x) > 1})
        if dupes:
            self.problems.append(f"factor listed twice: {', '.join(dupes)}")
        clash = sorted(label for label in spec_labels if label.casefold() in self.existing)
        if clash and not self.reuse:
            self.problems.append(f"factor already in the project: {', '.join(clash)}")
        have = sorted(s.key for s in self.spec.sources if s.key in self.ref_keys)
        if have and not self.reuse:
            self.problems.append(f"source already in the project: {', '.join(have)}")

    def links(self) -> None:
        spec, labels, problems = self.spec, self.labels, self.problems
        for i, link in enumerate(spec.links, 1):
            for end in (link.from_, link.to):
                if not self.known_factor(end):
                    problems.append(f"link {i}: no factor named {end!r}")
            if link.from_.casefold() == link.to.casefold():
                problems.append(f"link {i}: a factor can't link to itself")
        # Reusing, a link already in the project is fine; only one listed twice in the spec is a problem.
        seen_links = (
            set() if self.reuse
            else {(labels.get(e.from_id), labels.get(e.to_id), e.kind) for e in self.substrate.edges}
        )
        for i, link in enumerate(spec.links, 1):
            key = (link.from_.casefold(), link.to.casefold(), link.kind or "causal")  # kinds are filled by now
            if key in seen_links:
                problems.append(f"link {i}: {link.from_} -> {link.to} ({link.kind}) is already a link")
            seen_links.add(key)

    def context(self) -> None:
        scale = self.spec.context.probability_scale if self.spec.context else None
        if scale:
            from latris.operations import reader

            if scale not in reader.SCALES:
                self.problems.append(f"context: no probability scale is called {scale!r}; the scales are: "
                                     f"{', '.join(reader.SCALES)}")

    def citations(self) -> None:
        spec = self.spec
        for where, items in [(f"factor {f.label!r}", f.sources + f.contradicts) for f in spec.factors] + [
            (f"link {i}", link.sources + link.contradicts) for i, link in enumerate(spec.links, 1)
        ]:
            for c in _citations(items):
                if c.key not in self.keys:
                    self.problems.append(f"{where}: no source with key {c.key!r} (add it under sources)")
        for i, t in enumerate(spec.thresholds, 1):
            if not self.known_factor(t.factor):
                self.problems.append(f"thresholds[{i}]: no factor named {t.factor!r}")
            for c in _citations(t.sources + t.contradicts):
                if c.key not in self.keys:
                    self.problems.append(f"thresholds[{i}]: no source with key {c.key!r} (add it under sources)")

    def outcome(self, model_type: str | None) -> None:
        spec, problems = self.spec, self.problems
        if model_type is None:
            needs = [name for name, given in (("outcome", spec.outcome), ("findings", spec.findings),
                                              ("interpretation", spec.interpretation), ("tests", spec.tests))
                     if given]
            if needs:
                problems.append(f"{', '.join(needs)}: no model type to read {'it' if len(needs) == 1 else 'them'} "
                                "by. Add `model_type:` to the spec, or choose one first "
                                "(`latris project select-models <type>`)")
            return
        if spec.outcome and not self.known_factor(spec.outcome):
            problems.append(f"outcome: no factor named {spec.outcome!r}")
        if spec.outcome:
            from latris.schema.model_types import get_model_type, list_model_types

            plugin = formalisms.get(model_type)
            allowed = get_model_type(model_type).allowed_roles
            if plugin and plugin.outcome_role is None:
                problems.append(f"outcome: {plugin.outcome_refusal}")
            elif not plugin and allowed and "outcome" not in allowed:
                takes = sorted({f.model_type for f in formalisms.all_formalisms() if f.outcome_role}
                               | {m.id for m in list_model_types() if "outcome" in m.allowed_roles})
                problems.append(f"outcome: {model_type} has no outcome role ({', '.join(takes)} do)")

    def targets(self) -> None:
        """What assumptions, findings, challenges and decisions say they are about."""
        spec = self.spec
        for i, a in enumerate(_assumptions(spec.assumptions), 1):
            self._target(f"assumption {i}", a.target)
        for i, f in enumerate(spec.findings, 1):
            for t in f.targets:
                self._target(f"finding {i}", t)
        for i, c in enumerate(spec.challenges, 1):
            self._target(f"challenge {i}", c.target)
        for i, d in enumerate(spec.decisions, 1):
            self._target(f"decision {i}", d.target)

    def interpretation(self) -> None:
        from latris.operations.interpret_registry import INTERPRET_SECTION_REGISTRY

        for item in self.spec.interpretation:
            if item.section not in INTERPRET_SECTION_REGISTRY:
                self.problems.append(
                    f"interpretation: no section {item.section!r} "
                    f"(one of: {', '.join(sorted(INTERPRET_SECTION_REGISTRY))})"
                )


def _existing_citations(paths) -> set[tuple[str, str, str]]:
    """(target, attribute, source key) of every citation already in the project."""
    from latris.schema import EvidenceLog

    if not paths.evidence_yaml.exists():
        return set()
    store = load_model(EvidenceLog, paths.evidence_yaml)
    return {(e.target_id, e.attribute, e.bibkey) for e in store.citations}


def _link_values(edge_id: str, paths) -> set[str]:
    """Which of a link's values (polarity, weight, description, confidence) it already has."""
    from latris.operations.attributes import get_attribute

    has = {a for a in ("description", "confidence") if get_attribute(edge_id, a, root=paths.root)}
    for attribute in formalisms.link_stores():
        if any(e.target_id == edge_id for e in formalisms.link_values(paths, attribute).entries):
            has.add(attribute)
    return has


def build_from_spec(
    spec: BuildSpec,
    *,
    verified_by: str = "human",
    existing: Literal["refuse", "reuse"] = "refuse",
    run_analyses: bool = True,
    checks_from: str | None = None,
    import_kind: ImportKind = "spec",
    library_id: str | None = None,
    imported_from: str | None = None,
    import_format: str | None = None,
    root: Path | None = None,
) -> BuildResult:
    """Apply ``spec`` to the project as one commit.

    ``checks_from``: the model the spec was taken from, when the build is an import (a library model, a
    share link): the checks its items carry are kept as made there. Without it they are kept when a person
    builds the spec (as made in the spec's ``made_in``), and dropped when an AI agent does: an agent can
    write any name into a spec, and only a person checks. An import is also recorded once
    (``operations/imports``): ``import_kind`` and ``library_id`` say what was brought in.

    ``imported_from``: the file the spec was read from, when it came in another tool's format
    (``operations/formats``; ``import_format`` names it). Recorded as an import too, but nothing is kept as
    checked: such a file carries no checks, and whoever runs the import hasn't made any.

    ``existing``: what to do with a factor, link or source the project already has. "refuse" (the default)
    refuses the spec; "reuse" uses it as it is — its description, kind and link values are kept, the spec
    fills only what it lacks, and the spec's citations on it are added (once). Values in a model type's
    block (roles, equations, tables) are applied as the block gives them; ``preview_build`` shows which.
    ``run_analyses`` false leaves the spec's analyses unrun (a preview).
    """
    paths = require_project(root)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    library = (
        load_model_or_default(ReferenceLibrary, paths.references_yaml)
    )
    foundation = load_model(ProjectFoundation, paths.project_yaml)
    # No model type in the spec or the project: the spec builds a model map and nothing more (it isn't read
    # as a causal loop diagram). What needs a type to mean anything is refused by ``_check``.
    model_type = spec.model_type or next(iter(foundation.selected_model_types), None)
    # A link without a kind takes the model type's own (a formula's dependency, a gate's logical input, a
    # cause), or stays a general link when there is no type.
    kind = default_edge_kind([model_type] if model_type else [])
    given = spec  # as the source stated it, before defaults are filled in
    spec = spec.model_copy(update={"links": [ln if ln.kind else ln.model_copy(update={"kind": kind})
                                             for ln in spec.links]})
    reuse = existing == "reuse"
    ref_keys = {r.bibkey for r in library.entries}
    _check(spec, substrate, ref_keys, model_type, reuse=reuse)
    result = BuildResult()
    subject = _subject(spec, substrate, reuse)
    build = _Build(spec, paths, substrate, ref_keys, model_type, verified_by, reuse, result)
    made_in = checks_from or _made_in(spec, verified_by, result)
    build.keeps_people = made_in is not None

    with formalisms.keeping_checks_from(made_in, spec.origin), batch(paths.root, subject=subject):
        if spec.model_type and not foundation.selected_model_types:
            _select_spec_type(spec.model_type, paths.root, result)
        build.context()
        build.sources()
        build.factors()
        build.links()
        build.outcome_and_model_blocks()
        build.thresholds()  # once the model has its values: a threshold's units are read against the factor's
        build.tests()  # before the records: an assumption or a decision can be about a test
        build.records()
        if spec.interpretation and model_type:
            _apply_interpretation(spec, model_type, paths.root, result)
        if checks_from:
            from latris.operations.imports import record_import

            record_import(paths, kind=import_kind, name=checks_from, spec=given, things=build.made,
                          library_id=library_id)
        elif imported_from:
            from latris.operations.imports import record_import

            record_import(paths, kind="file", name=imported_from, spec=given, things=build.made,
                          format=import_format)
        build.carried()  # last: a sign-off covers the model as it now is
    if result.carried_checks:
        people = (f"{build.inherited_checks} of them a person's check, kept as made there"
                  if build.inherited_checks else "none of them a person's check")
        quoted = ("each with its quote found in the source text carried with it"
                  if build.quoted_checks == result.carried_checks
                  else f"{build.quoted_checks} of them with a quote, found in the source text carried with it")
        result.info.append(f"{result.carried_checks} source check(s) carried over from the original model, "
                           f"{quoted} ({people})")
    if result.dropped_checks:
        result.notes.append(f"{result.dropped_checks} source check(s) from the original model left unchecked: "
                            "the quote each rests on isn't in the source text this copy holds")

    result.commit_sha = git.head_sha(paths.root)
    _run_analyses(spec, result, paths.root, run_analyses)
    return result


def _made_in(spec: BuildSpec, verified_by: str, result: BuildResult) -> str | None:
    """Where the checks a spec carries were made, if this build keeps them: a person's build does, an AI
    agent's doesn't (and says how many it left)."""
    from latris.schema.common import default_origin

    if verified_by == "human" and default_origin() == "human-direct":
        return spec.made_in or "a build spec"
    stated = _count_checks(spec.model_dump(mode="json", exclude_none=True))
    if stated:
        result.info.append(f"{stated} check(s) the spec carries from the model it was written in were not kept: "
                           "this build is an AI agent's, and only a person's build brings a check with it")
    return None


def _count_checks(data: object) -> int:
    if isinstance(data, list):
        return sum(_count_checks(x) for x in data)
    if not isinstance(data, dict):
        return 0
    here = 1 if isinstance(data.get("checked"), dict) and "by" in data["checked"] else 0
    return here + sum(_count_checks(v) for v in data.values())


def _select_spec_type(model_type: str, root: Path, result: BuildResult) -> None:
    """The spec names its model type and the project has chosen none: the project takes the spec's, so what
    was built says what it is (the handover check and a shared report read the project's types)."""
    from latris.operations.project import update_selected_models
    from latris.schema.model_types import MODEL_TYPE_REGISTRY

    known = MODEL_TYPE_REGISTRY.get(model_type)
    if known is None or known.availability != "stable":
        return
    update_selected_models([model_type], root=root)
    result.info.append(f"the project had no model type; it is now {known.display_name} ({model_type}), as the "
                       "spec says")


class _Build:
    """Applying a checked spec to the project, a part at a time; ``result`` counts what each part did."""

    def __init__(
        self, spec: BuildSpec, paths: ProjectPaths, substrate: Substrate, ref_keys: set[str],
        model_type: str | None,
        verified_by: str, reuse: bool, result: BuildResult,
    ) -> None:
        self.spec = spec
        self.paths = paths
        self.root = paths.root
        self.ref_keys = ref_keys
        self.model_type = model_type
        self.verified_by = verified_by
        self.reuse = reuse
        self.result = result
        # Whether the people the spec names (who checked, who wrote) are kept: yes for an import and for a
        # person's build, no for an AI agent's own, which could name anyone.
        self.keeps_people = False
        self.left_closed = 0  # closed entries an AI agent's own build didn't write
        self.inherited_checks = 0  # carried citation checks a person made in the original, kept as theirs
        self.quoted_checks = 0  # carried citation checks that rest on a quote, found again here
        self.made: list[str] = []  # the factors, links and sources this build added
        # Where the spec's names lead: factors by label, links by their ends' labels. Filled as they're added.
        self.node_ids = {e.label.casefold(): e.id for e in substrate.entities}
        # ("tests", "findings" or "thresholds", place in the spec) → what the build recorded there
        self.placed: dict[tuple[str, int], str] = {}
        self.edge_ids = {
            (next(n.label for n in substrate.entities if n.id == e.from_id).casefold(),
             next(n.label for n in substrate.entities if n.id == e.to_id).casefold()): e.id
            for e in substrate.edges
        }
        self.edge_by_kind = {
            (e.from_id, e.to_id, e.kind): e.id for e in substrate.edges
        }  # an existing link a reusing spec names (same ends, same kind)
        self.cited = _existing_citations(paths) if reuse else set()

    def _person(self, name: str | None) -> str | None:
        return name if self.keeps_people else None

    def _target_id(self, name: str | None) -> str | None:
        if name is None:
            return None
        place = spec_place(name)
        if place is not None:
            # One the build couldn't record: what was said about it is kept, about the model.
            return self.placed.get(place)
        scenario = spec_scenario(name)
        if scenario is not None:
            return self._scenario_id(name, scenario)
        ends = split_link(name)
        if ends is None:
            return self.node_ids.get(name.casefold(), name)
        return self.edge_ids[(ends[0].casefold(), ends[1].casefold())]

    def _scenario_id(self, name: str, scenario: str) -> str | None:
        from latris.operations.scenarios import saved

        found = next((s.id for model_type, s in saved(self.paths) if model_type == self.model_type
                      and s.name.casefold() == scenario.casefold()), None)
        if found is None:
            self.result.notes.append(f"{name}: no scenario of that name is saved, so the entry is about the model")
        return found

    def _cite(self, target: str, attribute: str, items: list[str | SpecCitation], *, against: bool = False) -> None:
        from latris.operations._actor import written_by_person
        from latris.operations.evidence import add_evidence

        for c in _citations(items):
            if (target, attribute, c.key) in self.cited:
                continue  # already cites it
            self.cited.add((target, attribute, c.key))
            with stamped_as(c.origin), written_by_person(self._person(c.by or self.spec.by)):
                add_evidence(
                    target, attribute, c.key, origin=c.origin or formalisms.default_origin(self.verified_by),
                    notes=c.notes, contradicts=against, root=self.root,
                )
            self.result.citations += 1
            if c.check is not None:
                self._carry_check(target, attribute, c.key, c.check)

    def _carry_check(self, target: str, attribute: str, key: str, check: SpecCheck) -> None:
        """Record a check carried from the original model, if the text here backs its quote.

        Anyone can hand-craft a link, so the quote is looked up again in what this build holds for the
        source (the extract the link carried). A ``supports`` needs a quote found there; any check whose
        quote isn't found is dropped. What's kept is kept as it was made: the verdict, and the person's
        check behind it when there was one (``SpecCheck.checked``), as made in the original model
        (``Check.given_in``), like the check of a factor or a link. It is never a check by whoever builds,
        and an AI agent's build keeps the verdict without the check. Changing the verdict afterwards clears
        the check, as in any model.
        """
        from latris.operations._actor import carry
        from latris.operations._quotes import locate_quote
        from latris.operations.evidence import set_evidence_support_verdict

        reference = next((r for r in load_model_or_default(ReferenceLibrary, self.paths.references_yaml).entries
                          if r.bibkey == key), None)
        quote = (check.quote or "").strip() or None
        found = quote is not None and reference is not None and locate_quote(quote, reference, self.paths) is not None
        if (check.verdict == "supports" and not quote) or (quote and not found):
            self.result.dropped_checks += 1
            return
        person = formalisms.carried_check(check)
        carry(person)
        try:
            set_evidence_support_verdict(
                target, attribute, key, new_verdict=check.verdict, quote=quote, root=self.root,
                rationale=CARRIED_CHECK_NOTE + (CARRIED_QUOTE_NOTE if quote else ""),
                checked_by="human" if person is not None else None,
            )
        finally:
            carry(None)
        self.result.carried_checks += 1
        self.inherited_checks += person is not None
        self.quoted_checks += quote is not None

    def context(self) -> None:
        context = self.spec.context
        if not context:
            return
        from latris.operations.project import set_foundation_field

        for name, value in (("background", context.background), ("audience", context.audience),
                             ("boundary", context.boundary), ("exclusions", context.exclusions),
                             ("predictions", context.intuition), ("probability_scale", context.probability_scale)):
            if value and value.strip():
                set_foundation_field(name, value.strip(), root=self.root)

    def sources(self) -> None:
        from latris.operations.references import add_reference, set_source_snapshot

        # A source read in another goes in after it.
        for s in sorted(self.spec.sources, key=lambda s: s.cited_via is not None):
            if self.reuse and s.key in self.ref_keys:
                self.result.reused_sources += 1  # the project's own record of it stands
                continue
            with stamped_as(s.origin):
                made, _ = add_reference(
                    s.key, s.title, authors=s.authors or None, year=s.year, container=s.container,
                    doi=s.doi, url=s.url, notes=s.notes, cited_via=s.cited_via, root=self.root,
                )
            formalisms.keep_check(s, made.id, self.root)
            self.made.append(made.id)
            if s.extract and s.extract.strip():
                set_source_snapshot(
                    s.key, retrieval_url=s.extract_url or s.url or (f"https://doi.org/{s.doi}" if s.doi else ""),
                    extract=s.extract.strip(), kind=s.extract_kind, root=self.root,
                )
            self.result.sources += 1

    def factors(self) -> None:
        from latris.operations.attributes import get_attribute, set_attribute
        from latris.operations.nodes import add_node

        for f in self.spec.factors:
            reused = self.node_ids.get(f.label.casefold()) if self.reuse else None
            if reused:
                node_id = reused
            else:
                with stamped_as(f.origin):
                    node_id = add_node(f.label, kind=f.kind, root=self.root)[0].id
                formalisms.keep_check(f, node_id, self.root)
                self.made.append(node_id)
            self.node_ids[f.label.casefold()] = node_id
            if f.description and not (reused and get_attribute(node_id, "description", root=self.root)):
                set_attribute(node_id, "description", f.description, root=self.root)
            self._cite(node_id, "description", f.sources)
            self._cite(node_id, "description", f.contradicts, against=True)
            if reused:
                self.result.reused_factors += 1
            else:
                self.result.factors += 1

    def links(self) -> None:
        from latris.operations.edges import add_edge

        node_ids = self.node_ids
        for link in self.spec.links:
            ends = (node_ids[link.from_.casefold()], node_ids[link.to.casefold()]) if self.reuse else None
            reused = self.edge_by_kind.get((*ends, link.kind or "causal")) if ends else None  # filled by now
            if reused:
                edge_id = reused
            else:
                with stamped_as(link.origin):
                    edge_id = add_edge(link.from_, link.to, kind=link.kind, root=self.root)[0].id
                formalisms.keep_check(link, edge_id, self.root)
                self.made.append(edge_id)
            self.edge_ids[(link.from_.casefold(), link.to.casefold())] = edge_id
            self._set_link_values(link, edge_id, has=_link_values(edge_id, self.paths) if reused else set())
            claim = "polarity" if link.polarity else "description"
            self._cite(edge_id, claim, link.sources)
            self._cite(edge_id, claim, link.contradicts, against=True)
            if reused:
                self.result.reused_links += 1
            else:
                self.result.links.append({"id": edge_id, "from": link.from_, "to": link.to})

    def _set_link_values(self, link: SpecLink, edge_id: str, *, has: set[str]) -> None:
        """Set the link's values the spec gives, leaving alone those it already *has*."""
        from latris.operations.attributes import set_attribute
        from latris.operations.view_attributes import set_view_attribute

        if link.polarity and "polarity" not in has:
            set_view_attribute(edge_id, formalisms.link_owner("polarity"), "polarity", link.polarity,
                               rationale=link.rationale, root=self.root)
        if link.weight is not None and "weight" not in has:
            set_view_attribute(edge_id, formalisms.link_owner("weight"), "weight", str(link.weight), root=self.root)
        if link.description and "description" not in has:
            set_attribute(edge_id, "description", link.description, root=self.root)
        if link.confidence and "confidence" not in has:
            set_attribute(edge_id, "confidence", link.confidence, root=self.root)

    def outcome_and_model_blocks(self) -> None:
        """The outcome, and each model type's own block (roles, equations, tables, …)."""
        from latris.operations.view_roles import set_role

        spec, result = self.spec, self.result
        plugin = formalisms.get(self.model_type)
        if spec.outcome and plugin and plugin.set_outcome:
            plugin.set_outcome(spec.outcome, self.root)  # before its block, which may set values on it
            result.outcome = spec.outcome
        for f in formalisms.all_formalisms():
            block = getattr(spec, f.spec_field) if f.spec_field else None
            if block is not None:
                result.parameters += f.spec_apply(block, self.verified_by, self.root)
                if f.spec_info:
                    result.info += f.spec_info(block, self.root)
        if spec.outcome and not plugin and self.model_type:
            set_role(spec.outcome, self.model_type, "outcome", root=self.root)
            result.outcome = spec.outcome

    def thresholds(self) -> None:
        """The decision thresholds the spec carries, with the sources cited for each; one that can't be
        written as it stands (its units can't be read against the factor's) is noted."""
        from latris.operations._actor import written_by_person
        from latris.operations.thresholds import add_threshold, load

        def same(t: Any) -> tuple:
            return (t.direction, t.value, t.units or "", t.time)

        here = {(x.factor_id, *same(x)): x.id for x in load(self.paths)} if self.reuse else {}
        for i, t in enumerate(self.spec.thresholds, 1):
            already = here.get((self.node_ids.get(t.factor.casefold(), t.factor), *same(t)))
            if already is not None:
                self.placed[("thresholds", i)] = already  # reusing: the project's own record of it stands
                continue
            try:
                with stamped_as(t.origin), written_by_person(self._person(t.by)):
                    made, _ = add_threshold(
                        t.factor, t.direction, t.value, units=t.units, time=t.time, description=t.description,
                        checked=formalisms.spec_checked(t, self.verified_by), root=self.root,
                    )
            except ValueError as exc:
                self.result.notes.append(f"thresholds[{i}] not recorded: {exc}")
                continue
            self.placed[("thresholds", i)] = made.id
            self.result.thresholds += 1
            self._cite(made.id, "value", t.sources)
            self._cite(made.id, "value", t.contradicts, against=True)

    def tests(self) -> None:
        """The tests of the model the spec carries; one that can't be written as it stands is noted."""
        _add_spec_tests(self)

    def records(self) -> None:
        """Assumptions, questions, findings, challenges and decisions."""
        from latris.operations._actor import written_by_person
        from latris.operations.challenges import open_challenge
        from latris.operations.findings import record_new_finding
        from latris.operations.provenance import add_assumption, add_question, log_decision

        spec, result, target_id = self.spec, self.result, self._target_id
        # Findings first: an assumption, a challenge or a decision can be about one.
        for i, f in enumerate(spec.findings if self.model_type else (), 1):  # refused by the check with no type
            with stamped_as(f.origin):
                finding, _ = record_new_finding(
                    f.statement, f.category, self.model_type, detail=f.detail,
                    target_ids=[t for t in (target_id(x) for x in f.targets) if t], root=self.root,
                )
            formalisms.keep_check(f, finding.id, self.root)  # checked in the original, never here
            self.placed[("findings", i)] = finding.id
            result.findings += 1
        for a in _assumptions(spec.assumptions):
            if self._left_out(a):
                continue
            with stamped_as(a.origin), written_by_person(self._person(a.by)):
                self._closed_as(a, add_assumption(a.text, a.rationale, target_id=target_id(a.target), root=self.root))
            result.assumptions += 1
        for q in spec.questions:
            asked = SpecQuestion(text=q) if isinstance(q, str) else q
            if self._left_out(asked):
                continue
            with stamped_as(asked.origin), written_by_person(self._person(asked.by)):
                self._closed_as(asked, add_question(asked.text, root=self.root))
            result.questions += 1
        for c in spec.challenges:
            if self._left_out(c):
                continue
            with stamped_as(c.origin), written_by_person(self._person(c.by)):
                self._closed_as(c, open_challenge(target_id(c.target), c.statement, root=self.root))
            result.challenges += 1
        for d in spec.decisions:
            if self._left_out(d):
                continue
            with stamped_as(d.origin), written_by_person(self._person(d.by)):
                self._closed_as(d, log_decision(d.statement, d.rationale, target_id=target_id(d.target),
                                                root=self.root))
            result.decisions += 1

    def _left_out(self, item) -> bool:  # noqa: ANN001
        """A closed entry in an AI agent's own build: closing one is a person's act, so it isn't written."""
        if item.closed is None or self.keeps_people:
            return False
        self.left_closed += 1
        return True

    def _closed_as(self, item, written) -> None:  # noqa: ANN001
        if item.closed is not None:
            from latris.operations.provenance import keep_closure

            keep_closure(self.paths, written[0], item.closed)

    def carried(self) -> None:
        """What the spec says beyond the model's content: the origins that differ from its own, and the
        sign-offs (``operations/spec_carried.py``)."""
        from latris.operations import spec_carried
        from latris.operations.share_link import _namer

        spec, result = self.spec, self.result
        if spec.origins:
            substrate = load_model(Substrate, self.paths.conceptual_yaml)
            name = _namer(substrate, {e.id: e.label for e in substrate.entities})
            spec_carried.restate_origins(self.paths, spec.origins, name)
        if spec.signoffs and self.keeps_people:
            result.signoffs = spec_carried.keep_signoffs(self.paths, spec.signoffs, self._target_id)
        left = self.left_closed + (0 if self.keeps_people else len(spec.signoffs))
        if left:
            result.info.append(f"{left} closed entr(ies) and sign-off(s) the spec carries were left out: this "
                               "build is an AI agent's, and closing an entry or signing off is a person's act")


def _add_spec_tests(build: _Build) -> None:
    from latris.operations import model_tests
    from latris.operations._actor import written_by_person

    for i, t in enumerate(build.spec.tests if build.model_type else (), 1):
        given = t.model_dump(exclude_none=True)
        try:
            with stamped_as(t.origin), written_by_person(build._person(t.by)):
                test, _ = model_tests.add_test(
                    t.kind, t.statement, observe=given["observe"], changes=given.get("changes", []),
                    sweep=given.get("sweep"), scenario=t.scenario, expect=t.expect, minimum=t.min, maximum=t.max,
                    equals=t.equals, tolerance=t.tolerance, rank=t.rank, than=given.get("than"), choice=t.choice,
                    source=t.source,
                    rationale=t.rationale, model_type=build.model_type,
                    checked=formalisms.spec_checked(t, build.verified_by), root=build.root,
                )
        except ValueError as exc:
            build.result.notes.append(f"tests[{i}] ({t.kind}) not recorded: {exc}")
            continue
        build.result.tests.append(test.id)
        build.placed[("tests", i)] = test.id


def _run_tests(result: BuildResult, root: Path) -> None:
    """Run the tests the spec brought, on the model as built: a run is never carried from elsewhere."""
    from latris.operations import model_tests

    if not result.tests:
        return
    model_tests.run_tests(root=root)  # with the checks Latris makes itself
    result.tests_summary = model_tests.summary(model_tests.standings(root=root))
    result.commit_sha = git.head_sha(root)


def _run_analyses(spec: BuildSpec, result: BuildResult, root: Path, run_analyses: bool) -> None:
    """Run the spec's analyses once the model is built; each is recorded (its own commit) for the report."""
    from latris.operations.analysis_replay import run_analysis

    for a in spec.analyses if run_analyses else []:
        try:
            result.analyses.append(run_analysis(a, root=root))
        except RuntimeError as exc:  # an optional dependency (pgmpy, scipy) isn't installed
            from latris.operations.capabilities import INSTALL

            result.missing_extras = True
            result.notes.append(f"analysis {a.kind!r} not run: {exc} — install with: {INSTALL}")
        except ValueError as exc:
            result.notes.append(f"analysis {a.kind!r} not run: {exc}")
    if spec.carried_results and run_analyses:
        from latris.operations.carried_results import import_carried

        result.carried = import_carried(spec.carried_results, root=root)
    if result.analyses or result.carried:
        result.commit_sha = git.head_sha(root)
    if run_analyses:
        _run_tests(result, root)


def _subject(spec: BuildSpec, substrate: Substrate, reuse: bool) -> str:
    """The build's commit subject: how many factors and links it adds, and, reusing, how many it found."""
    if not reuse:
        return f"Built model from spec: {len(spec.factors)} factors, {len(spec.links)} links"
    labels = {e.label.casefold(): e.id for e in substrate.entities}
    links = {(e.from_id, e.to_id, e.kind) for e in substrate.edges}
    old_f = sum(f.label.casefold() in labels for f in spec.factors)
    old_l = sum((labels.get(lk.from_.casefold()), labels.get(lk.to.casefold()), lk.kind) in links for lk in spec.links)
    return (
        f"Built model from spec: {len(spec.factors) - old_f} new factors, {len(spec.links) - old_l} new links"
        f" ({old_f} factors and {old_l} links already there)"
    )


def _parents_first(scenarios: list) -> list:
    """Scenarios ordered so each comes after the one it extends (a parent must exist to be extended)."""
    by_name = {s.name.lower(): s for s in scenarios}
    out: list = []
    placed: set[str] = set()

    def place(s, trail: tuple[str, ...] = ()) -> None:  # noqa: ANN001
        key = s.name.lower()
        if key in placed or key in trail:
            return  # a loop is left for set_scenario to refuse with its own message
        parent = by_name.get((s.extends or "").lower())
        if parent is not None:
            place(parent, (*trail, key))
        placed.add(key)
        out.append(s)

    for s in scenarios:
        place(s)
    return out


def _apply_interpretation(spec: BuildSpec, model_type: str, root: Path, result: BuildResult) -> None:
    """Create the sections (and their claims) if needed, then set each section's prose."""
    from latris.operations.interpret import initialise_sections, load_interpretation, refresh_all_claims, update_prose

    _, _, skipped = initialise_sections(root=root)
    refresh_all_claims(root=root)
    store = load_interpretation(root=root)
    for item in spec.interpretation:
        section = next(
            (s for s in store.sections if s.section_type == item.section and s.model_type == model_type), None
        )
        if section is None:
            why = next((reason for mid, reason in skipped if mid == model_type), "no such section for this model")
            result.notes.append(f"interpretation {item.section!r} not applied: {why}")
            continue
        by_ai = item.by == "ai"
        update_prose(section.id, item.prose, source="ai" if by_ai else "human-edit", written_by_agent=by_ai,
                     written_against=item.written_against or None, root=root)
        result.interpretation += 1


@dataclass
class BuildPreview:
    """What building a spec would do, from a build into a scratch copy of the project (nothing here changes)."""

    ok: bool
    problems: list[str] = field(default_factory=list)  # why it can't be built, when it can't
    result: BuildResult | None = None  # what was added and reused
    changes: list[SemanticEvent] = field(default_factory=list)  # the semantic diff
    analyses: list[str] = field(default_factory=list)  # the analyses it would run and record, by title


def preview_build(
    spec: BuildSpec,
    *,
    existing: Literal["refuse", "reuse"] = "refuse",
    root: Path | None = None,
) -> BuildPreview:
    """Dry run of ``build_from_spec``: build into a throwaway copy of the project and report what changed
    (latris's semantic diff of the two commits), or the problems that refuse it. The same build, so the
    preview can't disagree with the real thing; the spec's analyses are listed, not run."""
    import shutil
    import tempfile

    from latris.diff.semantic import diff_commits
    from latris.operations.analysis_results import result_surfaces

    paths = require_project(root)
    titles = {r.analysis: r.title for r in result_surfaces()}
    analyses = [titles.get(a.kind, a.kind) for a in spec.analyses]
    with tempfile.TemporaryDirectory(prefix="latris-preview-") as tmp:
        copy = Path(tmp) / "project"
        shutil.copytree(paths.root, copy, symlinks=True)
        before = git.head_sha(copy)
        try:
            result = build_from_spec(spec, verified_by="human", existing=existing, run_analyses=False, root=copy)
        except ValueError as exc:
            lines = [ln[2:] if ln.startswith("- ") else ln for ln in str(exc).splitlines()[1:]] or [str(exc)]
            return BuildPreview(ok=False, problems=lines, analyses=analyses)
        changes = diff_commits(copy, before, git.head_sha(copy))
    result.commit_sha = ""  # nothing was committed to the project
    return BuildPreview(ok=True, result=result, changes=changes, analyses=analyses)
