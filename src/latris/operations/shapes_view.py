"""A view of what a step did, for shapes (docs/engineering/DATA.md → "Seeing each step").

``view_shapes`` reads the newest successful run of a step that made shapes, and the shapes that run stored,
and says:

- **the layer**: how many features, counted by their geometry's type, the coordinate system and the extent
  (the run's own record);
- **the attributes**, as a table's view shows a table: each column's type and statistics over every feature,
  and a sample of rows;
- **a drawing**: the geometries of the first features, simplified so that a screen can hold them, and
  labelled so;
- **the change**, when the step reads one set of shapes and a key says which feature is which (the step's
  key, or a column named ``id`` that both have): features added and removed, features whose geometry
  changed, and what changed in their attributes, as a table's view counts it. Otherwise what it read is
  beside the output, and it isn't called a change.

**Exact and sampled are kept apart.** The layer, the statistics and every count of the change are over every
feature; whether a geometry changed is told from the geometry as it is stored, never from the drawing. The
rows shown and the drawing are a sample: ``ShapesView.whole_layer`` and ``ShapesView.sampled`` name which
parts are which. The drawing is for looking at, never for measuring.

**Nothing is reprojected.** The extent and the drawing are in the layer's own coordinates. When a step
changed the coordinate system the view says so, and still compares each geometry as it is stored, in its own
system: a geometry counted as changed has other stored coordinates, which is not to say that it moved.

Nothing here runs a step's code or imports a step's file: a view reads records and stored shapes, so a
server can give one.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field
from typing_extensions import TypeAliasType

from latris.operations import _shapes_identity as identity
from latris.operations.step_view import (
    LISTED,
    MOST,
    SAMPLE_ROWS,
    Cell,
    Comparison,
    StepTable,
    TableChange,
)
from latris.schema._base import SchemaModel
from latris.schema.datasets import KIND_SAID
from latris.schema.shapes import ShapesLayer

if TYPE_CHECKING:
    import pandas as pd

    from latris.repo.layout import ProjectPaths
    from latris.schema.recipes import Recipe, Step, StepRun

DRAWN = 200  # features whose geometry is given for drawing, unless asked otherwise
MOST_DRAWN = 5000  # the most that can be asked for
FINENESS = 1000  # a drawing keeps what is larger than the layer's longer side divided by this
ID = "id"  # the column features are matched by when the step names no key
ROUND = 360.0  # degrees of longitude round the globe

# A geometry's coordinates as GeoJSON nests them: a position (x, y and perhaps z), or a list of these.
Coordinates = TypeAliasType(  # type: ignore[misc]
    "Coordinates", "list[float] | list[Coordinates]",
)


class _Shown(SchemaModel):
    """A response-only shape: strict, and its fields with a default are always sent."""


class DrawnPart(_Shown):
    """One geometry of a collection: its type and coordinates, as GeoJSON writes them."""

    type: str
    coordinates: Coordinates


class DrawnGeometry(_Shown):
    """One feature's geometry, for drawing: its ``type`` and ``coordinates`` as GeoJSON writes a geometry
    (RFC 7946), in the layer's own coordinate system, which GeoJSON's need not be. ``row`` is the feature's
    place in the layer, counted from 0 (its row of the attributes), and ``key`` its key's values when
    features are matched by one. A feature with no geometry has no ``type``; a ``GeometryCollection`` has
    ``parts`` and no coordinates of its own."""

    row: int
    key: dict[str, Cell]
    type: str | None = None
    coordinates: Coordinates | None = None
    parts: list[DrawnPart] = Field(default_factory=list)


class ShapesDrawing(_Shown):
    """Geometries for a person to look at. Never what a count, an extent or a change is worked out from.

    ``geometries`` are those of the first ``shown`` of the layer's ``of`` features, in the layer's order;
    ``complete`` is True when that is every feature. ``simplified`` is True when points were left out to
    draw them: every outline is then within ``tolerance`` (in the layer's own units) of where it is stored,
    ``points`` are given of the ``points_stored`` those features have, and ``how`` says so in words."""

    sampled: Literal[True] = True
    how: str
    shown: int
    of: int
    complete: bool
    simplified: bool
    tolerance: float | None
    points: int
    points_stored: int
    geometries: list[DrawnGeometry]


class ShapesShown(_Shown):
    """A set of shapes: its fingerprint, what the layer holds over every feature, its attributes as a table's
    view shows a table (``attributes.fingerprint`` is the attribute table's own, by a table's rules: unchanged
    by a step that changed only geometries), and a drawing."""

    fingerprint: str
    layer: ShapesLayer
    attributes: StepTable
    drawing: ShapesDrawing


class ShapesInput(_Shown):
    """One thing the step read: the function's argument, the dataset or step it came from and its fingerprint
    as the run recorded it. ``shapes`` is None when it isn't shapes or can't be shown as the run read it, and
    ``unavailable`` says why."""

    argument: str
    source: str
    kind: Literal["dataset", "step"]
    fingerprint: str
    shapes: ShapesShown | None = None
    unavailable: str | None = None


class GeometryChange(_Shown):
    """One feature whose geometry changed: its key, and its geometry's type and number of points before and
    after (no type: no geometry)."""

    key: dict[str, Cell]
    type_before: str | None
    type_after: str | None
    points_before: int
    points_after: int


class ShapesChange(_Shown):
    """What a step changed in a set of shapes, features matched by ``key``. Every count is over every
    feature.

    ``geometries_changed`` counts the features in both whose geometry isn't the one it was (its stored bytes
    differ: a moved point, a vertex added, a ring begun elsewhere), ``attributes_changed`` those with an
    attribute whose value differs, and ``features_changed`` those with either. ``attributes`` is the change
    in the attribute table, as a table's view gives one: its rows are the features, so its added and removed
    keys are the features added and removed. ``geometry_changes`` are the first ``listed`` features whose
    geometry changed, in the output's order. When the coordinate system isn't the one it was, geometries are
    still compared as stored, each in its own system: a reprojection gives other bytes to every geometry that
    has coordinates (not to a missing or an empty one), a system renamed over the same coordinates gives none,
    and neither count says whether the shapes themselves moved."""

    input: str  # the argument the change is against
    key: list[str]
    features_before: int
    features_after: int
    features_matched: int
    features_added: int
    features_removed: int
    features_changed: int
    geometries_changed: int
    attributes_changed: int
    coordinate_system_before: str | None
    coordinate_system_after: str | None
    attributes: TableChange
    listed: int
    geometry_changes: list[GeometryChange]


class ShapesView(_Shown):
    """What a step that made shapes did in its newest successful run (``run_id``).

    ``comparison`` says what is shown beside the output: ``change`` (features matched by ``key``),
    ``side_by_side`` (what it read beside the output, not matched) or ``output_only``; ``explanation`` says
    why, in words. ``key`` is the step's key, or ``id`` when the step names none and features are matched by
    that column. ``failed_since`` holds the error of a newer run of the step that failed, when there is one.
    ``whole_layer`` names the parts worked out over every feature and ``sampled`` the parts that are a
    sample."""

    recipe: str
    step: str
    step_id: str
    run_id: str
    ran_at: datetime
    recipe_commit: str
    key: list[str]
    comparison: Comparison
    explanation: str
    failed_since: str | None = None
    output: ShapesShown
    inputs: list[ShapesInput] = Field(default_factory=list)
    change: ShapesChange | None = None
    whole_layer: list[str]
    sampled: list[str]


# ── Shapes as the view shows them ──────────────────────────────────────────────────────────────────────


def _tolerance(layer: ShapesLayer) -> float | None:
    """How far a drawn outline may lie from the stored one: the layer's longer side over ``FINENESS``. None
    for a layer with no size (no geometry, or one point)."""
    if layer.extent is None:
        return None
    west, south, east, north = layer.extent
    width = east - west + (ROUND if layer.crosses_antimeridian else 0.0)
    longer = max(width, north - south)
    return longer / FINENESS if longer > 0 else None


def _parts(geometry: dict[str, Any]) -> list[DrawnPart]:
    """The geometries of a collection, those of a collection inside it among them."""
    out: list[DrawnPart] = []
    for part in geometry.get("geometries", []):
        if part.get("type") == "GeometryCollection":
            out.extend(_parts(part))
        else:
            out.append(DrawnPart(type=part["type"], coordinates=part["coordinates"]))
    return out


def _drawing(shapes: Any, layer: ShapesLayer, key: list[str], drawn: int) -> ShapesDrawing:
    import numpy as np
    import shapely

    from latris.operations import step_view

    total = len(shapes)
    shown = min(drawn, total)
    stored = np.asarray(shapes.geometry.values[:shown])
    tolerance = _tolerance(layer)
    points_stored = int(shapely.get_num_coordinates(stored).sum())
    simpler = stored if tolerance is None else shapely.simplify(stored, tolerance, preserve_topology=True)
    points = int(shapely.get_num_coordinates(simpler).sum())
    simplified = points < points_stored  # simplifying only ever leaves points out
    geometries = simpler if simplified else stored
    head = step_view._plain(identity.attributes(shapes).head(shown))
    keys = step_view._rows(head[[k for k in key if k in head.columns]]) if key else [{} for _ in range(shown)]
    given: list[DrawnGeometry] = []
    for row, text in enumerate(shapely.to_geojson(geometries).tolist() if shown else []):
        geometry = None if text is None else json.loads(text)
        if geometry is None:
            given.append(DrawnGeometry(row=row, key=keys[row]))
        elif geometry["type"] == "GeometryCollection":
            given.append(DrawnGeometry(row=row, key=keys[row], type=geometry["type"], parts=_parts(geometry)))
        else:
            given.append(DrawnGeometry(row=row, key=keys[row], type=geometry["type"],
                                       coordinates=geometry["coordinates"]))
    which = (f"every feature ({total})" if shown == total
             else f"the first {shown} of {total} features, in the layer's order")
    how = (f"{which}; simplified for drawing: {points} of their {points_stored} points, each outline within "
           f"{tolerance:.6g} of where it is stored (the layer's own units). Not for measuring"
           if simplified else f"{which}, as they are stored")
    return ShapesDrawing(how=how, shown=shown, of=total, complete=shown == total, simplified=simplified,
                         tolerance=tolerance if simplified else None, points=points, points_stored=points_stored,
                         geometries=given)


def _shown(shapes: Any, layer: ShapesLayer, fingerprint: str, key: list[str], sample: int, drawn: int) -> ShapesShown:
    from latris.operations import step_view
    from latris.operations._table_identity import table_fingerprint

    # The attribute table's fingerprint is its own, by a table's rules: the same before and after a step that
    # changed only geometries, which the shapes' fingerprint (of both) is not.
    attributes = identity.attributes(shapes)
    return ShapesShown(fingerprint=fingerprint, layer=layer,
                       attributes=step_view._table_view(attributes, table_fingerprint(attributes), sample),
                       drawing=_drawing(shapes, layer, key, drawn))


def _layer(shapes: Any) -> ShapesLayer:
    from latris.operations import _shapes

    return ShapesLayer(**_shapes.layer_facts(shapes)[0])


# ── Finding the run and what it read ───────────────────────────────────────────────────────────────────


def _newest(runs: list[StepRun], recipe: Recipe, step: Step) -> tuple[StepRun, str | None]:
    """The newest successful run of *step* that made shapes, and the error of a failed run after it."""
    from latris.operations import step_view

    own = [r for r in runs if r.step_id == step.id]
    if own and own[-1].succeeded:
        step_view.shown_elsewhere(recipe, step, own[-1], "shapes")
    done = [r for r in own if r.succeeded and r.stored_as and r.output and r.output_type == "shapes"]
    if not done:
        raise ValueError(
            f"step {step.name!r} of recipe {recipe.name!r} has no run to show"
            + (f" (its last run failed: {own[-1].error})" if own else "")
            + f": run the recipe first (latris data run {recipe.name})")
    newest = done[-1]
    later = own[own.index(newest) + 1:]
    return newest, (later[-1].error or "it failed") if later and not later[-1].succeeded else None


def _stored(paths: ProjectPaths, stored_as: str) -> Any:
    """Stored shapes; ``LookupError`` or ``ValueError`` in words when the store can't give them."""
    from latris.operations import _shapes
    from latris.repo import store

    try:
        return _shapes.from_store(paths.root, stored_as)
    except store.MissingObjectError:
        raise LookupError(f"the data store doesn't hold it ({stored_as}): it was stored on another "
                          "machine, or removed to keep the store under its limit (`latris data pull` "
                          "fetches what the project's remote holds)") from None
    except store.CorruptObjectError:
        raise ValueError(f"its bytes in the data store no longer match their fingerprint ({stored_as})") from None


