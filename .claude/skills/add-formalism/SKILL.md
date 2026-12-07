---
name: add-formalism
description: Add a new model type (formalism) to latris, or finish wiring a half-added one. Use when asked to add, register or complete a model type; walks the one-module-plus-four-central-entries recipe and ends by running the guards that name what is missing.
---

# Add a formalism

The design is in `docs/engineering/ARCHITECTURE.md` → "Adding a formalism". Read that section first:
it is the source of truth, and this skill is only its order of work and its checks. If the two
disagree, the doc wins; fix this file in the same change.

## Before you start

- Is the type on `docs/engineering/ROADMAP.md`, or does an issue ask for it? If not, ask before building.
- Read one existing plugin of similar shape in `src/latris/operations/formalisms/` (a quantified
  type such as the event tree or MCDA for one with results; `causal.py` for one made of the model
  map alone).
- No model type is the default, and shared code never tests a type's id. What sets the type apart
  is a field or hook on its `Formalism`.

## Order of work

1. **Schema** for its parameters in `src/latris/schema/`, with round-trip tests in `tests/schema/`,
   before any operation uses it.
2. **Operations module** in `src/latris/operations/`: setters, structure check, analysis, `record`.
   Storage goes through `operations/_view_store.ViewStore`; commits only through
   `operations/commit.py`.
3. **CLI module** (`cli/*_cmd.py`, one parse + one call + one print) and **routes module**
   (`server/routes/`). Each declares its `PLACE` in the workflow.
4. **The plugin module** in `operations/formalisms/`, declaring a `Formalism` with its hooks. What
   shared code needs to know about the type goes here as a field or hook, never as a table keyed by
   its id in a shared module.
5. **The five central entries**:
   1. its `ModelTypeSpec` in `schema/model_types.py` (including `values`);
   2. its build-spec block on `BuildSpec` (`schema/build_spec.py`) and a model per analysis kind in
      the `SpecAnalysis` union;
   3. its entry in the foundations registry (`operations/foundations.py`) and `docs/FOUNDATIONS.md`;
   4. its help topic (a file in `server/help_topics/`, listed in `_order.txt` and in the overview
      topic's list, with a `place:` header) and its keys in `latris build --help`;
   5. its module's name in `operations/formalisms/_order.py` (registration order is the order
      commands, routes and report sections appear in).
6. **An example project** in `src/latris/testing/examples/` that records every new result kind.
7. **Tests** in `tests/operations/`, `tests/cli/`, `tests/server/`; **the worked example**
   (use the `add-cli-command` skill for each command).
8. **A replication** from the literature where one exists (use the `add-replication` skill).
9. **Docs**: the model-type counts and lists in `README.md`, `CLAUDE.md`, `llms.txt`,
   `docs/engineering/ARCHITECTURE.md` (the list at the top of "Adding a formalism"),
   `docs/engineering/ROADMAP.md`, and `docs/CLI_REFERENCE.md`
   (`python scripts/gen_cli_index.py`). Search for the current count in words and digits.

## Checks

Run these as you go; each names what is missing:

```bash
python -m pytest tests/operations/test_formalisms.py tests/testing/test_examples.py -n0
python -m pytest tests/test_no_type_branches.py tests/operations/test_no_type_branches.py tests/test_no_type_tables.py -n0
python -m pytest tests/test_new_formalism.py -n0   # a type added through its module and the central entries alone
python -m pytest tests/schema/test_declared_values.py tests/schema/test_model_types.py -n0
python -m pytest tests/test_places.py tests/operations/test_workflow_declarations.py tests/operations/test_methods_register.py -n0
python -m pytest tests/operations/test_foundations.py -n0
```

Then finish with the `pr-ready` skill.

## Words

Readers see "model map", never "substrate". Don't call the type, its links or its results causal
unless they are: a link means what the type's `default_edge_kind` says.
