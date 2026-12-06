"""The model as a build spec (``latris export spec``, ``GET /api/export/spec``).

``export md`` and ``export dot`` are not operations here: they print a document or write it to a file, and
their routes answer it as text (a download), not JSON (``cli/export_cmd.py``, ``server/routes/export.py``)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from latris.operations.spec import OpContext, Opt, operation


class SpecInput(BaseModel):
    model_type: str | None = Opt(None, "--model-type", "-m", help="Model type whose values to include (default: "
                                                                  "the first chosen).")


@operation("export.spec", cli="export spec", route=("GET", "/api/export/spec"), step="communicate.sharing",
           output=dict[str, Any], examples=[{}])
def spec(inp: SpecInput, ctx: OpContext) -> dict[str, Any]:
    """Print the model as a build spec (JSON): what `latris link` carries, and what `latris build --spec`
    reads back — factors, links, sources, the model type's values and its analyses."""
    from latris.operations.share_link import export_spec, spec_data

    _, built = export_spec(model_type=inp.model_type, root=ctx.root)
    return spec_data(built)
