"""The identity of shapes: one defined way of turning a set of features into bytes
(docs/engineering/DATA.md → "The identity of data").

Shapes are a ``geopandas.GeoDataFrame``: features in an order, each with a geometry in one geometry column
and attributes in the others. Their fingerprint is over, in this order:

- the coordinate system: an authority's code where the layer's system is exactly one (``EPSG:4326``),
  otherwise its definition as WKT, and nothing for a layer that names none;
- the geometry column's name;
- each feature's geometry, in feature order, as WKB (ISO, little-endian, every coordinate at full width, no
  SRID). A feature with no geometry is marked as such, apart from one whose geometry is empty;
- the attribute table: every other column, by the rules of a table's fingerprint
  (``operations/_table_identity.py``), so its column names, types, order and values, in feature order.

The file the shapes came from, its format and its layer's name aren't part of it. Feature order is, and so
is the order of a geometry's points: the same polygon started from another corner has another fingerprint.
Nothing is reprojected, rounded or repaired on the way.

Change any of this only with ``RULES``, since recorded fingerprints stop matching.
"""

from __future__ import annotations

import hashlib
import struct
from typing import TYPE_CHECKING, Any

from latris.operations._table_identity import TableTypeError, as_table, table_fingerprint
from latris.schema.fingerprint import fingerprint_from_hex

if TYPE_CHECKING:
    import pandas as pd

RULES = b"latris-shapes/1\n"  # the version of these rules: part of every fingerprint
RULES_TEXT = RULES.decode().strip()


class ShapesTypeError(TypeError):
    """A value isn't a set of shapes, or holds something a fingerprint of shapes doesn't cover."""


def is_shapes(value: Any) -> bool:
    """Whether *value* is a ``geopandas`` ``GeoDataFrame`` or ``GeoSeries``, without importing geopandas."""
    return any((cls.__module__ or "").split(".")[0] == "geopandas" and cls.__name__ in ("GeoDataFrame", "GeoSeries")
               for cls in type(value).__mro__)


def as_shapes(value: Any) -> Any:
    """*value* as shapes: a ``GeoDataFrame`` with one geometry column, text column names each used once, and
    no index (a named index becomes columns, as for a table). Anything else is refused, saying what it
    was. Nothing of its geometries or its coordinate system is changed."""
    import geopandas as gpd
    import pandas as pd

    if isinstance(value, gpd.GeoSeries):
        raise ShapesTypeError("it returned a GeoSeries (geometries with no attribute table): return a "
                              "GeoDataFrame, e.g. geopandas.GeoDataFrame(geometry=series)")
    if not isinstance(value, gpd.GeoDataFrame):
        raise ShapesTypeError(f"it returned a {type(value).__name__}, not shapes (a geopandas GeoDataFrame)")
    name = value._geometry_column_name  # noqa: SLF001 - `.geometry` raises a long AttributeError when it is unset
    if name is None or name not in value.columns:
        raise ShapesTypeError("it returned a GeoDataFrame with no geometry column (it was dropped or renamed): "
                              "name it with set_geometry, or return the plain table (pandas.DataFrame(frame))")
    if not isinstance(value[name].dtype, gpd.array.GeometryDtype):
        raise ShapesTypeError(f"its geometry column {name!r} doesn't hold geometries ({value[name].dtype})")
    second = [str(c) for c in value.columns
              if c != name and isinstance(value[c], pd.Series) and isinstance(value[c].dtype, gpd.array.GeometryDtype)]
    if second:
        raise ShapesTypeError(f"it has a second geometry column ({second[0]!r}): shapes have one geometry for "
                              "each feature, so drop the other or turn it into text (WKT)")
    try:
        shapes = as_table(value)
    except TableTypeError as exc:
        raise ShapesTypeError(str(exc)) from None
    if shapes._geometry_column_name != name or name not in shapes.columns:  # noqa: SLF001
        shapes = shapes.set_geometry(name)
    return shapes


def attributes(shapes: Any) -> pd.DataFrame:
    """The attribute table of shapes ``as_shapes`` gave: every column but the geometry, as a plain table."""
    import pandas as pd

    return pd.DataFrame(shapes.drop(columns=[shapes.geometry.name]))


def coordinate_system(crs: Any) -> str | None:
    """How a coordinate system is named, in a fingerprint and to a person: an authority's code where it is
    exactly one (``EPSG:4326``), otherwise its definition as WKT; None for none."""
    if crs is None:
        return None
    exact = crs.to_authority(min_confidence=100)
    return f"{exact[0]}:{exact[1]}" if exact else str(crs.to_wkt())


def wkb_of(geometries: Any) -> Any:
    """Each geometry of an array as the bytes a fingerprint is over (None for a missing one): ISO WKB,
    little-endian, every coordinate as it is held, with no coordinate system written into it."""
    import shapely

    return shapely.to_wkb(geometries, flavor="iso", byte_order=1, include_srid=False)


def geometries_wkb(shapes: Any) -> Any:
    """Each feature's geometry as the bytes its fingerprint is over (None for a feature with none)."""
    import numpy as np

    return wkb_of(np.asarray(shapes.geometry.values))


def _text(digest: Any, text: str) -> None:
    raw = text.encode("utf-8")
    digest.update(struct.pack("<Q", len(raw)))
    digest.update(raw)


def shapes_fingerprint(shapes: Any) -> str:
    """The fingerprint (``sha256:<64 hex>``) of shapes ``as_shapes`` gave (the module says over what).
    ``ShapesTypeError`` for an attribute column of a type a table's fingerprint doesn't cover."""
    digest = hashlib.sha256(RULES)
    system = coordinate_system(shapes.crs)
    digest.update(b"\x01" if system is not None else b"\x00")
    _text(digest, system or "")
    _text(digest, str(shapes.geometry.name))
    blobs = geometries_wkb(shapes)
    digest.update(struct.pack("<Q", len(blobs)))
    for blob in blobs:
        if blob is None:
            digest.update(b"\x00")
        else:
            digest.update(b"\x01")
            digest.update(struct.pack("<Q", len(blob)))
            digest.update(blob)
    try:
        _text(digest, table_fingerprint(attributes(shapes)))
    except TableTypeError as exc:
        raise ShapesTypeError(str(exc)) from None
    return fingerprint_from_hex(digest.hexdigest())
