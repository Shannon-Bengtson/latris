"""Dataset registration schemas.

First-class representation of structured data sources that algorithms can
consume — distinct from ``Reference`` (a citation of an external document).
See ``docs/engineering/SCHEMA_NOTES.md → "First-class data and analysis objects"`` for the full design rationale.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from latris.schema._base import SchemaModel
from latris.schema.common import AIActor, HumanActor, Provenanced


class _Base(SchemaModel):
    """Shared base for this module's models (strict; see ``schema._base``)."""


ColumnDtype = Literal["string", "int64", "float64", "bool", "datetime", "category"]  # a column's kind of value


class ColumnSpec(_Base):
    """Current metadata for a single column in a dataset.

    Tracks the column name (matching the CSV header), inferred dtype,
    optional semantic role, and optional description.  Updated after
    every structural data operation (rename, cast, drop, etc.).
    """

    name: str
    dtype: ColumnDtype = "string"
    role: Literal["feature", "target", "index", "ignore", "id"] | None = None
    description: str | None = None


class Dataset(Provenanced):
    """A registered dataset that analysis runs can reference. It carries the provenance fields like
    everything else: who or what registered it, and whether a person has checked it."""

    id: str
    name: str
    description: str
    source_type: Literal["file", "url", "database", "api", "synthetic"]
    location: str
    schema_info: dict | None = None
    rows: int | None = None
    columns: list[ColumnSpec] = Field(default_factory=list)
    license: str | None = None
    storage_policy: Literal["committed", "external", "lfs"] = "external"
    author: HumanActor | AIActor | None = None


class DatasetLibrary(_Base):
    """All registered datasets in a project."""

    entries: list[Dataset] = Field(default_factory=list)
