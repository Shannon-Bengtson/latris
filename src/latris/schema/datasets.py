"""Dataset registration schemas.

A dataset is the data a project starts from, registered with Latris (docs/engineering/DATA.md →
"Datasets"): its registration is committed, in ``data/datasets.yaml``; its bytes are in the data store,
outside git, named by their fingerprint (``repo/store.py``). It is distinct from a ``Reference`` (a citation
of an external document), which a dataset can name as the reference it is cited by.
See ``docs/engineering/SCHEMA_NOTES.md → "First-class data and analysis objects"`` for the full design rationale.
"""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Literal

from pydantic import Field

from latris.schema._base import SchemaModel
from latris.schema.common import AIActor, HumanActor, Provenanced, now_utc
from latris.schema.fingerprint import Fingerprint
from latris.schema.grids import GridInfo
from latris.schema.shapes import ShapesInfo


class _Base(SchemaModel):
    """Shared base for this module's models (strict; see ``schema._base``)."""


ColumnDtype = Literal["string", "int64", "float64", "bool", "datetime", "category"]  # a column's kind of value


class ColumnSpec(_Base):
    """Current metadata for a single column in a dataset.

    Tracks the column name (matching the CSV header), inferred dtype,
    optional semantic role, and optional description.  Read from the bytes when they are registered.
    """

    name: str
    dtype: ColumnDtype = "string"
    role: Literal["feature", "target", "index", "ignore", "id"] | None = None
    description: str | None = None


DatasetKind = Literal["table", "grid", "shapes"]  # what the bytes hold
# How the bytes are read: into a table (CSV, TSV, a Parquet file), into a grid (a NetCDF file, a Zarr folder),
# or into shapes (a GeoPackage, GeoJSON, GeoParquet, or a shapefile as a .zip of its parts).
DatasetFormat = Literal["csv", "tsv", "parquet", "netcdf", "zarr", "gpkg", "geojson", "geoparquet", "shapefile"]
# Each kind as a sentence names it: "dataset X holds a grid", "step Y made shapes".
KIND_SAID: dict[str, str] = {"table": "a table", "grid": "a grid", "shapes": "shapes"}


class DatasetBytes(_Base):
    """One set of bytes a dataset has been registered with: their fingerprint (the store's name for them),
    their size, when they were retrieved and from where. The current one is on the dataset itself; the
    earlier ones are its ``history``, newest last."""

    fingerprint: Fingerprint
    size: int
    retrieved_at: datetime
    location: str  # where they came from, as given (a file name, a path, a URL)
    rows: int | None = None


class Dataset(Provenanced):
    """A registered dataset that analysis runs can reference. It carries the provenance fields like
    everything else: who or what registered it, and whether a person has checked it.

    Its bytes are in the data store, never in git: ``fingerprint`` names them (``sha256:<64 hex>``), and
    a project cloned without them still lists and reports the dataset; what needs the bytes stops and
    says which are missing and where they came from (``operations/data_access.py``). Registering changed
    bytes under the same name gives a new fingerprint, and the earlier ones are kept in ``history``.
    ``location`` is where the bytes came from, as given; ``reference_id`` the reference it is cited by,
    when it has one.

    A dataset of ``kind`` ``grid`` (a NetCDF file or a Zarr folder) says what it holds in ``grid``, and has no
    rows or columns. A dataset of ``kind`` ``shapes`` says what it holds in ``shapes``, its features and its
    attribute columns among it, and has no rows or columns either: ``rows``, ``columns`` and ``schema_info``
    are a table's, so what reads them never takes another kind of data for a table. A folder's
    ``fingerprint`` names its tree in the store (a manifest listing each file's fingerprint;
    ``repo/store.py``), ``files`` says how many files it has and ``size`` is their total.

    A table's registration can also name a copy of its table in the store: ``table_stored_as`` is the
    object, a Parquet file a step that asks for the dataset lazily scans, and ``table_fingerprint`` the
    table's fingerprint (``operations/_table_identity.py``), which is what a run records for the dataset as
    an input. Both are written when the bytes are registered, both or neither, and they are of the current
    bytes only: a dataset registered before they existed has neither and is read whole as it always was.
    A table registered from a Parquet file (``format`` ``parquet``) has no copy: the file can be read in part
    itself, so its ``table_stored_as`` is its own ``fingerprint``, the object it was registered with."""

    # Left out of the file while unset, so a registration with no copy is written as it always was.
    OMIT_WHEN_DEFAULT: ClassVar[tuple[str, ...]] = ("table_stored_as", "table_fingerprint")

    id: str
    name: str
    description: str
    kind: DatasetKind = "table"
    format: DatasetFormat = "csv"
    source_type: Literal["file", "url", "database", "api", "synthetic"]
    location: str
    fingerprint: Fingerprint
    size: int
    retrieved_at: datetime = Field(default_factory=now_utc)
    reference_id: str | None = None
    history: list[DatasetBytes] = Field(default_factory=list)
    schema_info: dict | None = None
    rows: int | None = None
    columns: list[ColumnSpec] = Field(default_factory=list)
    grid: GridInfo | None = None
    shapes: ShapesInfo | None = None
    files: int | None = None
    table_stored_as: Fingerprint | None = None
    table_fingerprint: Fingerprint | None = None
    license: str | None = None
    author: HumanActor | AIActor | None = None


class DatasetLibrary(_Base):
    """All registered datasets in a project."""

    entries: list[Dataset] = Field(default_factory=list)
