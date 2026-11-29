from __future__ import annotations

import typer
from rich.console import Console

from latris.cli._errors import handle_cli_errors
from latris.cli._output import emit
from latris.operations import share_link as link_ops
from latris.operations.capabilities import WHAT_YOU_GET_WHERE

console = Console()


@handle_cli_errors
def link(
    model_type: str = typer.Option(None, "--model-type", "-m", help="Model type to carry (default: the first chosen)."),
    app_url: str = typer.Option(None, "--app-url", help="Latris app address (default https://app.latris.app)."),
) -> None:
    """Print a link that opens this model in the Latris app (made offline).

    The model travels inside the link, so making it needs no network and
    uploads nothing; opening it needs app.latris.app. Give the link to the
    person: it opens as a report with the full Latris figure that they can
    share, and save to a free account to get the editor and a Word report.

    Which link to share: this one never stops working (opening it again
    shows the same model). The report page it opens has a short address
    that lasts 30 days unless the model is saved; saving keeps the model
    and gives a short link that doesn't expire.
    """
    share = link_ops.make_link(model_type=model_type, app_url=app_url)

    def human() -> None:
        console.print(share.url, markup=False, highlight=False, soft_wrap=True)
        console.print(
            f"\n[dim]{share.factors} factors, {share.links} links. This link is the shareable report: give it "
            "to the person as it is — no wrapper page or separate document needed. It opens the interactive "
            "report (figure, result charts, interpretation); saving it to a free account adds the editor, "
            "Word, a review pack and the scrollytelling story. Nothing was uploaded — the model is inside the "
            "link; opening it needs app.latris.app.\n"
            "Which link to share: this one keeps working. The report page it opens has a short address that "
            "lasts 30 days unless the model is saved; saving gives a short link that doesn't expire.[/dim]"
        )
        for what in share.left_out:
            console.print(f"[yellow]To fit, the link leaves out {what}; the copy shows those as unchecked. "
                          "Share the project itself with `latris sync share` to keep them.[/yellow]")
        if share.long:
            console.print(
                f"[yellow]The link is long ({share.chars} characters). If the chat cuts it off, "
                "or an email or document may break it, open it once and save the model to get a short link."
                "[/yellow]"
            )

    emit(
        {"url": share.url, "chars": share.chars, "factors": share.factors, "links": share.links, "long": share.long,
         "left_out": list(share.left_out), "note": WHAT_YOU_GET_WHERE["link_is_the_report"]},
        human=human,
    )


# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "communicate.sharing"
