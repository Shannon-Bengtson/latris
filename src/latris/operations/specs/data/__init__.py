"""The ``data`` group's operations (``latris data …``, ``/api/datasets``, ``/api/data``): one module per group of
commands, each found through this package (``operations/spec.py``). A new group of data commands is a new module
here, imported below. What every module shares is declared here: the step, the response base, who is acting, and
the names of the things the parity fixture writes, which the examples and ``tests/test_operation_parity.py`` use.
"""

from __future__ import annotations

from latris.operations.spec import OpContext
from latris.schema._base import SchemaModel

STEP = "data"

# What the parity fixture writes (``tests/test_operation_parity.py``), by the names the examples use.
EXAMPLE_RECIPE = "tidy"  # the recipe the parity fixture writes
EXAMPLE_STEP = "sorted"  # a step of the recipe the parity fixture writes and runs: no key, so side by side
EXAMPLE_KEYED_STEP = "capped"  # one with a key, which changes cells and drops a row: a change
EXAMPLE_CHART_COLUMN = "hours"  # a numeric column of the parity fixture's roster: a histogram
EXAMPLE_GRID_RECIPE = "warming"  # a recipe of the parity fixture whose step makes a grid
EXAMPLE_GRID_STEP = "warmer"
EXAMPLE_SHAPES_RECIPE = "regions"  # a recipe of the parity fixture whose step makes shapes
EXAMPLE_SHAPES_STEP = "larger"
EXAMPLE_TEMPLATE = "sort_rows"  # a template the examples add as a step of the parity fixture's recipe
EXAMPLE_NEW_RECIPE = "weekly"  # a recipe the examples start
EXAMPLE_DRAFT = "draft_01J0000000000000000000DRAF"  # a draft of the parity fixture's recipe, by this ID


class _Shown(SchemaModel):
    """A response-only shape: strict, and its fields with a default are always sent."""


def _ai(ctx: OpContext) -> bool:
    """Whether an AI agent is making this change: what it adds is ``ai-proposed`` and unchecked."""
    return ctx.by(None) == "ai"


# The groups, in the order their operations are declared. Bindings of data to factors (`data bind`, `data binding
# …`) and the trace from a factor to its data (`data trace`) are declared in their own modules beside this package
# (`specs/_data_bindings.py`, `specs/_data_trace.py`), which other groups and the parity test import too; they
# are imported here so that the `data` group, asked for by name, has them.
# isort: off
from latris.operations.specs.data import datasets, store, remote, recipes, seeing, maps, templates  # noqa: E402, F401
from latris.operations.specs.data import building, drafts  # noqa: E402, F401
import latris.operations.specs._data_bindings  # noqa: E402, F401
import latris.operations.specs._data_trace  # noqa: E402, F401
# isort: on
