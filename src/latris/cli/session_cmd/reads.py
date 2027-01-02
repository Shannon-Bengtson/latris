"""How the session commands' results read to a person. Each function is named for its command."""

from __future__ import annotations

from typing import Any

from rich.console import Console
from rich.markup import escape

from latris.operations.sessions import answer_words as _said

_console = Console()


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def _asked(ask: Any, names: dict[str, str]) -> str:
    if ask.structure:
        return "the model's structure"
    if ask.question is not None:
        return str(ask.question)
    return f"{names.get(ask.target_id, ask.target_id) if ask.target_id else 'the model'} ({ask.attribute})"


def start(session: Any, sha: str | None) -> None:
    _console.print(f"[green]started session[/green] {escape(session.title)} [cyan]{session.id}[/cyan] "
                   f"({session.people}, {len(session.participants)} participants){_sha(sha)}")


def activity(session: Any, sha: str | None) -> None:
    added = session.activities[-1]
    _console.print(f"[green]added activity[/green] {len(session.activities)}. {escape(added.title)} "
                   f"[cyan]{added.id}[/cyan] ({added.entry}, {added.form}){_sha(sha)}")


def reveal(session: Any, sha: str | None) -> None:
    _console.print(f"[green]revealed[/green] · `latris session show` now shows what was said{_sha(sha)}")


def answer(entry: Any, sha: str | None) -> None:
    relayed = f" · relayed by {escape(entry.agent)}, unchecked" if entry.agent else ""
    _console.print(f"[green]recorded answer[/green] [cyan]{entry.id}[/cyan]{relayed}{_sha(sha)}")


def close(session: Any, sha: str | None) -> None:
    _console.print(f"[green]closed session[/green] {escape(session.title)}{_sha(sha)}")


def list(lines: Any) -> None:  # noqa: A001 - named for its command
    if not lines:
        _console.print("[dim](no sessions)[/dim]")
        return
    for s in lines:
        days = ", ".join(str(d) for d in s.dates)
        _console.print(f"[bold]{escape(s.title)}[/bold]  {s.phase} · {days} · {s.protocol} · {s.people} · "
                       f"{s.participants} participants · {s.activities} activities · {s.answered} answers  "
                       f"[cyan]{s.id}[/cyan]", highlight=False)


def show(shown: Any) -> None:
    s = shown.session
    out = _console.print
    out(f"[bold]{escape(s.title)}[/bold]  [cyan]{s.id}[/cyan]", highlight=False)
    out(f"{s.phase} · {', '.join(str(d) for d in s.dates)} · protocol: {escape(s.protocol)} · facilitator: "
        f"{escape(s.facilitator.name)}", highlight=False)
    out(f"people: {s.people} · a report may show participants as {s.report.participants}, answers as "
        f"{s.report.answers}", highlight=False)
    if s.consent:
        until = f" · answers can be withdrawn until {s.consent.withdraw_until}" if s.consent.withdraw_until else ""
        named = "may" if s.consent.named else "may not"
        out(f"consent: {escape(s.consent.terms)} · participants {named} be named in outputs{until}", highlight=False)
    if s.notes or s.notes_file:
        out(f"notes: {escape(s.notes or s.notes_file)}", highlight=False)
    called = {p.id: p.called for p in s.participants}
    for p in s.participants:
        more = ", ".join(x for x in (p.affiliation, p.credentials, p.role) if x)
        out(f"  • {escape(p.called)}" + (f" ({escape(more)})" if more else ""), highlight=False)
    for n, (act, said) in enumerate(zip(s.activities, shown.answers, strict=True), 1):
        entered = act.entry + (f", revealed {act.revealed_at:%Y-%m-%d}" if act.revealed_at else "")
        whose = "each a participant's" if act.attributed else "the group's"
        out(f"\n[bold]{n}. {escape(act.title)}[/bold]  [cyan]{act.id}[/cyan]", highlight=False)
        out(f"   round {act.round} · entered {entered} · answers are {whose} · form: {act.form} · reasons: "
            f"{act.reasons} · rule: {escape(act.rule)}", highlight=False)
        for ask in act.asks:
            out(f"   asks: {escape(_asked(ask, shown.names))}", highlight=False)
        if said.hidden:
            out(f"   {said.answered} answers from {said.participants} participants, not revealed yet",
                highlight=False)
            continue
        for c in said.contributions:
            who = called.get(c.participant_id, "the group") if c.participant_id else "the group"
            words = f" “{escape(c.statement)}”" if c.statement else ""
            why = f" because {escape(c.rationale)}" if c.rationale else ""
            state = f" [dim]({c.closed.outcome})[/dim]" if c.closed else ""
            relayed = ""
            if c.agent and not c.checked:
                relayed = f" [yellow](relayed by {escape(c.agent)}, unchecked)[/yellow]"
            given = _said(c.answer, lambda i: shown.names.get(i, i))
            out(f"   - {escape(who)}: {escape(given)}{words}{why}{state}{relayed}", highlight=False)
    if shown.log is not None:
        out("\n[bold]Log[/bold]")
        for line in shown.log:
            out(f"  {line.sha[:10]}  {line.at[:10]}  {escape(line.author)}  {escape(line.subject)}", highlight=False)
