"""The sections about what the model rests on: evidence, references, elicitation and datasets."""

from __future__ import annotations

from latris.exporters.report.context import ReportContext, audit_text, md_escape, recorded_about, short_citation


def section_contested(rep: ReportContext) -> None:
    # ---------- Evidence ----------
    if rep.include("contested"):
        rep.out.extend(_render_contested(rep.evidence, rep.challenges, rep.labels, rep.references))


def section_evidence(rep: ReportContext) -> None:
    if rep.include("evidence"):
        rep.out.append("## Evidence")
        rep.out.append("")
        if not rep.evidence.entries:
            rep.out.append("_No evidence attached yet._")
        elif rep.evidence.citations:
            by_key: dict[str, list] = {}
            for link in rep.evidence.citations:
                by_key.setdefault(link.bibkey, []).append(link)
            ref_by_key = {r.bibkey: r for r in rep.references}
            from latris.operations import evidence_flags

            confidence = {t: e.value for (t, a), e in rep.confidence.items() if a == "confidence"}
            on_web = evidence_flags.high_confidence_on_web(
                rep.evidence.citations, confidence, ref_by_key, {e.id for e in rep.substrate.edges})

            def _tags(link) -> list[tuple[str, str]]:
                # A source against a claim is marked "against" (below); its
                # check, like any other, says what the source was read as.
                tags = [("by", "ai" if link.origin == "ai-proposed" else "human"), ("source", link.source_access)]
                verdict = link.support_verdict
                if link.stance == "against" and verdict == "contradicts":
                    verdict = "confirmed_against"
                tags.append(("verdict", verdict))
                if link.quote:
                    tags.append(("quote", "found" if link.quote_verified else "not_found"))
                return tags

            # The same audit tag on every line is noise: a tag every citation
            # shares is stated once, and lines keep only the ones that differ.
            values: dict[str, set[str]] = {}
            for link in rep.evidence.citations:
                for k, v in _tags(link):
                    values.setdefault(k, set()).add(v)
            shared = {k: next(iter(v)) for k, v in values.items() if len(v) == 1}
            if shared:
                common = " · ".join(audit_text(k, v) for k, v in shared.items())
                rep.out.append(f"_Every citation below: {common}._")
                rep.out.append("")
            for bibkey, links in sorted(by_key.items()):
                rep.out.append(_source_heading(rep, bibkey, ref_by_key.get(bibkey)))
                rep.out.append("")
                for link in links:
                    # Who proposed the citation and whether the source supports the claim are
                    # separate axes, each said in its own words.
                    own = " · ".join(audit_text(k, v) for k, v in _tags(link) if k not in shared)
                    rep.out.extend(_citation_lines(rep, link, " · ".join(x for x in (own, *_flags(link, on_web)) if x)))
                rep.out.append("")
        _evidence_from_data(rep)


def _source_heading(rep: ReportContext, bibkey: str, ref) -> str:
    """A source's heading. Reader packs name the source, not its internal key. Its year is in the citation;
    a source without one, or without an author, says so."""
    from latris.operations import evidence_flags

    cite = short_citation(ref) if ref else ""
    lacks = evidence_flags.missing(ref) if ref else []
    gap = f" — _no {' or '.join(lacks)} recorded_" if lacks else ""
    if cite and not rep.show_ids:
        return f"### {cite}{gap}"
    return f"### `{bibkey}` — {cite}{gap}" if cite else f"### `{bibkey}`"


def _citation_lines(rep: ReportContext, link, own: str) -> list[str]:
    """A citation's line under its source, and its quote."""
    target_label = rep.labels.get(link.target_id, link.target_id)
    audit = f" ({own})" if own else ""
    if link.is_against:
        audit = f" — **against**{audit}"
    note = f" — _{link.notes}_" if link.notes else ""
    # "existence" is a sentinel attribute meaning the reference supports the existence/presence of the
    # entity or edge itself, not one of its sub-fields. Render without the "/ attribute" suffix in that case.
    claim = "" if link.attribute == "existence" else f" / **{link.attribute}**"
    return [f"- {target_label}{claim}{audit}{note}", *([f"  > {link.quote}"] if link.quote else [])]


def _flags(link, on_web: dict[str, list[str]]) -> list[str]:
    """The source flags (operations/evidence_flags.py) on the citation they concern. The high-confidence flag
    marks only the citations it counts: one read as off topic or as contradicting the link isn't among the
    sources the confidence rests on, so it carries no mark."""
    from latris.operations import evidence_flags

    return [
        *(["the link's high confidence rests on news or web sources alone"]
          if link.target_id in on_web and evidence_flags.backs(link) else []),
        *([f"short quote (under {evidence_flags.MIN_QUOTE_WORDS} words)"] if evidence_flags.short_quote(link) else []),
    ]


def _evidence_from_data(rep: ReportContext) -> None:
    """The evidence that cites a dataset, worded as ``latris provenance`` words it."""
    from latris.operations import provenance_view as pv

    measured = pv.views(list(rep.evidence.from_data), root=rep.paths.root)
    if not measured:
        return
    rep.out += ["### From the project's data", ""]
    for v in measured:
        claim = "" if v.attribute in (None, "existence") else f" / **{v.attribute}**"
        rep.out.append(f"- {md_escape(v.about)}{claim}: {md_escape(v.statement)}")
    rep.out.append("")


