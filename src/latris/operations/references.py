"""Reference library operations.

CRUD + BibTeX import + DOI import + OpenAlex search.
"""

from __future__ import annotations

import difflib
import hashlib
import re
from contextlib import suppress
from pathlib import Path
from urllib.parse import urlsplit

from latris.operations.commit import auto_commit
from latris.operations.errors import NotFoundError
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, load_model, load_raw
from latris.schema import Reference, ReferenceLibrary, SourceSnapshot, SourceSnapshotKind
from latris.schema.common import SourceAccess, default_provenance
from latris.schema.references import CSL_TYPES, SNAPSHOT_EXTRACT_MAX, validate_bibkey

# ── Helpers ────���─────────────────────────────────────────────────────


def load_library(paths: ProjectPaths) -> tuple[ReferenceLibrary, Path]:
    """Load the reference library, backfilling any missing IDs."""
    library_path = paths.references_yaml
    if not library_path.exists():
        return ReferenceLibrary(), library_path
    library = load_model(ReferenceLibrary, library_path)
    _ensure_ids(library, library_path)
    return library, library_path


def _ensure_ids(library: ReferenceLibrary, library_path: Path) -> bool:
    """Backfill IDs for references that pre-date the id field.

    Pydantic's ``default_factory`` fills in random IDs during load, so
    we can't detect missing IDs by inspecting the model.  Instead, read
    the raw YAML and check for entries lacking an ``id`` key.  If any
    are found, persist the library (with its pydantic-generated IDs) to
    make them stable across loads.
    """
    if not library_path.exists() or not library.entries:
        return False
    raw = load_raw(library_path)
    raw_entries = raw.get("entries") or []
    if any("id" not in entry for entry in raw_entries):
        dump_model(library, library_path)
        return True
    return False


def _find_ref(library: ReferenceLibrary, query: str) -> Reference:
    """Resolve a reference by bibkey or id (or id-prefix)."""
    # Exact bibkey match.
    for r in library.entries:
        if r.bibkey == query:
            return r
    # Exact id match.
    for r in library.entries:
        if r.id == query:
            return r
    # ID prefix match (min 4 chars after underscore).
    if query.startswith("reference_") and len(query) > len("reference_") + 3:
        matches = [r for r in library.entries if r.id.startswith(query)]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise ValueError(f"ambiguous prefix {query!r} matches {len(matches)} references")
    raise NotFoundError(f"no reference matching {query!r}")


# ── Read ──────────────────────────────────────��──────────────────────


def list_references(root: Path | None = None) -> list[Reference]:
    paths = require_project(root)
    library, _ = load_library(paths)
    return library.entries


def get_reference(query: str, *, root: Path | None = None) -> Reference:
    """Resolve a single reference by bibkey, id, or id-prefix."""
    paths = require_project(root)
    library, _ = load_library(paths)
    return _find_ref(library, query)


# ── Create ───────────────────────────────────────────────────────────


class ReferenceInUseError(ValueError):
    """A reference can't be removed while citations use it."""


def _clean_url(url: str | None) -> str | None:
    """A reference's link opens in a browser, so it is a web address or nothing (never ``javascript:``…)."""
    if url is None or not url.strip():
        return None if url is None else ""
    url = url.strip()
    if re.match(r"(?i)https?://", url):
        return url
    # "www.who.int/guidelines" or "example.org:8080/x": a web address typed without its scheme.
    if "://" not in url and not re.match(r"[A-Za-z][A-Za-z0-9+.\-]*:(?!\d)", url):
        return f"https://{url}"
    raise ValueError("A reference's URL must start with http:// or https://")


def _web_url_or_none(url: str | None) -> str | None:
    """For an import: keep a web address, drop anything else rather than refuse the whole file."""
    try:
        return _clean_url(url) or None
    except ValueError:
        return None