def _input(paths: ProjectPaths, recipe: Recipe, runs: list[StepRun], source: str,
           fingerprint: str) -> tuple[Any | None, str | None, bool]:
    """The shapes a run read from *source*, as they were then (their fingerprint is *fingerprint*), or why
    they can't be shown; and whether what it read there may have been shapes (False only when it is known to
    be another kind of data, a table or a grid)."""
    from latris.operations import _shapes, data_access
    from latris.operations import datasets as dataset_ops

    if source in recipe.datasets:
        try:
            dataset = dataset_ops.get_dataset(recipe.datasets[source], root=paths.root)
            if dataset.kind != "shapes":
                return None, f"dataset {source!r} is {KIND_SAID[dataset.kind]}", False
            shapes, _ = _shapes.read_file(data_access.dataset_bytes(dataset, paths), dataset.format)
            now = identity.shapes_fingerprint(shapes)
        except (LookupError, OSError, ValueError, TypeError) as exc:
            return None, f"dataset {source!r} can't be read ({exc})", True
        if now != fingerprint:
            return None, (f"dataset {source!r} has changed since this run, so the shapes the step read aren't "
                          "there to compare; run the recipe again"), True
        return shapes, None, True
    made = [r for r in runs if r.recipe_id == recipe.id and r.step == source and r.succeeded
            and fingerprint in (r.output, r.fingerprint if r.lazy else None)]
    if not made:
        return None, f"no record of step {source!r} producing what this run read", True
    record = made[-1]
    if record.output_type != "shapes":
        return None, f"step {source!r} made {KIND_SAID[record.output_type or 'table']}", False
    try:
        return _stored(paths, record.stored_as or ""), None, True
    except (LookupError, ValueError, TypeError) as exc:
        return None, f"the output of step {source!r} that this run read can't be shown: {exc}", True


