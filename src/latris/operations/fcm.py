"""A fuzzy cognitive map's inference settings: the update rule, the transfer function and when a run stops.

They are the model's, not a run's: stored at ``views/parameters/fcm-settings.yaml``, so that inference
(``latris fcm infer``), a prediction on a caller's inputs (``operations/predictors/fcm.py``) and the
behaviour tests that read it all run the same rule. A run may still override one for that run
(``fcm infer --memory``); the result then records what it ran with.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations._view_store import ViewStore
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.schema.common import PROVENANCE_FIELDS, default_origin
from latris.schema.settings import FCMSettings

MODEL_TYPE = "fcm"
_store = ViewStore(MODEL_TYPE)


def get_settings(*, root: Path | ProjectPaths | None = None) -> FCMSettings:
    """The stored settings; the defaults (Kosko's rule, sigmoid, steepness 1) when none have been set."""
    return _store.load(root, "settings", FCMSettings)


def set_settings(*, root: Path | None = None, **fields: Any) -> tuple[FCMSettings, str]:
    """Update the transfer function, its steepness, the rule (with or without memory) and when a run stops.
    Only what is given changes."""
    paths = require_project(root)
    s = FCMSettings.model_validate({**get_settings(root=paths).model_dump(), "origin": default_origin(),
                                    "checked": None, **fields})  # changed, so no longer checked
    sha = _store.save(paths, "settings", s,
                      subject="FCM settings: " + ", ".join(f"{k}={v}" for k, v in fields.items()))
    return s, sha


def values(settings: FCMSettings) -> dict[str, Any]:
    """The settings without their provenance."""
    return settings.model_dump(exclude={"model_type", *PROVENANCE_FIELDS})


def differing(settings: FCMSettings) -> dict[str, Any]:
    """The settings that aren't the defaults: what a result needs to say it ran with."""
    default = values(FCMSettings())
    return {k: v for k, v in values(settings).items() if v != default[k]}


def for_run(paths: ProjectPaths, given: dict[str, Any] | None = None) -> tuple[FCMSettings, dict[str, Any]]:
    """What a run uses: the stored settings with the run's own (``given``, ``None`` meaning not given) over
    them; and what it records, which is every stored setting that isn't the default plus all it was given."""
    given = {k: v for k, v in (given or {}).items() if v is not None}
    stored = get_settings(root=paths)
    return FCMSettings(**{**values(stored), **given}), {**differing(stored), **given}