def add_reference(
    bibkey: str,
    title: str,
    *,
    authors: list[str] | None = None,
    year: int | None = None,
    container: str | None = None,
    doi: str | None = None,
    url: str | None = None,
    notes: str | None = None,
    cited_via: str | None = None,
    type: str | None = None,  # noqa: A002  (the field's name)
    root: Path | None = None,
) -> tuple[Reference, str]:
    """Add a reference.

    ``cited_via`` names the source this one was read through (a review
    quoting a primary study), which must already be in the library.
    ``type`` is what kind of publication it is, one of the CSL item types
    (``CSL_TYPES``); another value is refused, naming the closest.
    """
    paths = require_project(root)
    library, library_path = load_library(paths)

    validate_bibkey(bibkey)
    if any(r.bibkey == bibkey for r in library.entries):
        raise ValueError(f"reference with bibkey {bibkey!r} already exists")
    doi = _clean_doi(doi)
    url = _clean_url(url)
    _check_cited_via(library, bibkey, cited_via)
    type = check_csl_type(type)  # noqa: A001

    ref = Reference(
        bibkey=bibkey,
        title=title,
        authors=authors or [],
        year=year,
        container=container,
        doi=doi,
        url=url,
        notes=notes,
        cited_via=cited_via,
        type=type,
        imported_from="manual",
        **default_provenance(),
    )
    library.entries.append(ref)
    dump_model(library, library_path)

    sha = auto_commit(
        paths.root,
        subject=f'Added reference "{bibkey}"',
        body=f"title: {title}",
        paths=[library_path],
    )
    return ref, sha


def check_csl_type(value: str | None) -> str | None:
    """A source's type as given, when it is one of the CSL item types; None for none. Anything else is
    refused, naming the closest CSL type (a BibTeX entry type, such as ``article``'s journal sense, is
    told apart by what CSL calls it)."""
    if value is None or not value.strip():
        return None
    value = value.strip()
    if value in CSL_TYPES:
        return value
    word = value.lower().lstrip("@")
    # Another vocabulary's word for it (BibTeX's, Crossref's, OpenAlex's) first, else the nearest spelling.
    hint = (word if word in CSL_TYPES else None) or BIBTEX_TO_CSL.get(word) or CROSSREF_TO_CSL.get(word) or (
        _OPENALEX_TO_CSL.get(word)) or next(iter(difflib.get_close_matches(word, CSL_TYPES, n=1, cutoff=0.0)), None)
    raise ValueError(
        f"{value!r} isn't a CSL item type" + (f"; the closest is {hint!r}" if hint else "")
        + ". A source's type is one of the CSL 1.0.2 item types, spelt as CSL spells them "
        "(see `latris help gather-references`)."
    )


# BibTeX and BibLaTeX entry types, as CSL item types. ``misc`` and anything not here stay untyped.
BIBTEX_TO_CSL: dict[str, str] = {
    "article": "article-journal",
    "book": "book",
    "incollection": "chapter",
    "inbook": "chapter",
    "inproceedings": "paper-conference",
    "conference": "paper-conference",
    "techreport": "report",
    "report": "report",
    "phdthesis": "thesis",
    "mastersthesis": "thesis",
    "thesis": "thesis",
    "online": "webpage",
}
# A BibLaTeX ``@article`` whose ``entrysubtype`` says what kind of periodical it appeared in.
_ARTICLE_SUBTYPES = {"newspaper": "article-newspaper", "magazine": "article-magazine"}


def csl_type_of_bibtex(entry_type: str | None, entrysubtype: str | None = None) -> str | None:
    """The CSL item type of a BibTeX or BibLaTeX entry type, or None (``@misc``, or one not known)."""
    kind = (entry_type or "").strip().lower()
    if kind == "article" and (sub := (entrysubtype or "").strip().lower()) in _ARTICLE_SUBTYPES:
        return _ARTICLE_SUBTYPES[sub]
    return BIBTEX_TO_CSL.get(kind)


def _clean_doi(doi: str | None) -> str | None:
    """A bare DOI ("10.1234/abc"), from any of its usual spellings; refuses what isn't one.

    This checks the form only: a well-formed DOI can still be wrong, which
    is why `gate communicate` flags sources with nothing on file showing they
    were read (`ref fetch`, `ref snapshot`).
    """
    if doi is None or not doi.strip():
        return None
    try:
        return _normalize_doi(doi)
    except ValueError:
        raise ValueError(
            f"{doi!r} isn't a DOI (a DOI looks like 10.1234/abcd). Leave it out rather than guess; "
            "give the source's --url instead"
        ) from None


