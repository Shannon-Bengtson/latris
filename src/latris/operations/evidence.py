"""Evidence operations: cite a source on a claim, a (target, attribute) pair, and check it.

A citation is an entry (``schema/provenance.Evidence``); ``operations/provenance.py`` constructs and
stores it. A person's check of one (reading the source and recording a verdict) is the check on the
ladder: it writes ``checked``. Evidence from a dataset is the same entry, naming a dataset where a
citation names a source.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from latris.operations import provenance as _entries
from latris.operations._actor import check as _check
from latris.operations.commit import auto_commit
from latris.operations.targets import resolve as _resolve_address
from latris.repo.project import require_project
from latris.repo.yaml_io import load_model
from latris.schema import (
    DatasetLibrary,
    Evidence,
    ReferenceLibrary,
    SupportVerdict,
)
from latris.schema.common import ProvenanceOrigin


def _load_library(paths) -> ReferenceLibrary:
    if not paths.references_yaml.exists():
        return ReferenceLibrary()
    return load_model(ReferenceLibrary, paths.references_yaml)


def add_evidence(
    target: str | None,
    attribute: str,
    bibkey: str,
    *,
    origin: ProvenanceOrigin | None = None,
    notes: str | None = None,
    contradicts: bool = False,
    root: Path | None = None,
) -> tuple[Evidence, str]:
    """Cite ``bibkey`` on a (target, attribute) claim.

    ``contradicts=True`` records a source that argues *against* the claim
    (``stance="against"``): it stays on the same link as the supporting
    sources, so reports can show both sides. Like any citation it is not
    yet checked; ``set_evidence_support_verdict`` records a check.

    ``origin`` says who attached it; left out, it is whoever is writing now (a person, an agent driving
    the CLI, or the AI proposal being applied).
    """
    paths = require_project(root)

    address = _resolve_address(target, paths, attribute=attribute)
    target_id, attribute = address.target_id, address.attribute or attribute

    library = _load_library(paths)
    matching_ref = next((r for r in library.entries if r.bibkey == bibkey), None)
    if matching_ref is None:
        raise ValueError(
            f"unknown reference {bibkey!r}. Add it first with `latris ref add {bibkey} --title ...`"
        )

    store = _entries.load_entries(paths, Evidence)

    dup = next(
        (e for e in store.entries if e.target_id == target_id and e.attribute == attribute and e.bibkey == bibkey),
        None,
    )
    if dup is not None:
        label = f"{target_id} / {attribute}" if target_id else f"model / {attribute}"
        raise ValueError(f"evidence {bibkey!r} is already attached to {label}")

    # Phase 2: promote `source_access` to `"abstract"` when the
    # Reference has an abstract or an abstract/full-text snapshot.
    # Landing-page-text snapshots stay at `"title_only"`. Phase 4
    # promotes further to full_text_chunk via apply()-time quote
    # validation.
    from latris.operations.references import compute_source_access

    source_access = compute_source_access(matching_ref)

    link = _entries.new_entry(
        Evidence,
        paths,
        target_id=target_id,
        attribute=attribute,
        bibkey=bibkey,
        statement=(notes or "").strip(),
        **({"origin": origin} if origin else {}),
        source_access=source_access,
        stance="against" if contradicts else "for",
    )
    store.entries.append(link)
    _entries.save_entries(paths, Evidence, store)

    target_label = f"{target_id[:15]}…" if target_id else "model"
    sha = auto_commit(
        paths.root,
        subject=f'Attached {"contradicting " if contradicts else ""}evidence "{bibkey}" to {target_label}/{attribute}',
        body=f"target: {target_id or 'model'}\nattribute: {attribute}\norigin: {link.origin}",
        paths=[paths.evidence_yaml],
    )
    return link, sha


def _resolve_link(
    store,  # noqa: ANN001 — the evidence log
    target: str | None,
    attribute: str,
    bibkey: str,
    paths,
) -> Evidence:
    target_id = _resolve_address(target, paths).target_id
    match = next(
        (
            e
            for e in store.entries
            if e.target_id == target_id and e.attribute == attribute and e.bibkey == bibkey
        ),
        None,
    )
    if match is None:
        label = f"{target_id} / {attribute}" if target_id else f"model / {attribute}"
        raise ValueError(f"no evidence link {bibkey!r} on {label}")
    return match


def remove_evidence(
    target: str | None,
    attribute: str | None = None,
    bibkey: str | None = None,
    *,
    rationale: str | None = None,
    root: Path | None = None,
) -> tuple[Evidence, str]:
    """Detach a citation: by (target, attribute, bibkey), or by its ID given alone as ``target``.

    The rationale is written into the commit body when present —
    that's the audit record (per the git-native design).
    """
    paths = require_project(root)
    store = _entries.load_entries(paths, Evidence)
    if attribute is None and bibkey is None:
        found = _entries.get_entry(target or "", kind="evidence", root=paths.root)
        assert isinstance(found, Evidence)
        link, attribute, bibkey = found, found.attribute, found.bibkey
    elif attribute is None or bibkey is None:
        raise ValueError("Name the citation by its ID, or by all three: the target, the attribute and the source.")
    else:
        link = _resolve_link(store, target, attribute, bibkey, paths)
    store.entries = [e for e in store.entries if e.id != link.id]
    _entries.save_entries(paths, Evidence, store)

    target_label = f"{link.target_id[:15]}…" if link.target_id else "model"
    body = f"target: {link.target_id or 'model'}\nattribute: {link.attribute}\nbibkey: {link.bibkey}"
    if rationale:
        body += f"\nrationale: {rationale}"
    sha = auto_commit(
        paths.root,
        subject=f'Detached evidence "{bibkey}" from {target_label}/{attribute}',
        body=body,
        paths=[paths.evidence_yaml],
    )
    return link, sha


def _record_verdict(
    link: Evidence, verdict: SupportVerdict, rationale: str, checked_by: str | None, root: Path
) -> None:
    """Set the verdict, add the reason to the citation's rationale, and say whether a person has
    checked it: a person's verdict is the check; any other change of verdict leaves it unchecked,
    since what was checked is no longer what is there; and an AI confirming the verdict a person
    recorded (adding a quote, say) leaves the person's check standing."""
    who = {"human": " (checked by a person)", "ai": " (checked by an AI)"}.get(checked_by or "", "")
    line = f"verdict {link.support_verdict} → {verdict}{who}: {rationale}"
    link.rationale = f"{link.rationale}\n{line}" if link.rationale else line
    if checked_by == "human" and verdict != "unverified":
        link.checked = _check(root)
    elif verdict != link.support_verdict:
        link.checked = None
    link.support_verdict = verdict


