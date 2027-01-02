"""Formalism plugins — everything one model type adds, registered in one module.

A model type built on the shared substrate needs the same dozen hooks:
readiness validators, how it treats an "outcome", its interpretation claims,
its recorded result kinds (report renderer, analysis replay), its block in a
build spec (check, apply, export for share links), its diagram, and its CLI
and server modules. Rather than a branch for each type in a dozen files,
each type declares a :class:`Formalism` in its own module here, and the
shared code reads :data:`FORMALISMS`.

Adding a type: register its :class:`~latris.schema.model_types.ModelTypeSpec`
(schema), its foundations entry (``operations/foundations.py``), its help
topic (``server/help_topics/``) and its build-spec block and analysis kinds
(``schema/build_spec.py``, static pydantic fields), then write one module here
and add it to the import list (``_order.py``). ``tests/operations/test_formalisms.py``
checks every stable type is fully wired, and ``tests/test_new_formalism.py`` adds a
type through those places alone and uses it, so no shared file needs editing.

Every stable type is registered: the causal types (CLD, DAG, FCM) from ``causal.py``, whose shared
interpretation, readiness and diagram code reads their declared fields rather than their names.

Hooks import their operations lazily, so importing this package is cheap and
can't create import cycles.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from latris.schema.common import Check, HumanActor, ProvenanceOrigin
from latris.schema.workflow import is_place, require_step

if TYPE_CHECKING:
    from latris.schema.build_spec import SpecChecked

Claims = Callable[[Any, str], list[str]]  # (paths, section) → claims; sections below
CLAIM_SECTIONS = ("structure", "answer", "gaps", "implications", "sensitivity")
# The interpretation section each of those sections' claims go in, where the two names differ.
_INTERPRET_SECTION = {"answer": "answer_to_question", "gaps": "evidence_gaps", "structure": "structural_summary"}


def live_reader(analyse: Callable[[Path], dict[str, Any]],
                reader_claims: Callable[[dict[str, Any], dict[str, list[str]]], None]) -> Claims:
    """A type's ``Formalism.reader_claims`` from its analysis run live: ``analyse(root)`` gives the payload a
    recorded run of it would hold, and the result kind's own ``reader_claims`` words it. So a section someone
    deciding reads says what the model shows in the same words its recorded result does, and a claim both
    give is said once (``interpret.extract_claims``)."""
    from collections import defaultdict

    def claims(paths: Any, section: str) -> list[str]:
        out: dict[str, list[str]] = defaultdict(list)
        reader_claims(analyse(paths.root), out)
        return list(out.get(_INTERPRET_SECTION.get(section, section), []))

    return claims


@dataclass(frozen=True)
class ChatTool:
    """How a chat assistant runs an analysis: a tool of its own, which latris-app generates from the surface
    manifest (``latris capabilities --surface``). Its options are the analysis's build-spec model
    (``schema/build_spec.py``), whose field descriptions document them."""

    name: str  # e.g. "query_bn", "analyse_mcda"
    description: str  # what it answers and when to reach for it; mention options by their spec names


@dataclass(frozen=True)
class ChatOp:
    """How a chat assistant writes part of a formalism's build-spec block: one operation, which latris-app
    generates from the surface manifest. ``fields`` names block fields: one field holding a list of entries
    gives an operation that adds or updates one entry (its fields are the entry's); anything else gives an
    operation that sets those fields' values. It is applied as a partial ``build --spec``.

    ``step`` is its place in the workflow (``schema/workflow.py``): one of Formalise's steps, by the rules in
    ``docs/engineering/WORKFLOW_STRUCTURE.md`` (a named alternative → scenarios; how uncertain → ranges; a
    quantity on one element → values; otherwise → definitions)."""

    step: str  # e.g. "formalise.values"
    name: str  # e.g. "set_mcda_score"
    fields: tuple[str, ...]
    description: str

    def __post_init__(self) -> None:
        require_step(self.step, "formalise")


@dataclass(frozen=True)
class ResultKind:
    """A recorded analysis a formalism produces, and how reports and links handle it."""

    kind: str  # ``AnalysisRun.result_kind``, e.g. "ft-analysis"
    title: str  # heading in the report's Results section
    render: Callable[[dict[str, Any]], list[str]]  # payload → Markdown lines
    analysis: str  # the build-spec ``SpecAnalysis.kind`` that runs it, e.g. "ft_analyse"
    run: Callable[[Any, Path], str]  # (SpecAnalysis, root) → run id; runs and records it
    # recorded payload → SpecAnalysis that reproduces it; (payload, run record) when definition_reads_run
    definition: Callable[..., Any]
    # (payload, claims by interpretation section) → add this result's claims, e.g. to "answer_to_question"
    claims: Callable[[dict[str, Any], dict[str, list[str]]], None] | None = None
    # payload → [(chart kind, extra keys)] for the report's ``latris-chart`` markers; the app draws them.
    # Chart kinds are namespaced per formalism ("mcda-swing") so each app renderer owns its contract.
    charts: Callable[[dict[str, Any]], list[tuple[str, dict[str, Any]]]] | None = None
    # The most runs of this kind a report shows (default 4) — e.g. a BN query per evidence set.
    report_limit: int | None = None
    # payload → what this run was of, for its heading ("given Hot week = yes"), so repeated
    # headings say which run is which.
    subtitle: Callable[[dict[str, Any]], str] | None = None
    # Every chart kind ``charts`` may emit, declared so surfaces that draw them (the app) can be checked
    # against the library without running anything. Required when ``charts`` is set.
    chart_kinds: tuple[str, ...] = ()
    # The run reads a dataset (``latris data``), not only the model: a share link can't re-run it.
    needs_dataset: bool = False
    # ``definition`` also needs the run's hyperparameters (e.g. SD's clock and saved scenario names, which
    # older payloads don't hold): it is then called as ``definition(payload, hyperparameters)``.
    definition_reads_run: bool = False
    # payload → the result's heading, when it depends on the run ("Sensitivity of PM2.5 Load"); else ``title``.
    title_for: Callable[[dict[str, Any]], str] | None = None
    # The chat tool that runs it (every result kind declares one; the app leaves out those needing a dataset).
    tool: ChatTool | None = None
    # A newer run over the same or a wider scope replaces it in reports (a simulation of the whole model
    # supersedes an older one of part of it); otherwise reports keep the latest run per analysis key.
    superseded_by_wider: bool = False
    # Its place in the workflow (``schema/workflow.py``): one of Analyse's steps, by the rules in
    # ``docs/engineering/WORKFLOW_STRUCTURE.md`` (reads a dataset → estimation; reads no values → structural;
    # compares options → options; varies inputs one by one or apportions → sensitivity; samples the inputs
    # together → uncertainty; otherwise → base_case). Required: construction fails without one.
    step: str = ""
    # The methods it offers at its step, which `latris analyse <step> --method` picks between: a sensitivity
    # analysis is a "tornado" (one input at a time over its range), a "sweep" (one input over a grid) or
    # global ("sobol", "morris"; the method is then one of its options). Every one at analyse.sensitivity
    # declares at least one (``operations/analyse_step.py``).
    methods: tuple[str, ...] = ()
    # Of the several a type has at its step, the one `latris analyse <step>` runs when no method is named:
    # set where the step had this one analysis, and so needed no method, before the type gained others (the
    # equation model's sweep). At most one at a step of a type; with none, the method has to be named.
    without_method: bool = False
    # Set by a result only a modeller reads (measures of the map's shape, in terms of art): payload → what
    # it says to anyone else, in a sentence with the factors' names, or "" where there is no honest plain
    # wording. A report for a reader outside the modelling work that keeps a modeller's material for its
    # appendix (``PackConfig.modeller_detail_last``) shows the sentence where the result would be, and the
    # result in the appendix.
    in_words: Callable[[dict[str, Any]], str] | None = None
    # The reader's form (docs/engineering/REPORT-SURFACE.md → "The reader's form"): payload → the result's
    # summary for someone who has to decide something, and (payload, claims by section) → its claims worded
    # the same way. Every number in them comes through ``operations/reader.py``; the technical summary and
    # ``claims`` stay as they are. A kind without them is listed in ``tests/operations/test_reader_claims.py``.
    reader_summary: Callable[[dict[str, Any]], str] | None = None
    reader_claims: Callable[[dict[str, Any], dict[str, list[str]]], None] | None = None

    def __post_init__(self) -> None:
        require_step(self.step, "analyse")


@dataclass(frozen=True)
class Analysis:
    """An analysis layer on an existing model type — e.g. effect estimation on a DAG.

    Not a model type of its own: it adds a recorded result kind to ``model_type``.
    """

    model_type: str
    result: ResultKind
    fingerprint_files: Callable[[Any], list[Path]] | None = None  # extra inputs its results depend on


@dataclass(frozen=True)
class Verification:
    """A check Latris makes of every model of a type, reported as a verification test (the Test stage).

    Either the type's structure problems of the ``kinds`` named (none: it passed, and ``passed`` says
    what that means), or ``run``: paths → (outcome, what was found), raising ``ValueError`` when the model
    can't be run."""

    kinds: tuple[str, ...] = ()
    passed: str = ""
    run: Callable[[Any], tuple[str, str]] | None = None
    # paths → whether this model has anything for the check to hold (a model with no stock declared
    # non-negative has no such stock to watch). Unset: it always does.
    applies: Callable[[Any], bool] | None = None


