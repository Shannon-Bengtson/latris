"""The sections about who decided what: assumptions, decisions, sign-offs, sessions, questions, exclusions,
predictions and challenges."""

from __future__ import annotations

from typing import Any

from latris.exporters._format import actor_name as _actor_name
from latris.exporters.report.context import (
    ReportContext,
    about_target,
    entry_author,
    entry_byline,
    is_meta_question,
    md_escape,
    raised_by,
    still_standing,
)
from latris.schema.ids import id_timestamp


def section_assumptions(rep: ReportContext) -> None:
    if rep.include("assumptions"):
        rep.out.append("## Assumptions")
        rep.out.append("")
        assumptions = still_standing(rep, rep.assumptions)
        if not assumptions:
            rep.out.append("_None._")
        else:
            for a in assumptions:
                why = a.rationale
                rationale = f" — _{why}_" if why else ""
                rep.out.append(
                    f"- **{md_escape(a.statement)}**{about_target(rep, a.target_id)}{rationale}"
                    + entry_byline(rep, a)
                )
        rep.out.append("")


def section_decisions(rep: ReportContext) -> None:
    if rep.include("decisions"):
        rep.out.append("## Decisions")
        rep.out.append("")
        decisions = still_standing(rep, rep.decisions)
        if not decisions:
            rep.out.append("_None._")
        else:
            for d in decisions:
                rep.out.append(
                    f"- **{md_escape(d.statement)}**{about_target(rep, d.target_id)} — _{d.rationale}_"
                    + entry_byline(rep, d)
                )
        rep.out.append("")


def _signoff_standing(rep: ReportContext, signoff: Any) -> str:
    """What to add to a sign-off that no longer stands: it was taken back, or what it covered has changed."""
    if signoff.closed is not None:
        return f" _(withdrawn by {_actor_name(signoff.closed.author)}, {signoff.closed.at.date().isoformat()})_"
    from latris.operations.maturity import signoff_fingerprint

    covered = signoff_fingerprint(signoff.target_id, rep.paths)
    if signoff.fingerprint and signoff.fingerprint != covered:
        what = "the model" if signoff.target_id is None else "what it covers"
        return f" _(given for an earlier state: {what} has changed since)_"
    return ""


def section_signoffs(rep: ReportContext) -> None:
    if rep.include("signoffs"):
        rep.out.append("## Sign-offs")
        rep.out.append("")
        if not rep.signoffs:
            rep.out.append("_None._")
        else:
            for s in rep.signoffs:
                notes = f" — _{s.rationale}_" if s.rationale else ""
                tests = f" Tests when it was given: {md_escape(s.tests)}" if s.tests else ""
                rep.out.append(
                    f"- **{s.role}** on _{md_escape(s.statement)}_ — "
                    f"{_actor_name(s.author)}, {s.signed_at.date().isoformat()}"
                    f"{notes}{_signoff_standing(rep, s)}{tests}"
                )
        rep.out.append("")


def _session_line(s: Any, answered: int) -> str:
    """One session in a line: when, what, who ran it, and how much was said. Who took part is shown as the
    session allows (``report.participants``): names, labels, or only how many."""
    shown = s.report.participants
    if (shown == "names" and s.people == "named") or (shown == "labels" and s.people == "labelled"):
        who = ", ".join(p.called for p in s.participants) or "nobody listed"
    else:
        who = f"{len(s.participants)} participant{'' if len(s.participants) == 1 else 's'}"
    days = ", ".join(d.isoformat() for d in s.dates)
    return (f"- **{days}** — {s.title} ({s.protocol}; facilitated by {s.facilitator.name}; {who}; "
            f"{len(s.activities)} activit{'y' if len(s.activities) == 1 else 'ies'}; {answered} "
            f"answer{'' if answered == 1 else 's'}; {s.phase})")


def section_sessions(rep: ReportContext) -> None:
    if rep.include("sessions"):
        rep.out.append("## Sessions")
        rep.out.append("")
        if not rep.sessions:
            rep.out.append("_None._")
        else:
            for s in rep.sessions:
                rep.out.append(_session_line(s, rep.session_answers.get(s.id, 0)))
        rep.out.append("")