def _check_cited_via(library: ReferenceLibrary, bibkey: str, cited_via: str | None) -> None:
    if not cited_via:
        return
    if cited_via == bibkey:
        raise ValueError("a source can't be cited via itself")
    if not any(r.bibkey == cited_via for r in library.entries):
        raise ValueError(
            f"cited_via {cited_via!r} isn't a reference yet: add the source you read it in first"
        )


# ── Source access + snapshot (AI interrogation Phase 2) ──────────────


def compute_source_access(reference: Reference) -> SourceAccess:
    """Determine what level of source access a Reference grants.

    `landing_page_text` snapshots are deliberately NOT promoted to
    `abstract` — generic publisher landing-page copy is not the
    paper's content, and verification prompts should not treat it
    as such. See docs/engineering/AI_LAYER.md.
    """
    if reference.abstract:
        return "abstract"
    snapshot = reference.source_snapshot
    if snapshot is not None and snapshot.kind in {"abstract", "full_text_excerpt"}:
        return "abstract"
    return "title_only"


def set_source_snapshot(
    bibkey: str,
    *,
    retrieval_url: str,
    extract: str,
    kind: SourceSnapshotKind = "abstract",
    root: Path | None = None,
) -> tuple[Reference, str]:
    """Persist a fetched source snapshot against a Reference.

    Phase 4 will fill the URL→fetch path automatically; Phase 2
    exposes the manual setter so the schema slot is reachable from
    operations and CLI today.
    """
    if len(extract) > SNAPSHOT_EXTRACT_MAX:
        raise ValueError(
            f"extract is {len(extract)} characters; the limit is {SNAPSHOT_EXTRACT_MAX}. "
            "Keep the passage that bears on the claim (quotes are checked against it)."
        )
    paths = require_project(root)
    library, library_path = load_library(paths)
    ref = _find_ref(library, bibkey)

    content_hash = "sha256:" + hashlib.sha256(extract.encode("utf-8")).hexdigest()
    ref.source_snapshot = SourceSnapshot(
        retrieval_url=retrieval_url,
        content_hash=content_hash,
        extract=extract,
        kind=kind,
    )
    ref.checked = None  # what was checked is no longer what is there

    dump_model(library, library_path)
    sha = auto_commit(
        paths.root,
        subject=f'Set source snapshot for "{ref.bibkey}" ({kind})',
        body=f"retrieval_url: {retrieval_url}\ncontent_hash: {content_hash}",
        paths=[library_path],
    )
    return ref, sha


# ── Tier-1 fetch (AI interrogation Phase 4b) ─────────────────────────


_HTML_TAG_RE = re.compile(r"<[^>]+>")
_HTML_SCRIPT_STYLE_RE = re.compile(
    r"<(script|style)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL
)
_HTML_WHITESPACE_RE = re.compile(r"\s+")


def _strip_html(html: str) -> str:
    """Deterministic HTML → readable text. No bs4 dep.

    Drops <script> and <style> blocks first (their textContent is
    code, not prose), then strips remaining tags, then collapses
    whitespace. Adequate for verification: the apply-time check
    requires verbatim match against this same text.
    """
    no_scripts = _HTML_SCRIPT_STYLE_RE.sub(" ", html)
    no_tags = _HTML_TAG_RE.sub(" ", no_scripts)
    return _HTML_WHITESPACE_RE.sub(" ", no_tags).strip()


_MAX_PDF_PAGES = 300


def _extract_pdf_text(content: bytes) -> str:
    """Extract text from a PDF byte payload. Optional pypdf dep.

    Raises a clear ValueError if pypdf isn't installed, pointing the
    user at the install path. We keep PDF support optional so the
    minimum-deps story stays clean — HTML/text fetch works without
    any new package.
    """
    try:
        import pypdf  # type: ignore[import-not-found]
    except ImportError as exc:
        raise ValueError(
            "PDF fetch needs `pypdf` installed (`pip install pypdf`). "
            "Until then, paste source content via "
            "`latris ref snapshot <bibkey> --extract ...` instead."
        ) from exc

    import io

    reader = pypdf.PdfReader(io.BytesIO(content))
    pages: list[str] = []
    for index, page in enumerate(reader.pages):
        if index >= _MAX_PDF_PAGES:
            break
        try:
            pages.append(page.extract_text() or "")
        except Exception:  # noqa: BLE001 — extraction is best-effort per page
            pages.append("")
    return "\n".join(pages).strip()


