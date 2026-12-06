"""Reference library routes: built from the operations' specs (``operations/specs/ref.py``), as the ``ref``
commands are."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("ref")
