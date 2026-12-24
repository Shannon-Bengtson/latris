"""A binding: which data measures a factor.

"Catch is the column ``catch_kt`` of the recipe output ``landings/yearly``, in kt": said once, so each
analysis and test that reads that data for the factor reads the same column, and so there is one thing a
person accepts (docs/engineering/DATA.md → "Binding outputs to factors", "Trust").

A binding is about one factor, and where the factor holds several values, ``attribute`` says which, as an
entry's ``attribute`` does (``sd:constant``). It names what it reads by the reference a record stores
(``operations/data_access.py``): a dataset's ID, or ``<recipe ID>/<step ID>`` for a recipe's output, so a
rename changes nothing. It is a thing like any other: it carries the provenance fields, and entries can be
about it (``schema/targets.py``). Accepting an output for a factor is a sign-off about the binding.

When one was made is read from its ID (``schema.ids.id_timestamp``), never stored.

Bindings are stored in ``data/bindings.yaml``. Design: ``docs/engineering/SCHEMA_NOTES.md`` → "Bindings".
"""

from __future__ import annotations

from pydantic import Field, field_validator

from latris.schema._base import SchemaModel
from latris.schema.common import HumanActor, Provenanced
from latris.schema.ids import validate_id


class Binding(Provenanced):
    """One binding: ``factor_id`` (its ``attribute``, where it holds several values) is measured by
    ``column`` of ``dataset_id``, in ``units``."""

    id: str
    factor_id: str
    attribute: str | None = None  # which of the factor's values, where it holds several; None: the factor itself
    dataset_id: str  # the dataset's ID, or a recipe output's reference (operations/data_access.py)
    column: str
    units: str = ""  # as the person wrote them; empty: the factor's own, or a pure number
    author: HumanActor
    agent: str | None = None  # the AI that wrote it, when one did

    @field_validator("id")
    @classmethod
    def _binding_id(cls, value: str) -> str:
        return validate_id(value, kind="binding")

    @field_validator("factor_id")
    @classmethod
    def _of_a_factor(cls, value: str) -> str:
        return validate_id(value, kind="node")

    @field_validator("dataset_id")
    @classmethod
    def _a_reference(cls, value: str) -> str:
        """A dataset's ID, or ``<recipe ID>/<step ID>``."""
        recipe, sep, step = value.partition("/")
        if sep:
            validate_id(recipe, kind="recipe")
            validate_id(step, kind="step")
        else:
            validate_id(value, kind="dataset")
        return value

    @field_validator("column")
    @classmethod
    def _named(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("a binding names the column that measures the factor")
        return value


class BindingRegister(SchemaModel):
    """Every binding of a project (``data/bindings.yaml``)."""

    bindings: list[Binding] = Field(default_factory=list)
