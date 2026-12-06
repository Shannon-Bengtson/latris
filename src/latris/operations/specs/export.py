"""The model as a build spec (``latris export spec``, ``GET /api/export/spec``).

``export md`` and ``export dot`` are not operations here: they print a document or write it to a file, and
their routes answer it as text (a download), not JSON (``cli/export_cmd.py``, ``server/routes/export.py``)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, model_serializer

from latris.operations.spec import OpContext, Opt, operation
from latris.schema.build_spec import BuildSpec


class SpecInput(BaseModel):
    model_type: str | None = Opt(None, "--model-type", "-m", help="Model type whose values to include (default: "
                                                                  "the first chosen).")


class SpecJson(BuildSpec):
    """A build spec as ``latris build --spec`` reads it: aliases, and nothing empty or left at its default."""

    # Described as it is read (a field left out takes its default), since that is how it is written.
    model_config = ConfigDict(json_schema_mode_override="validation")

    @model_serializer(mode="wrap")
    def _sparse(self, handler: Any):
        # BuildSpec's own serializer, not this one's (which would call itself); the return isn't annotated, so
        # the API description is the model's, not a free-form object.
        return BuildSpec.__pydantic_serializer__.to_python(self, mode="json", by_alias=True, exclude_none=True,
                                                           exclude_defaults=True)


@operation("export.spec", cli="export spec", route=("GET", "/api/export/spec"), step="communicate.sharing",
           output=SpecJson, examples=[{}])
def spec(inp: SpecInput, ctx: OpContext) -> SpecJson:
    """Print the model as a build spec (JSON): what `latris link` carries, and what `latris build --spec`
    reads back — factors, links, sources, the model type's values and its analyses."""
    from latris.operations.share_link import export_spec, spec_data

    _, built = export_spec(model_type=inp.model_type, root=ctx.root)
    return SpecJson.model_validate(spec_data(built))
