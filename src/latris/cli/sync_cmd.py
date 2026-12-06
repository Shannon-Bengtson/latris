"""``latris sync …``: the project's remote and sharing. The commands that read local state or ask the control
plane are built from the operations' specs (``operations/specs/sync.py``), as their routes are; this module
holds how a person reads them.

Hand-written, and why: ``login`` takes two calls and a code from an email; ``push``, ``pull``, ``fetch``,
``share`` and ``clone`` are network sync against the remote (``clone`` writes a new folder on this machine);
``link`` changes the shared project's report link for everyone who has it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.markup import escape

from latris.cli._errors import handle_cli_errors
from latris.cli._output import emit
from latris.cli._spec import command
from latris.operations import sync as ops

app = typer.Typer(help="Sync the project with a remote (push, pull, fetch).", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "*": "project",
    "link": "communicate.sharing",
}
console = Console()

# The real public control plane and the real public hosted app — both
# overridable for anyone self-hosting either. Backend code never hardcodes
# either domain; these are purely CLI-default conveniences.
DEFAULT_SERVER_URL = "https://sync.latris.app"
DEFAULT_APP_URL = "https://app.latris.app"


def _status(s: dict[str, Any]) -> None:
    if not s["url"]:
        console.print(f"[dim](no '{escape(s['remote'])}' remote configured)[/dim]")
        console.print(f"branch: [cyan]{escape(s['branch'])}[/cyan]")
        return
    console.print(f"remote [cyan]{escape(s['remote'])}[/cyan]: {escape(s['url'])}")
    console.print(f"branch: [cyan]{escape(s['branch'])}[/cyan]")
    if s["ahead"] is None:
        console.print("[dim]no upstream tracking yet — push to establish it[/dim]")
    else:
        console.print(f"ahead [green]{s['ahead']}[/green] · behind [yellow]{s['behind']}[/yellow] (since last fetch)")
    if s["uncommitted"]:
        console.print("[yellow]uncommitted changes in the working tree[/yellow]")
    if s.get("has_conflict"):
        console.print("[red]a merge conflict is waiting to be resolved[/red]")


def _remote(r: Any) -> None:
    if r.url:
        console.print(f"[cyan]{escape(r.name)}[/cyan] → {escape(r.url)}")
    else:
        console.print(f"[dim](no '{escape(r.name)}' remote — set one with `latris sync remote <url>`)[/dim]")


def _projects(found: Any) -> None:
    if not found.projects:
        console.print("[dim](no shared projects: `latris sync share` puts one online)[/dim]")
    for p in found.projects:
        console.print(f"{escape(p.get('name') or '')}  [dim]{p['id']} · {p.get('role') or ''}[/dim]")


def _members(found: Any) -> None:
    if not found.members:
        console.print("[dim](no members recorded: the project isn't shared, or `latris sync share` it)[/dim]")
    for m in found.members:
        console.print(f"{escape(m.actor.name)} {escape(m.actor.email or '')}  [dim]{m.role}[/dim]")


def _report_link(link: Any) -> None:
    if link.report_url:
        pack = f" ({link.report_pack})" if link.report_pack else ""
        console.print(f"report link{pack}: {link.report_url}")
    else:
        console.print("[dim](no report link: `latris sync link on` turns one on)[/dim]")


command(app, "sync.status", human=_status)
command(app, "sync.remote", human=_remote)
command(app, "sync.projects", human=_projects)
command(app, "sync.members", human=_members)
command(app, "sync.report-link", human=_report_link)


@app.command("push")
@handle_cli_errors
def push(
    remote: str = typer.Option("origin", "--remote", "-r", help="Remote name."),
) -> None:
    """Push the current branch to the remote."""
    sha = ops.push(remote=remote)
    console.print(f"[green]pushed[/green] to [cyan]{remote}[/cyan] · HEAD [cyan]{sha[:10]}[/cyan]")


@app.command("pull")
@handle_cli_errors
def pull(
    remote: str = typer.Option("origin", "--remote", "-r", help="Remote name."),
) -> None:
    """Fetch and merge changes from the remote."""
    sha = ops.pull(remote=remote)
    console.print(f"[green]pulled[/green] from [cyan]{remote}[/cyan] · HEAD [cyan]{sha[:10]}[/cyan]")


@app.command("fetch")
@handle_cli_errors
def fetch(
    remote: str = typer.Option("origin", "--remote", "-r", help="Remote name."),
) -> None:
    """Fetch refs from the remote without merging."""
    ops.fetch(remote=remote)
    console.print(f"[green]fetched[/green] from [cyan]{remote}[/cyan]")


@app.command("login")
@handle_cli_errors
def login(
    email: str = typer.Option(..., "--email", help="Account email."),
    code: str = typer.Option(None, "--code", help="The one-time code emailed to you. Omit to request one."),
    server: str = typer.Option(DEFAULT_SERVER_URL, "--server", help="Control-plane server URL."),
    device: str = typer.Option("Latris CLI", "--device", help="Label shown for this login in account settings."),
    intent: str = typer.Option("auto", "--intent", help="auto | signin | signup."),
    first_name: str = typer.Option(None, "--first-name", help="Only used when creating a new account."),
    last_name: str = typer.Option(None, "--last-name", help="Only used when creating a new account."),
    organisation: str = typer.Option(None, "--organisation", help="Only used when creating a new account."),
    country: str = typer.Option(None, "--country", help="Only used when creating a new account."),
    role: str = typer.Option(None, "--role", help="Only used when creating a new account."),
    industry: str = typer.Option(None, "--industry", help="Only used when creating a new account."),
) -> None:
    """Sign in (or create an account) on the Latris control plane.

    Two calls: first without --code to get one emailed to you, then again
    with --code to finish. Lets an agent carry a human through sign-in —
    run this, relay "what code did you get?" to them, then run it again.
    """
    if code is None:
        ops.login_request_code(server, email, intent)
        console.print(f"[green]code sent[/green] to [cyan]{email}[/cyan] — check your inbox, then run:")
        console.print(f'  latris sync login --email {email} --code <the code>')
        return
    account = ops.login_verify(
        server, email, code, device,
        intent=intent, first_name=first_name, last_name=last_name,
        organisation=organisation, country=country, role=role, industry=industry,
    )
    console.print(f"[green]signed in[/green] as {account.get('display_name')} <{account['email']}>")
    console.print('[dim]next: `latris sync share "<project name>"` to put a project online, or '
                  '`latris sync clone "<project name>"` to get one that is shared with you[/dim]')


@app.command("share")
@handle_cli_errors
def share(
    name: str = typer.Argument(..., help="Name for the shared project."),
    app_url: str = typer.Option(DEFAULT_APP_URL, "--app-url", help="Hosted app URL to show in the confirmation."),
) -> None:
    """Share this project to the control plane so others can view/collaborate online.

    Requires `latris sync login` first. Creates a remote project, wires it
    as the git remote, and pushes — then prints the link to open it in the
    hosted app.
    """
    account = ops.current_account()
    proj = ops.share(name)
    console.print(f'[green]shared[/green] "{name}" ({proj["id"]})')
    email_hint = f" (sign in with {account['email']})" if account else ""
    console.print(f"[dim]open in the app:[/dim] {app_url}/{email_hint}")
    if proj.get("report_url"):
        console.print(f"[dim]report link:[/dim] {proj['report_url']}")


@app.command("clone")
@handle_cli_errors
def clone(
    project: str = typer.Argument(..., help="The shared project: its name or its id (`latris sync projects`)."),
    folder: Path = typer.Argument(None, help="Where to put it (default: a folder named after the project)."),
) -> None:
    """Get a project that is shared with you, as a folder on this machine.

    Requires `latris sync login` first. What arrives is an ordinary Latris
    project (a git repository) with every published version and milestone, so
    `latris predict --version … --milestone …` and `latris.load(folder, …)` work
    on it straight away, and `latris sync pull` brings it up to date.
    """
    proj, dest = ops.clone_named(project, folder)
    emit(
        {"project": proj, "path": str(dest)},
        human=lambda: console.print(f'[green]cloned[/green] "{escape(proj["name"])}" ({proj["id"]}) → {dest}'),
    )


@app.command("link")
@handle_cli_errors
def link(
    state: str = typer.Argument(..., help="on | off"),
    pack: str = typer.Option(None, "--pack", "-p", help="Report pack the link shows (default: client)."),
) -> None:
    """Turn the project's public report link on or off (owner only).

    Anyone with the link can read the report (no sign-in); it isn't indexed by
    search engines. Turning it off and on again issues a new link.
    """
    if state not in {"on", "off"}:
        raise ValueError("state must be 'on' or 'off'")
    result = ops.set_report_link(state == "on", pack=pack)
    url = result.get("report_url")
    emit(
        result,
        human=lambda: console.print(
            f"[green]report link on[/green] ({result.get('report_pack')}): {url}" if url
            else "[green]report link off[/green]"
        ),
    )
