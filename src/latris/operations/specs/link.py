"""The link that opens the model in the Latris app (``latris link``, ``GET /api/link``), made offline."""

from __future__ import annotations

from pydantic import BaseModel

from latris.operations.spec import OpContext, Opt, operation


class LinkInput(BaseModel):
    model_type: str | None = Opt(None, "--model-type", "-m", help="Model type to carry (default: the first chosen).")
    app_url: str | None = Opt(None, "--app-url", help="Latris app address (default https://app.latris.app).")


class SharedLink(BaseModel):
    url: str
    chars: int
    factors: int
    links: int
    long: bool  # long enough that a chat or an email may break it
    left_out: list[str]  # what the link had to leave out to fit, in words
    note: str  # what opening it gives the person


@operation("link", cli="link", route=("GET", "/api/link"), step="communicate.sharing", output=SharedLink,
           examples=[{}, {"app_url": "https://example.org"}])
def link(inp: LinkInput, ctx: OpContext) -> SharedLink:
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
    from latris.operations import share_link
    from latris.operations.capabilities import WHAT_YOU_GET_WHERE

    share = share_link.make_link(model_type=inp.model_type, app_url=inp.app_url, root=ctx.root)
    return SharedLink(url=share.url, chars=share.chars, factors=share.factors, links=share.links, long=share.long,
                      left_out=list(share.left_out), note=WHAT_YOU_GET_WHERE["link_is_the_report"])
