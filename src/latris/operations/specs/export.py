"""The model as a build spec (``latris export spec``, ``GET /api/export/spec``), and in a format another
tool reads (``latris export model``, ``GET /api/export/model``; ``latris export formats`` lists them, from
the registry in ``operations/formats.py``), and the report's structure (``latris export sections``,
``GET /api/export/sections``: the major sections and each section's place, from ``exporters/report/structure.py``).

``export md`` and ``export dot`` are not operations here: they print a document or write it to a file, and
their routes answer it as text (a download), not JSON (``cli/export_cmd.py``, ``server/routes/export.py``)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_serializer

from latris.operations.formats import Exported, FormatInfo
from latris.operations.spec import NoInput, OpContext, Opt, operation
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


class ExportInput(BaseModel):
    format: str = Opt(..., "--format", "-f", help="The format to write (`latris export formats` lists them).")


@operation("export.model", cli="export model", route=("GET", "/api/export/model"), step="communicate.sharing",
           output=Exported, examples=[{"format": "links-csv"}])
def export(inp: ExportInput, ctx: OpContext) -> Exported:
    """Write the model in a format another tool reads. `left_out` lists what the model holds that the
    format can't carry; `latris export spec` carries everything."""
    from latris.operations import formats

    return formats.export_model(format=inp.format, root=ctx.root)


@operation("export.formats", cli="export formats", route=("GET", "/api/export/formats"),
           step="communicate.sharing", output=list[FormatInfo], examples=[{}])
def list_(inp: NoInput, ctx: OpContext) -> list[FormatInfo]:
    """List the formats a model can be read from or written in: the model map's, then each model type's."""
    from latris.operations import formats

    return formats.list_formats()


class SectionsInput(BaseModel):
    pack: str | None = Opt(None, "--pack", "-p", help="Lay the structure out as this pack's report is: what "
                                                      "opens it, under the headings it prints.")
    model_type: str | None = Opt(None, "--model-type", "-m", help="Mark the sections a report of this model type "
                                                                  "can't have (`applies` is false).")


class ReportSection(BaseModel):
    """A section of the report: the name `sections` takes, and what it holds."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    id: str
    label: str = Field(description="The heading the report prints for it.")
    description: str
    packs: list[str] = Field(description="The packs that hold it.")
    applies: bool = Field(True, description="False when a report of the model type named can't have it.")
    former_ids: list[str] = Field(default_factory=list, description="Names it had before, still read as it.")


class MajorSection(BaseModel):
    """A major section of the report, with its sections in the order they are written."""

    name: str
    heading: str | None = Field(description="The heading the report prints; null for the untitled opening.")
    sections: list[ReportSection]


class ReportPack(BaseModel):
    """A pack: who it is for, and the sections it holds."""

    name: str
    audience: str
    purpose: str
    sections: list[str]


class ReportStructure(BaseModel):
    """The report's structure: its major sections in reading order, and the packs."""

    major_sections: list[MajorSection]
    packs: list[ReportPack]


@operation("export.sections", cli="export sections", route=("GET", "/api/export/sections"),
           step="communicate.report", output=ReportStructure,
           examples=[{}, {"pack": "client"}])
def sections(inp: SectionsInput, ctx: OpContext) -> ReportStructure:
    """List the report's sections under its major sections, in the order a report is written, and the
    packs with what each holds. A report made from a pack, from chosen sections or from both has
    this structure (a major section with nothing in it gets no heading); only the full report, with neither,
    is written without major sections. A section's `id` is the name `sections` takes on
    `GET /api/export/markdown`."""
    from dataclasses import asdict

    from latris.exporters.packs import PACKS
    from latris.exporters.report import structure
    from latris.schema.model_types import get_model_type

    if inp.model_type:
        get_model_type(inp.model_type)
    majors = structure.listing(pack=inp.pack, model_type=inp.model_type)
    return ReportStructure(
        major_sections=[MajorSection.model_validate(asdict(m)) for m in majors],
        packs=[ReportPack(name=p.name, audience=p.audience, purpose=p.purpose,
                          sections=[s for s in structure.section_ids() if s in structure.pack_sections(p)])
               for p in PACKS.values()],
    )
