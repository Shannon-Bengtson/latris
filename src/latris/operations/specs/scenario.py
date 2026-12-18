"""Saved scenarios of every model type: list them, rename one (``latris scenario …``, ``/api/scenarios``).

A scenario is set and removed with its model type's own operations (``sd set-scenario``, ``bn set-scenario``,
``eq scenario``). What is the same for all of them is here.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from latris.operations.spec import Arg, Done, NoInput, OpContext, operation
from latris.schema.bn import BNScenario
from latris.schema.equation_model import EquationScenario
from latris.schema.sd import SDScenario

STEP = "formalise.scenarios"


class ScenarioRow(BaseModel):
    """A saved scenario: the model type that holds it (and how that reads) and where it stands (``rung``)."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    id: str
    name: str
    model_type: str
    model_type_label: str
    description: str | None = None
    extends: str | None = None
    origin: str | None = None
    rung: str


@operation("scenario.list", cli="scenario list", route=("GET", "/api/scenarios"), step=STEP,
           output=list[ScenarioRow], examples=[{}])
def list_(inp: NoInput, ctx: OpContext) -> list[ScenarioRow]:
    """Every saved scenario, with the model type that holds it and whether a person has checked it."""
    from latris.operations import scenarios

    return [ScenarioRow.model_validate(r) for r in scenarios.list_scenarios(root=ctx.root)]


# A scenario as its model type keeps it: one of the scenario models of the types that save scenarios (each
# formalism's ``scenario_store``; a new one is added here). Their fields tell them apart.
SavedScenario = SDScenario | BNScenario | EquationScenario


class ScenarioRenameInput(BaseModel):
    scenario: str = Arg(help="The scenario's name or ID.")
    new_name: str = Arg(help="What to call it.")


@operation("scenario.rename", cli="scenario rename", route=("POST", "/api/scenarios/rename"), step=STEP,
           mutates=True, output=SavedScenario, examples=[{"scenario": "Slow", "new_name": "Slow drain"}])
def rename(inp: ScenarioRenameInput, ctx: OpContext) -> Done[SavedScenario]:
    """Rename a saved scenario. What is recorded about it and the results that ran it stay with it.

    Gives the scenario as its model type keeps it."""
    from latris.operations import scenarios

    renamed, sha = scenarios.rename_scenario(inp.scenario, inp.new_name, root=ctx.root)
    return Done(renamed, sha)
