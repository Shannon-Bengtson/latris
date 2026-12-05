"""`latris range`: give any model type's value a distribution, and say which ranges move together (latris#151).

One command for every type (operations/ranges.py): what a target names, and which options name it further,
is the type's own (``Formalism.range_slot``, ``Formalism.range_options``).
"""

from __future__ import annotations

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._errors import handle_cli_errors
from latris.cli._options import ORIGIN_HELP
from latris.cli._output import emit

app = typer.Typer(help="Say how uncertain a value is, for the uncertainty and sensitivity analyses.",
                  no_args_is_help=True)
console = Console()

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {"*": "formalise.ranges"}

TYPE_HELP = "The model type (default: the project's first)."
TARGET_HELP = ("The value: a fault tree's event, a bow-tie's barrier or threat, an event tree's heading or "
               "initiating event, a decision tree's terminal node, branch 'Parent -> Child' or chance node, a "
               "Markov transition 'From -> To' or state, an SD constant or stock, a Bayesian network's node "
               "(its table), an equation model's input or parameter.")
QUANTITY_HELP = ("Which of its values, where the target leaves it open. Decision tree: payoff | value | "
                 "probability | probabilities. Markov: transition | rate | shape | hazard_ratio, or a state's "
                 "cost | utility | leaving.")
GIVEN_HELP = "Event tree: the condition of a heading's probability, 'Heading=yes|no' (repeatable)."
STRATEGY_HELP = "Markov: this strategy's own value only."
ROW_HELP = "Bayesian network: one row of the table, 'Parent=state,Other=state'."


def _type(model_type: str | None) -> str:
    from latris.operations.project import active_model_type

    return active_model_type(model_type)


def _given(given: list[str]) -> list[tuple[str, str]] | None:
    cond = [tuple(x.strip() for x in g.split("=", 1)) for g in given]
    if any(len(c) != 2 for c in cond):
        raise ValueError("--given takes 'Heading=yes' or 'Heading=no'")
    return cond or None  # type: ignore[return-value]


def _options(quantity: str | None, given: list[str], strategy: str | None, row: str | None):  # noqa: ANN202
    from latris.operations.ranges import RangeOptions

    return RangeOptions(quantity=quantity, given=_given(given), strategy=strategy, row=row)


