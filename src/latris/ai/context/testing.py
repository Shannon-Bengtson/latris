"""The context of the prompt that proposes tests of the model (ProposeTests).

It gives the model as it is built for one model type, the kinds of test that type can have with the options
each takes (what `latris test kinds` gives), and the tests already written. It never gives a result of the
model (a run, an analysis, whether a test passed): an expectation set after seeing the result proves little
(docs/engineering/MODEL_TESTING.md)."""

from __future__ import annotations

from typing import Any

from latris.ai import interactions as inter_ops
from latris.ai.context._shared import (
    APPROVED_TAG,
    REJECTED_TAG,
    ContextPack,
    _edge_lines,
    _format_block,
    _format_kv_block,
    _foundation_summary,
    _load_foundation,
    _load_substrate,
    _relevant_assumptions_exclusions,
    compose_system,
)
from latris.repo.layout import ProjectPaths

# The options every test takes, said once in the prompt; a kind's own list leaves them out.
_EVERY_TEST = ("rationale", "statement", "model_type")
# The options that name something the project must have for a test to be written with them.
_NAMES_SOMETHING = ("dataset", "source", "with_type")


def _kinds(model_type: str, have: set[str]) -> tuple[list[str], dict[str, str]]:
    """The kinds of test a person (or an AI) writes that *model_type* can have, a line each, and the options
    they take between them with what each means: `latris test kinds`, as a prompt reads it. A kind that needs
    something the project doesn't *have* (a dataset, a reference to cite, a second model type) is left out:
    there is nothing a test of it could name."""
    from latris.operations import test_kinds
    from latris.operations.specs import test as test_spec

    lines: list[str] = []
    options: dict[str, str] = {}
    for k in test_kinds.kinds():
        schema = test_spec.test_schema(k, model_type)
        if schema is None or k.automatic or k.comes_with or k.unable(model_type):
            continue
        if any(name in _NAMES_SOMETHING and name not in have for name in schema["required"]):
            continue
        groups = [schema["anyOf"]] if "anyOf" in schema else [g["anyOf"] for g in schema.get("allOf", [])]
        one_of = [[x["required"][0] for x in group] for group in groups]
        needs = [name for name in schema["required"] if name not in _EVERY_TEST]
        said = {*_EVERY_TEST, *needs, *(name for group in one_of for name in group)}
        also = [name for name in schema["properties"] if name not in said]
        lines.append(f"{k.name}: {schema['description']} Needs: "
                     f"{', '.join([*needs, *('one of ' + ' / '.join(g) for g in one_of)]) or '(nothing more)'}. "
                     f"Also takes: {', '.join(also) or '(nothing more)'}.")
        for name in schema["properties"]:
            if name not in _EVERY_TEST:
                options.setdefault(name, schema["properties"][name]["description"])
    return lines, options


def _candidate_line(c: Any, *, value: bool) -> str:
    """An input or an output of the model, as a test names it. An input's value is part of the model (what
    it is set to); an output's is a result, and is never shown."""
    said = [f'"{c.label}"']
    if c.cell:
        said.append(f"cell {c.cell}")
    if c.states:
        said.append("states: " + ", ".join(str(s) for s in c.states))
    if c.units:
        said.append(f"units: {c.units}")
    if value and c.value is not None:
        said.append(f"set to {c.value}")
    if value and (c.valid_min is not None or c.valid_max is not None):
        said.append(f"valid from {c.valid_min if c.valid_min is not None else '-inf'} to "
                    f"{c.valid_max if c.valid_max is not None else 'inf'}")
    if not value and c.needs_metric:
        said.append("a time series: say which number of it with `metric`")
    return "; ".join(said)


def _reads_and_changes(paths: ProjectPaths, model_type: str) -> str:
    """What a test of this model type can read and what it can change, where the type computes outputs from
    inputs. Building this reads the model's files; nothing is run."""
    from latris.operations import contract

    try:
        predictor = contract.predictor_for(model_type, paths)
        outputs, inputs = predictor.outputs(), predictor.inputs()
    except Exception:  # noqa: BLE001 — a type with no outputs to list, or a model not built yet: the factors stand
        return ""
    return (_format_block("What a test can read (the model's outputs)",
                          [_candidate_line(c, value=False) for c in outputs])
            + _format_block("What a test can change (the model's inputs)",
                            [_candidate_line(c, value=True) for c in inputs]))