# ── The change ─────────────────────────────────────────────────────────────────────────────────────────


def _type(geometry: Any) -> str | None:
    return None if geometry is None else str(geometry.geom_type)


def _change(argument: str, before: Any, after: Any, key: list[str], listed: int) -> ShapesChange:
    """What changed between two sets of shapes whose features *key* matches."""
    import numpy as np
    import shapely

    from latris.operations import step_view

    attributes, in_before, in_after, rows_changed = step_view._changed(
        argument, identity.attributes(before), identity.attributes(after), key, listed)
    was = np.asarray(before.geometry.values)[in_before]
    now = np.asarray(after.geometry.values)[in_after]
    # As the fingerprint reads a geometry: its bytes, so nothing is called unchanged that a fingerprint tells apart.
    differs = np.array([a != b for a, b in zip(identity.wkb_of(was), identity.wkb_of(now), strict=True)],
                       dtype=bool)
    keys = step_view._rows(step_view._plain(identity.attributes(after)).iloc[in_after][key]) if differs.any() else []
    listed_changes = [
        GeometryChange(key=keys[place], type_before=_type(was[place]), type_after=_type(now[place]),
                       points_before=int(shapely.get_num_coordinates(was[place])),
                       points_after=int(shapely.get_num_coordinates(now[place])))
        for place in np.flatnonzero(differs)[:listed].tolist()]
    return ShapesChange(
        input=argument, key=key, features_before=len(before), features_after=len(after),
        features_matched=attributes.rows_matched, features_added=attributes.rows_added,
        features_removed=attributes.rows_removed, features_changed=int((differs | rows_changed).sum()),
        geometries_changed=int(differs.sum()), attributes_changed=int(rows_changed.sum()),
        coordinate_system_before=identity.coordinate_system(before.crs),
        coordinate_system_after=identity.coordinate_system(after.crs),
        attributes=attributes, listed=listed, geometry_changes=listed_changes)


