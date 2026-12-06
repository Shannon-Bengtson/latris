"""Canvas layout persistence — GET/PUT for node positions and sizes.

The layout file is gitignored by default (coordinates aren't model content),
so a PUT writes it without committing.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter

from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import dump_model, load_model_or_default
from latris.schema.layout_ui import CanvasLayout
from latris.server.deps import Root
from latris.server.routes._envelope import Response

router = APIRouter(prefix="/api/layout", tags=["layout"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "project"


class LayoutSaved(Response):
    """The layout was written."""

    status: Literal["ok"]


@router.get("")
def get_layout(root: Root) -> CanvasLayout:
    return load_model_or_default(CanvasLayout, ProjectPaths(root).canvas_layout_yaml)


@router.put("")
def put_layout(body: CanvasLayout, root: Root) -> LayoutSaved:
    dump_model(body, ProjectPaths(root).canvas_layout_yaml)
    return LayoutSaved(status="ok")
