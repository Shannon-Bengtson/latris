"""One operation per step of Analyse: run a model type's uncertainty or sensitivity analysis (latris#151).

Each type declares its analyses on its formalism as result kinds at a workflow step (``ResultKind.step``),
each with the build-spec analysis that runs it and, at the sensitivity step, the methods it offers
(``ResultKind.methods``). This module names no type: for a step, a type and a method it finds the kind,
validates the options against its spec analysis (an option the type doesn't take is refused, naming those it
does), and runs it through the kind's own ``run``, recording the result as the per-type commands did.

The type is the one named or the project's first selected type (``operations/project.active_model_type``);
never a default type.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations.project import active_model_type
from latris.repo.project import require_project

STEPS = ("uncertainty", "sensitivity")


def _kinds(step: str, model_type: str) -> list[Any]:
    from latris.operations import formalisms

    return [r for mt, r in formalisms._owned() if mt == model_type and r.step == f"analyse.{step}"]


def model_types(step: str) -> list[str]:
    """The types with an analysis at ``step``."""
    from latris.operations import formalisms

    return list(dict.fromkeys(mt for mt, r in formalisms._owned() if r.step == f"analyse.{step}"))


def methods(step: str, model_type: str) -> list[str]:
    return [m for r in _kinds(step, model_type) for m in r.methods]


def pick(step: str, model_type: str, method: str | None = None) -> Any:
    """The result kind that runs ``step`` for ``model_type`` (by ``method`` where the type offers several)."""
    if step not in STEPS:
        raise ValueError(f"the steps here are {', '.join(STEPS)}")
    kinds = _kinds(step, model_type)
    if not kinds:
        raise ValueError(f"no {step} analysis for a {_name(model_type)}; it is for {', '.join(model_types(step))}")
    if method is None:
        if len(kinds) == 1:
            return kinds[0]
        unnamed = [r for r in kinds if r.without_method]
        if len(unnamed) == 1:
            return unnamed[0]
        raise ValueError(f"say which method (--method): {', '.join(methods(step, model_type))}")
    chosen = [r for r in kinds if method in r.methods]
    if not chosen:
        offered = methods(step, model_type)
        raise ValueError(f"a {_name(model_type)} {step} analysis has no method {method!r}"
                         + (f"; it offers {', '.join(offered)}" if offered else ""))
    return chosen[0]


def _name(model_type: str) -> str:
    from latris.schema.model_types import get_model_type

    try:
        return get_model_type(model_type).display_name
    except (KeyError, ValueError):
        return model_type


def options(kind: Any) -> list[str]:
    """The options a result kind's analysis takes (its build-spec analysis's fields)."""
    from latris.schema.build_spec import analysis_model

    return [n for n in analysis_model(kind.analysis).model_fields if n != "kind"]


def analyse(step: str, *, model_type: str | None = None, method: str | None = None,
            options_given: dict[str, Any] | None = None, record: bool = True,
            root: Path | None = None) -> dict[str, Any]:
    """Run ``model_type``'s analysis at ``step``. Returns the result kind, its payload and, when recorded, the
    run's id and commit."""
    from latris.operations.analysis_results import Computed, computing, get_result
    from latris.repo.git import head_sha
    from latris.schema.build_spec import make_analysis

    paths = require_project(root)
    mt = active_model_type(model_type, root=paths.root)
    kind = pick(step, mt, method)
    given = {k: v for k, v in (options_given or {}).items() if v not in (None, [], {})}
    if method is not None and "method" in options(kind):
        given["method"] = method
    unread = sorted(set(given) - set(options(kind)))
    if unread:
        takes = ", ".join(options(kind)) or "no options"
        raise ValueError(f"{', '.join(unread)} {'doesn' if len(unread) == 1 else 'don'}'t apply to a "
                         f"{_name(mt)} {step} analysis ({kind.kind}); it takes {takes}")
    spec = make_analysis(kind=kind.analysis, **given)
    out: dict[str, Any] = {"model_type": mt, "step": step, "result_kind": kind.kind, "method": method}
    if not record:
        try:
            with computing():
                kind.run(spec, paths.root)
        except Computed as done:
            return {**out, "result": done.payload, "run_id": None, "commit_sha": None}
        raise ValueError(f"{kind.kind} recorded nothing")  # every analysis records through record_result
    run_id = kind.run(spec, paths.root)
    _, payload = get_result(run_id, root=paths.root)
    return {**out, "result": payload, "run_id": run_id, "commit_sha": head_sha(paths.root)}


def render(out: dict[str, Any]) -> list[str]:
    """The result as the report shows it (its kind's Markdown)."""
    from latris.operations import formalisms

    kind = next(r for _, r in formalisms._owned() if r.kind == out["result_kind"])
    return kind.render(out["result"])
