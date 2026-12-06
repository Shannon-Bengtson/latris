"""Replication routes: built from the operations' specs (``operations/specs/replicate.py``), as the ``replicate``
commands are. Building or checking a replication has no route: each builds whole projects into folders of their
own (the app starts a project from one through ``/api/library``)."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("replicate")
