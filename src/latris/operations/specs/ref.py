"""The reference library: the sources a project cites (``latris ref …``, ``/api/references``)."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.schema.references import Reference, SourceSnapshotKind

BASE = "/api/references"
STEP = "references"
AUTHOR_FLAGS = ("--author", "-a")


@operation("ref.list", cli="ref list", route=("GET", BASE), step=STEP, output=list[Reference], examples=[{}])
def list_(inp: NoInput, ctx: OpContext) -> list[Reference]:
    """List references in the project library."""
    from latris.operations import references

    return references.list_references(root=ctx.root)


class RefSearchInput(BaseModel):
    query: str = Arg(help="What to look for: words from the title, an author, a topic.")
    limit: int = Opt(10, "--limit", help="At most this many.", ge=1, le=50)


@operation("ref.search", cli="ref search", route=("GET", f"{BASE}/search"), step=STEP, needs_project=False,
           output=list[Reference], examples=[{"query": "volunteer burnout", "limit": 2}])
def search(inp: RefSearchInput, ctx: OpContext) -> list[Reference]:
    """Search OpenAlex for sources to cite. Nothing is added: `latris ref import-doi` adds one."""
    from latris.operations import references

    return references.search_references(inp.query, limit=inp.limit)


class RefShowInput(BaseModel):
    bibkey: str = Arg(help="The reference's key.")


@operation("ref.show", cli="ref show", route=("GET", f"{BASE}/{{bibkey}}"), step=STEP, output=Reference,
           examples=[{"bibkey": "smith2020"}])
def show(inp: RefShowInput, ctx: OpContext) -> Reference:
    """Show a reference: its details, and what was read of it."""
    from latris.operations import references

    return references.get_reference(inp.bibkey, root=ctx.root)


class RefAddInput(BaseModel):
    bibkey: str = Arg(help="BibTeX-style citation key (unique within the project).")
    title: str = Opt(..., "--title", help="Reference title.")
    authors: list[str] = Opt([], *AUTHOR_FLAGS, help="Author, 'Last, First' form. Repeat for multiple authors.")
    year: int | None = Opt(None, "--year", help="Publication year.")
    container: str | None = Opt(None, "--container", help="Journal / conference / book.")
    doi: str | None = Opt(None, "--doi", help="DOI.")
    url: str | None = Opt(None, "--url", help="URL.")
    notes: str | None = Opt(None, "--notes", help="Free-text notes.")
    cited_via: str | None = Opt(None, "--cited-via", help="Key of the source you read this one in (e.g. a review "
                                                          "quoting a study).")
    type: str | None = Opt(None, "--type", help="What kind of publication it is, as a CSL item type: "
                                                "article-journal, report, book, chapter, webpage, "
                                                "article-newspaper, thesis, dataset, ... Untyped when left out.")


@operation("ref.add", cli="ref add", route=("POST", BASE), step=STEP, mutates=True, output=Reference,
           examples=[{"bibkey": "jones2021", "title": "Volunteer retention", "authors": ["Jones, A"], "year": 2021,
                      "type": "article-journal"}])
def add(inp: RefAddInput, ctx: OpContext) -> Done[Reference]:
    """Add a reference to the project library.

    Give only identifiers you have seen: a DOI recalled from memory is worse than none. A source read
    second-hand (a review describing a study) takes `--cited-via <review key>`, and the report says so.
    `--type` says what kind of publication it is, in CSL's words (`article-journal`, `report`,
    `article-newspaper`, `webpage`, ...); a word outside CSL's list is refused, naming the closest.
    """
    from latris.operations import references

    ref, sha = references.add_reference(inp.bibkey, inp.title, authors=inp.authors, year=inp.year,
                                        container=inp.container, doi=inp.doi, url=inp.url, notes=inp.notes,
                                        cited_via=inp.cited_via, type=inp.type, root=ctx.root)
    return Done(ref, sha)


class RefEditInput(BaseModel):
    bibkey: str = Arg(help="Key of the reference to correct.")
    title: str | None = Opt(None, "--title")
    authors: list[str] | None = Opt(None, *AUTHOR_FLAGS, help="Replaces the author list. Repeat for several.")
    year: int | None = Opt(None, "--year")
    container: str | None = Opt(None, "--container")
    doi: str | None = Opt(None, "--doi", help='Correct the DOI; "" removes it.')
    url: str | None = Opt(None, "--url", help='Correct the URL; "" removes it.')
    notes: str | None = Opt(None, "--notes")
    cited_via: str | None = Opt(None, "--cited-via", help='Key of the source you read it in; "" clears it.')


@operation("ref.edit", cli="ref edit", route=("PUT", f"{BASE}/{{bibkey}}"), step=STEP, mutates=True,
           output=Reference, examples=[{"bibkey": "smith2020", "year": 2021, "container": "J. Vol. Stud."}])
def edit(inp: RefEditInput, ctx: OpContext) -> Done[Reference]:
    """Correct a reference's details (only those given change), as a recorded change."""
    from latris.operations import references

    ref, sha = references.update_reference(
        inp.bibkey, title=inp.title, authors=inp.authors or None, year=inp.year, container=inp.container,
        doi=inp.doi, url=inp.url, notes=inp.notes, cited_via=inp.cited_via, root=ctx.root)
    return Done(ref, sha)


