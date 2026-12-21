---
title: References Workspace
summary: Import, search, review, and reuse citations as project evidence.
place: references
---

## What References mode is for

References mode is the project bibliography and evidence base. References can come from BibTeX, DOI import, manual entry, or scholarly search.

## Main tasks

- Import BibTeX records.
- Import a source by DOI when metadata is available.
- Search for scholarly references.
- Review titles, authors, years, identifiers, abstracts, and URLs.
- Use references as citations for attributes on nodes and edges.

## What kind of source it is

A source can record what kind of publication it is: a journal article, a report, a book, a newspaper story, a web page. The words come from CSL, the Citation Style Language that Zotero, Mendeley and EndNote share, spelt as CSL spells them: `article-journal`, `article-newspaper`, `article-magazine`, `report`, `book`, `chapter`, `thesis`, `paper-conference`, `webpage`, `post-weblog`, `dataset` and the rest of CSL 1.0.2's item types.

- **By hand:** `latris ref add <key> --title "..." --type report`. A word outside CSL's list is refused, and the message names the closest one (`techreport` → `report`).
- **From BibTeX:** each entry's type is mapped: `@article` → `article-journal`, `@book` → `book`, `@incollection` and `@inbook` → `chapter`, `@inproceedings` → `paper-conference`, `@techreport` and `@report` → `report`, the thesis types → `thesis`, `@online` → `webpage`. A BibLaTeX `@article` with `entrysubtype = {newspaper}` or `{magazine}` becomes `article-newspaper` or `article-magazine`. `@misc` and anything else stays untyped.
- **By DOI:** the type OpenAlex gives, where it says plainly.

A source with no type is untyped; nothing is guessed for sources added before types existed.

## Evidence links

A reference becomes evidence only when it is attached to a specific claim or attribute. Attach citations in the inspector so reviewers can see exactly what a source supports.

## Source snapshots

A reference can carry a `source_snapshot` recording publisher-fetched content (abstract, landing-page text, or a full-text excerpt) with retrieval URL, fetch timestamp, and content hash. This is distinct from the user-authored `notes` field.

When attaching evidence, the system promotes `source_access` from `title_only` to `abstract` only when the reference has a real abstract or an abstract / full-text snapshot. User notes alone and landing-page-text snapshots do **not** confer abstract-grade access — they may discuss topical context but they are not the paper's content.

## Practical advice

Keep references broad enough to support the model, but attach them narrowly. A paper might support a node definition, an edge direction, a polarity judgement, or a confidence rating; those are different claims and should be linked separately when possible.