@dataclass(frozen=True)
class LinkStore:
    """How the value a type's links carry (``Formalism.link_attribute``: a polarity, a weight) is kept: the
    file's model, how a value given as text is read (raising ``ValueError`` on one it can't be), and how an
    entry is made for a link."""

    set_model: type[BaseModel]  # the attribute set written to ``view_attribute_path(type, attribute)``
    coerce: Callable[[str], Any]  # raw value → the value stored
    entry: Callable[[str, Any], Any]  # (target id, value) → an entry of ``set_model``


@dataclass(frozen=True)
class Formalism:
    model_type: str

    # ── outcome of interest ──
    # The role an "outcome" becomes in this formalism (a spec's ``outcome:``), or None if it has no single
    # outcome; ``outcome_refusal`` is what someone asking for an "outcome" role is told.
    outcome_role: str | None
    outcome_refusal: str
    outcome_ids: Callable[[Any], set[str]]  # paths → ids of the outcome(s) of interest
    set_outcome: Callable[[str, Path], Any] | None = None  # (target, root): give the outcome its role

    # ── the structure check (``operations/checks/structure.py``) ──
    structure_problems: Callable[[Path], list[Any]] | None = None  # root → its structure's ``Problem``s
    validators: dict[str, tuple[str, ...]] = field(default_factory=dict)  # validator name → problem kinds it reports
    advisories: Callable[[Path], list[Any]] | None = None  # root → ``Problem``s worth knowing that never block
    # root → ``checks.coherence.SignConflict``s: links whose polarity what this type computes contradicts
    sign_conflicts: Callable[[Path], list[Any]] | None = None
    whole_label: str = "(model)"  # how a problem about the whole model is labelled
    # verification test kind (``operations/test_kinds/verification``) → the check behind it
    verification: dict[str, Verification] = field(default_factory=dict)

    # ── interpretation ──
    claims: Claims | None = None
    # (paths, section) → its claims for a section someone deciding reads (``InterpretSectionSpec.reader_form``),
    # every number worded through ``operations/reader.py``; unset: ``claims`` are already in a reader's words.
    reader_claims: Claims | None = None
    centrality: bool = True  # do generic graph-centrality claims mean anything here?
    own_implications: bool = False  # implications come from ``claims`` instead of centrality
    sensitivity_fallback: str | None = None  # set: sensitivity comes only from ``claims`` (else this text)

    # ── results ──
    results: tuple[ResultKind, ...] = ()
    fingerprint_files: Callable[[Any], list[Path]] | None = None  # extra inputs a result depends on

    # ── build spec and share links ──
    spec_field: str | None = None  # the ``BuildSpec`` field holding this formalism's block
    spec_check: Callable[[Any, Callable[[str], bool], str | None], list[str]] | None = None  # (block, known, outcome)
    spec_apply: Callable[[Any, str, Path], int] | None = None  # (block, verified_by, root) → values set
    spec_export: Callable[[Any, dict[str, str]], Any] | None = None  # (paths, labels) → block or None
    # Formats another tool reads or writes that carry this type's model (``operations/formats.ModelFormat``):
    # each translates to and from the build spec. The model map's own are declared in ``operations/formats``.
    formats: tuple[Any, ...] = ()
    # (block, root) → what applying it tells the author, e.g. which factors each SD equation reads; returned
    # by ``build`` as ``info`` (not ``notes``, which say what failed).
    spec_info: Callable[[Any, Path], list[str]] | None = None
    # How chat writes the block: an operation per part of it (every block field covered by one).
    chat_ops: tuple[ChatOp, ...] = ()

    # ── how shared code treats it (declared here rather than branching on the type's name) ──
    scope_noun: str | None = None  # what its own factors are called in claims ("simulation", "network")
    loop_claims: bool = False  # feedback-loop claims (polarity, loop participation) mean something here
    acyclicity_claims: bool = False  # the structure claims confirm (or deny) that it is acyclic
    findings_priority: tuple[str, ...] | None = None  # finding categories in the order its claims rank them
    feedback_via_stocks: bool = False  # feedback runs through stocks (flows), never a causal-edge cycle
    # paths → the factors it computes on (a quantified type sharing its map with a loop map)
    parameterised_nodes: Callable[[Any], set[str]] | None = None
    # (paths, factor id) → which of its declared ``values`` the factor holds now (``constant``, not
    # ``sd:constant``); unset, the type doesn't say, and a factor it holds is taken to hold any of them
    held_values: Callable[[Any, str], frozenset[str]] | None = None
    scenario_store: str | None = None  # module holding its saved scenarios (load(paths).scenarios)
    diagram_direction: str = "LR"  # the generic diagram's layout: "LR" or "TB"
    polarity_labels: bool = False  # its links are labelled with their polarity (+/−) in diagrams
    whole_map: bool = False  # it is the project's whole map (the causal types), not factors given a role in it
    connected_structure: bool = True  # it lives on links; False for MCDA, ACH, event trees (elements, no links)
    # Its links are written by its own values (an equation model's formulas add the links they read), so
    # Build doesn't ask for its factors to be connected before Formalise.
    links_from_values: bool = False
    # (attribute, how the AI is told to fill it): the value each link carries in this type, e.g. polarity
    link_attribute: tuple[str, str] | None = None
    # Where setting that value sits in the workflow (``schema/workflow.py``): a link's sign is Build's
    # structure, a link's strength a Formalise value. Required with ``link_attribute``.
    link_attribute_step: str | None = None
    # How that value is stored and read (``view set``, ``configure``, the structure check). Required with
    # ``link_attribute``.
    link_store: LinkStore | None = None
    # (gap type, message): readiness when nothing has joined it yet, for a type sharing the map
    empty_scope_gap: tuple[str, str] | None = None
    source_label: str | None = None  # how a claim pooled from several types names this one ("Network")
    # paths → factor id → its states, for a type whose factors have named states (a BN): what a surface
    # offers for an analysis option that is a state (``state``, ``evidence``)
    factor_states: Callable[[Any], dict[str, list[str]]] | None = None
    # paths → factor id → verified?, for a type whose claims are its own values and formulas, each naming its
    # source (an equation model): evidence coverage is then measured over those, not over links
    parameter_sources: Callable[[Any], dict[str, bool]] | None = None

    # ── running on a caller's inputs ──
    # Module with ``build(paths) -> Predictor`` (``operations/predictors``): what the type offers a contract
    # and how it computes outputs from inputs. None: no forward calculation, so no contract or predict.
    predictor: str | None = None
    # Module with ``observations``, ``check`` and ``evaluate`` (``operations/test_kinds/data``): the type's
    # outputs against a dataset's rows, fitted on the training rows where the split says so. A type
    # that has one can have tests against data.
    data_tester: str | None = None
    # Its links read as a causal DAG: two factors d-separated by a set of others are implied independent
    # given them, which a test can hold against a dataset (``operations/test_kinds/independence``).
    implies_independences: bool = False
    # Its links carry a sign and it computes nothing else: a ``direction`` test reads the sign a change
    # carries along its links (``analysis.analyse_propagation``), since there is no output to compute.
    signs_propagate: bool = False
    # The graph analyses of the map it accepts (names from ``GRAPH_ANALYSES``): each runs only inside a
    # model type that accepts it, reading that type as its check does, never the whole map
    # (``operations/analysis.reading_type``). None by default: a type has to say an analysis means
    # something on its links.
    graph_analyses: tuple[str, ...] = ()
    # How propagate, drivers and paths read its links: ``(edges, paths) -> (links, signs)``, the links the
    # analysis walks and the signs they carry beyond the loop map's (``operations/analysis._links``). None:
    # propagate and paths read the mechanism links (``graph_analysis.causal_edges``), drivers every link.
    analysis_links: Callable[[list, Any], tuple[list, dict[str, str]]] | None = None
    # What propagate's answer says about how to read its effects in this type, when something must be said.
    propagate_note: str | None = None

    # ── diagram ──
    mermaid: Callable[[Any, list, list], str] | None = None  # (paths, entities, edges) → full source, or ""
    mermaid_groups: Callable[[Any], tuple[list[str], dict[str, str], dict[str, str]]] | None = None
    # ↑ paths → (group order, group names, entity id → group): columns for the generic diagram

    # ── surfaces (module paths; the CLI and server layers import them) ──
    # Its uncertainty problem (``operations/uncertainty_problem.ProblemSource``): its values that can carry a
    # range and a function from them to its outputs. Global sensitivity reads it (latris#151).
    problem: Any = None
    # How a person's target names one of its values that can carry a range (``operations/ranges.py``):
    # ``(paths, target, RangeOptions) -> InputSlot``, and which of the options it reads.
    range_slot: Callable[[Any, str, Any], Any] | None = None
    range_options: frozenset[str] = frozenset()
    cli: tuple[str, str] | None = None  # (module, command name), e.g. ("latris.cli.ft_cmd", "ft")
    routes: str | None = None  # module with a FastAPI ``router``


