"""A model read from, or written in, a format another tool reads or writes.

A format translates to and from a build spec, never straight to project files:

- **read**: the file's text → a ``BuildSpec`` (factors, links and a model type's block), plus what the file
  holds that Latris doesn't take. ``import_model`` builds it with ``build_from_spec``, so the structure
  check, the commit and the record of the import (``operations/imports``) are the ones every build has.
  What a reader makes is stamped ``imported``: it came from outside Latris with no provenance of its own.
- **write**: the project as a build spec (``export_spec``) → the file's text, plus what the model holds
  that the format can't carry.

Nothing is dropped silently: both lists come back to the caller and are shown.

A format belongs to one model type, declared on its plugin (``Formalism.formats``), or to the model map,
declared here (``_map_formats``): a link list carries no type. Shared code finds a format by its id and
names no type. Design: docs/engineering/ARCHITECTURE.md → "Adding a formalism".
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import ConfigDict, with_config

from latris.operations.build import BuildPreview, BuildResult
from latris.operations.errors import NotFoundError
from latris.schema.build_spec import BuildSpec


@dataclass(frozen=True)
class Read:
    """A file as a build spec, and what in the file the spec doesn't hold."""

    spec: BuildSpec
    left_out: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Written:
    """A model as a file's text, and what in the model the file doesn't hold."""

    text: str
    left_out: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ModelFormat:
    """One format. ``read`` takes the file's text and the name to record it under; ``write`` takes the
    project's build spec. A format may have only one of them."""

    id: str  # "links-csv": what --format takes; unique across every type
    title: str  # "Link list (CSV)"
    extension: str  # "csv", without the dot
    carries: str  # one sentence: what the file holds
    read: Callable[[str, str], Read] | None = None
    write: Callable[[BuildSpec], Written] | None = None


@dataclass(frozen=True)
class FormatInfo:
    """A format as a surface lists it."""

    id: str
    title: str
    extension: str
    carries: str
    model_type: str | None  # None: the model map's, whatever the project's type
    reads: bool
    writes: bool


@dataclass
class Imported:
    """What an import did, or with ``dry_run`` would do."""

    format: str
    source: str  # the name the import is recorded under
    left_out: list[str] = field(default_factory=list)  # what the file holds that wasn't taken
    built: BuildResult | None = None
    preview: BuildPreview | None = None


@with_config(ConfigDict(json_schema_serialization_defaults_required=True))  # every field is sent
@dataclass
class Exported:
    """A model in a format's text."""

    format: str
    filename: str  # a name to save it under
    text: str
    left_out: list[str] = field(default_factory=list)  # what the model holds that the file doesn't


def _map_formats() -> tuple[ModelFormat, ...]:
    from latris.operations.adjacency_matrix import ADJACENCY_MATRIX
    from latris.operations.graphml import GRAPHML
    from latris.operations.link_list import LINK_LIST

    return (LINK_LIST, ADJACENCY_MATRIX, GRAPHML)


def _declared() -> list[tuple[str | None, ModelFormat]]:
    from latris.operations import formalisms

    return [(None, f) for f in _map_formats()] + [
        (plugin.model_type, f) for plugin in formalisms.all_formalisms() for f in plugin.formats]


def list_formats() -> list[FormatInfo]:
    """Every format: the model map's first, then each model type's."""
    return [FormatInfo(id=f.id, title=f.title, extension=f.extension, carries=f.carries, model_type=model_type,
                       reads=f.read is not None, writes=f.write is not None)
            for model_type, f in _declared()]


def get_format(format_id: str) -> tuple[str | None, ModelFormat]:
    """The format ``format_id`` and the model type it belongs to (None: the model map)."""
    for model_type, f in _declared():
        if f.id == format_id:
            return model_type, f
    known = ", ".join(f.id for _, f in _declared())
    raise NotFoundError(f"unknown format {format_id[:60]!r}. Formats: {known}")


def import_model(
    text: str,
    *,
    format: str,  # noqa: A002
    name: str | None = None,
    existing: Literal["refuse", "reuse"] = "refuse",
    verified_by: str = "human",
    dry_run: bool = False,
    root: Path | None = None,
) -> Imported:
    """Read ``text`` as ``format`` and build it into the project, as one commit, recorded as an import.

    ``name`` is what the import is recorded under (the file's name). With ``dry_run`` nothing changes."""
    from latris.operations.build import build_from_spec, preview_build

    _, fmt = get_format(format)
    if fmt.read is None:
        raise ValueError(f"{fmt.title} can be written, not read")
    source = name or f"a {fmt.title} file"
    read = fmt.read(text, source)
    out = Imported(format=fmt.id, source=source, left_out=read.left_out)
    if dry_run:
        out.preview = preview_build(read.spec, existing=existing, root=root)
    else:
        out.built = build_from_spec(read.spec, verified_by=verified_by, existing=existing, imported_from=source,
                                    import_format=fmt.id, root=root)
    return out


def export_model(*, format: str, root: Path | None = None) -> Exported:  # noqa: A002
    """The project's model in ``format``. A model type's format writes that type's values."""
    from latris.operations.share_link import export_spec
    from latris.repo.project import require_project

    model_type, fmt = get_format(format)
    if fmt.write is None:
        raise ValueError(f"{fmt.title} can be read, not written")
    paths = require_project(root)
    _, spec = export_spec(model_type=model_type, root=paths.root)
    written = fmt.write(spec)
    return Exported(format=fmt.id, filename=f"{_slug(spec.made_in or paths.root.name)}.{fmt.extension}",
                    text=written.text, left_out=written.left_out)


def _slug(name: str) -> str:
    kept = "".join(c if c.isalnum() else "-" for c in name.lower()).strip("-")
    while "--" in kept:
        kept = kept.replace("--", "-")
    return kept or "model"
