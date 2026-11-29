"""The model library: the textbook models that ship with Latris, as starting points for a project.

Each entry is a replication (``operations/replications``): a model from the literature with its source and
the results it must reproduce. This module is the way in for people — the catalogue, and loading one as a
project of your own, analyses run, with each check's expected value next to what Latris computed. The
catalogue is read from ``latris/replications/`` each time, so a replication added there is in the library.

A loaded project is the person's from then on. ``provenance/library-origin.yaml`` records where it began;
the citations the model carries are recorded as attached by an AI, since nobody has read them for this
project (the checks themselves say who compared each expected value with the original).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from latris.operations import replications as reps
from latris.operations.commit import auto_commit
from latris.operations.replications import CheckOutcome
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, load_model
from latris.schema import Substrate
from latris.schema.replication import LibraryOrigin, Replication, ReplicationCheck


@dataclass
class LibraryEntry:
    """One model in the library, as the catalogue lists it."""

    id: str
    title: str
    model_type: str
    question: str
    summary: str
    citation: str
    doi: str | None
    url: str | None
    checks: int
    # How many checks' expected values have been compared with the original, by whom: no | ai | person.
    checked: dict[str, int]
    analyses: int  # how many analyses loading it runs
    datasets: list[str]  # the published data files it ships, by name
    notes: list[str]  # where the model departs from the original, and what isn't checked


@dataclass
class LibraryLoad:
    """A library model loaded as a project: what was built, and how it compares with the original."""

    id: str
    title: str
    root: str
    analyses: list[str]  # run ids, in the spec's order
    passed: bool  # every check reproduces its expected value
    outcomes: list[CheckOutcome] = field(default_factory=list)


def _entry(rep: Replication) -> LibraryEntry:
    from latris.operations.build import load_spec

    spec = load_spec(reps.spec_path(rep.id).read_text(encoding="utf-8"))
    by = [c.checked for c in rep.checks]
    return LibraryEntry(
        id=rep.id,
        title=rep.title,
        model_type=rep.model_type,
        question=rep.question,
        summary=rep.summary,
        citation=rep.source.citation,
        doi=rep.source.doi,
        url=rep.source.url,
        checks=len(rep.checks),
        checked={who: by.count(who) for who in ("person", "ai", "no") if who in by},
        analyses=len(spec.analyses),
        datasets=[p.name for p in reps.data_files(rep.id)],
        notes=list(rep.notes),
    )


def list_library() -> list[LibraryEntry]:
    """Every model in the library, in id order."""
    return [_entry(rep) for rep in reps.list_replications()]


def get_entry(model_id: str) -> LibraryEntry:
    """One model's catalogue entry; ``NotFoundError`` if the library has no such model."""
    return _entry(reps.get_replication(model_id))


def get_checks(model_id: str) -> list[ReplicationCheck]:
    """The results the model must reproduce: each one's claim, expected value, basis and who checked it."""
    return list(reps.get_replication(model_id).checks)


def new_project(model_id: str, root: Path, *, name: str = "") -> LibraryLoad:
    """Create a project at ``root`` (a new or empty folder) holding library model ``model_id``."""
    from latris.operations.init import init_project

    rep = reps.get_replication(model_id)
    init_project(root, statement=rep.question, name=name or rep.title)
    return _load(rep, root)


def load_into_project(model_id: str, *, root: Path | None = None) -> LibraryLoad:
    """Load library model ``model_id`` into the project at ``root``, which must hold no model yet.

    The project's question becomes the model's and its model type is selected, then the model is built and
    its analyses run. Refused (ValueError) once the project has factors: the library starts a project, it
    doesn't merge into one.
    """
    from latris.operations.project import set_question

    rep = reps.get_replication(model_id)
    paths = require_project(root)
    if load_model(Substrate, paths.conceptual_yaml).entities:
        raise ValueError(
            "this project already has a model: a library model starts a new project "
            f"(`latris init <folder> --from {rep.id}`)"
        )
    set_question(paths.root, rep.question)
    return _load(rep, paths.root)


def _load(rep: Replication, root: Path) -> LibraryLoad:
    from latris import __version__

    runs = reps.apply_replication(rep.id, root, verified_by="ai")
    paths = require_project(root)
    dump_model(LibraryOrigin(id=rep.id, title=rep.title, latris_version=__version__), paths.library_origin_yaml)
    auto_commit(
        paths.root,
        subject=f"Loaded library model {rep.id}",
        body=f"{rep.title}\nSource: {rep.source.citation}\nBuilt by latris {__version__}",
        provenance="human-authored",
        paths=[paths.library_origin_yaml],
    )
    outcomes = reps.measure_checks(rep.id, root, runs)
    return LibraryLoad(
        id=rep.id,
        title=rep.title,
        root=paths.root.as_posix(),
        analyses=runs,
        passed=all(o.passed for o in outcomes),
        outcomes=outcomes,
    )


def origin(root: Path | None = None) -> LibraryOrigin | None:
    """The library model the project started from, or None if it didn't start from one."""
    path = require_project(root).library_origin_yaml
    return load_model(LibraryOrigin, path) if path.is_file() else None
