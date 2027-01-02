"""Reading provenance: one thing's block, and the register of every entry.

Wherever a thing is shown its provenance is shown the same way: how it came to be, what produced it,
whether a person has checked it, the reason for it, then what has been said about it, kind by kind.
``block`` builds that for anything the resolver finds, ``register`` lists every entry with the name of
what it is about, and ``block_lines`` / ``entry_lines`` are the one text form of each. The command line
(``latris provenance``, every kind's ``list`` and ``show``), the API (``GET /api/provenance``) and the
report read these, so none of them words it their own way. Nothing here writes.

What is empty is left out, and nothing is said about what is missing (PROVENANCE.md → "Never
prompting"). Design: docs/engineering/PROVENANCE.md → "What a person sees".
"""

from __future__ import annotations

from datetime import datetime
from functools import cached_property
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from latris.operations import provenance as _entries
from latris.operations import step_review
from latris.operations.maturity import Ladder, thing_at, value_standing
from latris.operations.origins import resolve_origin_record
from latris.operations.targets import Address, name_of, names, resolve
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import load_model_or_default
from latris.schema import ENTRY_KINDS, Contribution, Entry, Evidence, Signoff
from latris.schema.ids import id_timestamp
from latris.schema.origins import ORIGIN_WORDS, OriginRecord
from latris.schema.provenance import entry_kind
from latris.schema.recipes import Step
from latris.schema.references import ReferenceLibrary, source_name

_VERDICT_WORDS = {
    "unverified": "not checked against the source",
    "supports": "supports",
    "contradicts": "contradicts",
    "orthogonal": "off-topic",
    "insufficient_extract": "the extract is too thin to say",
}


class EntryView(BaseModel):
    """One entry as a reader is shown it. ``entry`` is the stored entry; the rest is worked out."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    id: str
    kind: str  # "assumption"
    about: str  # the name of what it is about: a factor's label, a link as "A → B", "the model"
    target_id: str | None = None
    attribute: str | None = None
    statement: str  # what it says, in one line: for a citation, its source and what was found
    # What a reader needs to know about what it was written about: an entry about a result that has
    # been run again says so, and whether the numbers have changed since.
    note: str = ""
    rationale: str = ""
    by: str  # "R. Haddad", "proposed by an agent, for R. Haddad", "raised by Latris"
    at: datetime
    checked: str = ""  # "checked by R. Haddad on 2026-12-04", or nothing
    stands: bool = True
    closed: str = ""  # "answered by R. Haddad on 2026-12-04: …", or nothing
    produced_by: OriginRecord | None = None
    entry: dict[str, Any]


class Block(BaseModel):
    """Everything recorded about one thing: its own provenance, then the entries about it by kind."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    target_id: str | None = None
    kind: str  # the kind of thing: "factor", "link", "project"
    name: str
    attribute: str | None = None  # set when the block is narrowed to one claim about the thing
    # The thing's own origin, check and rung; of the value alone where ``attribute`` names a value the
    # thing holds (``sd:constant``). None for the model as a whole.
    origin: str | None = None
    origin_words: str = ""
    checked: str = ""
    rung: str | None = None  # proposed, checked or signed-off; None where the ladder doesn't apply
    rationale: str = ""
    produced_by: OriginRecord | None = None
    entries: dict[str, list[EntryView]] = Field(default_factory=dict)  # by kind, the empty kinds left out


def _day(at: datetime) -> str:
    return at.date().isoformat()


def check_words(checked: Any) -> str:
    """A check for a reader: who and when. Nothing when there is none."""
    if not checked:
        return ""
    where = f", in {checked.given_in}" if getattr(checked, "given_in", None) else ""
    return f"checked by {checked.author.name} on {_day(checked.at)}{where}"


def byline(entry: Entry) -> str:
    """Who an entry is by, as a reader should hear it: the person, the AI that proposed it for them, or
    Latris when it raised the entry itself."""
    if entry.origin == "ai-proposed":
        return f"proposed by {entry.agent or 'an AI'}, for {entry.author.name}"
    if entry.origin == "computed":
        return "raised by Latris"
    return entry.author.name