# The graph analyses of the map (``latris analyse <name>``). None belongs to the map itself: a formalism
# names the ones it accepts (``Formalism.graph_analyses``), and :func:`accepting` is the one place the
# commands, their routes and their help read which model types those are.
GRAPH_ANALYSES = ("loops", "propagate", "drivers", "paths", "d-sep", "blanket", "adjustment-sets")

FORMALISMS: dict[str, Formalism] = {}
ANALYSES: list[Analysis] = []


def _check_declared(new: list[ResultKind]) -> None:
    for r in new:
        if bool(r.charts) != bool(r.chart_kinds):
            raise ValueError(f"result kind {r.kind!r}: declare chart_kinds exactly when it has a charts hook")


def _refuse_clash(new: list[ResultKind]) -> None:
    kinds = {r.kind for r in result_kinds()}
    analyses = {r.analysis for r in result_kinds()}
    tools = {r.tool.name for r in result_kinds() if r.tool}
    clash = ((kinds & {r.kind for r in new}) | (analyses & {r.analysis for r in new})
             | (tools & {r.tool.name for r in new if r.tool}))
    if clash:
        raise ValueError(f"result or analysis kind(s) {sorted(clash)} already registered")


def register(f: Formalism) -> Formalism:
    if f.model_type in FORMALISMS:
        raise ValueError(f"formalism {f.model_type!r} registered twice")
    if (f.link_attribute is None) != (f.link_attribute_step is None):
        raise ValueError(f"{f.model_type}: link_attribute and link_attribute_step go together")
    if f.problem is not None and not (f.problem.short and f.problem.noun):
        raise ValueError(f"{f.model_type}: its uncertainty problem needs a short name and a noun")
    if (f.link_attribute is None) != (f.link_store is None):
        raise ValueError(f"{f.model_type}: link_attribute and link_store go together")
    if f.link_attribute_step is not None and not is_place(f.link_attribute_step):
        raise ValueError(f"{f.model_type}: {f.link_attribute_step!r} is not a workflow place")
    unknown = sorted(set(f.graph_analyses) - set(GRAPH_ANALYSES))
    if unknown:
        raise ValueError(f"{f.model_type}: no graph analysis {', '.join(unknown)} (they are "
                         f"{', '.join(GRAPH_ANALYSES)})")
    _check_declared(list(f.results))
    _refuse_clash(list(f.results))
    FORMALISMS[f.model_type] = f
    return f