_CHECKPOINT_NAMES = {
    "framing": "Framing — the decision, the reader, the expected answer",
    "structure": "Structure — what's in the map, and what can be changed",
    "values": "Values — the estimates the answer depends on most",
    "surprise": "Surprise — the result against what was expected",
    "testing": "Testing — what failed, and the tests nobody had confirmed",
    "audience": "Audience — who the report is written for",
}


def section_person_input(rep: ReportContext) -> None:
    """What the person said at each checkpoint of an AI-built model — answered, skipped, or never asked.

    Says nothing for a model a person built (no checkpoint applied and none was recorded)."""
    if not rep.include("person_input"):
        return
    from latris.operations.checkpoints import checkpoint_report

    report = checkpoint_report(root=rep.paths.root)
    if all(s.state == "not_needed" for s in report.checkpoints) and not any(s.entry for s in report.checkpoints):
        return
    intro = [
        "_An AI built this model, stopping at each phase to check with the person who asked for it. This is "
        "what they said — their words as relayed, not a sign-off — and where the AI carried on without them._",
        "",
    ]
    rep.out += ["## What the person reviewed", "", *intro]
    if rep.detail_last:
        # A reader outside the work is told what the person said, and how many checkpoints passed without
        # them; each checkpoint's own line is in the appendix, where the structure places this chunk.
        rep.out += [*_checkpoints_in_short(report.checkpoints), ""]
        rep.begin("person_input_detail")
        rep.out += ["## What the person reviewed, checkpoint by checkpoint", "", *intro]
    rep.out += [*(_checkpoint_line(s) for s in report.checkpoints), ""]


def _checkpoint_line(s: Any, *, skipped: str = "not asked") -> str:
    name = _CHECKPOINT_NAMES[s.id]
    e = s.entry
    if s.state == "answered" and e is not None:
        via = f" via {e.agent}" if e.agent else ""
        return (f"- **{name}:** “{md_escape(e.answers or '')}”  "
                f"_{_actor_name(e.author)}{via}, {e.at.date().isoformat()}_")
    if s.state == "skipped" and e is not None:
        return f"- **{name}:** {skipped} — {md_escape(e.rationale or '')}"
    if s.state == "not_asked":
        return f"- **{name}:** not asked — the person asked the AI to just build."
    if s.state == "open":
        return f"- **{name}:** not asked yet."
    if s.state == "not_needed" and s.id == "framing":
        return f"- **{name}:** on record (above)."
    return f"- **{name}:** not reached."


_NUMBER_WORDS = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")


def _in_words(n: int) -> str:
    return _NUMBER_WORDS[n] if n < len(_NUMBER_WORDS) else str(n)


def _checkpoints_in_short(checkpoints: list[Any]) -> list[str]:
    """The checkpoints for a reader outside the work: the ones the person answered or had skipped, each
    named, and the rest as one count. One line when the person was asked at none."""
    said = [s for s in checkpoints if s.state in ("answered", "skipped") and s.entry is not None]
    # The framing of a model whose question, reader and expectation the person wrote themselves.
    on_record = [s for s in checkpoints if s.state == "not_needed" and s.id == "framing"]
    rest = len(checkpoints) - len(said) - len(on_record)
    if not said:
        if on_record:
            return ["The framing (the decision, the reader and the expected answer) is on record above. The "
                    f"author was not asked to review at any of the other {_in_words(rest)} checkpoints."]
        return [f"The author was not asked to review at any of the {_in_words(rest)} checkpoints."]
    out = [_checkpoint_line(s, skipped="skipped") for s in checkpoints if s in said or s in on_record]
    if rest:
        out += ["", "The author was not asked to review at the other checkpoint." if rest == 1 else
                f"The author was not asked to review at the other {_in_words(rest)} checkpoints."]
    return out


def section_questions(rep: ReportContext) -> None:
    if rep.include("questions"):
        rep.out.append("## Open questions")
        rep.out.append("")
        open_qs = [q for q in rep.questions if q.stands]
        # Defensive filter: drop prompt-engineering meta-questions that
        # leaked from RaiseQuestions / SuggestCitations (a 4DWW capability
        # bug). These are tooling concerns, not project concerns, and
        # should never reach a partner-facing report.
        open_qs = [q for q in open_qs if not is_meta_question(q.statement)]
        if not open_qs:
            rep.out.append("_None._")
        else:
            for q in open_qs:
                rep.out.append(
                    f"- {md_escape(q.statement)}{about_target(rep, q.target_id)} _({raised_by(q)}, "
                    f"{id_timestamp(q.id).date().isoformat()})_"
                )
        rep.out.append("")