def _resolve_fetch_url(ref: Reference) -> str:
    """Pick the URL to fetch for a Reference. Argument > ref.url > DOI."""
    if ref.url:
        return ref.url
    if ref.doi:
        # DOI resolves through doi.org — publisher landing page in
        # most cases. Tier-2 will route OA papers through OpenAlex /
        # arXiv first; for Phase 4b this is the simple path.
        return f"https://doi.org/{ref.doi.strip()}"
    raise ValueError(
        f"reference {ref.bibkey!r} has no `url` or `doi` to fetch from. "
        "Set one with `latris ref edit`, or pass --url explicitly."
    )


_EXTRACT_CHARS = SNAPSHOT_EXTRACT_MAX


def fetch_reference_source(
    bibkey: str,
    *,
    url: str | None = None,
    http_get=None,  # injection seam for tests; defaults to _net_guard.safe_get
    root: Path | None = None,
) -> tuple[Reference, str]:
    """Fetch a reference's full text and store it as a per-bibkey artefact.

    Phase 4b. Resolves the URL (argument > ``ref.url`` > DOI), fetches
    with httpx, and writes the extracted text to
    ``paths.references_extracts_dir / f"{bibkey}.txt"``. Updates the
    Reference's ``source_snapshot`` with ``kind="full_text_excerpt"``,
    ``extract`` = first ``_EXTRACT_CHARS`` of full text, retrieval URL,
    fetched_at, and the content hash of the full text.

    Refetches overwrite — git history preserves prior snapshots, the
    same git-native principle that drove Phase 3.

    The ``http_get`` parameter is an injection seam for tests; default
    uses :func:`latris._net_guard.safe_get` (http(s) only, public
    addresses only on every redirect hop, size-capped). Tests pass a stub to stay hermetic.
    """
    from latris._net_guard import safe_get
    from latris.schema.common import now_utc

    paths = require_project(root)
    library, library_path = load_library(paths)
    ref = _find_ref(library, bibkey)

    target_url = url or _resolve_fetch_url(ref)
    # Every fetched URL — even through the test seam — must be http(s);
    # the real fetcher also refuses non-public addresses on every hop.
    if urlsplit(target_url).scheme.lower() not in {"http", "https"}:
        raise ValueError(f"only http(s) URLs can be fetched, not {target_url!r}")
    fetch = http_get if http_get is not None else safe_get

    import httpx

    # A source that can't be reached, or answers with an error, is the request's problem to report (as
    # import_doi does), not a crash.
    try:
        response = fetch(
            target_url,
            timeout=20,
            headers={"User-Agent": "Latris/0.1 (source verification)"},
        )
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise ValueError(f"{target_url!r} answered with an error ({exc.response.status_code})") from exc
    except httpx.TimeoutException as exc:
        raise ValueError(f"fetching {target_url!r} timed out") from exc
    except httpx.HTTPError as exc:
        raise ValueError(f"could not reach {target_url!r}: {exc}") from exc

    content_type = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
    final_url = str(getattr(response, "url", None) or target_url)

    if content_type == "application/pdf" or final_url.lower().endswith(".pdf"):
        full_text = _extract_pdf_text(response.content)
    elif content_type in {"text/plain", ""}:
        # Some servers omit content-type for .txt; treat as plain text.
        full_text = response.text.strip()
    else:
        # Default: HTML/XHTML/etc. → strip tags.
        full_text = _strip_html(response.text)

    if not full_text:
        raise ValueError(
            f"fetched {target_url!r} but extracted empty text — the URL may "
            "be a paywall, login gate, or non-text resource."
        )

    # Persist artefact (gitignored).
    paths.references_extracts_dir.mkdir(parents=True, exist_ok=True)
    artefact = paths.references_extract_path(bibkey)
    artefact.write_text(full_text, encoding="utf-8", newline="")

    content_hash = "sha256:" + hashlib.sha256(full_text.encode("utf-8")).hexdigest()
    extract = full_text[:_EXTRACT_CHARS]
    ref.source_snapshot = SourceSnapshot(
        retrieval_url=final_url,
        fetched_at=now_utc(),
        content_hash=content_hash,
        extract=extract,
        kind="full_text_excerpt",
    )

    dump_model(library, library_path)
    sha = auto_commit(
        paths.root,
        subject=f'Fetched source for "{bibkey}" ({len(full_text)} chars)',
        body=(
            f"retrieval_url: {final_url}\n"
            f"content_hash: {content_hash}\n"
            f"chars: {len(full_text)}"
        ),
        paths=[library_path],
    )
    return ref, sha