@app.command("set")
@handle_cli_errors
def set_(
    target: str = typer.Argument(..., help=TARGET_HELP),
    distribution: str | None = typer.Argument(
        None, help="beta (probabilities, utilities) | gamma (costs) | normal | lognormal | uniform | triangular | "
                   "dirichlet (a set of probabilities, or a Bayesian network's table). Optional with --n alone "
                   "(a Dirichlet) or --median and --error-factor (a lognormal)."),
    model_type: str | None = typer.Option(None, "--type", "-t", help=TYPE_HELP),
    quantity: str | None = typer.Option(None, "--quantity", "-q", help=QUANTITY_HELP),
    given: list[str] = typer.Option([], "--given", help=GIVEN_HELP),
    strategy: str | None = typer.Option(None, "--strategy", help=STRATEGY_HELP),
    row: str | None = typer.Option(None, "--row", help=ROW_HELP),
    median: float | None = typer.Option(None, "--median", help="Lognormal median (with --error-factor)."),
    error_factor: float | None = typer.Option(
        None, "--error-factor", "--ef", help="Lognormal error factor: 95th percentile ÷ median (e.g. 3, 10)."),
    mean: float | None = typer.Option(None, "--mean", help="Mean (with --sd): beta and gamma convert by the "
                                                          "method of moments."),
    sd: float | None = typer.Option(None, "--sd", help="Standard deviation (e.g. a study's standard error)."),
    min_: float | None = typer.Option(None, "--min", help="Lower bound (uniform, triangular; truncates others)."),
    mode: float | None = typer.Option(None, "--mode", help="Most likely value (triangular)."),
    max_: float | None = typer.Option(None, "--max", help="Upper bound (uniform, triangular; truncates others)."),
    alpha: float | None = typer.Option(None, "--alpha", help="Beta shape α."),
    beta: float | None = typer.Option(None, "--beta", help="Beta shape β."),
    shape: float | None = typer.Option(None, "--shape", help="Gamma shape."),
    scale: float | None = typer.Option(None, "--scale", help="Gamma scale."),
    n: float | None = typer.Option(None, "--n", help="Dirichlet: how many observations the probabilities are "
                                                    "worth (5 a rough guess, 500 a table learned from plenty "
                                                    "of data)."),
    reason: str = typer.Option("", "--rationale", help="Why this range (e.g. 'trial, 95% CI 0.04–0.08')."),
    source: str | None = typer.Option(None, "--source", help="Source ID backing the range."),
    origin: str = typer.Option("human-direct", "--origin", help=ORIGIN_HELP),
    verified: bool = typer.Option(False, "--verified", help="Mark the range as checked by a person."),
) -> None:
    """Say how uncertain a value is, as a distribution in its own units.

    The usual choices: a lognormal by its median and error factor for a
    failure probability or frequency (--median 1e-3 --error-factor 3); a beta
    for a probability or utility and a gamma for a cost, each by the mean and
    standard error a study reports (--mean 0.1 --sd 0.02); a triangular for
    a judged value (--min 90 --mode 120 --max 140). A set of probabilities
    that must sum to 1 (a chance node's branches, a state's transitions out,
    a Bayesian network's table) takes a Dirichlet worth n observations
    (--n 20). Probabilities are kept within [0, 1], and the range must
    include the current value. Setting a range replaces any earlier one.
    """
    from latris.operations import ranges

    raw = {"median": median, "error_factor": error_factor, "mean": mean, "sd": sd, "min": min_, "mode": mode,
           "max": max_, "alpha": alpha, "beta": beta, "shape": shape, "scale": scale, "n": n}
    params = {k: v for k, v in raw.items() if v is not None}
    entry, sha = ranges.set_range(_type(model_type), target, distribution, params,
                                  options=_options(quantity, given, strategy, row), rationale=reason,
                                  source_id=source, origin=origin,  # type: ignore[arg-type]
                                  checked=verified)
    pretty = ", ".join(f"{k}={v:.4g}" for k, v in entry.params.items())
    emit(entry.model_dump(mode="json"),
         human=lambda: console.print(f"[green]range[/green] {escape(target)} ~ {entry.distribution}({pretty}) · "
                                     f"commit [cyan]{sha[:10]}[/cyan]"),
         commit_sha=sha)


@app.command("clear")
@handle_cli_errors
def clear(
    target: str = typer.Argument(..., help=TARGET_HELP),
    model_type: str | None = typer.Option(None, "--type", "-t", help=TYPE_HELP),
    quantity: str | None = typer.Option(None, "--quantity", "-q", help=QUANTITY_HELP),
    given: list[str] = typer.Option([], "--given", help=GIVEN_HELP),
    strategy: str | None = typer.Option(None, "--strategy", help=STRATEGY_HELP),
    row: str | None = typer.Option(None, "--row", help=ROW_HELP),
) -> None:
    """Hold a value fixed again: remove its range, and any correlation it was in.

    Clearing a Bayesian network's table clears its rows' ranges too.
    """
    from latris.operations import ranges

    sha = ranges.clear_range(_type(model_type), target, options=_options(quantity, given, strategy, row))
    emit({"cleared": target}, human=lambda: console.print(f"[green]cleared[/green] {escape(target)} · "
                                                           f"commit [cyan]{sha[:10]}[/cyan]"), commit_sha=sha)