def _key(step: Step, output: pd.DataFrame, before: pd.DataFrame) -> tuple[list[str], str | None]:
    """The columns features are matched by, and why none are when there are none: the step's key, or a column
    named ``id`` that the output and what it read both have and that names one feature in each."""
    from latris.operations import step_view

    if step.key:
        return list(step.key), None
    if ID not in output.columns or ID not in before.columns:
        return [], (f"Step {step.name!r} has no key, and what it read and its output don't both have a column "
                    f"named {ID!r}, so nothing says which feature is which")
    for table, called in ((output, "the output"), (before, "what it read")):
        twice = step_view._duplicates(step_view._plain(table), [ID])
        if twice:
            return [], (f"Step {step.name!r} has no key, and {ID!r} doesn't identify a feature of {called}: more "
                        f"than one has {step_view._named(twice)}")
    return [ID], None


_WHOLE = ["output.layer", "output.attributes.rows", "output.attributes.columns", "inputs[].shapes.layer",
          "inputs[].shapes.attributes.rows", "inputs[].shapes.attributes.columns"]
_WHOLE_CHANGE = ["change"]
_SAMPLED = ["output.attributes.sample", "output.drawing", "inputs[].shapes.attributes.sample",
            "inputs[].shapes.drawing"]


def _compare(step: Step, reasons: dict[str, str | None], read: dict[str, Any], unseen: list[str], output: Any,
             listed: int) -> tuple[Comparison, str, list[str], ShapesChange | None]:
    """Which comparison the view makes, why in words, the key features are matched by, and the change when
    it is one. *reasons* has each argument the run read, with why it can't be shown (None: it is in *read*);
    *unseen* names those that can't be shown and may have been shapes. A change is worked out only for a
    step that read one set of shapes, whether or not the others can be shown."""
    from latris.operations import step_view

    attributes = step_view._plain(identity.attributes(output))
    if step.key:
        step_view._hold_key_to_output(attributes, list(step.key))
    if not reasons:
        return "output_only", "The step reads nothing, so there is nothing to set its output against.", [], None
    hidden = "; ".join(f"{argument}: {why}" for argument, why in reasons.items() if why is not None)
    if not read:
        return "output_only", f"No shapes the step read can be shown ({hidden}).", list(step.key), None
    if len(read) > 1:
        return ("side_by_side", f"The step reads {len(read)} sets of shapes, and a change is worked out against "
                "one: what it read is beside its output, features not matched."
                + (f" Not shown: {hidden}." if hidden else ""), list(step.key), None)
    argument, before = next(iter(read.items()))
    if unseen:
        return ("side_by_side", f"Besides {argument}, the step read {', '.join(unseen)}, which can't be shown and "
                f"may be shapes too ({hidden}). A change is worked out for a step that read one set of shapes, so "
                f"{argument} is beside the output, features not matched.", list(step.key), None)
    before_attributes = step_view._plain(identity.attributes(before))
    key, why_not = _key(step, attributes, before_attributes)
    if not key:
        return ("side_by_side", f"{why_not}: they are side by side, and this is not a view of what changed. Give "
                "the step a key (the columns that identify a feature) to see features added, removed and "
                "changed.", [], None)
    why = step_view._unmatchable(before_attributes, attributes, key)
    if why is not None:
        return ("side_by_side", "What the step read and its output are side by side, features not matched: "
                f"{why}.", key, None)
    change = _change(argument, before, output, key, listed)
    by = ", ".join(key) if step.key else f"their {ID!r} column (the step names no key)"
    moved = ("" if change.coordinate_system_before == change.coordinate_system_after else
             f" The coordinate system changed ({change.coordinate_system_before or 'none'} to "
             f"{change.coordinate_system_after or 'none'}). Geometries are compared as they are stored, each in "
             "its own system: one counted as changed has other stored coordinates, which doesn't say it moved.")
    return ("change", f"Features of what the step read ({argument}) and of its output are matched by {by}; "
            f"every count is over every feature.{moved}" + (f" Not shown: {hidden}." if hidden else ""), key, change)