# ── Update ────��───────────────────────────────��──────────────────────


def update_reference(
    bibkey: str,
    *,
    title: str | None = None,
    authors: list[str] | None = None,
    year: int | None = None,
    container: str | None = None,
    doi: str | None = None,
    url: str | None = None,
    notes: str | None = None,
    cited_via: str | None = None,
    root: Path | None = None,
) -> tuple[Reference, str]:
    """Correct a reference's details. Only the fields given change; "" clears an optional one.

    Correcting a DOI or URL keeps any stored snapshot: it is still the
    text that was read.
    """
    paths = require_project(root)
    library, library_path = load_library(paths)
    ref = _find_ref(library, bibkey)
    before = ref.model_dump()
    if doi:
        doi = _clean_doi(doi)
    if cited_via:
        _check_cited_via(library, ref.bibkey, cited_via)

    if title is not None:
        ref.title = title
    if authors is not None:
        ref.authors = authors
    if year is not None:
        ref.year = year
    if container is not None:
        ref.container = container
    if doi is not None:
        ref.doi = doi
    if url is not None:
        ref.url = _clean_url(url) or None
    if notes is not None:
        ref.notes = notes
    if cited_via is not None:
        ref.cited_via = cited_via
    for field in ("container", "doi", "url", "notes", "cited_via"):
        if getattr(ref, field) == "":
            setattr(ref, field, None)

    after = ref.model_dump()
    changed = [k for k in after if after[k] != before[k]]
    if not changed:
        from latris.repo import git

        return ref, git.head_sha(paths.root)
    ref.checked = None  # what was checked is no longer what is there
    dump_model(library, library_path)
    sha = auto_commit(
        paths.root,
        subject=f'Updated reference "{ref.bibkey}": {", ".join(changed)}',
        body="\n".join(f"{k}: {before[k]!r} → {after[k]!r}" for k in changed),
        paths=[library_path],
    )
    return ref, sha


# ── Delete ────────────���──────────────────────────────────────────────


def remove_reference(
    bibkey: str,
    *,
    with_citations: bool = False,
    rationale: str | None = None,
    root: Path | None = None,
) -> tuple[Reference, str]:
    """Remove a reference.

    Refuses while evidence links cite it, unless ``with_citations``: then
    those citations go too, in the same commit. Refuses while another
    reference was read through it (``cited_via``).
    """
    paths = require_project(root)
    library, library_path = load_library(paths)
    ref = _find_ref(library, bibkey)

    via = [r.bibkey for r in library.entries if r.cited_via == ref.bibkey]
    if via:
        raise ValueError(
            f"cannot remove reference {ref.bibkey!r}: {', '.join(via)} {'was' if len(via) == 1 else 'were'} "
            f"read through it (`latris ref edit <key> --cited-via \"\"` first)"
        )

    # Referential integrity: check evidence links.
    from latris.schema import Evidence, EvidenceLog

    evidence_path = paths.evidence_yaml
    touched = [library_path]
    citing = []
    if evidence_path.exists():
        evidence = load_model(EvidenceLog, evidence_path)
        citing = [e for e in evidence.entries if e.bibkey == ref.bibkey]
        if citing and not with_citations:
            raise ReferenceInUseError(
                f"cannot remove reference {ref.bibkey!r}: {len(citing)} "
                f"{'citation still uses' if len(citing) == 1 else 'citations still use'} it. "
                "Remove those citations first."
            )
        if citing:
            from latris.operations.provenance import save_entries

            evidence.entries = [e for e in evidence.entries if e.bibkey != ref.bibkey]
            save_entries(paths, Evidence, evidence)
            touched.append(evidence_path)

    library.entries = [r for r in library.entries if r.bibkey != ref.bibkey]
    dump_model(library, library_path)
    # Evidence about the source itself describes it and goes with it; what was argued about it stays.
    from latris.operations.provenance import drop_evidence_about

    evidence_file, _ = drop_evidence_about(paths, {ref.id})
    if evidence_file is not None and evidence_file not in touched:
        touched.append(evidence_file)
    body = f"title: {ref.title}"
    if citing:
        body += f"\ncitations removed: {len(citing)}"
    if rationale:
        body += f"\nrationale: {rationale}"
    sha = auto_commit(
        paths.root,
        subject=f'Removed reference "{ref.bibkey}"' + (f" and its {len(citing)} citation(s)" if citing else ""),
        body=body,
        paths=touched,
    )
    return ref, sha


