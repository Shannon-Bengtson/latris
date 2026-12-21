"""Datasets: registering one, its column metadata, and reading a page or a column's statistics.

A dataset's registration is committed (``data/datasets.yaml``); its bytes go to the data store, outside git
(``repo/store.py``; docs/engineering/DATA.md → "No data in git"). Nothing here changes a dataset's bytes:
data is prepared by a recipe's steps (``operations/recipes.py``), and registering changed bytes under the
same name gives the dataset a new fingerprint, keeping the earlier ones in its history. Reading the bytes
goes through the one loader, ``operations/data_access.py``.
"""

from __future__ import annotations

from pathlib import Path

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
    """Register a CSV/TSV file: its bytes go to the data store, its registration is committed.

    The registration records the bytes' fingerprint and size, when they were retrieved, where they came from
    (``location``, as the caller gives it; by default the file's path in the project, or its name when it is
    outside), the reference it is cited by (``reference``, a reference's key or ID), and the columns read
    from it. Registering a file under a name already registered is a new version of that dataset: the bytes
    get a new fingerprint, the earlier ones go to its ``history``, and a person's check of it is cleared, as
    what was checked is no longer what is there. The same bytes again change nothing (no commit: ``None``).
    Nothing is written in the project's folders but the registration.
    """
    from latris.operations._tables import format_of, infer_column_specs, read_table

    paths, library = _load_datasets(root)
    file_path = Path(file_path).resolve()
    if not file_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")
    came_from = location or _as_given(file_path, paths.root)
    fmt = format_of(file_path.name)
    dataset_name = name if name is not None else file_path.stem
    if not dataset_name.strip():
        raise ValueError("Dataset name must not be empty")
    reference_id = None
    if reference:
        from latris.operations.references import get_reference

        reference_id = get_reference(reference, root=paths.root).id

    df = read_table(file_path, fmt)  # read first: a file that isn't a table is refused before anything is stored
    columns = infer_column_specs(df)
    fingerprint = store.put_file(paths.root, file_path)
    size = store.size(paths.root, fingerprint)
    existing = next((d for d in library.entries if d.name == dataset_name), None)

    if existing is not None:
        if existing.fingerprint == fingerprint and existing.format == fmt:
            return existing, None
        existing.history.append(DatasetBytes(fingerprint=existing.fingerprint, size=existing.size,
                                             retrieved_at=existing.retrieved_at, location=existing.location,
                                             rows=existing.rows))
        existing.fingerprint, existing.size, existing.retrieved_at = fingerprint, size, now_utc()
        existing.location, existing.format = came_from, fmt
        existing.rows, existing.columns = len(df), columns
        existing.schema_info = {"columns": [c.name for c in columns]}
        if reference_id is not None:
            existing.reference_id = reference_id
        existing.checked = None  # what was checked is no longer what is there
        dump_model(library, paths.data_datasets_yaml)
        sha = auto_commit(
            paths.root,
            subject=f'New version of dataset "{dataset_name}" ({len(df)} rows, {len(columns)} columns)',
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
        schema_info={"columns": [c.name for c in columns]},
        rows=len(df),
        columns=columns,
        **default_provenance(),
    )
    library.entries.append(dataset)
    dump_model(library, paths.data_datasets_yaml)
    sha = auto_commit(
        paths.root,
        subject=f'Added dataset "{dataset_name}" ({len(df)} rows, {len(columns)} columns)',
        body=f"id: {dataset.id}\nfingerprint: {fingerprint}\nfrom: {came_from}",
        paths=[paths.data_datasets_yaml],
    )
    return dataset, sha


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


# ---------------------------------------------------------------------------
# Read-only: preview and stats, from the store
# ---------------------------------------------------------------------------


def preview_data(
    dataset_id: str,
    *,
    offset: int = 0,
    limit: int = 100,
    root: Path | None = None,
) -> dict:
    """Return a paginated preview of a dataset (or a recipe output: ``data_access.resolve``)."""
    from latris.operations import data_access
    from latris.operations._tables import dataframe_to_page

    return dataframe_to_page(data_access.load(dataset_id, root).table, offset, limit)


def column_stats(
    dataset_id: str,
    column_name: str,
    *,
    root: Path | None = None,
) -> dict:
    """Compute summary statistics for a single column of a dataset (or a recipe output)."""
    from latris.operations import data_access
    from latris.operations._tables import compute_column_stats

    return compute_column_stats(data_access.load(dataset_id, root).table, column_name)
