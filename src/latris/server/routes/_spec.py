"""The route adapter: a FastAPI route built from an operation's spec (``operations/spec.py``).

``router(group)`` gives the routes of a group's operations. Fields named in an operation's path come from the
path; for ``GET`` the rest are query parameters, otherwise they are the JSON body (the inputs model itself
when the path names none of its fields). A read answers its result; a change answers
``{"result": …, "commit_sha": …}``. Both are serialised with ``spec.to_json``, as the CLI's ``--json`` is.
"""

from __future__ import annotations

import inspect
import re
from typing import Annotated, Any

from fastapi import APIRouter, Body, Path, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, create_model

from latris.operations.spec import OPERATIONS, OpContext, Operation, load_group, to_json, unpack
from latris.server.deps import Root

from ._envelope import Result


def _fields_model(op: Operation, names: list[str], suffix: str) -> type[BaseModel]:
    """The inputs the query or body carries. A field it doesn't have is refused (422), not ignored: a client
    still sending a renamed field hears about it."""
    strict = ConfigDict(extra="forbid")
    if set(names) == set(op.inputs.model_fields):
        return type(op.inputs.__name__, (op.inputs,), {"model_config": {**op.inputs.model_config, **strict},
                                                       "__module__": op.inputs.__module__})
    fields = {n: (op.inputs.model_fields[n].annotation, op.inputs.model_fields[n]) for n in names}
    # Named for the operation (NodeRetypeBody), not its inputs model, which several groups may name alike.
    name = "".join(w.title() for w in re.split(r"[.\-]", op.name)) + suffix
    return create_model(name, __config__=strict, **fields)  # type: ignore[call-overload]


def endpoint(op: Operation) -> Any:
    """The route's endpoint for ``op``."""
    assert op.route is not None
    method, _path = op.route
    rest = [n for n in op.inputs.model_fields if n not in op.path_params]
    params: list[inspect.Parameter] = []
    if op.needs_project:
        params.append(inspect.Parameter("root", inspect.Parameter.KEYWORD_ONLY, annotation=Root))
    for name in op.path_params:
        info = op.inputs.model_fields[name]
        params.append(inspect.Parameter(name, inspect.Parameter.KEYWORD_ONLY,
                                        annotation=Annotated[info.annotation, Path(description=info.description)]))
    carrier: str | None = None
    if rest:
        model = _fields_model(op, rest, "Query" if method == "GET" else "Body")
        carrier = "_inputs"
        if method == "GET":
            params.append(inspect.Parameter(carrier, inspect.Parameter.KEYWORD_ONLY,
                                            annotation=Annotated[model, Query()]))
        elif all(not model.model_fields[n].is_required() for n in rest):
            # Nothing in the body is required: a call may send none.
            params.append(inspect.Parameter(carrier, inspect.Parameter.KEYWORD_ONLY,
                                            annotation=Annotated[model | None, Body()], default=None))
        else:
            params.append(inspect.Parameter(carrier, inspect.Parameter.KEYWORD_ONLY,
                                            annotation=Annotated[model, Body()]))

    def call(**kwargs: Any) -> JSONResponse:
        root = kwargs.pop("root", None)
        given: dict[str, Any] = {n: kwargs[n] for n in op.path_params}
        if carrier is not None and kwargs.get(carrier) is not None:
            given.update(kwargs[carrier].model_dump(exclude_unset=True))
        ctx = OpContext(root=root, surface="server")
        result, sha, changed = unpack(op.call(given, ctx))
        return JSONResponse({"result": to_json(result), "commit_sha": sha} if changed else to_json(result))

    call.__signature__ = inspect.Signature(params)  # type: ignore[attr-defined]
    call.__name__ = op.name.replace(".", "_").replace("-", "_")
    call.__doc__ = op.help
    call.__latris_place__ = op.step  # type: ignore[attr-defined]
    call.__latris_operation__ = op.name  # type: ignore[attr-defined]
    return call


def add(router: APIRouter, op: Operation) -> None:
    assert op.route is not None
    method, path = op.route
    response_model = Result[op.output] if op.mutates else op.output  # type: ignore[name-defined]
    router.add_api_route(
        path, endpoint(op), methods=[method], response_model=response_model, summary=op.summary,
        description=op.help, name=op.name, openapi_extra={"x-latris-place": op.step, "x-latris-operation": op.name},
        tags=[op.name.split(".")[0]],
    )


def router(group: str) -> APIRouter:
    """The routes of one group's operations."""
    r = APIRouter()
    for op in load_group(group):
        if op.route is not None:
            add(r, op)
    return r


def every_route_operation() -> list[Operation]:
    return [op for op in OPERATIONS.values() if op.route is not None]
