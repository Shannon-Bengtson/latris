"""Shapes: what a dataset of shapes says in its registration, and what a step run says of the shapes it made
(docs/engineering/DATA.md → "Datasets", "The identity of data", "Seeing each step").

**Shapes** are vector data: features in an order, each a geometry (a point, a line, a polygon, or several of
one) with attributes (a GeoPackage, GeoJSON, GeoParquet or a zipped shapefile; a ``geopandas.GeoDataFrame``
in a step). Two things are stored about a set of them, and both say the same of the layer itself
(``ShapesLayer``):

- ``ShapesInfo``, on a dataset's registration: with what the file doesn't say (``not_found``) and the
  shapes' own fingerprint;
- ``ShapesSummary`` (``schema/recipes.py``, beside the column statistics it holds), on a step's run record:
  with each attribute column's statistics over every feature.

The shapes' own fingerprint (``operations/_shapes_identity.py``) is over their geometries, attributes and
coordinate system, not over the bytes of the file that holds them.
"""

from __future__ import annotations

from pydantic import Field

from latris.schema._base import SchemaModel
from latris.schema.fingerprint import Fingerprint


class _Base(SchemaModel):
    """Shared base for this module's models (strict; see ``schema._base``)."""


class ShapesLayer(_Base):
    """What a set of shapes holds, apart from its attributes.

    ``features`` is how many there are. ``geometry_column`` is the name of the column a step finds the
    geometries in. ``geometry_types`` counts the features by their geometry's type (``Point``,
    ``MultiPolygon``…), ``missing`` those with no geometry at all, and ``empty`` those whose geometry has no
    points (they are counted under their type too).

    ``coordinate_system`` says what the coordinates mean: an authority's code where the layer's system is
    exactly one (``EPSG:4326``), otherwise its definition as WKT; None when the layer names none.
    ``coordinate_system_name`` is its name as it gives it, and ``geographic`` whether its coordinates are a
    longitude and a latitude in degrees (None with no coordinate system).

    ``extent`` is the box around every geometry, in the layer's own coordinates and in the order STAC writes
    a bounding box (west, south, east, north); None when no feature has a point. Nothing is reprojected to
    give it. For a geographic layer whose features lie on both sides of the antimeridian and fit within half
    the globe only when taken across it, the box is taken across it, as STAC writes one: its west is then
    greater than its east, and ``crosses_antimeridian`` is True."""

    features: int
    geometry_column: str
    geometry_types: dict[str, int] = Field(default_factory=dict)
    missing: int = 0
    empty: int = 0
    coordinate_system: str | None = None
    coordinate_system_name: str | None = None
    geographic: bool | None = None
    extent: list[float] | None = None
    crosses_antimeridian: bool = False


class ShapesColumn(_Base):
    """One attribute column of a set of shapes as its file gives it: its name, and the type of its values as
    a table's fingerprint names it (``operations/_table_identity.py``)."""

    name: str
    type: str


class ShapesInfo(ShapesLayer):
    """What a dataset of shapes holds, read from the file when it was registered: the layer
    (``ShapesLayer``; ``features`` is how many there are) and its attribute columns (``columns``; the
    geometry isn't one of them). Everything about shapes is said here, as a grid's is in ``GridInfo``: the
    dataset's own ``rows`` and ``columns`` are a table's and stay empty, so nothing that reads a table's
    columns takes an attribute of shapes for one.

    ``layer`` is the name the file gives the layer that was read, where its format names layers (a
    GeoPackage). ``not_found``
    says, in words, each thing the file doesn't say that Latris looked for (a coordinate system; whether a
    feature more than half the globe wide was meant to cross the antimeridian). ``fingerprint`` is the
    shapes' own (geometries, attributes and coordinate system), as a step is handed them; ``rules`` the
    version of the rules it was taken by."""

    columns: list[ShapesColumn] = Field(default_factory=list)
    layer: str | None = None
    not_found: list[str] = Field(default_factory=list)
    fingerprint: Fingerprint
    rules: str
