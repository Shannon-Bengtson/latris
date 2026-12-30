"""Export endpoints — Markdown and DOT (text, for a download), and the build spec (JSON, from its operation).

The polished formats (Word, review pack, story HTML) are served by the
Latris app through the server plugin hook, at /api/export/word,
/api/export/review and /api/story/export."""

from __future__ import annotations

from fastapi import APIRouter, Query
from fastapi.responses import PlainTextResponse

from latris.exporters import dot as dot_exporter
from latris.exporters import markdown as md_exporter
from latris.repo.layout import ProjectPaths
from latris.server.deps import Root
from latris.server.routes._spec import router as spec_router

router = APIRouter(tags=["export"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "export_markdown": "communicate.report",
    "export_dot": "communicate.diagram",
}

# `GET /api/export/spec` is built from its operation's spec (operations/specs/export.py), as `latris export spec` is.
router.include_router(spec_router("export"))


class MarkdownResponse(PlainTextResponse):
    """A Markdown document."""

    media_type = "text/markdown"


@router.get("/api/export/markdown", response_class=MarkdownResponse)
def export_markdown(
    root: Root,
    sections: list[str] | None = Query(default=None, description="The sections to keep (`GET /api/export/sections` "
                                       "lists them); their order changes nothing. A name that is no section is "
                                       "refused."),
    pack: str | None = Query(default=None, description="The pack the report is written as. With `sections`, the "
                             "pack's report holding those sections."),
    model_type: str | None = Query(default=None),
) -> PlainTextResponse:
    """The report as Markdown, laid out under its major sections: a pack's, a pack's with the sections named,
    or those sections in the technical form. With neither, every section in turn. With no `model_type`, the
    whole model.

    It makes no AI call: the structure and history text is the plain wording worked out from the model, as
    the shared page and the chat connector give it, so a download reads the same wherever it comes from and
    every time (what an AI helped write in Interpret, and a person kept, is in it as it was saved)."""
    paths = ProjectPaths(root)
    content = md_exporter.render(paths, pack=pack, sections=sections, model_type=model_type, ai=False)
    return MarkdownResponse(content)


@router.get("/api/export/dot", response_class=PlainTextResponse)
def export_dot(root: Root, view: str = "system_map") -> PlainTextResponse:
    paths = ProjectPaths(root)
    content = dot_exporter.render(paths, view=view)
    return PlainTextResponse(content, media_type="text/plain")