def section_references(rep: ReportContext) -> None:
    if rep.include("references"):
        rep.out.append("## References")
        rep.out.append("")
        if not rep.references:
            rep.out.append("_None._")
        else:
            # Reader packs list sources by author and year, without keys.
            order = (lambda r: r.bibkey) if rep.show_ids else (
                lambda r: ((r.authors or [r.title])[0].lower(), r.year or 0)
            )
            for r in sorted(rep.references, key=order):
                # "Surname, Given" names already hold commas; separate them
                # with semicolons so the list stays readable.
                sep = "; " if any("," in a for a in r.authors or []) else ", "
                authors = sep.join(r.authors) if r.authors else ""
                year = f"({r.year})" if r.year else ""
                # Names ending in an initial ("L.") already close with a stop.
                bits = [x.rstrip(".") for x in [authors, year, f"*{r.title}*"] if x]
                line = f"- **`{r.bibkey}`** — {'. '.join(bits)}." if rep.show_ids else f"- {'. '.join(bits)}."
                if r.doi:
                    line += f" DOI: {r.doi}"
                if r.url:
                    line += f" · <{r.url}>"
                via = next((v for v in rep.references if v.bibkey == r.cited_via), None) if r.cited_via else None
                if via is not None:
                    line += f" _Read as cited in {short_citation(via)}, not first-hand._"
                rep.out.append(line)
        rep.out.append("")
        recorded_about(rep, list(rep.references), "source", "What is recorded about each source")


def section_elicitations(rep: ReportContext) -> None:
    if rep.include("elicitations"):
        rep.out.append("## Elicitation Sessions")
        rep.out.append("")
        if not rep.elicit_sessions:
            rep.out.append("_None._")
        else:
            for s in rep.elicit_sessions:
                experts = ", ".join(e.name for e in s.experts) if s.experts else "none listed"
                targets = (
                    ", ".join(f"{rep.labels.get(t.target_id, t.target_id)}/{t.attribute}" for t in s.target_attributes)
                    if s.target_attributes
                    else "none"
                )
                notes = f" — _{s.notes}_" if s.notes else ""
                rep.out.append(
                    f"- **{s.held_at.isoformat()}** — {s.protocol.name} "
                    f"(facilitated by {s.facilitator.name}; "
                    f"experts: {experts}; targets: {targets}; "
                    f"phase: {s.phase}){notes}"
                )
        rep.out.append("")


def section_datasets(rep: ReportContext) -> None:
    if rep.include("datasets"):
        rep.out.append("## Datasets")
        rep.out.append("")
        if not rep.datasets:
            rep.out.append("_None registered._")
        else:
            rep.out.append("| Name | From | Rows | Columns | Fingerprint | Description |")
            rep.out.append("|------|------|------|---------|-------------|-------------|")
            for d in rep.datasets:
                cols = len(d.columns) if d.columns else "?"
                rows = d.rows if d.rows is not None else "?"
                if d.shapes is not None:  # which have features and attributes, said under ``shapes``
                    rows, cols = f"{d.shapes.features} features", f"{len(d.shapes.columns)} attributes"
                rep.out.append(
                    f"| {md_escape(d.name)} | {md_escape(d.location)} | {rows} | {cols} | `{d.fingerprint[:19]}…` | "
                    f"{md_escape(d.description)} |"
                )
        rep.out.append("")
        recorded_about(rep, list(rep.datasets), "dataset", "What is recorded about each dataset")
        _recipe_steps(rep)
        _bindings(rep)
        _trace(rep)


def _bindings(rep: ReportContext) -> None:
    """Which data measures which factor: each binding with how it stands (an accepted one is signed off),
    then what is recorded about each. Left out when nothing is bound. The trace from a factor through its
    output's steps to their datasets follows it (``_trace``)."""
    from latris.operations import bindings as binding_ops
    from latris.operations import provenance_view as pv

    bound = binding_ops.load(rep.paths)
    if not bound:
        return
    rep.out += ["### Data bound to factors", "", "| Binding | How it stands |", "|---------|---------------|"]
    for block in pv.blocks(bound, "binding", root=rep.paths.root):
        rep.out.append(f"| {md_escape(block.name)} | {md_escape(pv.block_standing(block, for_reader=rep.reader))} |")
    rep.out.append("")
    recorded_about(rep, bound, "binding", "What is recorded about each binding")


