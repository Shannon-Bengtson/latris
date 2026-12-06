"""``latris contract …`` and ``latris predict``: declare a model's inputs and outputs, then run it on values you
give. Built from the operations' specs (``operations/specs/contract.py``, ``operations/specs/predict.py``), as
the routes are; this module holds how a person reads them, and ``predict``'s ``--inputs`` file."""

from __future__ import annotations

import inspect
import json
import sys
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._errors import handle_cli_errors
from latris.cli._spec import _plain, build, command, invoke
from latris.operations.spec import OPERATIONS, load_group

app = typer.Typer(help="A model's contract: the inputs a caller may give it and the outputs it returns.",
                  no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "*": "use.contract",
    "predict": "use.prediction",
    "check": "checks",
    "diff": "versions",
}
console = Console()


def _sha(sha: str | None) -> str:
    return f"commit [cyan]{sha[:10]}[/cyan]" if sha else "no change"


def _g(x: Any) -> str:
    return "—" if x is None else f"{x:,.6g}" if isinstance(x, int | float) else str(x)


def _print_contract(d: dict[str, Any]) -> None:
    from latris.operations._units import display

    console.print(f"[bold]{escape(d['model_type'])}[/bold] contract · hash [cyan]{d['hash']}[/cyan]")
    t = Table(show_header=True, header_style="bold", title="Inputs", title_justify="left")
    for c in ("Name", "Factor", "Takes", "Default", "Valid range"):
        t.add_column(c)
    for i in d["inputs"]:
        takes = (display(i["units"]) or "a number") if i["kind"] == "value" else \
            f"{' | '.join(i['states'])} ({'set' if i['mode'] == 'set' else 'observed'})"
        bounded = i["valid_min"] is not None or i["valid_max"] is not None
        span = f"{_g(i['valid_min'])} – {_g(i['valid_max'])}" if bounded else ""
        t.add_row(i["name"], escape(i["label"] or "?"), escape(takes),
                  "required" if i["required"] else _g(i["default"]), span)
    console.print(t)
    t = Table(show_header=True, header_style="bold", title="Outputs", title_justify="left")
    for c in ("Name", "Factor", "Returns"):
        t.add_column(c)
    for o in d["outputs"]:
        returns = {"value": (display(o["units"] or "") or "a number") + (f" ({o['metric']})" if o["metric"] else ""),
                   "series": f"a series in {display(o['units'] or '') or 'numbers'}",
                   "distribution": f"the probability of {' | '.join(o['states'])}",
                   "choice": f"one of {' | '.join(o['states'])}"}[o["kind"]]
        t.add_row(o["name"], escape(o["label"] or "?"), escape(returns))
    console.print(t)
    for p in d["problems"]:
        console.print(f"[yellow]![/yellow] {escape(p)}")


def _types(r: Any) -> None:
    for t in r.available:
        console.print(f"{t}{' [green](has a contract)[/green]' if t in r.declared else ''}")


def _drafted(d: dict[str, Any], sha: str | None) -> None:
    _print_contract(d)
    console.print(f"drafted · {_sha(sha)}")


def _show(d: dict[str, Any]) -> None:
    _print_contract(d)
    p = d["provenance"]
    review = p["review"]
    # what a pipeline writes down to run exactly this: the version, the milestone, the commit, the latris
    for line in (
        f"version {review['version']!r}" if review["version"] else "",
        f"milestone {review['milestone']['name']!r} ({review['milestone']['maturity']})"
        if review["milestone"] else "",
        f"commit {(p['commit'] or '(none)')[:10]}" + (" with unsaved changes" if p["uncommitted_changes"] else "")
        + f" · written with latris {p['written_with'] or '(not recorded)'}",
    ):
        if line:
            console.print(f"[dim]{escape(line)}[/dim]", soft_wrap=True)


def _available(d: dict[str, Any]) -> None:
    for what in ("inputs", "outputs"):
        t = Table(show_header=True, header_style="bold", title=f"Possible {what}", title_justify="left")
        cells = any(r["cell"] for r in d[what])
        for c in ("Factor", *(("Cell",) if cells else ()), "What it is", "Kind", "Units / states",
                  "In the contract as"):
            t.add_column(c)
        for r in d[what]:
            t.add_row(escape(r["label"]), *((escape(r["cell"] or ""),) if cells else ()), r["role"],
                      " | ".join(r["kinds"]),
                      escape(r["units"] or " | ".join(r["states"])), ", ".join(r["in_contract"]) or "—")
        console.print(t)
    for p in d["problems"]:
        console.print(f"[yellow]![/yellow] {escape(p)}")


def _input(entry: Any, sha: str | None) -> None:
    console.print(f"[green]input[/green] {entry.name} ← {escape(entry.target_id)} · {_sha(sha)}")


def _output(entry: Any, sha: str | None) -> None:
    console.print(f"[green]output[/green] {entry.name} ← {escape(entry.target_id)} ({entry.kind}) · {_sha(sha)}")


def _removed(r: Any, sha: str | None) -> None:
    console.print(f"[green]removed[/green] {r.removed} · {_sha(sha)}")


