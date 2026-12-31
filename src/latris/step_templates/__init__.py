"""Step templates: starter steps Latris ships, each a plain function a project copies and owns.

A step is a plain Python function in a project (docs/engineering/DATA.md → "Steps"). Latris ships a
few as templates (DATA.md → "Templates"); using one copies its file into the project, so a project
holds every line it runs and a later Latris can't change it underneath.

The convention every template follows:

- **One file per template**, holding one public function and two constants: ``TEMPLATE`` (its name)
  and ``VERSION`` (an integer, raised whenever the file changes, its behaviour or only its words: a
  project's copy is compared with this text, and a copy of an earlier text must read as another
  version, not as edited). A file that names columns also has ``_Column = str``.
- **It imports nothing from Latris**, nor from another template: the file is copied on its own and
  runs with pandas alone. Helpers it needs are written in the file.
- **Data arguments are ordinary parameters; settings are keyword-only.**
- **Each setting says what it is, in the signature and the docstring**, so a form can be drawn for it
  with no code of its own (``latris data template show``; ``operations/_template_settings.py`` reads
  it). Its annotation is its type: ``_Column`` (the file's own name for ``str``) for a column of the
  table and ``list[_Column]`` for several, ``typing.Literal[...]`` for one of a fixed set of values, ``bool``,
  ``int``, ``float`` or ``str``, and a list, a mapping or ``object`` for anything wider. The docstring
  ends with a ``Settings:`` list, one item per setting, ``- ``name`` (required): what to give`` on one
  line or with its further lines indented; ``(required)`` only on a setting that must be given.
  ``typing`` is imported as a module, for ``Literal`` alone, so the file still offers no name but its
  function, ``TEMPLATE`` and ``VERSION``.
- **The input is never changed in place**, and the output keeps the input's rows in the input's
  order (with its index).
- **No column name is special.** A template adds no helper column to a table it works on (it keeps
  what it needs in separate Series), so a column called ``value`` or ``index`` is a column like any other.
- **The docstring says in words what the function does and every choice it makes**, so someone who
  doesn't read the code can tell what it will do.
- **A setting that is wrong or missing raises ``ValueError``** saying what to give. A required
  setting defaults to ``None`` so that leaving it out is answered that way too.
- **Nothing is reprojected, and two inputs are never assumed to share a coordinate system.** A
  template that combines shapes with a grid, or two sets of shapes, compares their coordinate systems
  first and raises ``ValueError`` when they differ, naming both and saying to bring one into the
  other's in a step of its own. An input that names no coordinate system is refused, never taken
  to be in one. Latris reprojects nothing on the way to a step either, so what a
  template is handed is in the system its file or the step before gave it.

The order-dependent templates (``lag``, ``difference``, ``percent_change``, ``cumulative_sum``,
``rolling``, ``fill_missing``) also share these rules:

- ``order`` (the column that puts rows in sequence, a date or a number) is required; ``by`` (one or
  more columns naming a group, such as a station) is optional. A value never comes from another group.
- Two rows with the same ``by`` and ``order`` are refused, as is a row with no value in either.
- ``every`` (the spacing of ``order``: a number, or a pandas offset such as ``"1D"`` for dates) is
  optional. Given, "three back" means the row whose ``order`` is three times ``every`` earlier in
  the same group, and is missing where there is no such row. Not given, it means three rows back in
  the group, and the template refuses a group whose spacing isn't constant, unless
  ``gaps="by-position"`` says counting rows is intended.
- The result goes in the column ``into`` (each template has a default name for it; ``fill_missing``
  fills ``column`` itself). Another column already in the table is refused as ``into`` unless
  ``overwrite=True``; ``into`` naming ``column`` replaces it.
- Dates and whole numbers in ``order`` match a step exactly (a column of integers at any size, to
  the ends of its type); numbers with fractions match within a
  billionth of the largest value, since ``0.2 + 0.1`` isn't exactly ``0.3``, and never more than a
  thousandth of the step, so a missing step is a gap however large the values are; values too large
  beside the step for floating-point numbers to tell steps apart are refused. Steps are taken at
  full width (float64, int64) whatever number type the column has, so a narrow one neither loses a
  step to rounding nor wraps round.

Their helpers are written out the same in each of those files, between the ``# --- shared`` markers;
``tests/step_templates/test_order_dependent.py`` checks they stay the same.

The table templates (renaming, casting, filtering, sorting, rescaling, encoding, reshaping and the
rest of what a table needs that doesn't depend on row order) follow the same convention, with these
exceptions to "the output keeps the input's rows": a template whose job is to remove rows keeps the
rest in their order with their index; ``sort_rows`` puts them in a new order, each keeping its index;
``add_rows`` adds rows after them; and a reshaped table (``melt``, ``pivot``, ``aggregate`` with
``shape="groups"``) has rows of its own, numbered from 0. Hand edits (``set_cells``, ``add_rows``,
``remove_rows``) find a row by its key, never by its position. A derived column has no template: it
is a step someone writes. ``tests/step_templates/test_convention.py`` checks every template against
the convention.

The grid templates (``climatology``, ``anomaly``) follow the same convention for a grid: their data
arguments are grids (an xarray Dataset, as the runner hands one over: ``field``, and the anomaly's
``climatology``) and they return one. They import no library at all: they work through the methods of the
grid they are handed, so the file runs with whatever reads the grid, and listing the templates needs no
grid library. A setting that names variables of the grid is ``variables``, a list; a template refuses a
table, and a time coordinate that isn't dates in the standard calendar. Their helpers are written out the
same in each file, between the ``# --- shared`` markers; ``tests/step_templates/test_grid_templates.py``
checks they stay the same. The third, ``area_weighted_mean``, is handed shapes beside its grid (``regions``, a
GeoDataFrame, as the runner hands shapes over) and returns a table: it works out the geometry of cells and
regions with ``shapely``, the one library a template may import, inside its function and never at the top of
its file, so that listing the templates still needs none; anything else it does through the methods of what
it is handed. Days are matched by month and day, never by day of the year (docs/engineering/
DATA.md → "A recorded step that was wrong").

Each template ships with tests of its own, in ``_tests.yaml`` beside these files: a small table, the
settings to run it with, what to read from the output and the known answer, written as a step test is
(docs/engineering/MODEL_TESTING.md → "Tests of a step"). Using a template writes them into the project
as tests of the step it was added for. A new template adds its list there;
``tests/step_templates/test_shipped_tests.py`` holds every template to having one, and each to passing.
A grid template's test hands each input a small NetCDF file instead (``file: tests/fixtures/<template>_
<input>.nc``; latris#507), and shapes a GeoJSON file (``<template>_<input>.geojson``; latris#372): the file ships in
``_fixtures/`` under that name and is copied into the project
with the step. ``tests/step_templates/_fixtures.py`` makes those files, and the same test holds each to
what it makes; change one there and write it again, never by hand.

Settings use the library's words: the column a template writes is ``into``, always with
``overwrite`` (writing over another existing column is refused unless it is ``True``; a true/false
setting given anything but ``True`` or ``False`` is refused, never read as one); why a hand edit
was made is ``rationale``; the summary to compute is ``statistic``; and a template that takes
something away is named ``remove_``, never ``drop_``.
"""
