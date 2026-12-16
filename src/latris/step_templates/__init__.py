"""Step templates: the starter steps Latris ships (docs/engineering/DATA.md → "Templates").

A template is copied into a project and run there, so each file stands alone. The convention every
template follows:

- One file per template, holding one public function and two constants: ``TEMPLATE`` (its name, the
  same as the file's and the function's) and ``VERSION`` (an integer, starting at 1).
- It imports nothing from ``latris``, and uses pandas (and numpy, which pandas brings) only.
- Data arguments are ordinary parameters; **settings are keyword-only**.
- The input is never changed in place: the function returns a new table.
- The output keeps the input's row order, unless putting rows in order is what the template does
  (sorting) or the table is reshaped (melt, pivot); a template that removes rows keeps the rest in
  their order.
- The docstring says in words what the function does and every choice it makes.
- A setting that is wrong or missing, or data the template can't handle as it says, raises
  ``ValueError`` saying what to give.

Nothing imports this package's modules from the rest of Latris; ``tests/step_templates/`` holds the
convention.
"""