def _said(entry: Entry, project: _Project, thing: Any | None) -> str:
    """What the entry says in one line."""
    ladder = project.ladder
    if isinstance(entry, Evidence):
        found = [_VERDICT_WORDS[entry.support_verdict]]
        if entry.dataset_id is not None:
            found[0] = found[0].replace("the source", "the data")
        if entry.stance == "against" and entry.support_verdict != "contradicts":
            found.insert(0, "cited against")
        if entry.quote_verified is not None:
            found.append("quote found" if entry.quote_verified else "quote not found")
        if entry.dataset_id is not None:
            source = _measured(entry, name_of(entry.dataset_id, project.paths, known=project.known))
        else:
            source = project.sources.get(entry.bibkey, entry.bibkey)
        return f"{source} ({'; '.join(found)})" + (f": {entry.statement}" if entry.statement else "")
    if isinstance(entry, Signoff):
        lapsed = "" if entry.closed or ladder.stands(entry, thing) else ", given for an earlier state"
        tests = f"; tests then: {entry.tests}" if entry.tests else ""
        return f"{entry.author.name}, {entry.role}, {_day(entry.signed_at)}{lapsed}{tests}"
    if isinstance(entry, Contribution):
        from latris.operations.sessions import answer_words

        said = answer_words(entry.answer, lambda i: name_of(i, project.paths, known=project.known))
        asked = f"{entry.question} " if entry.question else ("On the structure: " if entry.structure else "")
        return f"{asked}{said}" + (f" (“{entry.statement}”)" if entry.statement else "")
    return entry.statement


def _measured(entry: Evidence, dataset: str) -> str:
    """Evidence from a dataset, named: the dataset, the columns it rests on, and what was measured."""
    said = f"data: {dataset}"
    if entry.column_names:
        said += f", {' and '.join(entry.column_names)}"
    measured = " ".join(t for t in (entry.statistic, entry.value) if t)
    return f"{said}, {measured}" if measured else said


def _closed_words(entry: Entry) -> str:
    c = entry.closed
    if c is None:
        return ""
    return f"{c.outcome} by {c.author.name} on {_day(c.at)}" + (f": {c.rationale}" if c.rationale else "")


def _view(entry: Entry, project: _Project, thing: Any | None) -> EntryView:
    paths, known = project.paths, project.known
    return EntryView(
        id=entry.id,
        kind=entry_kind(type(entry)).name,
        about=name_of(entry.target_id, paths, known=known),
        target_id=entry.target_id,
        attribute=entry.attribute,
        statement=_said(entry, project, thing),
        note=project.run_note(entry.target_id),
        rationale="" if isinstance(entry, Evidence) else entry.rationale,
        by=byline(entry),
        at=id_timestamp(entry.id),
        checked=check_words(entry.checked),
        stands=entry.stands,
        closed=_closed_words(entry),
        produced_by=resolve_origin_record(entry.source_id, root=paths.root),
        entry=entry.model_dump(mode="json"),
    )


class _Project:
    """A project read once, to build many views: the names of its things, its ladder, its entries."""

    def __init__(self, paths: ProjectPaths) -> None:
        self.paths = paths
        self.known = names(paths)
        self.ladder = Ladder(paths)
        self._things: dict[str | None, Any] = {None: None}
        self._about: dict[str | None, list[Entry]] | None = None

    @cached_property
    def sources(self) -> dict[str, str]:
        """Each source's key → its name for a reader."""
        library = load_model_or_default(ReferenceLibrary, self.paths.references_yaml)
        return {r.bibkey: source_name(r) for r in library.entries}

    def thing(self, target_id: str | None) -> Any | None:
        """The stored thing with this ID; None for the model, or for a thing since removed."""
        if target_id not in self._things:
            there = target_id in self.known
            self._things[target_id] = thing_at(resolve(target_id, self.paths), self.paths) if there else None
        return self._things[target_id]

    def about(self, target_id: str | None) -> list[Entry]:
        """Every entry about this thing, in the order of the kinds."""
        if self._about is None:
            self._about = {}
            for k in ENTRY_KINDS:
                for e in _entries.shown(self.paths, list(_entries.load_entries(self.paths, k.model).entries)):
                    self._about.setdefault(e.target_id, []).append(e)
        return self._about.get(target_id, [])

    def view(self, entry: Entry) -> EntryView:
        return _view(entry, self, self.thing(entry.target_id))

    # A result is run again and again. An entry names the run it was written about, and is shown with
    # the newest run of the same analysis (PROVENANCE.md → "Results").

    @cached_property
    def _runs(self) -> dict[str, Any]:
        from latris.repo.yaml_io import iter_jsonl
        from latris.schema.analysis import AnalysisRun

        path = self.paths.analysis_runs_jsonl
        return {r.id: r for r in iter_jsonl(AnalysisRun, path)} if path.exists() else {}

    def _same_analysis(self, run_id: str | None) -> list[Any]:
        """The runs of the analysis ``run_id`` is a run of, oldest first; nothing for anything else."""
        run = self._runs.get(run_id) if run_id is not None and run_id.startswith("analysis-run_") else None
        if run is None:
            return []
        if not (run.result_kind and run.analysis_key):
            return [run]
        from latris.operations.analysis_results import analysis_identity

        same = analysis_identity(run)  # as reports tell one analysis from another
        return [r for r in self._runs.values() if analysis_identity(r) == same]

    @cached_property
    def _numbers(self) -> dict[str, Any]:
        return {}

    def _numbers_of(self, run: Any) -> Any:
        if run.id not in self._numbers:
            from latris.operations.analysis_results import load_payload

            self._numbers[run.id] = load_payload(run, root=self.paths.root)
        return self._numbers[run.id]

    def run_note(self, target_id: str | None) -> str:
        """What to say of an entry about ``target_id`` when that is a result since run again."""
        runs = self._same_analysis(target_id)
        if target_id is None or not runs or runs[-1].id == target_id:
            return ""
        was, now = self._numbers_of(self._runs[target_id]), self._numbers_of(runs[-1])
        changed = was is not None and now is not None and was != now
        return "about an earlier run" + ("; the numbers have changed since" if changed else "")

    def block(self, target_id: str | None, kind: str, attribute: str | None = None, thing: Any | None = None) -> Block:
        thing = thing if thing is not None else self.thing(target_id)
        out = Block(
            target_id=target_id, kind=kind, name=name_of(target_id, self.paths, known=self.known), attribute=attribute
        )
        value = value_standing(Address(kind, target_id, attribute), self.paths) if attribute else None
        if value is not None:  # one value the thing holds: its own origin and check, not the thing's
            out.origin = value.origin
            out.origin_words = ORIGIN_WORDS[value.origin]
            out.checked = check_words(value.checked)
            out.rung = value.rung
            out.rationale = value.rationale
            out.produced_by = resolve_origin_record(value.source_id, root=self.paths.root)
        elif thing is not None:
            out.origin = thing.origin
            out.origin_words = ORIGIN_WORDS[thing.origin]
            out.checked = check_words(thing.checked)
            if isinstance(thing, Step):  # how it was reviewed, and whether the review still covers it
                out.checked = step_review.words(self.paths, thing, out.checked)
            out.rung = self.ladder.rung(thing)
            out.rationale = thing.rationale
            out.produced_by = resolve_origin_record(thing.source_id, root=self.paths.root)
        elif target_id is None:
            out.rung = self.ladder.project_rung()
        runs = self._same_analysis(target_id)
        earlier = [r.id for r in runs[:-1]] if runs and runs[-1].id == target_id else []
        for entry in [e for run_id in earlier for e in self.about(run_id)] + self.about(target_id):
            if attribute is None or entry.attribute == attribute:
                out.entries.setdefault(entry_kind(type(entry)).name, []).append(self.view(entry))
        return out