def register_analysis(a: Analysis) -> Analysis:
    _check_declared([a.result])
    _refuse_clash([a.result])
    ANALYSES.append(a)
    return a


def get(model_type: str | None) -> Formalism | None:
    return FORMALISMS.get(model_type) if model_type else None


def all_formalisms() -> list[Formalism]:
    return list(FORMALISMS.values())


def _owned() -> list[tuple[str, ResultKind]]:
    """Every registered result kind with the model type it belongs to — formalisms first, then analyses."""
    return [(f.model_type, r) for f in FORMALISMS.values() for r in f.results] + [
        (a.model_type, a.result) for a in ANALYSES
    ]


def result_kinds() -> list[ResultKind]:
    return [r for _, r in _owned()]


def results_of(model_type: str, step: str | None = None) -> list[ResultKind]:
    """Every result kind a model type records (its own and any analysis layered on it), optionally only those
    in one workflow step (``schema/workflow.py``)."""
    return [r for mt, r in _owned() if mt == model_type and (step is None or r.step == step)]


def result_kind(kind: str) -> tuple[str, ResultKind] | None:
    """(model type, result kind) for a recorded ``result_kind``, or None if it isn't a registered one."""
    return next(((mt, r) for mt, r in _owned() if r.kind == kind), None)


def kind_model_types() -> dict[str, str]:
    return {r.kind: mt for mt, r in _owned()}


