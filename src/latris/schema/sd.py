"""System Dynamics schema — equations, initial values, constants, table functions.

An SD model lives on the ordinary substrate. Stocks, flows, auxiliaries,
constants and source/sink clouds are all substrate ``variable`` entities; their
SD meaning is a *view role* (``views/roles/sd-roles.yaml``, see ``schema/roles.py``),
not a substrate kind. Material movement uses ``flow`` edges
(``stock → flow → stock``); "X appears in Y's equation" uses ``causal`` edges.

Stored (one file each, via the generic view-attribute path convention):

- ``views/parameters/sd-equations.yaml``     — :class:`SDEquationSet` (flows + auxiliaries)
- ``views/parameters/sd-initial_value.yaml`` — :class:`SDStockSet`
- ``views/parameters/sd-constant.yaml``      — :class:`SDConstantSet`
- ``views/parameters/sd-table.yaml``         — :class:`SDTableSet`

Every entry carries its own provenance (``EntryBase``), so one equation or one
initial value is independently attributable — and a one-number edit is a
one-line, sourced git diff.

Only intrinsic shape is enforced here. Whether a unit string actually parses,
whether an equation references real variables, and whether the model is
dimensionally consistent are operations/readiness concerns
(``operations/_units.py``, ``operations/_sd_eval.py``, ``operations/readiness.py``).
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator, model_validator

from latris.schema.attributes import EntryBase, _Base
from latris.schema.common import Provenanced


def _non_blank(value: str, what: str) -> str:
    if not value or not value.strip():
        raise ValueError(f"{what} must not be empty")
    return value.strip()


class SDEquationEntry(EntryBase):
    """The equation for a flow or auxiliary.

    ``expression`` references other SD variables by their slugified labels
    (``Birth Rate`` → ``birth_rate``). ``units`` declares the result's units;
    the evaluator checks the expression actually produces them.
    """

    attribute: str = "equations"
    expression: str
    units: str

    @field_validator("expression")
    @classmethod
    def _expression_present(cls, v: str) -> str:
        return _non_blank(v, "an equation expression")

    @field_validator("units")
    @classmethod
    def _units_present(cls, v: str) -> str:
        return _non_blank(v, "units (use 'dimensionless' for a pure number)")


class SDEquationSet(_Base):
    entries: list[SDEquationEntry] = Field(default_factory=list)


class SDStockEntry(EntryBase):
    """A stock's value at the simulation's initial time."""

    attribute: str = "initial_value"
    initial_value: float
    units: str
    non_negative: bool = False  # warning-only in v1: flagged if the run goes negative

    @field_validator("units")
    @classmethod
    def _units_present(cls, v: str) -> str:
        return _non_blank(v, "units")


class SDStockSet(_Base):
    entries: list[SDStockEntry] = Field(default_factory=list)


class SDConstantEntry(EntryBase):
    """A parameter held fixed for the duration of a run."""

    attribute: str = "constant"
    value: float
    units: str

    @field_validator("units")
    @classmethod
    def _units_present(cls, v: str) -> str:
        return _non_blank(v, "units (use 'dimensionless' for a pure number)")


class SDConstantSet(_Base):
    entries: list[SDConstantEntry] = Field(default_factory=list)


class TablePoint(_Base):
    x: float
    y: float


class SDTableEntry(EntryBase):
    """A piecewise-linear lookup ("graphical function") owned by one flow/auxiliary.

    The owner's equation calls it as ``TABLE(<input expression>)``. Outside the
    point range the output is clamped to the end values (``clamp``) or the end
    segments are extended (``linear``).
    """

    attribute: str = "table"
    points: list[TablePoint]
    x_units: str
    y_units: str
    extrapolate: Literal["clamp", "linear"] = "clamp"

    @field_validator("x_units", "y_units")
    @classmethod
    def _units_present(cls, v: str) -> str:
        return _non_blank(v, "table units (use 'dimensionless' for a pure number)")

    @model_validator(mode="after")
    def _check_points(self) -> SDTableEntry:
        if len(self.points) < 2:
            raise ValueError("a table function needs at least two points")
        xs = [p.x for p in self.points]
        if any(b <= a for a, b in zip(xs, xs[1:], strict=False)):
            raise ValueError(f"table x-values must be strictly increasing, got {xs}")
        return self


class SDTableSet(_Base):
    entries: list[SDTableEntry] = Field(default_factory=list)


# ── scenarios ────────────────────────────────────────────────────────


class SDOverride(_Base):
    """One value a scenario changes: a constant, or a stock's initial value.

    ``units`` may differ from the declared units if they're compatible
    (a scenario can say ``6 month`` for a constant declared in years).
    """

    target_id: str
    attribute: Literal["constant", "initial_value"]
    value: float
    units: str

    @field_validator("units")
    @classmethod
    def _units_present(cls, v: str) -> str:
        return _non_blank(v, "units (use 'dimensionless' for a pure number)")


class SDScenario(Provenanced):
    """A named what-if: the baseline model with some values changed.

    Saved with the model (``views/parameters/sd-scenarios.yaml``) so a report
    can say exactly what each scenario changed, who proposed it and why.

    ``extends`` names another scenario this one builds on: its overrides apply
    first and this scenario's own ``overrides`` on top (e.g. "Programme delayed
    1 year" extends "Programme" and changes only the start year). A comparison
    measures a scenario against the one it extends when both are compared, so
    "the cost of waiting" is delayed-vs-undelayed, not delayed-vs-do-nothing.

    ``id`` is what an entry about the scenario and a result that ran it refer to, so both follow a
    rename; saving a scenario again under its name keeps its ID.
    """

    id: str
    name: str
    description: str = ""
    extends: str | None = None
    overrides: list[SDOverride] = Field(default_factory=list)
    source_id: str | None = None

    @field_validator("name")
    @classmethod
    def _name_present(cls, v: str) -> str:
        name = _non_blank(v, "a scenario name")
        if name.lower() == "baseline":
            raise ValueError("'baseline' is the unchanged model; give the scenario another name")
        return name


class SDScenarioSet(_Base):
    scenarios: list[SDScenario] = Field(default_factory=list)


class SDStoredSettings(Provenanced):
    """The model's own run settings (``views/parameters/sd-settings.yaml``), so the clock travels with it.

    Any field left out falls back to the default (years, 0–100, dt 0.25, rk4); options given
    to a run override these for that run. ``outcome`` is the factor the model explains (SD
    roles are one per factor, so a stock can't also carry the ``outcome`` role).
    """

    time_units: str | None = None
    initial_time: float | None = None
    final_time: float | None = None
    dt: float | None = None
    saveper: float | None = None
    integration_method: Literal["euler", "rk2", "rk4", "adaptive"] | None = None
    outcome: str | None = None
