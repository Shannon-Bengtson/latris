"""Interpret: the sections, their claims and their prose (``latris interpret …``, ``/api/interpret``)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.schema.interpretation import InterpretSection

STEP = "interpret.interpretation"

SECTION_HELP = "Section ID, or section type (e.g. answer_to_question)."
MODEL_TYPE_HELP = "Pick between model types' sections."
EXAMPLE_PROSE_VERSION = "version_" + "0" * 25 + "1"  # the parity fixture's earlier prose of answer_to_question


class SectionView(InterpretSection):
    """A section as every surface shows it: the stored section, its title, whether its prose is out of date,
    and its hedge signals (they follow the evidence coverage and accepted findings, so they aren't stored)."""

    title: str
    stale: bool  # the claims changed after the prose was written
    hedge_active: bool  # coverage below half and no accepted findings: prose is held to hedged language
    coverage_ratio: float


class Interpretation(BaseModel):
    sections: list[SectionView]


class SkippedModelType(BaseModel):
    """A chosen model type that got no sections: it isn't ready (a CLD with no loops, a DAG with a cycle)."""

    model_type: str
    reason: str


class Initialised(Interpretation):
    skipped: list[SkippedModelType]


class Generated(BaseModel):
    """What generating a section's prose wrote, and the AI call that wrote it."""

    section: SectionView
    interaction_id: str | None
    cost_usd: float | None


class Failed(BaseModel):
    section_type: str
    error: str


class GeneratedAll(BaseModel):
    generated: list[Generated]
    failed: list[Failed]
    total_cost_usd: float


class SectionSpecView(BaseModel):
    section_type: str
    display_name: str
    description: str
    audience: Literal["technical", "stakeholder"]
    applicable_model_types: list[str]
    prompt_name: str


class SectionSpecs(BaseModel):
    specs: list[SectionSpecView]


def views(sections: list[InterpretSection], ctx: OpContext) -> list[SectionView]:
    """Each section with its title, staleness and hedge signals."""
    from latris.operations.interpret import coverage_ratio, hedge_mode_active
    from latris.operations.interpret_registry import INTERPRET_SECTION_REGISTRY
    from latris.repo.project import require_project

    paths = require_project(ctx.root)
    cache: dict[str, tuple[bool, float]] = {}
    out: list[SectionView] = []
    for s in sections:
        mt = s.model_type
        if mt and mt not in cache:
            cache[mt] = (hedge_mode_active(mt, paths), coverage_ratio(mt, paths)[2])
        active, ratio = cache.get(mt, (False, 1.0))
        spec = INTERPRET_SECTION_REGISTRY.get(s.section_type)
        out.append(SectionView(**s.model_dump(), title=spec.display_name if spec else s.section_type,
                               stale=s.is_stale(), hedge_active=active, coverage_ratio=ratio))
    return out


@operation("interpret.list", cli="interpret list", route=("GET", "/api/interpret"), step=STEP,
           examples=[{}])
def list_sections(inp: NoInput, ctx: OpContext) -> Interpretation:
    """The interpretation sections: their claims, prose and whether the prose is out of date."""
    from latris.operations.interpret import load_interpretation

    return Interpretation(sections=views(load_interpretation(root=ctx.root).sections, ctx))


class ShowInput(BaseModel):
    section: str = Arg(help=SECTION_HELP)
    model_type: str | None = Opt(None, "--model-type", "-m", help=MODEL_TYPE_HELP)


@operation("interpret.show", cli="interpret show", route=("GET", "/api/interpret/sections/{section}"), step=STEP,
           examples=[{"section": "answer_to_question"}])
def show(inp: ShowInput, ctx: OpContext) -> SectionView:
    """A section's claims (what the model supports) and its current prose.

    The claims are what the prose should say — write from them with `latris interpret set-prose`.
    """
    from latris.operations.interpret import resolve_section

    return views([resolve_section(inp.section, model_type=inp.model_type, root=ctx.root)], ctx)[0]


@operation("interpret.initialise", cli="interpret initialise", route=("POST", "/api/interpret/initialise"),
           step=STEP, mutates=True, output=Initialised, examples=[{}])
def initialise(inp: NoInput, ctx: OpContext) -> Done[Initialised]:
    """Create interpretation sections (with their claims) for all selected model types.

    A selected type whose structure isn't ready (a CLD with no loops, a DAG with a cycle) gets none; the
    result says which and why.
    """
    from latris.operations.interpret import initialise_sections

    store, sha, skipped = initialise_sections(root=ctx.root)
    return Done(Initialised(sections=views(store.sections, ctx),
                            skipped=[SkippedModelType(model_type=m, reason=r) for m, r in skipped]), sha)


class SetProseInput(BaseModel):
    section: str = Arg(help=SECTION_HELP)
    prose: str = Arg(help="The prose for this section.")
    model_type: str | None = Opt(None, "--model-type", "-m", help=MODEL_TYPE_HELP)
    by: Literal["human", "ai"] | None = Opt(
        None, "--by", help="human | ai — who wrote it (default: human; ai when an AI agent runs this).")


@operation("interpret.set-prose", cli="interpret set-prose", route=("PATCH", "/api/interpret/sections/{section}/prose"),
           step=STEP, mutates=True, person=True, output=SectionView,
           examples=[{"section": "answer_to_question", "prose": "The model answers it."}])
def set_prose(inp: SetProseInput, ctx: OpContext) -> Done[SectionView]:
    """Write a section's prose yourself (no AI key needed).

    Stick to the section's claims (`latris interpret show`). `--by ai` records it as AI-written. Either way
    the report marks it out of date when the claims change.
    """
    from latris.operations.interpret import resolve_section, update_prose

    by = ctx.by(inp.by)
    if by == "human":
        ctx.require_person("Prose --by human")
    target = resolve_section(inp.section, model_type=inp.model_type, root=ctx.root)
    section, sha = update_prose(target.id, inp.prose, source="ai" if by == "ai" else "human-edit",
                                written_by_agent=by == "ai", root=ctx.root)
    return Done(views([section], ctx)[0], sha)


class RestoreProseInput(BaseModel):
    section: str = Arg(help=SECTION_HELP)
    version: str = Arg(help="The version to bring back: its ID (`latris interpret show` lists them), or a prefix.")
    model_type: str | None = Opt(None, "--model-type", "-m", help=MODEL_TYPE_HELP)


@operation("interpret.restore-prose", cli="interpret restore-prose",
           route=("POST", "/api/interpret/sections/{section}/prose/restore"),
           step=STEP, mutates=True, person=True, output=SectionView,
           examples=[{"section": "answer_to_question", "version": EXAMPLE_PROSE_VERSION}])
def restore_prose(inp: RestoreProseInput, ctx: OpContext) -> Done[SectionView]:
    """Bring back an earlier version of a section's prose.

    It is saved as a new version, so nothing is lost: the section's versions (`prose_versions`) keep every
    draft, and the new one says which it restores and who restored it. Choosing the text is a person's
    call, like `set-prose --by human`. The prose is then held against the current claims.
    """
    from latris.operations.interpret import resolve_section
    from latris.operations.interpret import restore_prose as restore

    ctx.require_person("Restoring prose")
    target = resolve_section(inp.section, model_type=inp.model_type, root=ctx.root)
    section, sha = restore(target.id, inp.version, root=ctx.root)
    return Done(views([section], ctx)[0], sha)


class RefreshInput(BaseModel):
    section: str | None = Opt(None, "--section", "-s",
                              help="Section ID or type to refresh. Omit to refresh all sections.")
    model_type: str | None = Opt(None, "--model-type", "-m", help=MODEL_TYPE_HELP)


@operation("interpret.refresh-claims", cli="interpret refresh-claims",
           route=("POST", "/api/interpret/refresh-claims"), step=STEP, mutates=True, output=Interpretation,
           examples=[{}])
def refresh_claims(inp: RefreshInput, ctx: OpContext) -> Done[Interpretation]:
    """Re-extract claims from project state into one or all sections.

    Prose written against the old claims is then marked out of date, in `interpret list`/`show`,
    `gate communicate` and the report. The result is the sections refreshed.
    """
    from latris.operations import interpret as ops

    if inp.section is None:
        store, sha = ops.refresh_all_claims(root=ctx.root)
        return Done(Interpretation(sections=views(store.sections, ctx)), sha)
    target = ops.resolve_section(inp.section, model_type=inp.model_type, root=ctx.root)
    section, sha = ops.refresh_claims(target.id, root=ctx.root)
    return Done(Interpretation(sections=views([section], ctx)), sha)


class GenerateInput(BaseModel):
    section: str = Arg(help=SECTION_HELP)
    model_type: str | None = Opt(None, "--model-type", help=MODEL_TYPE_HELP)
    model: str | None = Opt(None, "--model", "-m", help="The AI model to use (default: the project's).")
    yes: bool = Opt(False, "--yes", "-y", hidden=True, help="Accepted for symmetry; interpret prompts auto-approve.")


@operation("interpret.generate-prose", cli="interpret generate-prose",
           route=("POST", "/api/interpret/sections/{section}/generate-prose"), step="ai", mutates=True,
           output=Generated, examples=[{"section": "answer_to_question"}])
def generate_prose(inp: GenerateInput, ctx: OpContext) -> Done[Generated]:
    """Write a section's prose with its AI prompt, and save it.

    Refused while the gate into Interpret has an item that blocks (required variables the completeness
    check found missing, where the project makes that block): the server answers 409 ``gate_blocked``.
    """
    from latris.operations.interpret import generate_prose as generate
    from latris.operations.interpret import resolve_section

    target = resolve_section(inp.section, model_type=inp.model_type, root=ctx.root)
    out = generate(target.id, model=inp.model, surface="server" if ctx.surface == "server" else None,
                   root=ctx.root)
    return Done(Generated(section=views([out.section], ctx)[0], interaction_id=out.interaction_id,
                          cost_usd=out.cost_usd), out.commit_sha)


class GenerateAllInput(BaseModel):
    model: str | None = Opt(None, "--model", "-m", help="The AI model to use (default: the project's).")
    yes: bool = Opt(False, "--yes", "-y", hidden=True, help="Accepted for symmetry; interpret prompts auto-approve.")


@operation("interpret.generate-all", cli="interpret generate-all", route=("POST", "/api/interpret/generate-all"),
           step="ai", mutates=True, output=GeneratedAll, fails_when=lambda r: 1 if r.failed else 0,
           examples=[{}])
def generate_all(inp: GenerateAllInput, ctx: OpContext) -> Done[GeneratedAll]:
    """Generate AI prose for every section. Carries on past a section that fails, and says which did."""
    from latris.operations.interpret import generate_prose as generate
    from latris.operations.interpret import load_interpretation
    from latris.repo import git
    from latris.repo.project import require_project

    store = load_interpretation(root=ctx.root)
    generated: list[Generated] = []
    failed: list[Failed] = []
    for s in store.sections:
        try:
            out = generate(s.id, model=inp.model, surface="server" if ctx.surface == "server" else None,
                           root=ctx.root)
        except Exception as exc:  # noqa: BLE001 — per-section tolerance on purpose
            failed.append(Failed(section_type=s.section_type, error=str(exc)))
            continue
        generated.append(Generated(section=views([out.section], ctx)[0], interaction_id=out.interaction_id,
                                   cost_usd=out.cost_usd))
    total = sum(g.cost_usd or 0.0 for g in generated)
    sha = git.head_sha(require_project(ctx.root).root) if generated else None
    return Done(GeneratedAll(generated=generated, failed=failed, total_cost_usd=total), sha)


def _first_type_with_sections() -> str:
    from latris.operations.interpret_registry import INTERPRET_SECTION_REGISTRY

    return next(t for spec in INTERPRET_SECTION_REGISTRY.values() for t in spec.applicable_model_types)


class SectionsForInput(BaseModel):
    model_type: str = Arg(help="The model type.")


@operation("interpret.sections", cli="interpret sections",
           route=("GET", "/api/interpret/sections-for-model/{model_type}"), step=STEP, needs_project=False,
           examples=lambda: [{"model_type": _first_type_with_sections()}])
def sections_for(inp: SectionsForInput, ctx: OpContext) -> SectionSpecs:
    """The sections a model type's interpretation has, and the prompt that writes each."""
    from dataclasses import asdict

    from latris.operations import formalisms  # noqa: F401 — registers the model types
    from latris.operations.interpret_registry import get_sections_for_model_types
    from latris.schema.model_types import get_model_type

    get_model_type(inp.model_type)  # an unknown type is refused, not answered with nothing
    return SectionSpecs(specs=[SectionSpecView(**asdict(s)) for s in get_sections_for_model_types([inp.model_type])])