def section_exclusions(rep: ReportContext) -> None:
    if rep.include("exclusions"):
        rep.out.append("## Exclusions")
        rep.out.append("")
        exclusions = still_standing(rep, rep.exclusions)
        if not exclusions:
            rep.out.append("_None._")
        else:
            for e in exclusions:
                rep.out.append(f"- **{md_escape(e.statement)}** — _{e.rationale}_" + entry_byline(rep, e))
        rep.out.append("")


def section_predictions(rep: ReportContext) -> None:
    if rep.include("predictions"):
        # Claims about the world written down before the outcome is known: the Test stage's last step.
        rep.out.append("## Tests against outcomes")
        rep.out.append("")
        if not rep.predictions:
            rep.out.append("_None recorded._")
        else:
            from latris.operations import outcomes

            found = outcomes.scored(root=rep.paths.root)
            rep.out += [outcomes.summary(found), ""]
            for s in found:
                p = s.prediction
                due = f"; due {p.due.isoformat()}" if p.due else ""
                late = "; **past its due date, no outcome recorded**" if s.overdue else ""
                rep.out.append(
                    f"- **{md_escape(p.statement)}**"
                    + (f" ({md_escape(s.claim)})" if s.claim else "")
                    + f" _(horizon: {p.horizon}{due}; status: {p.resolution}{late})_  "
                    f"_by {_actor_name(p.author)}{' (written by an AI: ' + p.agent + ')' if p.agent else ''}, "
                    f"{id_timestamp(p.id).date().isoformat()}_"
                )
                if p.resolution != "pending":
                    who = _actor_name(p.resolved_by) if p.resolved_by else ""
                    when = p.resolved_at.date().isoformat() if p.resolved_at else ""
                    if who and p.resolved_agent:
                        who = f"an AI ({p.resolved_agent}) for {who}"
                    by = f" Recorded by {who}, {when}." if who else ""
                    said = (s.found[:1].upper() + s.found[1:] + ".") if s.found else ""
                    notes = md_escape(p.resolution_notes.rstrip(".") + ".") if p.resolution_notes else ""
                    rep.out.append(f"  - {' '.join(x for x in (said, notes.strip(), by.strip()) if x)}")
        rep.out.append("")


def section_challenges(rep: ReportContext) -> None:
    if rep.include("challenges"):
        rep.out.append("## Challenges")
        rep.out.append("")
        if not rep.challenges:
            rep.out.append("_None raised._")
        else:
            open_cs = [c for c in rep.challenges if c.state == "open"]
            closed_cs = [c for c in rep.challenges if c.state != "open"]
            rep.out.append("### Open")
            rep.out.append("")
            if not open_cs:
                rep.out.append("_None._")
            else:
                for c in open_cs:
                    target_label = rep.labels.get(c.target_id, c.target_id)
                    attr = f"/{c.attribute}" if c.attribute else ""
                    rep.out.append(
                        f"- **{target_label}{attr}**: {md_escape(c.statement)}  "
                        f"_({raised_by(c, 'opened by')}, "
                        f"{id_timestamp(c.id).date().isoformat()})_"
                    )
            rep.out.append("")
            rep.out.append("### Resolved")
            rep.out.append("")
            if not closed_cs:
                rep.out.append("_None._")
            else:
                for c in closed_cs:
                    target_label = rep.labels.get(c.target_id, c.target_id)
                    attr = f"/{c.attribute}" if c.attribute else ""
                    rationale = f" — _{c.closed.rationale}_" if c.closed.rationale else ""
                    rep.out.append(
                        f"- **{target_label}{attr}** → `{c.state}`"
                        f"{rationale}  _({md_escape(c.statement)}, "
                        f"{entry_author(c)}, "
                        f"{id_timestamp(c.id).date().isoformat()})_"
                    )
            rep.out.append("")
