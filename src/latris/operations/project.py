"""Operations against the project foundation (``project.yaml``)."""

from __future__ import annotations

from pathlib import Path

from latris.operations import provenance as prov_ops
from latris.operations.batch import batch
from latris.operations.commit import auto_commit
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, load_model
from latris.schema import ProjectFoundation
from latris.schema.provenance import Decision


def load_foundation(start: Path | None = None) -> tuple[ProjectPaths, ProjectFoundation]:
    paths = require_project(start)
    return paths, load_model(ProjectFoundation, paths.project_yaml)


def active_model_type(model_type: str | None = None, *, root: Path | None = None) -> str:
    """The model type a per-type command works on: the one named, else the project's first selected type.

    A project with no model type is a model map and nothing more; it is never read as some type by default,
    so with neither this raises, saying how to choose one.
    """
    if model_type:
        return model_type
    _, foundation = load_foundation(root)
    if foundation.selected_model_types:
        return foundation.selected_model_types[0]
    raise ValueError("this project has no model type yet, so there is none to do this for: choose one "
                     "(`latris project select-models <type>`; `latris capabilities` lists them) or name one")


def update_selected_models(
    model_type_ids: list[str],
    *,
    root: Path | None = None,
) -> tuple[Path, str]:
    """Set the project's selected model types.

    Validates each ID against the model-type registry and rejects
    ``planned`` or unknown types.
    """
    from latris.schema.model_types import get_model_type

    for mid in model_type_ids:
        spec = get_model_type(mid)  # raises ValueError if unknown
        if spec.availability != "stable":
            raise ValueError(
                f"Cannot select model type {mid!r}: availability is {spec.availability!r} "
                "(only stable types allowed)"
            )

    paths, existing = load_foundation(root)
    updated = existing.model_copy(update={"selected_model_types": model_type_ids})
    dump_model(updated, paths.project_yaml)
    sha = auto_commit(
        paths.root,
        subject="Updated selected model types",
        body=f"Selected: {', '.join(model_type_ids) or '(none)'}",
        provenance="human-authored",
        paths=[paths.project_yaml],
    )
    return paths.root, sha


def _select(model_type_ids: list[str], paths: ProjectPaths, foundation: ProjectFoundation) -> None:
    """Write the selection and close the decision of each type it drops (inside a batch)."""
    dropped = [m for m in foundation.selected_model_types or [] if m not in model_type_ids]
    update_selected_models(model_type_ids, root=paths.root)
    for mid in dropped:
        prov_ops.reverse_model_type_decision(mid, root=paths.root)


def select_model_types(model_type_ids: list[str], *, root: Path | None = None) -> tuple[Path, str]:
    """Set the project's model types as one change. A type dropped from the list has the decision that chose
    it closed as reversed, as ``retire_model_choice`` does; a type added has no reason recorded until one is
    given (``add_model_choice``)."""
    paths, existing = load_foundation(root)
    with batch(paths.root, subject="Updated selected model types"):
        _select(model_type_ids, paths, existing)
    return paths.root, git.head_sha(paths.root)


# ---------------------------------------------------------------------------
# Model choices: why each model type was chosen is a decision about the
# project (its ``model_type:<id>`` attribute), with the other decisions.
# ``selected_model_types`` stays the live set. Choosing a type with a reason
# writes the decision, a new reason revises it, and retiring the type closes
# it as reversed, so it stays on record.
# ---------------------------------------------------------------------------


def add_model_choice(
    model_type_id: str,
    rationale: str = "",
    *,
    origin: str = "human-direct",
    root: Path | None = None,
) -> tuple[Path, str]:
    """Select a model type and, when a reason is given, record the decision, in a single commit.

    If the type is already selected, this is treated as a rationale revision.
    """
    paths, existing = load_foundation(root)
    current = list(existing.selected_model_types or [])
    if model_type_id in current:
        return revise_model_choice(model_type_id, rationale, origin=origin, root=root)
    new_list = [*current, model_type_id]
    with batch(paths.root, subject=f"Selected model type: {model_type_id}"):
        update_selected_models(new_list, root=root)
        prov_ops.decide_model_type(model_type_id, rationale, origin=origin, root=root)
    return paths.root, git.head_sha(paths.root)


def retire_model_choice(
    model_type_id: str,
    rationale: str = "",
    *,
    root: Path | None = None,
) -> tuple[Path, str]:
    """Deselect a model type and close the decision that chose it as reversed (it stays on record)."""
    paths, existing = load_foundation(root)
    current = list(existing.selected_model_types or [])
    if model_type_id not in current:
        chosen = ", ".join(current) or "none"
        raise ValueError(f"{model_type_id!r} isn't one of the project's model types (chosen: {chosen})")
    new_list = [m for m in current if m != model_type_id]
    with batch(paths.root, subject=f"Retired model type: {model_type_id}"):
        update_selected_models(new_list, root=root)
        prov_ops.reverse_model_type_decision(model_type_id, rationale, root=root)
    return paths.root, git.head_sha(paths.root)