def label(model_type: str) -> str:
    """How a claim pooled from several model types names this one."""
    f = get(model_type)
    return f.source_label if f and f.source_label else model_type.upper()


def quantified(model_type: str | None) -> bool:
    """A type that computes on its own factors (parameters given to part of the map), e.g. SD, BN."""
    f = get(model_type)
    return bool(f and f.parameterised_nodes)


def whole_map_types() -> tuple[str, ...]:
    return tuple(f.model_type for f in FORMALISMS.values() if f.whole_map)


def accepting(analysis: str) -> tuple[str, ...]:
    """The model types that accept a graph analysis (one of ``GRAPH_ANALYSES``), in the order they
    registered."""
    if analysis not in GRAPH_ANALYSES:
        raise KeyError(f"no graph analysis {analysis!r}")
    return tuple(f.model_type for f in FORMALISMS.values() if analysis in f.graph_analyses)


def attribute_home(attribute: str) -> str | None:
    """The model type whose links carry ``attribute`` (where its values are stored), e.g. polarity → cld."""
    return next((f.model_type for f in FORMALISMS.values() if f.link_attribute and f.link_attribute[0] == attribute),
                None)


def link_stores() -> dict[str, LinkStore]:
    """Attribute → how its values are kept, for every attribute a type's links carry."""
    return {f.link_attribute[0]: f.link_store for f in FORMALISMS.values() if f.link_attribute and f.link_store}


