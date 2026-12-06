"""Project foundation routes: built from the operations' specs (``operations/specs/project.py``), as the
``project`` commands are."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("project")