class RefRemoveInput(BaseModel):
    bibkey: str = Arg(help="Key of the reference to remove.")
    with_citations: bool = Opt(False, "--with-citations", help="Also remove the evidence links that cite it (same "
                                                               "commit).")
    rationale: str | None = Opt(None, "--rationale", "-r", help="Why (kept in the history).")


@operation("ref.remove", cli="ref remove", route=("POST", f"{BASE}/{{bibkey}}/remove"), step=STEP, mutates=True,
           output=Reference,
           examples=[{"bibkey": "lee2019"}, {"bibkey": "smith2020", "with_citations": True, "rationale": "Retracted."}])
def remove(inp: RefRemoveInput, ctx: OpContext) -> Done[Reference]:
    """Remove a reference (refused while it is cited, unless --with-citations)."""
    from latris.operations import references

    try:
        ref, sha = references.remove_reference(inp.bibkey, with_citations=inp.with_citations,
                                               rationale=inp.rationale, root=ctx.root)
    except references.ReferenceInUseError as exc:
        if ctx.surface != "cli":  # the app says what to do in its own words
            raise
        raise ValueError(f"{exc} (`latris evidence remove`, or pass --with-citations)") from exc
    return Done(ref, sha)


class RefImportInput(BaseModel):
    bibtex: str = Arg(help="BibTeX entries: the text, or on the command line a .bib file's path.")


_EXAMPLE_BIBTEX = "@article{brown2018, title={Why volunteers stay}, author={Brown, C}, year={2018}}"


@operation("ref.import", cli="ref import", route=("POST", f"{BASE}/import"), step=STEP, mutates=True,
           output=list[Reference], examples=[{"bibtex": _EXAMPLE_BIBTEX}])
def import_(inp: RefImportInput, ctx: OpContext) -> Done[list[Reference]]:
    """Add the references in BibTeX entries to the library (a key already there is left as it is)."""
    from latris.operations import references

    text = inp.bibtex
    # Only the command line reads a file, and only the one its user names: the server takes the text.
    if ctx.surface == "cli" and not text.lstrip().startswith("@") and Path(text).is_file():
        text = Path(text).read_text(encoding="utf-8")
    if "@" not in text:
        raise ValueError("no BibTeX entries in that (an entry starts with @article{key, …}); give the text, or on "
                         "the command line a .bib file's path")
    refs, sha = references.import_bibtex(text, root=ctx.root)
    return Done(refs, sha)


class RefImportDoiInput(BaseModel):
    doi: str = Arg(help="The DOI (10.xxxx/…, or a doi.org link).")


@operation("ref.import-doi", cli="ref import-doi", route=("POST", f"{BASE}/import-doi"), step=STEP, mutates=True,
           output=Reference, examples=[{"doi": "10.1234/vol.2019.1"}])
def import_doi(inp: RefImportDoiInput, ctx: OpContext) -> Done[Reference]:
    """Add a reference by its DOI, with the details OpenAlex holds for it (and its abstract)."""
    from latris.operations import references

    ref, sha = references.import_doi(inp.doi, root=ctx.root)
    return Done(ref, sha)


class RefSnapshotInput(BaseModel):
    bibkey: str = Arg(help="Reference bibkey to attach a source snapshot to.")
    url: str = Opt(..., "--url", help="URL the extract was read at.")
    extract: str = Opt(..., "--extract", help="The passage, as read (≤ ~2000 chars); checks' quotes are looked up "
                                              "in it.")
    kind: SourceSnapshotKind = Opt("abstract", "--kind", help="abstract | landing_page_text | full_text_excerpt.")


@operation("ref.snapshot", cli="ref snapshot", route=("POST", f"{BASE}/{{bibkey}}/snapshot"), step=STEP,
           mutates=True, output=Reference,
           examples=[{"bibkey": "smith2020", "url": "https://example.org/smith2020",
                      "extract": "Longer rosters were followed by more reported exhaustion."}])
def snapshot(inp: RefSnapshotInput, ctx: OpContext) -> Done[Reference]:
    """Save what was read of a source, the passage and where, so the report can say a citation was read and a
    check's quote can be found in it."""
    from latris.operations import references

    ref, sha = references.set_source_snapshot(inp.bibkey, retrieval_url=inp.url, extract=inp.extract,
                                              kind=inp.kind, root=ctx.root)
    return Done(ref, sha)


class RefFetchInput(BaseModel):
    bibkey: str = Arg(help="Reference bibkey to fetch full text for.")
    url: str | None = Opt(None, "--url", help="The URL to fetch; default: the reference's url, or doi.org/<doi>.")


@operation("ref.fetch", cli="ref fetch", route=("POST", f"{BASE}/{{bibkey}}/fetch"), step=STEP, mutates=True,
           output=Reference, examples=[{"bibkey": "smith2020", "url": "https://example.org/smith2020.txt"}])
def fetch(inp: RefFetchInput, ctx: OpContext) -> Done[Reference]:
    """Fetch a reference's full text.

    Stores the extracted text at ``ai/reference-extracts/<bibkey>.txt`` (not committed) and sets the
    reference's ``source_snapshot`` (``kind=full_text_excerpt``); checking a citation then reads the whole text.
    """
    from latris.operations import references

    ref, sha = references.fetch_reference_source(inp.bibkey, url=inp.url, root=ctx.root)
    return Done(ref, sha)
