"""Datasets: what is registered and what it holds (``latris data …``, ``/api/datasets``).

Registering one is ``latris data add <file>`` on the command line and an upload in the app
(``server/routes/datasets.py``): a file on the caller's machine is not an input a route can take. The data
workspace's cleaning and reshaping routes are there too.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, NoInput, OpContext, operation
from latris.schema import Dataset

BASE = "/api/datasets"
STEP = "data"


@operation("data.list", cli="data list", route=("GET", BASE), step=STEP, output=list[Dataset], examples=[{}])
def list_(inp: NoInput, ctx: OpContext) -> list[Dataset]:
    """List registered datasets."""
    from latris.operations import datasets

    return datasets.list_datasets(root=ctx.root)


class DatasetInput(BaseModel):
    dataset: str = Arg(help="Dataset name or ID.")


@operation("data.show", cli="data show", route=("GET", f"{BASE}/{{dataset}}"), step=STEP, output=Dataset,
           examples=[{"dataset": "roster"}])
def show(inp: DatasetInput, ctx: OpContext) -> Dataset:
    """Show a dataset's columns and types."""
    from latris.operations import datasets

    return datasets.get_dataset(inp.dataset, root=ctx.root)


@operation("data.remove", cli="data remove", route=("DELETE", f"{BASE}/{{dataset}}"), step=STEP, mutates=True,
           output=Dataset, examples=[{"dataset": "roster"}])
def remove(inp: DatasetInput, ctx: OpContext) -> Done[Dataset]:
    """Remove a dataset, its action log and its versions, and the evidence that cites it or is about it."""
    from latris.operations import datasets

    ds, sha = datasets.remove_dataset(inp.dataset, root=ctx.root)
    return Done(ds, sha)


# ── The store (docs/engineering/DATA.md → "No data in git") ────────────────────────────────────────────

STORE = "/api/data/store"


class StoreStatus(BaseModel):
    """The project's local store: how many objects it holds and their total size."""

    location: str  # the store's folder, from the project's root
    objects: int
    total_bytes: int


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
    """How many objects the data store holds, and their total size."""
    from latris.repo import store
    from latris.repo.project import require_project

    paths = require_project(ctx.root)
    st = store.status(paths.root)
    return StoreStatus(location=store.location(), objects=st.objects, total_bytes=st.total_bytes)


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