def link_store(attribute: str) -> LinkStore | None:
    return link_stores().get(attribute)


def link_owner(attribute: str) -> str:
    """:func:`attribute_home` for an attribute known to be a link's: the type its values are filed under."""
    home = attribute_home(attribute)
    if home is None:
        raise KeyError(f"no model type's links carry {attribute!r}")
    return home


def link_values(paths: Any, attribute: str) -> Any:
    """What is stored of an attribute a type's links carry: its set (``.entries``), empty when nothing has
    been given yet. Shared code reads a polarity or a weight through this, not by the type's path."""
    from latris.repo.yaml_io import load_model_or_default

    return load_model_or_default(link_stores()[attribute].set_model,
                                 paths.view_attribute_path(link_owner(attribute), attribute))


def fingerprint_files(model_type: str, paths: Any) -> list[Path]:
    """Inputs beyond structure, roles and parameters that this model type's results read."""
    out: list[Path] = []
    f = get(model_type)
    if f and f.fingerprint_files:
        out += f.fingerprint_files(paths)
    for a in ANALYSES:
        if a.model_type == model_type and a.fingerprint_files:
            out += a.fingerprint_files(paths)
    return out


def for_analysis(analysis: str) -> ResultKind | None:
    return next((r for r in result_kinds() if r.analysis == analysis), None)


def claims(model_type: str, paths: Any, section: str, *, for_reader: bool = False) -> list[str]:
    """This formalism's claims for one interpretation section ([] for types not registered here); with
    ``for_reader``, the ones worded for someone deciding, where the type has them (``Formalism.reader_claims``)."""
    f = get(model_type)
    if f and for_reader and f.reader_claims:
        return f.reader_claims(paths, section)
    return f.claims(paths, section) if f and f.claims else []


