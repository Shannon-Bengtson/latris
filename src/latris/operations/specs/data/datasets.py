"""Datasets: listing, showing and removing one (``latris data list|show|remove``, ``/api/datasets``).

Registering one is ``latris data add <file>`` on the command line and an upload in the app
(``server/routes/datasets.py``): a file on the caller's machine is not an input a route can take. A page of a
dataset's rows and a column's statistics are there too, read from the store.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, NoInput, OpContext, operation
from latris.schema import Dataset

if TYPE_CHECKING:
    pass

from latris.operations.specs.data import STEP

BASE = "/api/datasets"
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
    """Remove a dataset's registration, and the evidence that cites it or is about it. Its bytes stay in the store."""
    from latris.operations import datasets

    ds, sha = datasets.remove_dataset(inp.dataset, root=ctx.root)
    return Done(ds, sha)
