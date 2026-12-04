"""Project discovery and handle.

``find_project_root`` walks upward from a starting directory looking for the
marker ``.graph-tooling/version`` file that init lays down.
"""

from __future__ import annotations

from pathlib import Path

from latris.repo.layout import STATE_DIR_NAME, VERSION_FILE_NAME, ProjectPaths
from latris.schema.project import SCHEMA_VERSION


class NotAProjectError(RuntimeError):
    """Raised when no latris project is found at or above a path."""


class SchemaVersionError(NotAProjectError):
    """Raised when a project was saved in a schema version this latris doesn't read."""


def check_schema_version(paths: ProjectPaths) -> None:
    """Refuse a project saved in another schema version, saying what to do about it.

    A schema version is a hard break: there are no aliases and no migration, so a file from another
    version would fail on its first unknown field with an error about that field. This says the real
    reason first. A version file that isn't a number is left to the loaders."""
    try:
        saved = int(paths.version_file.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return
    if saved < SCHEMA_VERSION:
        raise SchemaVersionError(
            f"this project was saved by an earlier Latris (schema version {saved}; this Latris reads version "
            f"{SCHEMA_VERSION}), and there is no automatic upgrade. Open it with the Latris it was made with, "
            "or carry it over: run `latris export spec` there, then `latris build --spec` in a new project here."
        )
    if saved > SCHEMA_VERSION:
        raise SchemaVersionError(
            f"this project was saved by a newer Latris (schema version {saved}; this Latris reads version "
            f"{SCHEMA_VERSION}). Upgrade Latris to open it: `pip install -U latris`."
        )


def find_project_root(start: Path | None = None) -> Path | None:
    """Return the project root for ``start`` (defaults to cwd), or ``None`` if none.

    A project root is the first ancestor directory containing
    ``<root>/.graph-tooling/version``.
    """
    here = (start or Path.cwd()).resolve()
    for candidate in (here, *here.parents):
        if (candidate / STATE_DIR_NAME / VERSION_FILE_NAME).is_file():
            return candidate
    return None


def require_project(start: Path | None = None) -> ProjectPaths:
    """Return ``ProjectPaths`` or raise ``NotAProjectError`` (``SchemaVersionError`` for a project saved in
    a schema version this latris doesn't read)."""
    root = find_project_root(start)
    if root is None:
        raise NotAProjectError("not inside a latris project. Run `latris init <name>` to create one.")
    paths = ProjectPaths(root)
    check_schema_version(paths)
    return paths