@app.command("list")
@handle_cli_errors
def list_(model_type: str | None = typer.Option(None, "--type", "-t", help=TYPE_HELP)) -> None:
    """List the ranges (and correlations) on a model type's values; a value not listed is held fixed."""
    from latris.operations import ranges

    data = ranges.list_ranges(_type(model_type))

    def human() -> None:
        if not data["ranges"]:
            console.print("No ranges yet. Add one with `latris range set`.")
            return
        t = Table(show_header=True, header_style="bold")
        for col in ("Value", "Which", "Distribution", "Origin", "Checked", "Reason"):
            t.add_column(col)
        for r in data["ranges"]:
            pretty = ", ".join(f"{k}={v:.4g}" for k, v in r["params"].items())
            which = r["parameter_cell_id"].split(":", 1)[-1]
            t.add_row(escape(r["label"]), escape(which), f"{r['distribution']}({pretty})", r["origin"],
                      "yes" if r["checked"] else "—", escape(r["rationale"]))
        console.print(t)
        for c in data["correlations"]:
            console.print(f"correlated: {escape(c['a_label'])} ~ {escape(c['b_label'])} (rank {c['rho']:+g})"
                          + (f" — {escape(c['rationale'])}" if c["rationale"] else ""))

    emit(data, human=human)


@app.command("correlate")
@handle_cli_errors
def correlate(
    target: str = typer.Argument(..., help="A value with a range (as `range set` names it)."),
    other: str = typer.Argument(..., help="Another value with a range."),
    rho: float = typer.Argument(0.0, help="Rank correlation, -0.99 to 0.99: positive when they rise together."),
    model_type: str | None = typer.Option(None, "--type", "-t", help=TYPE_HELP),
    quantity: str | None = typer.Option(None, "--quantity", "-q", help="The first value's quantity."),
    other_quantity: str | None = typer.Option(None, "--other-quantity", help="The second value's quantity."),
    strategy: str | None = typer.Option(None, "--strategy", help="Markov: the first value's strategy."),
    other_strategy: str | None = typer.Option(None, "--other-strategy", help="Markov: the second's strategy."),
    reason: str = typer.Option("", "--rationale", help="Why they move together (e.g. 'both from the ARC trial')."),
    source: str | None = typer.Option(None, "--source", help="Source ID backing it."),
    origin: str = typer.Option("human-direct", "--origin", help=ORIGIN_HELP),
    verified: bool = typer.Option(False, "--verified", help="Mark it as checked by a person."),
    clear_: bool = typer.Option(False, "--clear", help="Remove the correlation instead."),
) -> None:
    """Say two uncertain values move together, so the uncertainty analysis samples them together.

    Two estimates from the same study (a treatment's effect and its cost, two
    transition rates from one cohort) are rarely independent. The correlation
    is a rank correlation: each value keeps its own range, and only how their
    draws pair up changes. For the types whose uncertainty analysis honours
    it (decision trees and Markov models); global sensitivity analysis
    ignores it (its indices need independent inputs) and says so.
    """
    from latris.operations import ranges

    mt = _type(model_type)
    a = ranges.RangeOptions(quantity=quantity, strategy=strategy)
    b = ranges.RangeOptions(quantity=other_quantity, strategy=other_strategy)
    if clear_:
        sha = ranges.clear_correlation(mt, target, other, options=a, other_options=b)
        emit({"cleared": [target, other]},
             human=lambda: console.print(f"[green]cleared[/green] {escape(target)} ~ {escape(other)} · "
                                         f"commit [cyan]{sha[:10]}[/cyan]"), commit_sha=sha)
        return
    entry, sha = ranges.set_correlation(mt, target, other, rho, options=a, other_options=b, rationale=reason,
                                        source_id=source, origin=origin,  # type: ignore[arg-type]
                                        checked=verified)
    emit(entry.model_dump(mode="json"),
         human=lambda: console.print(f"[green]correlated[/green] {escape(target)} ~ {escape(other)} "
                                     f"(rank {rho:+g}) · commit [cyan]{sha[:10]}[/cyan]"), commit_sha=sha)