def _trace(rep: ReportContext) -> None:
    """Each factor traced back to its data (``operations/data_trace.py``, as `latris data trace` gives it): the
    output and column it is bound to and who accepted it, each step that leads there with its summary, code,
    review, checks, tests and latest run, the datasets at the top, and what needs a look; then the factors
    that rest on judgement alone. Left out when nothing is bound."""
    from latris.operations import data_trace

    found = data_trace.traces(rep.paths)
    if not found:
        return
    rep.out += ["### From each factor to its data", ""]
    for t in (t for t in found if t.rests_on == "data"):
        rep.out.append(f"- **{md_escape(t.factor)}** rests on data.")
        for b in t.bindings:
            accepted = f"accepted by {', '.join(b.accepted_by)}" if b.accepted else "not accepted"
            rep.out.append(f"  - {md_escape(b.statement)}: {md_escape(accepted)}.")
            rep.out += [f"    - {md_escape(_step_line(s))}" for s in b.steps]
            rep.out += [f"    - {md_escape(_dataset_line(d))}" for d in b.datasets]
        if t.concerns:
            rep.out.append("  - Needs a look: " + "; ".join(md_escape(c) for c in t.concerns) + ".")
    judged = [t.factor for t in found if t.rests_on == "judgement"]
    if judged:
        rep.out.append(f"- {', '.join(f'**{md_escape(f)}**' for f in judged)} "
                       f"{'rests' if len(judged) == 1 else 'rest'} on judgement alone: no data is bound to "
                       f"{'it' if len(judged) == 1 else 'them'}.")
    rep.out.append("")


def _step_line(s) -> str:
    """One step of a trace, in one line."""
    from latris.operations.data_trace import RECORDED_WORDS

    said = [f"step {s.recipe}/{s.name}" + (f" ({s.summary})" if s.summary else ""), s.code_words, s.origin_words,
            s.review or "unreviewed"]
    if s.checks:
        said.append("checks: " + ", ".join(
            f"{c.check} {'held' if c.passed else 'failed' if c.passed is False else 'not run'}" for c in s.checks))
    said.append("tests: " + (", ".join(f"{t.statement} ({t.words})" for t in s.tests) if s.tests else "none"))
    run = s.latest_run
    said.append("never run" if run is None else
                f"latest run {'succeeded' if run.succeeded else 'failed'}, {RECORDED_WORDS[run.recorded]}")
    return " · ".join(w for w in said if w)


def _dataset_line(d) -> str:
    """A dataset at the top of a trace, in one line."""
    from latris.operations.data_trace import CLAIMED_WORDS

    if d.name is None:
        return f"dataset {d.id}, no longer registered"
    return " · ".join(w for w in (f"dataset {d.name}, from {d.location}", f"`{d.fingerprint}`", d.origin_words,
                                  "checked" if d.checked else "unchecked", CLAIMED_WORDS) if w)


def _recipe_steps(rep: ReportContext) -> None:
    """The steps that prepare the project's data, each with how it stands: who wrote it and a person's
    review of it (how it was made, and the versions when its latest run used others); then what is
    recorded about each. Left out when the project has no recipe."""
    from latris.operations import provenance_view as pv

    steps = _steps(rep)
    if not steps:
        return
    rep.out += ["### Steps of recipes", "", "| Step | Runs | How it stands |", "|------|------|---------------|"]
    for step, block in zip(steps, pv.blocks(steps, "step", root=rep.paths.root), strict=True):
        standing = pv.block_standing(block, for_reader=rep.reader)
        rep.out.append(f"| {md_escape(block.name)} | `{step.run}` | {md_escape(standing)} |")
    rep.out.append("")
    recorded_about(rep, steps, "step", "What is recorded about each step of a recipe")


def _steps(rep: ReportContext) -> list:
    """Every step of every recipe: a step's review, the reason for it and what has been said about it sit
    with the data it prepares."""
    from latris.operations import recipes

    return [step for recipe in recipes.list_recipes(rep.paths.root) for step in recipe.steps]


def _render_contested(evidence, challenges, labels: dict[str, str], references) -> list[str]:
    """Links and factors where sources disagree or a challenge is open.

    Nothing (not even a heading) when the model has no disagreement, so
    reader packs don't carry an empty section.
    """
    against: dict[str, list[str]] = {}
    for e in evidence.citations:
        if e.target_id and e.is_against:
            against.setdefault(e.target_id, []).append(e.bibkey)
    open_challenges: dict[str, list[str]] = {}
    for c in challenges:
        if c.state == "open" and c.target_id:
            open_challenges.setdefault(c.target_id, []).append(c.statement)
    targets = sorted(set(against) | set(open_challenges), key=lambda t: (labels.get(t, t), t))  # ties by id
    if not targets:
        return []
    ref_by_key = {r.bibkey: r for r in references}

    def _cite(key: str) -> str:
        ref = ref_by_key.get(key)
        return short_citation(ref) if ref else f"`{key}`"

    out = ["## Contested links", ""]
    out.append("_Where sources disagree, or someone has challenged the link and it isn't resolved._")
    out.append("")
    for t in targets:
        out.append(f"- **{md_escape(labels.get(t, t))}**")
        for_keys = sorted(
            {e.bibkey for e in evidence.citations if e.target_id == t and not e.is_against}
        )
        if for_keys:
            out.append(f"  - For: {'; '.join(_cite(k) for k in for_keys)}")
        if t in against:
            out.append(f"  - Against: {'; '.join(_cite(k) for k in sorted(set(against[t])))}")
        for arg in open_challenges.get(t, []):
            out.append(f"  - Open challenge: {md_escape(arg)}")
    out.append("")
    return out
