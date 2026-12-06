"""Routes built from the operations' specs (``operations/specs/view.py``, ``operations/specs/mapping.py``), as
the ``view`` and ``mapping`` commands are: a model type's view, its attributes and roles, and which factors
and links are in it."""

from __future__ import annotations

from fastapi import APIRouter

from latris.server.routes._spec import router as spec_router

router = APIRouter()
router.include_router(spec_router("mapping"))  # /api/views/mappings… before /api/views/{model_type}…
router.include_router(spec_router("view"))