def revise_model_choice(
    model_type_id: str,
    rationale: str,
    *,
    origin: str = "human-direct",
    root: Path | None = None,
) -> tuple[Path, str]:
    """Give the decision that chose a model type a new reason (or record one where there was none)."""
    paths = require_project(root)
    prov_ops.decide_model_type(model_type_id, rationale, origin=origin, root=root)
    return paths.root, git.head_sha(paths.root)


def current_model_choices(root: Path | None = None) -> dict[str, Decision]:
    """The standing decision for each currently selected model type, in the order they were selected.

    Types selected without a recorded reason are simply absent: callers treat that as "rationale
    missing".
    """
    paths, existing = load_foundation(root)
    decisions = prov_ops.model_type_decisions(paths)
    return {m: decisions[m] for m in existing.selected_model_types or [] if m in decisions}


def set_question(start: Path | None, statement: str) -> tuple[Path, str]:
    paths, existing = load_foundation(start)
    updated = existing.model_copy(update={"statement": statement})
    dump_model(updated, paths.project_yaml)
    verb = "Set" if existing.statement != statement else "Refreshed"
    subject = f"{verb} modelling question"
    sha = auto_commit(
        paths.root,
        subject=subject,
        body=f"Modelling question: {statement}",
        provenance="human-authored",
        paths=[paths.project_yaml],
    )
    return paths.root, sha


# String fields on ProjectFoundation that `set_foundation_field` is allowed
# to write. `statement` and `selected_model_types` have their own dedicated
# operations and are deliberately excluded.
_EDITABLE_FOUNDATION_FIELDS = (
    "name",
    "background",
    "boundary",
    "exclusions",
    "predictions",
    "coverage_dimensions",
    "granularity_level",
    "audience",
    "probability_scale",
)


def _check_field(field: str, value: str) -> None:
    """Refuse a value a foundation field can't hold: an empty name, a scale the registry doesn't hold."""
    if field == "name" and not value.strip():
        raise ValueError("The project needs a name.")
    if field == "probability_scale":
        from latris.operations import reader

        if value not in reader.SCALES:
            raise ValueError(f"no probability scale is called {value!r}; the scales are: {', '.join(reader.SCALES)} "
                             "(`latris foundations` describes each)")


def set_foundation_field(
    field: str,
    value: str,
    *,
    root: Path | None = None,
) -> tuple[Path, str]:
    """Set one of the project foundation's free-text fields.

    Whitelisted to: name, background, boundary, exclusions, predictions.
    Use ``set_question`` for ``statement`` and ``update_selected_models``
    for ``selected_model_types`` — those have their own commit messages.
    """
    if field not in _EDITABLE_FOUNDATION_FIELDS:
        raise ValueError(
            f"field must be one of {_EDITABLE_FOUNDATION_FIELDS}; got {field!r}"
        )
    _check_field(field, value)
    paths, existing = load_foundation(root)
    updated = existing.model_copy(update={field: value})
    dump_model(updated, paths.project_yaml)
    sha = auto_commit(
        paths.root,
        subject=f"Set project {field}",
        body=f"{field}: {value[:200]}{'…' if len(value) > 200 else ''}",
        provenance="human-authored",
        paths=[paths.project_yaml],
    )
    return paths.root, sha


def update_foundation(
    fields: dict[str, str | None] | None = None,
    *,
    statement: str | None = None,
    selected_model_types: list[str] | None = None,
    root: Path | None = None,
) -> str | None:
    """Apply several foundation edits as one commit; ``None`` when nothing changed.

    ``fields`` maps free-text field names (see :func:`set_foundation_field`)
    to new values; ``None`` values and unchanged ones are skipped. The
    question and the model selection go through their own operations so
    they keep their side effects, all inside one batch.
    """
    fields = {k: v for k, v in (fields or {}).items() if v is not None}
    unknown = sorted(set(fields) - set(_EDITABLE_FOUNDATION_FIELDS))
    if unknown:
        raise ValueError(f"field must be one of {_EDITABLE_FOUNDATION_FIELDS}; got {unknown}")
    for name, value in fields.items():
        _check_field(name, str(value))
    paths, foundation = load_foundation(root)
    changed = {k: v for k, v in fields.items() if getattr(foundation, k) != v}
    statement_changed = statement is not None and statement != foundation.statement
    models_changed = selected_model_types is not None and selected_model_types != foundation.selected_model_types
    if not (changed or statement_changed or models_changed):
        return None

    updated = foundation.model_copy(update=changed)
    subject = f"Updated project: {updated.name or 'untitled'}"
    sha_before = git.head_sha(paths.root)
    with batch(paths.root, subject=subject):
        if changed:
            dump_model(updated, paths.project_yaml)
            auto_commit(paths.root, subject=subject, paths=[paths.project_yaml])
        if statement_changed:
            set_question(paths.root, statement)  # type: ignore[arg-type]
        if models_changed:
            _select(selected_model_types, paths, foundation)  # type: ignore[arg-type]
    sha_after = git.head_sha(paths.root)
    return sha_after if sha_after != sha_before else None