def view(entry: Entry, *, root: Path | None = None) -> EntryView:
    """One entry as a reader is shown it."""
    return _Project(require_project(root)).view(entry)


def views(entries: list[Entry], *, root: Path | None = None) -> list[EntryView]:
    """``view`` for each of ``entries``, reading the project once."""
    project = _Project(require_project(root))
    return [project.view(e) for e in entries]


def register(
    kind: str | None = None, *, standing_only: bool = False, root: Path | None = None
) -> list[EntryView]:
    """Every entry in the project (of one kind, when named), each with the name of what it is about."""
    paths = require_project(root)
    return views(_entries.list_entries(kind, standing_only=standing_only, root=paths.root), root=paths.root)


def block(target: str | None = None, *, attribute: str | None = None, root: Path | None = None) -> Block:
    """Everything recorded about ``target`` (a label, a link as "From -> To", an ID; nothing for the model
    as a whole), or about one claim about it when ``attribute`` is given."""
    paths = require_project(root)
    address = resolve(target, paths, attribute=attribute)
    return _Project(paths).block(address.target_id, address.kind, address.attribute)


def blocks(things: list[Any], kind: str, *, root: Path | None = None) -> list[Block]:
    """The block of each of ``things`` (factors, or links: ``kind`` says which), reading the project once.
    For a surface that shows many things at once, such as the report."""
    project = _Project(require_project(root))
    return [project.block(t.id, kind, thing=t) for t in things]


# ── The one text form ────────────────────────────────────────────────────

_LABEL = 13  # the width of the widest heading, "Sign-offs" and "Produced by" included


def _row(label: str, text: str) -> str:
    return f"  {label:<{_LABEL}} {text}"


def _produced(record: OriginRecord) -> str:
    who = ", for ".join(w for w in (record.agent, record.author.name if record.author else None) if w)
    parts = [record.words, who, _day(record.at) if record.at else "", record.summary]
    return " · ".join(p for p in parts if p)


def _in_block(v: EntryView, narrowed: bool, tracking: bool = True) -> str:
    """An entry as one line of a block: what it says, then who it is by and what became of it, where
    that isn't simply "a person wrote it and it stands"."""
    claim = f"({v.attribute}) " if v.attribute and not narrowed else ""
    return f"{claim}{_said_and_stands(v, tracking)}"


