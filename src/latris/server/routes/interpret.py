"""Interpret phase routes, built from the operation specs (``operations/specs/interpret.py``), as the CLI's
``latris interpret`` commands are."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("interpret")