# ── BibTeX import ─────────��──────────────────────────────────────────


def _unbrace(text: str) -> str:
    """Drop BibTeX's protective braces (``{PM2.5}``) and tidy the spacing they leave."""
    return re.sub(r"\s+", " ", text.replace("{", "").replace("}", "")).strip()


def import_bibtex(
    bibtex_content: str,
    *,
    root: Path | None = None,
) -> tuple[list[Reference], str]:
    """Parse a BibTeX string and add new references.  Skips duplicates by bibkey."""
    import bibtexparser
    from bibtexparser.bparser import BibTexParser
    from bibtexparser.customization import convert_to_unicode

    # LaTeX in a field (``M{\\"u}ller``, ``{PM2.5}``) is decoded: the library holds what a reader sees.
    parser = BibTexParser(common_strings=True)
    parser.customization = convert_to_unicode
    # BibLaTeX's entry types (``@report``, ``@thesis``, ``@online``) are read too, not dropped as non-standard.
    parser.ignore_nonstandard_types = False
    bib = bibtexparser.loads(bibtex_content, parser=parser)

    paths = require_project(root)
    library, library_path = load_library(paths)
    existing_keys = {r.bibkey for r in library.entries}

    added: list[Reference] = []
    for entry in bib.entries:
        key = entry.get("ID", "")
        if not key or key in existing_keys:
            continue
        try:
            validate_bibkey(key)
        except ValueError:
            continue  # unsafe key (path separators, '..', ...) — skip like a duplicate

        # Map BibTeX fields → Reference fields.
        raw_author = _unbrace(entry.get("author", ""))
        authors = [a.strip() for a in raw_author.split(" and ")] if raw_author else []

        year = None
        raw_year = entry.get("year", "")
        if raw_year:
            with suppress(ValueError, TypeError):
                year = int(raw_year)

        container = None
        for cfield in ("journal", "booktitle", "series"):
            val = entry.get(cfield)
            if val:
                container = _unbrace(val)
                break

        title = _unbrace(entry.get("title", key)) or key

        abstract = entry.get("abstract") or None

        ref = Reference(
            bibkey=key,
            title=title,
            authors=authors,
            year=year,
            container=container,
            doi=entry.get("doi"),
            url=_web_url_or_none(entry.get("url")),
            abstract=abstract,
            type=csl_type_of_bibtex(entry.get("ENTRYTYPE"), entry.get("entrysubtype")),
            imported_from="bibtex",
            **default_provenance(),
        )
        library.entries.append(ref)
        existing_keys.add(key)
        added.append(ref)

    if not added:
        return [], ""

    dump_model(library, library_path)
    sha = auto_commit(
        paths.root,
        subject=f"Imported {len(added)} reference(s) from BibTeX",
        body=", ".join(r.bibkey for r in added),
        paths=[library_path],
    )
    return added, sha


# ── Academic search (OpenAlex) ───────────────────────────────────────

