"""The project foundation: its question, its free-text fields and its model types (``latris project …``,
``/api/project``)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.schema import ProjectFoundation, ProvenanceOrigin

STEP = "frame.question"
MODEL_TYPE_STEP = "frame.model_type"

FoundationField = Literal["name", "background", "boundary", "exclusions", "predictions", "coverage_dimensions",
                "granularity_level", "audience", "probability_scale"]


def _types(n: int) -> list[str]:
    """The first ``n`` model types in the registry, for the examples (no type is named in shared code)."""
    from latris.schema.model_types import list_model_types

    return [t.id for t in list_model_types()[:n]]


class Foundation(ProjectFoundation):
    """The foundation, and when the project was created and last changed (its first and latest commits)."""

    created: str | None = None
    updated: str | None = None


def _foundation(ctx: OpContext) -> Foundation:
    from latris.operations.project import load_foundation
    from latris.repo import git
    from latris.repo.git import GitError

    paths, foundation = load_foundation(ctx.root)
    created = updated = None
    try:
        head = git.head_sha(paths.root)
        first = git.first_commit(paths.root)
        created = git.commit_timestamp(first, paths.root).isoformat()
        updated = git.commit_timestamp(head, paths.root).isoformat()
    except (GitError, IndexError):
        pass
    return Foundation(**foundation.model_dump(), created=created, updated=updated)


@operation("project.show", cli="project show", route=("GET", "/api/project"), step="frame", examples=[{}])
def show(inp: NoInput, ctx: OpContext) -> Foundation:
    """The project foundation: its question, fields and model types."""
    return _foundation(ctx)


class QuestionInput(BaseModel):
    statement: str = Arg(help="The modelling question to record.")


@operation("project.set-question", cli="project set-question", route=("PUT", "/api/project/question"), step=STEP,
           mutates=True, output=Foundation, examples=[{"statement": "Why do volunteers leave?"}])
def set_question(inp: QuestionInput, ctx: OpContext) -> Done[Foundation]:
    """Set or update the project's modelling question."""
    from latris.operations.project import set_question as set_q

    _root, sha = set_q(ctx.root, inp.statement)
    return Done(_foundation(ctx), sha)


class FieldInput(BaseModel):
    field: FoundationField = Arg(help="name | background | boundary | exclusions | predictions | coverage_dimensions | "
                            "granularity_level | audience | probability_scale")
    value: str = Arg(help="Its new value.")


@operation("project.set", cli="project set", route=("PUT", "/api/project/field"), step="frame", mutates=True,
           output=Foundation, examples=[{"field": "audience", "value": "The volunteer committee"}])
def set_field(inp: FieldInput, ctx: OpContext) -> Done[Foundation]:
    """Set a free-text foundation field, or the scale of probability words the project's reports use
    (`probability_scale`: one of the scales `latris foundations` lists, icd203 when none is chosen). The question
    itself is `project set-question`."""
    from latris.operations.project import set_foundation_field

    _root, sha = set_foundation_field(inp.field, inp.value, root=ctx.root)
    return Done(_foundation(ctx), sha)


class ModelsInput(BaseModel):
    model_types: list[str] = Arg(help="Model type IDs to select; `latris capabilities` lists them.")


@operation("project.select-models", cli="project select-models", route=("PUT", "/api/project/models"),
           step=MODEL_TYPE_STEP, mutates=True, output=Foundation, examples=lambda: [{"model_types": _types(3)}])
def select_models(inp: ModelsInput, ctx: OpContext) -> Done[Foundation]:
    """Set the project's model types (without recording why: `project choose` does). A type taken off has the
    decision that chose it closed as reversed."""
    from latris.operations.project import select_model_types

    _root, sha = select_model_types(inp.model_types, root=ctx.root)
    return Done(_foundation(ctx), sha)


class ChooseInput(BaseModel):
    model_type: str = Arg(help="Model type ID.")
    rationale: str = Opt(..., "--rationale", help="Why this model type suits the question (the report's "
                                                  "Modelling Approach).")
    origin: ProvenanceOrigin = Opt("human-direct", "--origin", help="Who decided: human-direct, ai-proposed, …",
                                   hidden=True)


@operation("project.choose", cli="project choose", route=("POST", "/api/project/choose"), step=MODEL_TYPE_STEP,
           mutates=True, output=Foundation,
           examples=lambda: [{"model_type": _types(2)[1], "rationale": "It suits the question."}])
def choose(inp: ChooseInput, ctx: OpContext) -> Done[Foundation]:
    """Choose a model type and record why (or record a new reason for one already chosen)."""
    from latris.operations.project import add_model_choice

    _root, sha = add_model_choice(inp.model_type, inp.rationale, origin=inp.origin, root=ctx.root)
    return Done(_foundation(ctx), sha)


@operation("project.revise", cli="project revise", route=("POST", "/api/project/revise"), step=MODEL_TYPE_STEP,
           mutates=True, output=Foundation,
           examples=lambda: [{"model_type": _types(1)[0], "rationale": "A new reason."}])
def revise(inp: ChooseInput, ctx: OpContext) -> Done[Foundation]:
    """Record a new reason for a model type already chosen."""
    from latris.operations.project import revise_model_choice

    _root, sha = revise_model_choice(inp.model_type, inp.rationale, origin=inp.origin, root=ctx.root)
    return Done(_foundation(ctx), sha)


class RetireInput(BaseModel):
    model_type: str = Arg(help="Model type ID.")
    rationale: str = Opt("", "--rationale", help="Why it no longer suits the question.")


@operation("project.retire", cli="project retire", route=("POST", "/api/project/retire"), step=MODEL_TYPE_STEP,
           mutates=True, output=Foundation,
           examples=lambda: [{"model_type": _types(3)[2], "rationale": "No longer suits."}])
def retire(inp: RetireInput, ctx: OpContext) -> Done[Foundation]:
    """Stop using a model type, and record why. Its model stays in the project's history."""
    from latris.operations.project import retire_model_choice

    _root, sha = retire_model_choice(inp.model_type, inp.rationale, root=ctx.root)
    return Done(_foundation(ctx), sha)


class UpdateInput(BaseModel):
    name: str | None = Opt(None, "--name", help="The project's name.")
    statement: str | None = Opt(None, "--question", help="The modelling question.")
    background: str | None = Opt(None, "--background")
    boundary: str | None = Opt(None, "--boundary")
    exclusions: str | None = Opt(None, "--exclusions")
    predictions: str | None = Opt(None, "--predictions")
    coverage_dimensions: str | None = Opt(None, "--coverage-dimensions")
    granularity_level: str | None = Opt(None, "--granularity-level")
    audience: str | None = Opt(None, "--audience")
    probability_scale: str | None = Opt(None, "--probability-scale", help="The scale of probability words the "
                                        "project's reports use: one of those `latris foundations` lists.")
    selected_model_types: list[str] | None = Opt(None, "--model-type", help="A model type to select "
                                                                         "(repeatable; replaces the selection).")


@operation("project.update", cli="project update", route=("PATCH", "/api/project"), step="frame", mutates=True,
           output=Foundation,
           examples=[{"name": "Volunteers", "audience": "The committee", "statement": "Why do volunteers leave?"}])
def update(inp: UpdateInput, ctx: OpContext) -> Done[Foundation]:
    """Change several foundation fields in one commit (only those given; nothing when none changes)."""
    from latris.operations.project import update_foundation

    fields = inp.model_dump(exclude={"statement", "selected_model_types"})
    sha = update_foundation(fields, statement=inp.statement, selected_model_types=inp.selected_model_types,
                            root=ctx.root)
    return Done(_foundation(ctx), sha)