def problem_labels(substrate) -> dict[str, str]:
    """Entity and edge labels, for naming the element a structure problem is about."""
    labels = {e.id: e.label for e in substrate.entities}
    labels.update(
        {e.id: f"{labels.get(e.from_id, e.from_id)} → {labels.get(e.to_id, e.to_id)}" for e in substrate.edges}
    )
    return labels


# Where the spec being built was written (the model its checks were made in), while a build keeps the
# checks it carries; None when it doesn't (``build.build_from_spec`` decides).
_CHECKS_FROM: ContextVar[str | None] = ContextVar("latris_spec_checks_from", default=None)
_SPEC_ORIGIN: ContextVar[ProvenanceOrigin | None] = ContextVar("latris_spec_origin", default=None)


@contextmanager
def keeping_checks_from(made_in: str | None, origin: ProvenanceOrigin | None = None) -> Iterator[None]:
    """While a spec is applied: the checks its items carry are kept, as made in ``made_in``. With None
    they are dropped, and an item counts as checked only by its ``verified`` flag. ``origin`` is the
    spec's own: what an item that states none is stamped with."""
    from latris.operations._actor import carrying
    from latris.schema.common import stamped_as

    token, origin_token = _CHECKS_FROM.set(made_in), _SPEC_ORIGIN.set(origin)
    try:
        with carrying(), stamped_as(origin):
            yield
    finally:
        _CHECKS_FROM.reset(token)
        _SPEC_ORIGIN.reset(origin_token)


def keep_check(item: Any, target: str, root: Path) -> None:
    """Put the check a spec item carries on the thing just made from it (a factor, a link, a source, a
    scenario: what stands on the ladder), as it was made in the model the spec was written from."""
    from latris.operations._actor import carry
    from latris.operations.maturity import mark_checked

    carried = carried_check(item)
    if carried is not None:
        carry(carried)
        try:
            mark_checked(target, root=root)
        finally:
            carry(None)


def carried_check(item: Any) -> Check | None:
    """The check a spec item carries from the model it was written in, if this build keeps them."""
    stated = getattr(item, "checked", None)
    made_in = _CHECKS_FROM.get()
    if stated is None or made_in is None:
        return None
    return Check(author=HumanActor(name=stated.by), at=stated.at, given_in=stated.given_in or made_in)


def spec_checked(item: Any, verified_by: str) -> bool:
    """Whether the spec item about to be written is checked, as the operation writing it takes it.

    A check the item carries is kept as it was made (``_actor.carry``: the operation called next stores
    that check, not one made now). Otherwise its ``verified`` flag counts only when a person built the
    spec: only a person checks. Call it as the ``checked=`` argument of the operation that writes the item,
    every time, so a carried check never outlives its item (tests/operations/test_import_changes_nothing.py)."""
    from latris.operations._actor import carry

    carried = carried_check(item)
    carry(carried)
    return carried is not None or (bool(getattr(item, "verified", False)) and verified_by == "human")


def spec_checks(thing: Any) -> dict[str, Any]:
    """What a spec item says about a thing's check: ``verified`` (it is checked) and ``checked`` (by whom,
    when, where), as keyword arguments for the item."""
    return {"verified": getattr(thing, "checked", None) is not None, "checked": spec_check_of(thing)}


def spec_check_of(thing: Any) -> SpecChecked | None:
    """A thing's check as a spec carries it: who and when, and the model it was made in if not this one."""
    from latris.schema.build_spec import SpecChecked

    check = getattr(thing, "checked", None)
    return SpecChecked(by=check.author.name, at=check.at, given_in=check.given_in) if check else None


def default_origin(verified_by: str) -> ProvenanceOrigin:
    """The origin of a spec item that states none: the spec's own if it gives one, else the builder's."""
    return _SPEC_ORIGIN.get() or ("ai-proposed" if verified_by == "ai" else "human-direct")


def _load() -> None:
    import importlib

    from latris.operations.formalisms._order import MODULES

    for name in MODULES:
        importlib.import_module(f"{__name__}.{name}")


_load()
