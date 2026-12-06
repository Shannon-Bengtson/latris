"""``latris link``: the link that opens this model in the Latris app.

Built from the operation's spec (``operations/specs/link.py``), as the route is; this module holds how a person
reads it.
"""

from __future__ import annotations

from typing import Any

from rich.console import Console

console = Console()

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "communicate.sharing"


def show_link(share: Any) -> None:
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
