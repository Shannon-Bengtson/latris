"""The model library: the textbook models that ship with Latris, as starting points for a project.

Each entry is a replication (``operations/replications``): a model from the literature with its source and
the results it must reproduce. This module is the way in for people — the catalogue, and loading one as a
project of your own, analyses run, with each check's expected value next to what Latris computed. The
catalogue is read from ``latris/replications/`` each time, so a replication added there is in the library.

Before anything is written, a load checks that the optional extras the model's analyses need are installed
and fetches the data it doesn't ship; if building still fails, what the load wrote is taken back (a new
project's folder is removed, an existing project is reset to where it was), so it can be tried again.

A loaded project is the person's from then on. The load is recorded once, as an import
(``provenance/imports.yaml``, ``operations/imports``): which model, the Latris that built it, who loaded it
and what came with it. Each thing arrives as the model's own files say it stands: a check a file states is
kept as made there, and what no file says a person wrote or checked arrives as proposed by an AI and
unchecked (the checks of expected values say who compared each with the original).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, TypeVar

from pydantic import ConfigDict, with_config

from latris.operations import replications as reps
from latris.operations.commit import auto_commit
from latris.operations.replications import CheckOutcome
from latris.repo import git
from latris.repo.project import require_project
from latris.repo.yaml_io import load_model
from latris.schema import Substrate
from latris.schema.build_spec import BuildSpec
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
    # The optional extras loading it needs ("data", "quant"; see `latris doctor`), and the datasets it
    # downloads the first time (they aren't shipped with Latris), by file name.
    requires: list[str]
    downloads: list[str]


@with_config(ConfigDict(json_schema_serialization_defaults_required=True))  # every field is sent
@dataclass
class LibraryLoad:
    """A library model loaded as a project: what was built, and how it compares with the original."""

    id: str
    title: str
    root: str
    analyses: list[str]  # run ids, in the spec's order
    passed: bool  # every check reproduces its expected value
    outcomes: list[CheckOutcome] = field(default_factory=list)


Extra = Literal["data", "quant"]

# The optional extras each kind of analysis in the library needs: "data" is scipy and pandas, "quant" is
# pgmpy (which brings statsmodels). A kind the library uses must be listed, even with none, so a new one is
# a decision (tests/operations/test_library.py). An SD simulation needs scipy only for a method other than
# Euler (rk4 is the default).
ANALYSIS_EXTRAS: dict[str, tuple[Extra, ...]] = {
    "ach_analyse": (),
    "argument_analyse": (),
    "bn_query": ("data", "quant"),
    "bowtie_analyse": (),
    "dag_estimate": ("data", "quant"),
    "dt_analyse": (),
    "eq_evaluate": (),
    "et_analyse": (),
    "fcm_infer": (),
    "ft_analyse": (),
    "loops": (),
    "markov_analyse": (),
    "markov_fit_survival": ("data",),
    "mcda_analyse": (),
    "monte_carlo": (),
    "sd_calibrate": ("data",),
    "sd_gsa": ("data",),
    "simulate": ("data",),
    "toc_impact": ("data", "quant"),
    "toc_trace": (),
}


class MissingExtrasError(ValueError):
    """A library model's analyses need an optional extra that isn't installed."""


def _spec(rep: Replication) -> BuildSpec:
    from latris.operations.build import load_spec

    return load_spec((reps.REPLICATIONS_DIR / rep.id / "spec.json").read_text(encoding="utf-8"))


def _requires(rep: Replication, spec: BuildSpec) -> list[str]:
    needed: set[str] = set()
    if reps.dataset_names(rep):
        needed.add("data")  # registering a dataset reads it with pandas
    if spec.bn and spec.bn.learn:
        needed |= {"data", "quant"}
    sd_method = (spec.sd.settings.get("integration_method") if spec.sd else None) or "rk4"  # rk4: the default
    for a in spec.analyses:
        if a.kind == "simulate" and (a.settings.get("method") or sd_method) == "euler":
            continue
        needed.update(ANALYSIS_EXTRAS.get(a.kind, ()))
    return sorted(needed)


def _entry(rep: Replication) -> LibraryEntry:
    spec = _spec(rep)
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
        datasets=reps.dataset_names(rep),
        notes=list(rep.notes),
        requires=_requires(rep, spec),
        downloads=[f"{e.name}.csv" for e in rep.external_data],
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
    """Create a project at ``root`` (a new or empty folder) holding library model ``model_id``.

    If the load fails, the folder is left as it was found: removed if this made it, emptied if it was empty.
    """
    from latris.operations.init import init_project

    rep = reps.get_replication(model_id)
    _preflight(rep)
    made = not root.exists()
    init_project(root, statement=rep.question, name=name or rep.title)
    return _undo_on_failure(lambda: _load(rep, root), lambda: _remove(root, made))


def load_into_project(model_id: str, *, root: Path | None = None) -> LibraryLoad:
    """Load library model ``model_id`` into the project at ``root``, which must hold no model yet.

    The project's question becomes the model's and its model type is selected, then the model is built and
    its analyses run. Refused (ValueError) once the project has factors: the library starts a project, it
    doesn't merge into one. Refused too while the project has uncommitted changes, since a failed load puts
    the project back to its last commit.
    """
    from latris.operations.project import set_question

    rep = reps.get_replication(model_id)
    paths = require_project(root)
    if load_model(Substrate, paths.conceptual_yaml).entities:
        raise ValueError(
            "this project already has a model: a library model starts a new project "
            f"(`latris init <folder> --from {rep.id}`)"
        )
    if git.has_uncommitted_changes(paths.root):
        raise ValueError("this project has uncommitted changes: commit or discard them before loading a "
                         "library model")
    _preflight(rep)
    head = git.head_sha(paths.root)

    def load() -> LibraryLoad:
        set_question(paths.root, rep.question)
        return _load(rep, paths.root)

    return _undo_on_failure(load, lambda: git.restore_to(paths.root, head))


def _preflight(rep: Replication) -> None:
    """Refuse before anything is written: a missing extra, or data that can't be downloaded
    (``ExternalDataError``)."""
    from latris.operations.capabilities import installed_extras

    installed = installed_extras()
    missing = [e for e in _requires(rep, _spec(rep)) if not installed.get(e, False)]
    if missing:
        raise MissingExtrasError(
            f"library model {rep.id!r} needs the {' and '.join(missing)} extra{'s' if len(missing) > 1 else ''}"
            f", which isn't installed: pip install \"latris[{','.join(missing)}]\""
        )
    reps.fetch_external(rep.id)


T = TypeVar("T")


def _undo_on_failure(work: Callable[[], T], undo: Callable[[], None]) -> T:
    try:
        return work()
    except BaseException:
        undo()
        raise


def _remove(root: Path, made: bool) -> None:
    """Take back a new project at ``root``: the folder if this load made it, else what's in it."""
    if made:
        git.remove_tree(root)  # not shutil.rmtree: on Windows it leaves git's read-only object files
        return
    for child in root.iterdir():
        if child.is_dir() and not child.is_symlink():
            git.remove_tree(child)
        else:
            child.unlink(missing_ok=True)


