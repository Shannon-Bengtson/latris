"""What a build spec carries besides the model's content, so an import changes nothing (#147): the origin
of a role, a gate, a setting, a description or a polarity when it isn't the spec's own; how an entry was
closed; and the sign-offs.

A role or a setting is a record in a file under ``views/`` or ``substrate/attributes/`` with an ``origin``
of its own. The spec names each one whose origin differs from the spec's by where it is kept, what it is
about and which claim it is; the build writes the model as usual and then says the same of the same
records. Closures and sign-offs are a person's acts: a person's build and an import keep them, an AI
agent's own build doesn't (``build._made_in``)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import dump_raw, load_raw
from latris.schema import HumanActor, Signoff
from latris.schema.build_spec import SpecClosed, SpecOrigin, SpecSignoff

Namer = Callable[[str | None], str | None]
_FOLDERS = ("views", "substrate/attributes")


def _files(paths: ProjectPaths) -> list[Path]:
    return sorted(f for folder in _FOLDERS if (paths.root / folder).exists()
                  for f in (paths.root / folder).rglob("*.yaml") if f.is_file())


def _records(node: Any) -> Iterator[dict]:
    """Every record that states an origin, in the file's order."""
    if isinstance(node, dict):
        if "origin" in node:
            yield node
        for value in node.values():
            yield from _records(value)
    elif isinstance(node, list):
        for value in node:
            yield from _records(value)


def _keyed(data: Any, name: Namer) -> Iterator[tuple[tuple[str | None, str | None, int], dict]]:
    seen: Counter = Counter()
    for record in _records(data):
        about = (name(record.get("target_id")), record.get("attribute"))
        yield (*about, seen[about]), record
        seen[about] += 1


def stated_origins(paths: ProjectPaths, name: Namer, spec_origin: str | None) -> list[SpecOrigin]:
    """The records whose origin isn't the spec's own."""
    out: list[SpecOrigin] = []
    for file in _files(paths):
        where = file.relative_to(paths.root).as_posix()
        for (target, attribute, nth), record in _keyed(load_raw(file), name):
            if record["origin"] != spec_origin:
                out.append(SpecOrigin(where=where, target=target, attribute=attribute, nth=nth,
                                      origin=record["origin"]))
    return out


def restate_origins(paths: ProjectPaths, origins: list[SpecOrigin], name: Namer) -> int:
    """Give the records a spec names the origin it states for each. Returns how many changed."""
    changed = 0
    wanted: dict[str, dict[tuple[str | None, str | None, int], str]] = {}
    for o in origins:
        wanted.setdefault(o.where, {})[(o.target, o.attribute, o.nth)] = o.origin
    for where, by_key in wanted.items():
        file = paths.root / where
        if not where.startswith(_FOLDERS) or ".." in where or not file.is_file():
            continue
        data, here = load_raw(file), 0
        for key, record in _keyed(data, name):
            if key in by_key and record["origin"] != by_key[key]:
                record["origin"] = by_key[key]
                here += 1
        if here:
            dump_raw(data, file)
            changed += here
    return changed


def spec_closed(entry: Any) -> SpecClosed | None:
    c = entry.closed
    return None if c is None else SpecClosed(outcome=c.outcome, rationale=c.rationale, by=c.author.name, at=c.at)


def spec_signoffs(paths: ProjectPaths, name: Namer) -> list[SpecSignoff]:
    """The sign-offs, each with whether the thing it covers is still as it was when signed."""
    from latris.operations.maturity import signoff_fingerprint
    from latris.operations.provenance import load_entries

    out: list[SpecSignoff] = []
    for s in load_entries(paths, Signoff).entries if paths.signoffs_yaml.exists() else ():
        target = name(s.target_id)
        if s.target_id is not None and target is None:
            continue  # about something a spec has no name for (a source, a dataset)
        stands = s.closed is None and bool(s.fingerprint) and s.fingerprint == signoff_fingerprint(s.target_id, paths)
        out.append(SpecSignoff(target=target, scope=s.statement, role=s.role, notes=s.rationale, by=s.author.name,
                               at=s.signed_at, stands=stands, tests=s.tests, closed=spec_closed(s)))
    return out


def keep_signoffs(paths: ProjectPaths, signoffs: list[SpecSignoff], target_id: Callable[[str | None], str | None]
                  ) -> int:
    """Record the sign-offs a spec carries, as given by the person and on the date it says. One that
    stood covers the thing as built here; one that didn't is on record and doesn't stand."""
    from latris.operations._actor import author
    from latris.operations.provenance import append, carried_closure, new_signoff
    from latris.operations.targets import resolve_id

    kept = 0
    for s in signoffs:
        tid = target_id(s.target)
        if s.target is not None and tid is None:
            continue
        tid = resolve_id(tid, paths)
        entry = new_signoff(
            paths, target_id=tid, role=s.role, statement=s.scope, rationale=s.notes,
            author=HumanActor(name=s.by) if s.by else author(paths.root), fingerprint=None if s.stands else "",
            tests=s.tests or "",
        )
        entry.tests = s.tests
        entry.agent = None
        if s.at is not None:
            entry.signed_at = s.at
        if s.closed is not None:
            entry.closed = carried_closure(paths, Signoff, s.closed)
        append(paths, entry)
        kept += 1
    return kept