def set_evidence_support_verdict(
    target: str | None,
    attribute: str,
    bibkey: str,
    *,
    new_verdict: SupportVerdict,
    rationale: str,
    quote: str | None = None,
    checked_by: Literal["human", "ai"] | None = None,
    root: Path | None = None,
) -> tuple[Evidence, str]:
    """Record a check: whether the source supports the claim it is cited for.

    ``checked_by`` (a person reading the source, or an AI) is recorded with
    the reason; ``origin`` keeps saying who attached the citation.
    The reason is appended to the citation's ``rationale``, one line per
    check, so the audit chain stays in the YAML alongside the commit message.

    A person's check is the check on the ladder: it writes ``checked``.
    Anything else that changes the verdict (an AI's check, a demotion) leaves
    the citation unchecked, since nobody has confirmed it as it now stands;
    an AI's check that keeps a person's verdict leaves their check standing.

    A ``quote`` is looked up in the text Latris holds for the source
    (``_quotes.locate_quote``). Found: the quote, its location and what it
    was found in (``source_access``) are recorded, ``quote_verified=True``.
    Not found: an AI's check is refused (a paraphrase is not a quote); a
    person's is recorded with ``quote_verified=False``, since they may have
    read text Latris doesn't hold. An AI's "supports" needs a quote.
    """
    from latris.operations._quotes import has_stored_text, locate_quote

    paths = require_project(root)
    store = _entries.load_entries(paths, Evidence)
    link = _resolve_link(store, target, attribute, bibkey, paths)
    old_verdict = link.support_verdict
    if old_verdict == new_verdict and (quote is None or quote == link.quote):
        raise ValueError(
            f"evidence {bibkey!r} on {link.target_id or 'model'}/{attribute} "
            f"already has support_verdict {new_verdict!r}"
        )
    if checked_by == "ai" and new_verdict == "supports" and not quote:
        raise ValueError(
            "an AI's check that a source supports a claim needs --quote: a passage copied from the source"
        )

    match = None
    if quote:
        reference = next((r for r in _load_library(paths).entries if r.bibkey == bibkey), None)
        match = locate_quote(quote, reference, paths) if reference is not None else None
        if match is None and checked_by == "ai":
            held = (
                "the text it holds doesn't contain it" if reference is not None and has_stored_text(reference, paths)
                else "it holds no text for this source"
            )
            raise ValueError(
                f"the quote isn't in the text Latris holds for {bibkey!r} ({held}). A quote must be copied "
                "from the source, not paraphrased (at least 20 characters; '...' may mark a gap). Save the "
                f"passage you read first — `latris ref snapshot {bibkey} --url <where you read it> --kind "
                "abstract|full_text_excerpt --extract \"...\"` — then check again. A verdict other than "
                "supports can be recorded without --quote."
            )

    _record_verdict(link, new_verdict, rationale, checked_by, paths.root)

    link.quote = quote or None
    link.quote_location = match.location if match else None
    link.quote_verified = None if not quote else match is not None
    if match is not None:
        # What the check rests on: the text the quote was found in.
        link.source_access = match.tier

    _entries.save_entries(paths, Evidence, store)

    target_label = f"{link.target_id[:15]}…" if link.target_id else "model"
    subject_verb = (
        "Verified" if new_verdict == "supports" and match is not None
        else "Checked" if checked_by is not None
        else "Demoted"
    )
    body = f"target: {link.target_id or 'model'}\nattribute: {attribute}\nbibkey: {bibkey}\nrationale: {rationale}"
    if quote:
        body += f"\nquote: {'found in ' + match.where if match else 'not found in the stored text'}"
    sha = auto_commit(
        paths.root,
        subject=f'{subject_verb} evidence "{bibkey}" on {target_label}/{attribute}: {old_verdict} → {new_verdict}',
        body=body,
        paths=[paths.evidence_yaml],
    )
    return link, sha