def _load(rep: Replication, root: Path) -> LibraryLoad:
    from latris import __version__

    runs = reps.apply_replication(rep.id, root, verified_by="ai", as_import=True)
    paths = require_project(root)
    auto_commit(
        paths.root,
        subject=f"Loaded library model {rep.id}",
        body=f"{rep.title}\nSource: {rep.source.citation}\nBuilt by latris {__version__}",
        provenance="human-authored",
        paths=[paths.imports_yaml],
        allow_empty=True,
    )
    outcomes = reps.measure_checks(rep.id, root, runs)
    _keep_checks(rep, paths.root, runs)
    return LibraryLoad(
        id=rep.id,
        title=rep.title,
        root=paths.root.as_posix(),
        analyses=runs,
        passed=all(o.passed for o in outcomes),
        outcomes=outcomes,
    )


def _keep_checks(rep: Replication, root: Path, runs: list[str]) -> None:
    """The model's checks become the project's first comparison tests, so it keeps being held to its source
    as it is changed (``operations/test_kinds/library``)."""
    from latris.operations import model_tests
    from latris.operations.analysis_results import analysis_identity, get_result
    from latris.schema.model_tests import LibraryCheck

    checks = []
    for check in rep.checks:
        index = getattr(check.measure, "analysis", None)
        kind, key = analysis_identity(get_result(runs[index], root=root)[0]) if index is not None else (None, None)
        checks.append((LibraryCheck(library_id=rep.id, check_id=check.id, result_kind=kind, analysis_key=key),
                       check.claim, check.where or f"The library model's source gives this ({check.basis})."))
    model_tests.add_library_checks(rep.model_type, checks, root=root)


def origin(root: Path | None = None) -> LibraryOrigin | None:
    """The library model the project started from, or None if it didn't start from one: read from the
    record of the import."""
    from latris.operations.imports import load_imports

    paths = require_project(root)
    for record in load_imports(paths):
        if record.kind == "library" and record.library_id:
            title = record.name.removesuffix(" (library)")
            return LibraryOrigin(id=record.library_id, title=title, latris_version=record.latris_version)
    return None