_OPENALEX_SEARCH_URL = "https://api.openalex.org/works"
_OPENALEX_SELECT = (
    "title,authorships,publication_year,doi,primary_location,abstract_inverted_index,type,type_crossref"
)
_OPENALEX_HEADERS = {"User-Agent": "Latris/0.1 (mailto:latris-dev@example.com)"}


def _reconstruct_abstract(inverted_index: dict[str, list[int]] | None) -> str | None:
    """Reconstruct plain text from an OpenAlex abstract_inverted_index."""
    if not inverted_index:
        return None
    # Build (position, word) pairs and sort by position.
    pairs: list[tuple[int, str]] = []
    for word, positions in inverted_index.items():
        for pos in positions:
            pairs.append((pos, word))
    if not pairs:
        return None
    pairs.sort()
    return " ".join(word for _, word in pairs)


# Crossref's work types (which OpenAlex passes on as ``type_crossref``), as CSL item types: the mapping
# Crossref's own CSL output uses. A container (a journal, a proceedings volume) and ``other`` stay untyped.
CROSSREF_TO_CSL: dict[str, str] = {
    "journal-article": "article-journal",
    "book": "book",
    "monograph": "book",
    "edited-book": "book",
    "reference-book": "book",
    "book-chapter": "chapter",
    "book-part": "chapter",
    "book-section": "chapter",
    "proceedings-article": "paper-conference",
    "report": "report",
    "report-component": "report",
    "dissertation": "thesis",
    "dataset": "dataset",
    "posted-content": "article",
    "reference-entry": "entry",
    "standard": "standard",
    "peer-review": "review",
}
# OpenAlex's own work types, read when it gives no Crossref type (as it now does for most works). Its
# ``article`` and the journal pieces (a review article, a letter, an editorial) are typed by where they
# appeared: in a journal, ``article-journal``; at a conference, ``paper-conference``; elsewhere untyped.
_OPENALEX_TO_CSL: dict[str, str] = {
    "conference-paper": "paper-conference",
    "book": "book",
    "book-chapter": "chapter",
    "dataset": "dataset",
    "dissertation": "thesis",
    "report": "report",
    "preprint": "article",
    "standard": "standard",
    "software": "software",
    "peer-review": "review",
    "reference-entry": "entry",
}
_OPENALEX_BY_SOURCE = {"article", "review", "letter", "editorial", "erratum", "retraction"}
_SOURCE_TO_CSL = {"journal": "article-journal", "conference": "paper-conference"}


def csl_type_of_work(paper: dict) -> str | None:
    """The CSL item type of a work the DOI service (OpenAlex) returned, or None when it doesn't say plainly:
    its Crossref type when it gives one, else its own type, read with where the work appeared."""
    crossref = (paper.get("type_crossref") or "").strip().lower()
    if crossref:
        return CROSSREF_TO_CSL.get(crossref)
    kind = (paper.get("type") or "").strip().lower()
    if kind in _OPENALEX_BY_SOURCE:
        source = ((paper.get("primary_location") or {}).get("source") or {}).get("type") or ""
        return _SOURCE_TO_CSL.get(source.strip().lower())
    return _OPENALEX_TO_CSL.get(kind)


def _openalex_paper_to_reference(paper: dict) -> Reference:
    """Convert a single OpenAlex work dict into an unsaved Reference."""
    author_names = [
        a["author"]["display_name"] for a in (paper.get("authorships") or []) if a.get("author", {}).get("display_name")
    ]

    doi_url = paper.get("doi") or ""
    doi = doi_url.replace("https://doi.org/", "") if doi_url else None

    loc = paper.get("primary_location") or {}
    source = loc.get("source") or {}
    venue = source.get("display_name") or None
    url = loc.get("landing_page_url") or doi_url or None

    first_surname = author_names[0].split()[-1].lower() if author_names else "unknown"
    # Remote data: keep only letters/digits so the key is always path-safe.
    first_surname = "".join(ch for ch in first_surname if ch.isalnum())[:60] or "unknown"
    year = paper.get("publication_year")
    bibkey = f"{first_surname}{year or 'nd'}"

    abstract = _reconstruct_abstract(paper.get("abstract_inverted_index"))

    return Reference(
        bibkey=bibkey,
        title=paper.get("title") or "",
        authors=author_names,
        year=year,
        container=venue,
        doi=doi,
        url=url,
        abstract=abstract,
        type=csl_type_of_work(paper),
        imported_from="openalex",
        **default_provenance(),
    )


