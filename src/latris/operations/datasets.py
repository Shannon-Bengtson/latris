"""Datasets: registering one (a table, a grid or shapes), its column metadata, and reading a page or a
column's statistics.

A dataset's registration is committed (``data/datasets.yaml``); its bytes go to the data store, outside git
(``repo/store.py``; docs/engineering/DATA.md → "No data in git"). Nothing here changes a dataset's bytes:
data is prepared by a recipe's steps (``operations/recipes.py``), and registering changed bytes under the
same name gives the dataset a new fingerprint, keeping the earlier ones in its history. Reading the bytes
(a page of rows, a column's statistics, an analysis) goes through the one loader, ``operations/data_access.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations.commit import auto_commit
from latris.repo import store
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, load_model
from latris.schema import Dataset, DatasetBytes, DatasetLibrary, new_id
from latris.schema.common import default_provenance, now_utc

# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _load_datasets(root: Path | None) -> tuple:
    paths = require_project(root)
    if paths.data_datasets_yaml.exists():
        library = load_model(DatasetLibrary, paths.data_datasets_yaml)
    else:
        library = DatasetLibrary()
    return paths, library


def _find_dataset(library: DatasetLibrary, query: str) -> Dataset:
    """Resolve a dataset by ID or name (case-insensitive)."""
    for ds in library.entries:
        if ds.id == query:
            return ds
    for ds in library.entries:
        if ds.name.lower() == query.lower():
            return ds
    # Try ID prefix (min 4 chars after 'dataset_')
    if query.startswith("dataset_") and len(query) >= 12:
        matches = [ds for ds in library.entries if ds.id.startswith(query)]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise ValueError(f"Ambiguous dataset prefix {query!r}: {[d.id for d in matches]}")
    raise ValueError(f"Dataset not found: {query!r}")


def _as_given(file_path: Path, root: Path) -> str:
    """Where bytes came from, for a committed registration: a path inside the project from its root; a file
    outside it by its name alone, since a full path would put a path of this machine into the project."""
    try:
        return file_path.relative_to(root.resolve()).as_posix()
    except ValueError:
        return file_path.name


# ---------------------------------------------------------------------------
# Dataset lifecycle
# ---------------------------------------------------------------------------


def list_datasets(root: Path | None = None) -> list[Dataset]:
    """List all registered datasets."""
    _, library = _load_datasets(root)
    return list(library.entries)


def free_name(stem: str, root: Path | None = None) -> str:
    """A name for a new dataset made from ``stem`` (a file's name) that no dataset has yet: a second upload of
    the same file name gets a number."""
    taken = {d.name for d in list_datasets(root)}
    stem = stem.strip() or "dataset"
    name, n = stem, 2
    while name in taken:
        name, n = f"{stem} ({n})", n + 1
    return name


def get_dataset(query: str, root: Path | None = None) -> Dataset:
    """Get a dataset by ID or name."""
    _, library = _load_datasets(root)
    return _find_dataset(library, query)


def add_dataset(
    file_path: Path,
    *,
    name: str | None = None,
    description: str = "",
    location: str | None = None,
    reference: str | None = None,
    root: Path | None = None,
) -> tuple[Dataset, str | None]:
    """Register a file, or a folder: its bytes go to the data store, its registration is committed.

    A CSV, TSV or Parquet file is a table. A NetCDF file or a Zarr folder is a grid (``kind`` ``grid``; needs
    ``latris[grid]``): its registration says what it holds (``Dataset.grid``: variables, dimensions, units,
    calendar and coordinate system, read from the file where it follows the CF conventions, and what the file
    doesn't say). A folder is stored as a tree: each file an object, and a manifest naming them. A GeoPackage,
    a GeoJSON or GeoParquet file, or a shapefile in a .zip is shapes (``kind`` ``shapes``; needs
    ``latris[geo]``): ``Dataset.shapes`` says what the layer holds (features, geometry types, coordinate
    system, extent, attribute columns). A grid's and shapes' registrations leave ``rows`` and ``columns``
    empty: those are a table's.

    The registration records the bytes' fingerprint and size, when they were retrieved, where they came from
    (``location``, as the caller gives it; by default the file's path in the project, or its name when it is
    outside), the reference it is cited by (``reference``, a reference's key or ID), and the columns read
    from it. A table is also put in the store as Parquet (a batch of rows at a time; from the whole table
    only where its columns' types can't be settled that way; none for a table with no fingerprint),
    and its registration names that copy and the table's fingerprint (``table_stored_as``,
    ``table_fingerprint``; ``_table_copy.py``), so a step that asks for it lazily reads only what it uses; a
    new version gets a copy
    of its own, and the same bytes registered again get one when they had none. A Parquet file is kept as
    it is, with no copy: it is read in part itself, so the object its registration names to scan is its own,
    and its columns, rows and table's fingerprint are read from it a row group at a time
    (``_parquet_tables.py``, which also says what is refused: a nested column, a folder of parts).
    Registering a file under a
    name already registered is a new version of that dataset: the bytes get a new fingerprint, the earlier
    ones go to its ``history``, and a person's check of it is cleared, as what was checked is no longer what
    is there. The same bytes again change nothing (no commit: ``None``), unless the dataset had no copy of
    its table and gets one now, or its copy holds another table than the file reads as here (it was made
    under a pandas that reads the file's types differently) and is replaced: that alone is committed, and
    it is not a new version, though a person's check of the dataset is cleared, since the registration
    they checked named no copy, or another.
    Nothing is written in the project's folders but the registration.
    """
    paths, library = _load_datasets(root)
    file_path = Path(file_path).resolve()
    if not file_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")
    came_from = location or _as_given(file_path, paths.root)
    dataset_name = name if name is not None else file_path.stem
    if not dataset_name.strip():
        raise ValueError("Dataset name must not be empty")
    reference_id = None
    if reference:
        from latris.operations.references import get_reference

        reference_id = get_reference(reference, root=paths.root).id

    read = _read_for_registration(paths.root, file_path)  # read first: what can't be read is refused, nothing stored
    fingerprint, size, fmt, what = read["fingerprint"], read["size"], read["format"], read["what"]
    facts = read["facts"]
    existing = next((d for d in library.entries if d.name == dataset_name), None)

    if existing is not None:
        if existing.fingerprint == fingerprint and existing.format == fmt:
            was = existing.table_fingerprint
            if facts["table_stored_as"] is None or facts["table_fingerprint"] == was:
                return existing, None
            # The same bytes, registered before a table had a copy in the store: it has one now. Or its
            # copy was made where the file reads as another table (another pandas can read a file's types
            # differently), which a run that reads the dataset both whole and lazily refuses: the copy is
            # now the table as it reads here. It is not a new version, but the registration no longer says
            # what a person checked (PROVENANCE.md: a dataset's check covers its registration, every stored
            # field), so their check is cleared, as for any other change to it.
            existing.table_stored_as = facts["table_stored_as"]
            existing.table_fingerprint = facts["table_fingerprint"]
            existing.checked = None
            dump_model(library, paths.data_datasets_yaml)
            subject = (f'Kept a copy of the table of dataset "{dataset_name}" to read in part' if was is None
                       else f'Replaced the copy of the table of dataset "{dataset_name}" with the table read here')
            sha = auto_commit(
                paths.root,
                subject=subject,
                body=f"id: {existing.id}\nfingerprint: {fingerprint}\ntable: {existing.table_fingerprint}"
                     + ("" if was is None else f"\nwas: {was}"),
                paths=[paths.data_datasets_yaml],
            )
            return existing, sha
        existing.history.append(DatasetBytes(fingerprint=existing.fingerprint, size=existing.size,
                                             retrieved_at=existing.retrieved_at, location=existing.location,
                                             rows=existing.rows))
        existing.fingerprint, existing.size, existing.retrieved_at = fingerprint, size, now_utc()
        existing.location, existing.format = came_from, fmt
        for field, value in facts.items():
            setattr(existing, field, value)
        if reference_id is not None:
            existing.reference_id = reference_id
        existing.checked = None  # what was checked is no longer what is there
        dump_model(library, paths.data_datasets_yaml)
        sha = auto_commit(
            paths.root,
            subject=f'New version of dataset "{dataset_name}" ({what})',
            body=f"id: {existing.id}\nfingerprint: {fingerprint}\nwas: {existing.history[-1].fingerprint}",
            paths=[paths.data_datasets_yaml],
        )
        return existing, sha

    dataset = Dataset(
        id=new_id("dataset"),
        name=dataset_name,
        description=description,
        format=fmt,
        source_type="file",
        location=came_from,
        fingerprint=fingerprint,
        size=size,
        reference_id=reference_id,
        **facts,
        **default_provenance(),
    )
    library.entries.append(dataset)
    dump_model(library, paths.data_datasets_yaml)
    sha = auto_commit(
        paths.root,
        subject=f'Added dataset "{dataset_name}" ({what})',
        body=f"id: {dataset.id}\nfingerprint: {fingerprint}\nfrom: {came_from}",
        paths=[paths.data_datasets_yaml],
    )
    return dataset, sha


def _read_for_registration(root: Path, file_path: Path) -> dict[str, Any]:
    """Read what is at *file_path* as the kind of data it is, store its bytes, and give what a registration
    says of it: the bytes' fingerprint, size and format, the fields that describe it (``facts``), and a few
    words for the commit (``what``). What can't be read is refused before anything is stored."""
    from latris.operations import _grids, _parquet_tables, _shapes

    nothing: dict[str, Any] = {"rows": None, "columns": [], "grid": None, "shapes": None, "files": None,
                               "schema_info": None, "table_stored_as": None, "table_fingerprint": None}
    grid_format = _grids.format_of(file_path)
    if file_path.is_dir() and grid_format is None:
        _parquet_tables.refuse_folder(file_path)
        raise ValueError(f"{file_path.name} is a folder that isn't a Zarr folder (it has no zarr.json or .zgroup): "
                         "a dataset is a CSV, TSV or Parquet file, a NetCDF file or a Zarr folder, or a file of shapes "
                         "(a GeoPackage, GeoJSON, GeoParquet, or a shapefile in a .zip)")
    shapes_format = None if grid_format is not None else _shapes.format_of(file_path)
    if shapes_format is not None:
        return _read_shapes(root, file_path, shapes_format, nothing)
    if grid_format is None and _parquet_tables.is_file(file_path):
        return _read_parquet(root, file_path, nothing)
    if grid_format is None:
        from latris.operations import _table_copy
        from latris.operations._tables import format_of, infer_column_specs, read_table, require_pandas

        fmt = format_of(file_path.name)
        require_pandas()
        # The table goes to the store as Parquet too, for a step that asks for it lazily: a batch of rows
        # at a time, with what is registered worked out from the batches, so the whole table is never held
        # (a table with no fingerprint has no copy, and nor has any where pyarrow isn't installed: its rows
        # and columns are still counted from the batches). Only where the batches can't be sure of being
        # the table the loader reads (a column with a whole number past the signed 64-bit range that isn't
        # unsigned throughout: ``_table_copy.py`` says why) is the table read whole, as it always was, and
        # the copy made from that.
        copy = _table_copy.make(root, file_path, fmt)
        if copy is None:
            df = read_table(file_path, fmt)
            rows, columns = len(df), infer_column_specs(df)
            whole = _table_copy.from_table(root, df)
        else:
            rows, columns = copy.rows, copy.columns
            whole = None if copy.stored_as is None or copy.fingerprint is None else (copy.stored_as, copy.fingerprint)
        table = {} if whole is None else {"table_stored_as": whole[0], "table_fingerprint": whole[1]}
        fingerprint = store.put_file(root, file_path)
        return {"fingerprint": fingerprint, "size": store.size(root, fingerprint), "format": fmt,
                "what": f"{rows} rows, {len(columns)} columns",
                "facts": {**nothing, **table, "kind": "table", "rows": rows, "columns": columns,
                          "schema_info": {"columns": [c.name for c in columns]}}}

    from latris.operations import _grid_identity

    _grids.require_grid_libraries()
    try:
        opened = _grids.open_grid(file_path, grid_format)
    except ValueError as exc:
        raise ValueError(f"{file_path.name}: {exc}") from None
    try:
        grid = _grid_identity.as_grid(opened)
        info = _grids.describe(grid, _grid_identity.grid_fingerprint(grid))
    except _grid_identity.GridTypeError as exc:
        raise ValueError(f"{file_path.name} can't be registered as a grid: {str(exc).removeprefix('it returned ')}"
                         ) from None
    finally:
        opened.close()
    files = None
    if grid_format == "zarr":
        fingerprint = store.put_tree(root, file_path)
        size, files = store.tree_size(root, fingerprint), len(store.tree_files(root, fingerprint))
    else:
        fingerprint = store.put_file(root, file_path)
        size = store.size(root, fingerprint)
    return {"fingerprint": fingerprint, "size": size, "format": grid_format,
            "what": f"a grid: {len(info.variables)} variable{'' if len(info.variables) == 1 else 's'} over "
                    f"{', '.join(f'{d} ({n})' for d, n in info.dimensions.items()) or 'no dimensions'}",
            "facts": {**nothing, "kind": "grid", "grid": info, "files": files}}


def _read_parquet(root: Path, file_path: Path, nothing: dict[str, Any]) -> dict[str, Any]:
    """``_read_for_registration`` for a table that is a Parquet file (``_parquet_tables.py``): its columns
    from the file's schema, its rows from its metadata, and its table's fingerprint read a column of a row
    group at a time, so the table is never held whole. The file is kept as it is and no copy is made: the
    object a lazy step scans (``table_stored_as``) is the file's own."""
    from latris.operations import _parquet_tables
    from latris.operations._tables import require_pandas

    require_pandas()
    described = _parquet_tables.describe(file_path)  # refuses what isn't one table, before anything is stored
    fingerprint = store.put_file(root, file_path)
    return {"fingerprint": fingerprint, "size": store.size(root, fingerprint), "format": _parquet_tables.FORMAT,
            "what": f"{described.rows} rows, {len(described.columns)} columns",
            "facts": {**nothing, "kind": "table", "rows": described.rows, "columns": described.columns,
                      "schema_info": {"columns": [c.name for c in described.columns]},
                      "table_stored_as": fingerprint, "table_fingerprint": described.fingerprint}}


def _read_shapes(root: Path, file_path: Path, fmt: str, nothing: dict[str, Any]) -> dict[str, Any]:
    """``_read_for_registration`` for a file of shapes (needs ``latris[geo]``): ``Dataset.shapes`` says what
    the layer holds, its features and attribute columns among it. ``rows`` and ``columns`` stay empty, as for a
    grid: they are a table's, and what reads them (a binding, an analysis's inputs) reads tables."""
    from latris.operations import _shapes, _shapes_identity

    _shapes.require_shapes_libraries()
    try:
        shapes, layer = _shapes.read_file(file_path, fmt)
        info = _shapes.describe(shapes, _shapes_identity.shapes_fingerprint(shapes), layer)
    except (ValueError, _shapes_identity.ShapesTypeError) as exc:
        raise ValueError(f"{file_path.name}: {exc}") from None
    fingerprint = store.put_file(root, file_path)
    kinds = ", ".join(f"{count} {name}" for name, count in info.geometry_types.items()) or "no geometries"
    return {"fingerprint": fingerprint, "size": store.size(root, fingerprint), "format": fmt,
            "what": f"shapes: {info.features} feature{'' if info.features == 1 else 's'} ({kinds}), "
                    f"{len(info.columns)} attribute{'' if len(info.columns) == 1 else 's'}",
            "facts": {**nothing, "kind": "shapes", "shapes": info}}


def remove_dataset(
    query: str,
    *,
    root: Path | None = None,
) -> tuple[Dataset, str]:
    """Remove a dataset's registration, and the evidence about it.

    Its bytes stay in the store: a recorded run may have read them, and the store's objects are named by
    their content, so they are never taken from under a record.
    """
    paths, library = _load_datasets(root)
    dataset = _find_dataset(library, query)

    library.entries = [ds for ds in library.entries if ds.id != dataset.id]
    dump_model(library, paths.data_datasets_yaml)
    touched: list[Path] = [paths.data_datasets_yaml]

    # Evidence about the dataset describes it and goes with it; what was argued about it stays.
    from latris.operations.provenance import drop_evidence_about

    evidence_file, _ = drop_evidence_about(paths, {dataset.id})
    if evidence_file is not None:
        touched.append(evidence_file)

    sha = auto_commit(
        paths.root,
        subject=f'Removed dataset "{dataset.name}"',
        body=f"id: {dataset.id}",
        paths=touched,
    )
    return dataset, sha


# ---------------------------------------------------------------------------
# Column metadata (the bytes are never changed)
# ---------------------------------------------------------------------------


def update_column_metadata(
    dataset_id: str,
    column_name: str,
    *,
    role: str | None = ...,  # type: ignore[assignment]
    description: str | None = ...,  # type: ignore[assignment]
    root: Path | None = None,
) -> tuple[Dataset, str]:
    """Update metadata (role, description) on a column. The bytes are never changed."""
    paths, library = _load_datasets(root)
    dataset = _find_dataset(library, dataset_id)

    col = None
    for c in dataset.columns:
        if c.name == column_name:
            col = c
            break
    if col is None:
        raise ValueError(
            f"Column {column_name!r} not found in dataset {dataset.name!r}. "
            f"Available: {[c.name for c in dataset.columns]}"
        )

    if role is not ...:
        col.role = role  # type: ignore[assignment]
    if description is not ...:
        col.description = description
    dataset.checked = None  # what was checked is no longer what is there

    dump_model(library, paths.data_datasets_yaml)
    sha = auto_commit(
        paths.root,
        subject=f'Updated column "{column_name}" metadata in "{dataset.name}"',
        paths=[paths.data_datasets_yaml],
    )
    return dataset, sha