def _load_dataset_library(paths) -> DatasetLibrary:
    if not paths.data_datasets_yaml.exists():
        return DatasetLibrary()
    return load_model(DatasetLibrary, paths.data_datasets_yaml)


def add_data_evidence(
    target: str | None,
    dataset_id: str,
    *,
    attribute: str | None = None,
    column_names: list[str] | None = None,
    statistic: str | None = None,
    value: str | None = None,
    statement: str | None = None,
    rationale: str | None = None,
    derived: bool = False,
    root: Path | None = None,
) -> tuple[Evidence, str]:
    """Cite a dataset on a (target, attribute) claim: the columns it rests on, what was measured and
    what it came to. With no ``attribute`` the claim is that the thing belongs in the model
    (``existence``), or for the model as a whole, its ``statement``. ``derived`` marks evidence a build
    wrote from the data itself (origin ``data-derived``); otherwise it is whoever is at the keyboard's."""
    paths = require_project(root)

    address = _resolve_address(target, paths)
    attribute = attribute or ("statement" if address.target_id is None else "existence")
    address = _resolve_address(target, paths, attribute=attribute)
    target_id, attribute = address.target_id, address.attribute or attribute

    dataset = _dataset(paths, dataset_id)
    dataset_id = dataset.id

    column_names = [c.strip() for c in (column_names or []) if c and c.strip()]
    known = {c.name for c in dataset.columns}
    unknown = [c for c in column_names if c not in known]
    if unknown:
        raise ValueError(
            f"{dataset.name!r} has no column {', '.join(repr(c) for c in unknown)}. "
            f"Its columns: {', '.join(sorted(known))}"
        )

    store = _entries.load_entries(paths, Evidence)
    if any(_same_data_evidence(e, target_id, dataset_id, column_names) for e in store.entries):
        raise ValueError("That data evidence is already attached here.")

    link = _entries.new_entry(
        Evidence,
        paths,
        target_id=target_id,
        attribute=attribute,
        dataset_id=dataset_id,
        column_names=column_names,
        statistic=statistic or None,
        value=value or None,
        statement=(statement or "").strip(),
        rationale=(rationale or "").strip(),
        source_access="full_text",
        **({"origin": "data-derived"} if derived else {}),
    )
    store.entries.append(link)
    _entries.save_entries(paths, Evidence, store)

    target_label = f"{target_id[:15]}…" if target_id else "model"
    sha = auto_commit(
        paths.root,
        subject=f"Attached data evidence from {dataset_id[:20]} to {target_label}",
        paths=[paths.evidence_yaml],
    )
    return link, sha


