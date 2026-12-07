"""Route built from the operation's spec (``operations/specs/import.py``), as ``latris import`` is: a model
from a file in another tool's format, in one commit (``dry_run``: what it would do, changing nothing)."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("import")