# ── The view ───────────────────────────────────────────────────────────────────────────────────────────


def view_shapes(recipe: str, step: str, *, sample: int = SAMPLE_ROWS, listed: int = LISTED, drawn: int = DRAWN,
                root: Path | None = None) -> ShapesView:
    """What *step* of *recipe* did in its newest successful run, for a step that made shapes (the module's
    docstring says what that is).

    *sample* is how many rows of the attributes to show, *listed* how many changes to list and *drawn* how
    many features' geometries to give for drawing; none changes a count or a statistic. ``NotFoundError``
    for a recipe or step that isn't there; ``ValueError`` when the step made no shapes to show, its stored
    output can't be read, or its key doesn't fit its output (``KeyNotUniqueError`` names the duplicates)."""
    from latris.operations import _shapes, recipes, step_view
    from latris.repo.project import require_project

    for name, value, most in (("sample", sample, MOST), ("listed", listed, MOST), ("drawn", drawn, MOST_DRAWN)):
        if not 0 <= value <= most:
            raise ValueError(f"{name} is {value}: give a number from 0 to {most}")
    paths = require_project(root)
    found = recipes.get_recipe(recipe, paths.root)
    wanted = step_view._step(found, step)
    runs = recipes.list_runs(root=paths.root)
    run, failed_since = _newest(runs, found, wanted)
    assert run.shapes is not None
    _shapes.require_shapes_libraries()
    try:
        output = _stored(paths, run.stored_as or "")
    except (LookupError, ValueError, TypeError) as exc:
        raise ValueError(f"the output of step {wanted.name!r} can't be shown: {exc}. Run the recipe again "
                         f"(latris data run {found.name})") from None

    names = {s.name for s in found.steps}
    read: dict[str, Any] = {}
    reasons: dict[str, str | None] = {}
    unseen: list[str] = []  # can't be shown, and may have been shapes
    for argument, fingerprint in run.inputs.items():
        source = wanted.inputs.get(argument)
        if source is None or (source not in found.datasets and source not in names):
            reasons[argument] = f"the recipe no longer says where {argument!r} comes from"
            unseen.append(argument)
            continue
        shapes, reasons[argument], may_be_shapes = _input(paths, found, runs, source, fingerprint)
        if shapes is not None:
            read[argument] = shapes
        elif may_be_shapes:
            unseen.append(argument)
    comparison, explanation, key, change = _compare(wanted, reasons, read, unseen, output, listed)
    inputs = [ShapesInput(
        argument=argument, source=wanted.inputs.get(argument, ""),
        kind="dataset" if wanted.inputs.get(argument) in found.datasets else "step", fingerprint=fingerprint,
        unavailable=reasons[argument],
        shapes=None if argument not in read else _shown(read[argument], _layer(read[argument]), fingerprint, key,
                                                        sample, drawn))
        for argument, fingerprint in run.inputs.items()]
    layer = ShapesLayer(**run.shapes.model_dump(exclude={"columns"}))
    return ShapesView(
        recipe=found.name, step=wanted.name, step_id=wanted.id, run_id=run.id, ran_at=run.started_at,
        recipe_commit=run.recipe_commit, key=key, comparison=comparison, explanation=explanation,
        failed_since=failed_since, output=_shown(output, layer, run.output or "", key, sample, drawn),
        inputs=inputs, change=change,
        whole_layer=[*_WHOLE, *(_WHOLE_CHANGE if change is not None else [])], sampled=list(_SAMPLED))