def _said_and_stands(v: EntryView, tracking: bool = True) -> str:
    """What an entry says and why, then in brackets who it is by and what became of it, where that isn't
    simply "a person wrote it and it stands". Without ``tracking``, only what it says and why."""
    notes = [n for n in (v.by if v.by.startswith(("proposed by", "raised by")) else "", v.checked, v.closed) if n]
    why = f": {v.rationale}" if v.rationale and v.kind in ("assumption", "decision", "exclusion") else ""
    note = f" ({v.note})" if v.note else ""
    return f"{v.statement}{why}{note}" + (f" [{'; '.join(notes)}]" if notes and tracking else "")


def entry_words(v: EntryView, *, tracking: bool = True) -> str:
    """An entry in one line, as a block words it: what it says and why, and (with ``tracking``) who it
    is by and what became of it. For a surface that places a thing's entries itself."""
    return _said_and_stands(v, tracking)


def block_standing(b: Block, *, for_reader: bool = False) -> str:
    """How the thing itself stands, in one phrase: its origin, its check, and that it is signed off.
    For a reader outside the work, who checked it and when is left out, and so is an origin that is
    simply a person's own hand."""
    if for_reader:
        origin = b.origin_words if b.origin != "human-direct" else ""
        return " · ".join(w for w in (origin, "checked" if b.rung == "checked" else "",
                                      "signed off" if b.rung == "signed-off" else "") if w)
    return " · ".join(w for w in (b.origin_words, b.checked, "signed off" if b.rung == "signed-off" else "") if w)


def block_rows(b: Block, *, for_reader: bool = False) -> list[tuple[str, str]]:
    """A block's rows after its heading, in the one order: why, what produced it, then each kind of
    entry (the heading on a kind's first row only). What is empty is left out. A pack for a reader
    outside the work (``for_reader``) leaves out the entries that have been closed, the record of what
    produced the thing, and who recorded or checked what."""
    rows: list[tuple[str, str]] = []
    if b.rationale:
        rows.append(("Why", b.rationale))
    if b.produced_by and not for_reader:
        rows.append(("Produced by", _produced(b.produced_by)))
    for k in ENTRY_KINDS:
        shown = [v for v in b.entries.get(k.name, []) if v.stands or not for_reader]
        rows += [
            (k.heading if i == 0 else "", _in_block(v, b.attribute is not None, tracking=not for_reader))
            for i, v in enumerate(shown)
        ]
    return rows


def block_lines(b: Block) -> list[str]:
    """A block as text: the thing and how it stands, then its rows."""
    name = f"{b.name} ({b.attribute})" if b.attribute else b.name
    standing = block_standing(b)
    return [f"{name}    {standing}" if standing else name, *(_row(label, text) for label, text in block_rows(b))]


def entry_lines(v: EntryView) -> list[str]:
    """One entry in full, as text: what it is and is about, what it says, why, who, and what became of it."""
    kind = next(k for k in ENTRY_KINDS if k.name == v.kind)
    about = f"{v.about} ({v.attribute})" if v.attribute else v.about
    lines = [f"{v.id}    {kind.words} about {about}" + (f" ({v.note})" if v.note else ""), _row("Says", v.statement)]
    if v.rationale:
        lines.append(_row("Why", v.rationale))
    lines.append(_row("By", f"{v.by}, {_day(v.at)}"))
    if v.produced_by:
        lines.append(_row("Produced by", _produced(v.produced_by)))
    if v.checked:
        lines.append(_row("Checked", v.checked.removeprefix("checked ")))
    lines.append(_row("State", v.closed or ("open" if v.kind in ("question", "challenge") else "stands")))
    stored = v.entry
    if v.kind == "evidence":
        lines += [_row("Reasoning", line) for line in (stored.get("rationale") or "").splitlines()]
        if stored.get("quote"):
            lines.append(_row("Quote", stored["quote"]))
    for i, turn in enumerate(stored.get("conversation") or [], 1):
        speaker = turn["speaker"].get("name") or turn["speaker"].get("model_id") or "?"
        lines.append(_row("Turn" if i == 1 else "", f"{i}. {speaker}: {turn['message']}"))
    return lines


def register_lines(views: list[EntryView]) -> list[str]:
    """The register as text: every entry, grouped by kind, each naming what it is about."""
    lines: list[str] = []
    for k in ENTRY_KINDS:
        mine = [v for v in views if v.kind == k.name]
        if not mine:
            continue
        lines += ["", f"{k.heading} ({len(mine)})"] if lines else [f"{k.heading} ({len(mine)})"]
        for v in mine:
            about = f"{v.about} ({v.attribute})" if v.attribute else v.about
            lines.append(f"  {v.id.partition('_')[2][:10]}  {about}: {_said_and_stands(v)}")
    return lines


__all__ = [
    "Block", "EntryView", "block", "block_lines", "block_rows", "block_standing", "blocks", "byline",
    "check_words", "entry_lines", "register", "register_lines", "source_name", "view", "views",
]