_DOI_PATTERN = re.compile(r"(10\.\d{4,9}/[^\s]+)")


def _normalize_doi(raw: str) -> str:
    """Extract a clean DOI from various input formats.

    Accepts: ``10.xxxx/yyyy``, ``https://doi.org/10.xxxx/yyyy``,
    ``doi:10.xxxx/yyyy``, ``http://dx.doi.org/10.xxxx/yyyy``.
    Returns the bare DOI (e.g. ``10.xxxx/yyyy``).
    Raises ValueError if no DOI can be extracted.
    """
    raw = raw.strip()
    match = _DOI_PATTERN.search(raw)
    if not match:
        raise ValueError(f"could not extract a DOI from {raw!r}")
    return match.group(1)


_LOOKUP_UNREACHABLE = "Couldn't reach the reference lookup service (OpenAlex). Check the connection and try again."


def search_references(
    query: str,
    *,
    limit: int = 10,
) -> list[Reference]:
    """Search OpenAlex and return candidate Reference objects (not persisted)."""
    import httpx

    try:
        resp = httpx.get(
            _OPENALEX_SEARCH_URL,
            params={"search": query, "per_page": limit, "select": _OPENALEX_SELECT},
            headers=_OPENALEX_HEADERS,
            timeout=10,
        )
        resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 429:
            return []
        raise ValueError(f"The reference search service answered with an error ({exc.response.status_code}).") from exc
    except httpx.TimeoutException:
        return []
    except httpx.HTTPError as exc:
        raise ValueError(_LOOKUP_UNREACHABLE) from exc

    results = resp.json().get("results") or []
    return [_openalex_paper_to_reference(paper) for paper in results[:limit]]


# ── DOI import ──────────────────────────────────────────────────────


def import_doi(
    raw_doi: str,
    *,
    root: Path | None = None,
) -> tuple[Reference, str]:
    """Fetch metadata from OpenAlex by DOI and add to the library.

    Raises ValueError if the DOI cannot be parsed, the lookup fails,
    or the DOI already exists in the library.
    """
    import httpx

    doi = _normalize_doi(raw_doi)

    paths = require_project(root)
    library, library_path = load_library(paths)

    # Duplicate check: DOI already in library.
    if any(r.doi == doi for r in library.entries):
        raise ValueError(f"a reference with DOI {doi!r} already exists")

    # Fetch from OpenAlex entity endpoint (single work).
    try:
        resp = httpx.get(
            f"{_OPENALEX_SEARCH_URL}/https://doi.org/{doi}",
            params={"select": _OPENALEX_SELECT},
            headers=_OPENALEX_HEADERS,
            timeout=10,
        )
        resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            raise ValueError(f"DOI {doi!r} not found on OpenAlex") from exc
        raise ValueError(f"The reference lookup service answered with an error ({exc.response.status_code}).") from exc
    except httpx.TimeoutException as exc:
        raise ValueError("OpenAlex request timed out") from exc
    except httpx.HTTPError as exc:
        raise ValueError(_LOOKUP_UNREACHABLE) from exc

    ref = _openalex_paper_to_reference(resp.json())
    ref.imported_from = "doi"

    # Bibkey collision handling: append suffix if needed.
    existing_keys = {r.bibkey for r in library.entries}
    base_bibkey = ref.bibkey
    if base_bibkey in existing_keys:
        suffix = 2
        while f"{base_bibkey}_{suffix}" in existing_keys:
            suffix += 1
        ref.bibkey = f"{base_bibkey}_{suffix}"

    library.entries.append(ref)
    dump_model(library, library_path)

    sha = auto_commit(
        paths.root,
        subject=f'Imported reference "{ref.bibkey}" from DOI',
        body=f"doi: {doi}\ntitle: {ref.title}",
        paths=[library_path],
    )
    return ref, sha
