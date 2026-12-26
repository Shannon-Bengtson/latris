"""The data store: its status and its verification (``latris data store …``, ``/api/data/store``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel

from latris.operations.spec import NoInput, OpContext, operation

if TYPE_CHECKING:
    pass

from latris.operations.specs.data import STEP

# ── The store (docs/engineering/DATA.md → "No data in git") ────────────────────────────────────────────

STORE = "/api/data/store"


class StoreStatus(BaseModel):
    """The project's local store: how many objects it holds and their total size, the size it is kept
    under on this machine (``limit_bytes``; ``None`` when no limit is set), which objects the current commit
    refers to (``needed``, their fingerprints), and which of those aren't here (``missing``; `data pull`
    fetches them all, and `data run` the ones its steps read or reuse; a view fetches nothing)."""

    location: str  # the store's folder, from the project's root
    objects: int
    total_bytes: int
    limit_bytes: int | None  # LATRIS_STORE_LIMIT on this machine; never part of the project
    needed: list[str]
    missing: list[str]


class StoreProblem(BaseModel):
    """An object that failed verification. A stray file's path in the store stands in for its fingerprint."""

    fingerprint: str  # the object, as its place in the store names it
    kind: Literal["hash_mismatch", "stray_file"]
    message: str


class StoreVerification(BaseModel):
    """Every object re-hashed against its fingerprint, shaped as ``check integrity`` is: ``ok`` when every
    object is sound, how many were ``checked``, and the ``problems``, never an object's bytes."""

    ok: bool
    checked: int
    problems: list[StoreProblem]


@operation("data.store.status", cli="data store status", route=("GET", STORE), step=STEP, output=StoreStatus,
           examples=[{}])
def store_status(inp: NoInput, ctx: OpContext) -> StoreStatus:
    """How many objects the data store holds and their total size, against the limit set on this machine
    (``LATRIS_STORE_LIMIT``) when there is one; which objects the current commit refers to, and which of
    those are missing here."""
    from latris.operations import data_remote
    from latris.repo import store
    from latris.repo.project import require_project

    paths = require_project(ctx.root)
    st = store.status(paths.root)
    return StoreStatus(location=store.location(), objects=st.objects, total_bytes=st.total_bytes,
                       limit_bytes=data_remote.store_limit(), needed=data_remote.needed_objects(paths.root),
                       missing=data_remote.missing_objects(paths.root))


@operation("data.store.verify", cli="data store verify", route=("GET", f"{STORE}/verify"), step=STEP,
           output=StoreVerification, fails_when=lambda r: 0 if r.ok else 1, examples=[{}])
def store_verify(inp: NoInput, ctx: OpContext) -> StoreVerification:
    """Re-hash every object in the data store against its fingerprint; name each that doesn't match.

    Exits non-zero when any fails."""
    from latris.repo import store
    from latris.repo.project import require_project

    root = require_project(ctx.root).root
    v = store.verify_all(root)
    problems = [StoreProblem(fingerprint=p.fingerprint, kind=p.kind, message=p.message) for p in v.problems]
    return StoreVerification(ok=v.ok, checked=v.checked, problems=problems)
