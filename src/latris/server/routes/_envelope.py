"""The response envelope most routes share: ``{"result": …, "commit_sha": …}``. Typed (``Result[StoryDoc]``)
so the API description — and the app's generated types — say what ``result`` is.

``Response`` is the base of a hand-written route's response model. FastAPI reads a route's return value into
its model and drops any field the model doesn't name, so a model that misses one would change the response
without a word; ``Response`` forbids extra fields, so the route's tests fail instead
(``tests/server/test_responses_are_typed.py`` checks every route has a model)."""

from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict

T = TypeVar("T")


class Result(BaseModel, Generic[T]):
    # Every response carries commit_sha (null when nothing was committed), so the response schema lists it
    # as required; a defaulted field is otherwise optional there.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    result: T
    commit_sha: str | None = None  # the change's commit, for a route that makes one


class Response(BaseModel):
    """A hand-written route's response (or a part of one): exactly the fields the route sends."""

    model_config = ConfigDict(extra="forbid")
