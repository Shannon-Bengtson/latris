"""Step templates: listing and showing one (``latris data template …``, ``/api/data/templates``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, SerializerFunctionWrapHandler, model_serializer

from latris.operations.spec import Arg, NoInput, OpContext, operation
from latris.schema.recipes import Setting

if TYPE_CHECKING:
    pass

from latris.operations.specs.data import EXAMPLE_TEMPLATE, STEP, _Shown

# ── Building a recipe by command (docs/engineering/DATA.md → "The recipe", "Templates") ─────────────────

TEMPLATES = "/api/data/templates"



class TemplateSetting(_Shown):
    """A setting of a template, described precisely enough to draw a field for it: its ``type`` (one of
    ``operations/_template_settings.SETTING_TYPES``; ``value`` is anything YAML can write), whether it must
    be given, its ``default`` (left out when it must be given), its ``choices`` (for a ``choice``, left out
    otherwise) and a line of ``help``. All of it is read from the template's signature and docstring."""

    # ``default`` and ``choices`` are left out where they don't apply, so the API description mustn't call
    # them always sent.
    model_config = ConfigDict(json_schema_serialization_defaults_required=False)

    name: str
    type: Literal["column", "columns", "integer", "number", "text", "boolean", "choice", "value"]
    required: bool
    default: Setting = None
    choices: list[str | int] | None = None
    help: str

    @model_serializer(mode="wrap")
    def _without_what_does_not_apply(self, handler: SerializerFunctionWrapHandler):  # no return type: keeps the schema
        data = handler(self)
        if self.required:
            data.pop("default", None)
        if self.choices is None:
            data.pop("choices", None)
        return data


def _template_settings(template: Any) -> list[TemplateSetting]:
    return [TemplateSetting(name=s.name, type=s.type, required=s.required, default=s.default, choices=s.choices,
                            help=s.help) for s in template.settings]


class TemplateLine(_Shown):
    """A template in the list: its name, version and what it does, in a sentence, the tables it reads and
    its settings."""

    name: str
    version: int
    summary: str
    inputs: list[str]
    settings: list[TemplateSetting]


class TemplateShown(_Shown):
    """A template: its name and version, what it does in a sentence, the function a step runs, its data
    inputs (ordinary parameters), its settings (keyword-only) and its docstring, which says every choice it
    makes."""

    name: str
    version: int
    summary: str
    function: str
    inputs: list[str]
    settings: list[TemplateSetting]
    doc: str


class TemplateInput(BaseModel):
    template: str = Arg(help="Template name (see `latris data template list`).")


@operation("data.template.list", cli="data template list", route=("GET", TEMPLATES), step=STEP,
           output=list[TemplateLine], examples=[{}])
def template_list(inp: NoInput, ctx: OpContext) -> list[TemplateLine]:
    """List the step templates Latris ships: starter steps a recipe can use, each copied into the project.

    Each comes with the tables it reads and its settings, described precisely enough to draw a form."""
    from latris.operations import recipe_edit

    return [TemplateLine(name=t.name, version=t.version, summary=t.summary, inputs=t.inputs,
                         settings=_template_settings(t)) for t in recipe_edit.list_templates()]


@operation("data.template.show", cli="data template show", route=("GET", f"{TEMPLATES}/{{template}}"), step=STEP,
           output=TemplateShown, examples=[{"template": EXAMPLE_TEMPLATE}])
def template_show(inp: TemplateInput, ctx: OpContext) -> TemplateShown:
    """Show a template: its docstring, its data inputs and settings, and its version.

    Each setting has a type (column, columns, integer, number, text, boolean, choice, or value for anything
    YAML can write), whether it is required, its default, its choices and a line of help."""
    from latris.operations import recipe_edit

    t = recipe_edit.get_template(inp.template)
    return TemplateShown(name=t.name, version=t.version, summary=t.summary, function=t.function, inputs=t.inputs,
                         doc=t.doc, settings=_template_settings(t))