def _written(paths: ProjectPaths, model_type: str) -> list[str]:
    """The tests already written for this model type: what each says and its kind. Not its criterion's
    outcome, its runs or where it stands, which are results."""
    from latris.operations import model_tests

    return [f"{t.kind}: {t.statement}" for t in model_tests.load(paths).tests
            if t.model_type == model_type and t.retired is None]


def _proposed_before(paths: ProjectPaths) -> list[dict[str, Any]]:
    """Earlier calls of this prompt, tagged as a person left them, so what they rejected isn't proposed again."""
    tags = {"approved": APPROVED_TAG, "rejected": REJECTED_TAG}
    return [{"tag": tags.get(r.adoption, "[PENDING]"), "summary": r.response_summary,
             "rationale": r.rejection_reason}
            for r in inter_ops.list_interactions(prompt_name="ProposeTests", limit=6, root=paths.root)
            if r.adoption in ("approved", "rejected", "pending")]


def _build_propose_tests(paths: ProjectPaths, inputs: dict[str, Any]) -> ContextPack:
    """Context for ProposeTests: the project, the model as built for one model type (its factors and links,
    what a test can read and change), the kinds of test that type can have, the tests already written, the
    references a criterion can cite, and earlier proposals. No result of the model."""
    from latris.ai import prompts
    from latris.operations.datasets import list_datasets
    from latris.operations.references import list_references
    from latris.schema.model_types import get_model_type

    model_type = inputs.get("model_type")
    if not model_type:
        raise ValueError("ProposeTests proposes tests of one model type, and this project has none selected: "
                         "select one (`latris project select-models`), or name it as `model_type`")
    spec = get_model_type(model_type)
    substrate = _load_substrate(paths)
    foundation = _load_foundation(paths)
    references = list_references(paths.root)
    datasets = list_datasets(paths.root)
    others = [t for t in foundation.selected_model_types if t != model_type]
    have = {name for name, there in (("dataset", datasets), ("source", references), ("with_type", others)) if there}
    kinds, options = _kinds(model_type, have)
    if not kinds:
        raise ValueError(f"{model_type} can't have a test a person writes, so there is nothing to propose")
    asex = _relevant_assumptions_exclusions(paths)
    before = _proposed_before(paths)
    focus = str(inputs.get("focus") or "").strip()

    user = (
        "# Project foundation\n"
        f"{_foundation_summary(foundation)}"
        f"# The model\nModel type: {model_type} ({spec.display_name}). {spec.description}\n\n"
        + _format_block("Factors", [f'"{e.label}" ({e.kind})' for e in substrate.entities])
        + _format_block("Links", _edge_lines(substrate))
        + _reads_and_changes(paths, model_type)
        + _format_block("Assumptions", asex["assumptions"])
        + f"\n# Tests\nGive `model_type` as {model_type}.\n\n"
        + _format_block("Kinds of test this model type can have", kinds)
        + _format_block("What each option holds", [f"{name}: {said}" for name, said in options.items()])
        + _format_block("Tests already written (don't propose them again)", _written(paths, model_type))
        + (_format_block("References a criterion can cite (`source` takes a key from this list, never another)",
                         [f"{r.bibkey}: {r.title}" for r in references]) if references else "")
        + (_format_block("Datasets a test can read (`dataset` takes a name from this list)",
                         [f"{d.name}: columns {', '.join(c.name for c in d.columns) or '(not a table)'}"
                          for d in datasets]) if datasets else "")
        + (_format_block("The project's other model types (`with_type` takes one of these)", others)
           if others else "")
        + _format_kv_block("Earlier proposals of tests", before)
        + ("_The proposals above are for context only: don't propose again what a person rejected._\n"
           if before else "")
        + (f"\n# What the person asked for\n{focus}\n" if focus else "")
    )
    return ContextPack(system=compose_system(prompts.get("ProposeTests")), user=user)
