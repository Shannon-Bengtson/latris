"""Imports: the record of a model brought in, and what has changed in its source since.

``record_import`` is called by the build when it is an import (``build_from_spec(checks_from=…)``): a
library load, a share link, a spec from another project. ``source_changes`` compares a library model as it
was loaded with the one installed now; ``ask_about_changes`` raises one open question per thing that
differs, as Latris's own (origin ``computed``). Nothing in the project is changed: the person takes the
correction or keeps theirs, and closes the question with which.

Design: docs/engineering/PROVENANCE.md → "Taken from somewhere else".
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from latris.operations import provenance as _entries
from latris.operations._actor import author
from latris.operations.commit import auto_commit
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, load_model_or_default
from latris.schema.build_spec import BuildSpec
from latris.schema.ids import new_id
from latris.schema.imports import ImportKind, ImportLog, ImportRecord
from latris.schema.provenance import Question

# What names an item within a list in a spec, first match wins.
_NAMES = ("label", "key", "name", "node", "link", "option", "state", "hypothesis", "item")
_ALSO = ("criterion", "given", "to_state", "strategy", "row")  # what tells two items of one name apart
# What a spec says about where a thing came from, not about the thing: a source that restates these
# hasn't changed the model.
_NOT_THE_THING = {"origin", "checked", "by", "verified"}


def _fingerprint(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


def _strip(data: Any) -> Any:
    if isinstance(data, dict):
        return {k: _strip(v) for k, v in data.items() if k not in _NOT_THE_THING}
    if isinstance(data, list):
        return [_strip(v) for v in data]
    return data


def _name(item: dict[str, Any], index: int) -> str:
    if "from" in item and "to" in item:
        base = f"{item['from']} -> {item['to']}"
    else:
        base = next((str(item[k]) for k in _NAMES if item.get(k) not in (None, "")), f"#{index + 1}")
    more = [str(item[k]) for k in _ALSO if item.get(k) not in (None, "")]
    return " / ".join([base, *more])


def spec_items(spec: BuildSpec) -> dict[str, str]:
    """Each thing a spec states, named so a reader can follow it, with a fingerprint of what it says."""
    data = _strip(spec.model_dump(mode="json", by_alias=True, exclude_none=True, exclude_defaults=True))
    out: dict[str, str] = {}

    def add(prefix: str, items: list[Any]) -> None:
        for index, item in enumerate(items):
            name = _name(item, index) if isinstance(item, dict) else str(item)
            address, n = f"{prefix}: {name}", 2
            while address in out:  # two items of one name (a table per row): tell them apart
                address, n = f"{prefix}: {name} ({n})", n + 1
            out[address] = _fingerprint(item)

    singular = {"factors": "factor", "links": "link", "sources": "source"}
    for field, value in data.items():
        if isinstance(value, list) and field not in ("analyses", "carried_results"):
            add(singular.get(field, field), value)
        elif isinstance(value, dict):
            for part, inner in value.items():
                if isinstance(inner, list):
                    add(f"{field}.{part}", inner)
                else:
                    out[f"{field}.{part}"] = _fingerprint(inner)
    return out


def load_imports(paths: ProjectPaths) -> list[ImportRecord]:
    return load_model_or_default(ImportLog, paths.imports_yaml).entries


def record_import(
    paths: ProjectPaths, *, kind: ImportKind, name: str, spec: BuildSpec, things: list[str],
    library_id: str | None = None, format: str | None = None,  # noqa: A002
) -> ImportRecord:
    """Write the record of an import; the caller's commit (the build's) takes the file with it."""
    from latris import __version__

    record = ImportRecord(
        id=new_id("import"), kind=kind, name=name, library_id=library_id, format=format,
        latris_version=__version__,
        author=author(paths.root), things=things, items=spec_items(spec),
    )
    log = load_model_or_default(ImportLog, paths.imports_yaml)
    log.entries.append(record)
    dump_model(log, paths.imports_yaml)
    auto_commit(paths.root, subject=f"Brought in: {name}", body=f"id: {record.id}", paths=[paths.imports_yaml])
    return record


@dataclass(frozen=True)
class SourceChange:
    """One thing the source says differently now than when it was brought in."""

    import_id: str
    source: str  # the model it was taken from: "Asia (library)"
    item: str  # "factor: Smoking", "sd.constants: Contact rate"
    what: Literal["changed", "added", "removed"]

    @property
    def statement(self) -> str:
        said = {"changed": "says something different about", "added": "now also has",
                "removed": "no longer has"}[self.what]
        return (f"{self.source} {said} “{self.item}” since this model was started from it. "
                "Take the change, or keep what is here?")


def source_changes(*, root: Path | None = None) -> list[SourceChange]:
    """What the library models this project was started from say differently now. Only a library import
    can be compared: its source is installed with Latris. A model no longer in the library is skipped."""
    from latris.operations import replications as reps
    from latris.operations.build import load_spec
    from latris.operations.errors import NotFoundError

    out: list[SourceChange] = []
    for record in load_imports(require_project(root)):
        if record.kind != "library" or not record.library_id or not record.items:
            continue
        try:
            reps.get_replication(record.library_id)
        except NotFoundError:
            continue
        now = spec_items(load_spec(reps.spec_path(record.library_id).read_text(encoding="utf-8")))
        for item in sorted(set(record.items) | set(now)):
            what: Literal["changed", "added", "removed"] | None = (
                "added" if item not in record.items else "removed" if item not in now
                else "changed" if record.items[item] != now[item] else None
            )
            if what:
                out.append(SourceChange(import_id=record.id, source=record.name, item=item, what=what))
    return out


def _about(item: str, paths: ProjectPaths) -> str | None:
    """The factor or link an item names, if the project still has it; else the question is about the model."""
    from latris.operations.targets import resolve

    kind, _, name = item.partition(": ")
    if kind not in ("factor", "link"):
        return None
    try:
        return resolve(name, paths).target_id
    except (ValueError, LookupError):
        return None


def ask_about_changes(*, root: Path | None = None) -> tuple[list[Question], str | None]:
    """Raise an open question for each change in the source that has none yet. Returns the questions
    raised and the commit (None when there was nothing new to ask)."""
    paths = require_project(root)
    log = _entries.load_entries(paths, Question)
    asked = {q.statement for q in log.entries}
    raised: list[Question] = []
    for change in source_changes(root=paths.root):
        if change.statement in asked:
            continue
        question = _entries.new_entry(
            Question, paths, statement=change.statement, target_id=_about(change.item, paths),
            origin="computed", source_id=None, agent=None,  # latris raised it; nobody wrote it
        )
        log.entries.append(question)
        raised.append(question)
    if not raised:
        return [], None
    file = _entries.save_entries(paths, Question, log)
    sha = auto_commit(paths.root, subject=f"Asked about {len(raised)} change(s) in the library model",
                      body="\n".join(q.id for q in raised), paths=[file])
    return raised, sha
