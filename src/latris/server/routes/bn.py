"""Bayesian Network routes: built from the operations' specs (``operations/specs/bn.py``), as the ``bn``
commands are."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("bn")