def _checked(r: Any) -> None:
    if not r.problems:
        console.print("[green]The contract fits the model and can be run.[/green]")
    for p in r.problems:
        console.print(f"  - {escape(p)}")


def _diff(d: dict[str, Any]) -> None:
    says = {"breaking": "[red]Breaking[/red]: a caller written against the first version may fail on the second.",
            "compatible": "[green]Compatible[/green]: a caller written against the first version still works.",
            "internal": "[yellow]Internal only[/yellow]: the contract is the same, but the model behind it "
                        "changed, so the same inputs may give different outputs.",
            "same": "No change: the same contract and the same model."}[d["verdict"]]
    console.print(says)
    for line in d["breaking"]:
        console.print(f"  [red]✗[/red] {escape(line)}")
    for line in d["compatible"]:
        console.print(f"  [green]+[/green] {escape(line)}")
    if d["verdict"] in ("breaking", "compatible") and d["model_changed"]:
        console.print("  [dim]The model behind the contract changed too.[/dim]")


def _predicted(result: dict[str, Any]) -> None:
    from latris.operations._units import with_units

    t = Table(show_header=True, header_style="bold")
    t.add_column("Output")
    t.add_column("Result")
    for name, o in result["outputs"].items():
        if "value" in o:
            shown = "—" if o["value"] is None else with_units(_g(o["value"]), o["units"] or "dimensionless")
        elif "series" in o:
            s = o["series"]
            shown = (f"{len(s['values'])} points, {_g(s['values'][0])} → "
                     f"{with_units(_g(s['values'][-1]), o['units'] or 'dimensionless')} over {_g(s['times'][-1])} "
                     f"{s['time_units']}")
        elif "choice" in o:
            shown = str(o["choice"])
        else:
            shown = ", ".join(f"{k} {v:.1%}" for k, v in o["distribution"].items())
        t.add_row(f"{name}\n[dim]{escape(o['label'] or '')}[/dim]", escape(shown))
    console.print(t)
    using = ", ".join(f"{n} = {with_units(_g(v['value']), v['units'] or 'dimensionless')}" + (
        "" if v["source"] == "given" else f" ({v['source']})") for n, v in result["inputs"].items()
                      if v["value"] is not None)
    if using:
        console.print(f"[dim]with {escape(using)}[/dim]")
    for w in result["warnings"]:
        console.print(f"[yellow]![/yellow] {escape(w)}")
    for w in result["testing"]["warnings"]:
        console.print(f"[yellow]![/yellow] {escape(w)}")
    console.print(f"[dim]Tests: {escape(result['testing']['summary'])}[/dim]")
    p = result["provenance"]
    review = p["review"]
    stood = (review["milestone"] or {}).get("maturity") or review["maturity"]
    console.print(f"[dim]{escape(p['project'] or '')} at commit {(p['commit'] or '(none)')[:10]}"
                  + (f" ({escape(p['ref'])})" if p["ref"] else "") + f", contract {p['contract_hash']}"
                  + (f", {stood}" if stood else "")
                  + (f", written with latris {p['written_with']}" if p["written_with"] else "")
                  + ". Nothing was recorded.[/dim]")


command(app, "contract.types", human=_types)
command(app, "contract.init", human=_drafted)
command(app, "contract.show", human=_show)
command(app, "contract.available", human=_available)
command(app, "contract.input", human=_input)
command(app, "contract.output", human=_output)
command(app, "contract.remove", human=_removed)
command(app, "contract.check", human=_checked)
command(app, "contract.diff", human=_diff)


def _read_inputs(path: str) -> dict[str, Any]:
    text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    loaded = json.loads(text)
    if not isinstance(loaded, dict):
        raise ValueError("the inputs file must hold one JSON object: {name: value}")
    return loaded


def _predict_command() -> Any:
    """``latris predict``: the operation's command, plus ``--inputs`` (a JSON file, or - for stdin), read here
    because a route has no file to read; ``--set`` wins over the file."""
    load_group("predict")
    op = OPERATIONS["predict"]
    base = build(op, human=_predicted, module=__name__)
    from_file = inspect.Parameter(
        "inputs_file", inspect.Parameter.KEYWORD_ONLY, annotation=str,
        default=typer.Option(None, "--inputs", "-i", help="A JSON file of inputs {name: value}, or - for stdin."))

    def callback(**kwargs: Any) -> None:
        path = kwargs.pop("inputs_file", None)
        given = {k: _plain(v) for k, v in kwargs.items() if v is not None}
        if path:
            parsed: Any = op.inputs(inputs=given.get("inputs") or [])
            given["inputs"] = {**_read_inputs(path), **parsed.inputs}
        invoke(op, given, human=_predicted)

    callback.__signature__ = inspect.Signature([*base.__signature__.parameters.values(), from_file])  # type: ignore[attr-defined]
    for attr in ("__name__", "__qualname__", "__module__", "__doc__", "__latris_place__", "__latris_operation__"):
        setattr(callback, attr, getattr(base, attr))
    return handle_cli_errors(callback)


predict = _predict_command()