def _dataset(paths, query: str):  # noqa: ANN001, ANN202 - as _load_dataset_library
    """The dataset named ``query``: its ID, or its name (case ignored)."""
    library = _load_dataset_library(paths)
    dataset = next((d for d in library.entries if d.id == query), None) or next(
        (d for d in library.entries if d.name.lower() == query.strip().lower()), None
    )
    if dataset is None:
        raise ValueError(f"unknown dataset {query!r}. Add a dataset first with `latris data add ...`")
    return dataset


def _same_data_evidence(link: Evidence, target_id: str | None, dataset_id: str, column_names: list[str]) -> bool:
    return (
        link.target_id == target_id
        and link.dataset_id == dataset_id
        and sorted(link.column_names) == sorted(column_names)
    )


def remove_data_evidence(
    target: str | None,
    dataset_id: str,
    *,
    column_names: list[str] | None = None,
    rationale: str | None = None,
    root: Path | None = None,
) -> tuple[Evidence, str]:
    """Detach evidence from a dataset, found by (target, dataset, columns); the dataset by its ID or its name.
    The rationale goes in the commit body."""
    from latris.operations.errors import NotFoundError

    paths = require_project(root)
    target_id = _resolve_address(target, paths).target_id
    known = {d.id for d in _load_dataset_library(paths).entries}
    if dataset_id not in known:  # a dataset removed since keeps its ID on the evidence; a name is looked up
        dataset_id = _dataset(paths, dataset_id).id
    store = _entries.load_entries(paths, Evidence)
    columns = column_names or []
    found = next((e for e in store.entries if _same_data_evidence(e, target_id, dataset_id, columns)), None)
    if found is None:
        raise NotFoundError("no such data evidence is attached here")
    store.entries = [e for e in store.entries if e.id != found.id]
    _entries.save_entries(paths, Evidence, store)
    target_label = f"{target_id[:15]}…" if target_id else "model"
    body = f"target: {target_id or 'model'}\ndataset: {dataset_id}\ncolumns: {', '.join(columns) or '-'}"
    if rationale:
        body += f"\nrationale: {rationale}"
    sha = auto_commit(
        paths.root,
        subject=f"Detached data evidence {dataset_id[:20]} from {target_label}",
        body=body,
        paths=[paths.evidence_yaml],
    )
    return found, sha
