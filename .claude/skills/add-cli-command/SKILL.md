---
name: add-cli-command
description: Add or change a latris CLI command (and its server route) the whole way through - operation, thin CLI, route, tests, worked example, CLI reference, help topic. Use when adding a command, a flag that changes behaviour, or a user-facing feature.
---

# Add a CLI command

A command is done when all of these exist. Work in this order; each layer depends on the one above.

1. **Schema** (only if it stores something new): a pydantic model in `src/latris/schema/` with a
   round-trip test, before anything uses it.
2. **Operation** in `src/latris/operations/`: all the logic. Paths through `repo/layout.py`, YAML
   through `repo/yaml_io.py`, git through `repo/git.py`, commits through `operations/commit.py`,
   IDs through `schema/ids.py`, provenance entries through `operations/provenance.py`. A test in
   `tests/operations/`.
3. **CLI** in `src/latris/cli/*_cmd.py`: one parse, one call into `operations/`, one print. No
   logic. Declare its `PLACE` (workflow stage and track). Use the shared option names
   (`tests/cli/test_entry_verbs.py` lists them). Its own flags and error messages get a test in
   `tests/cli/`.
4. **Route** in `src/latris/server/routes/` calling the same operation, with its `PLACE`, the
   shared request field names, and a test in `tests/server/` that names the route.
5. **Worked example**: add a step to `worked_example/worked_example.py`, then regenerate the
   transcript and commit both:
   ```bash
   python -m pytest tests/test_worked_example.py --slow -n0
   ```
   Don't add the command to `worked_example/not_in_worked_example.txt`; that list only shrinks
   (it is for commands that need real keys or a network).
6. **CLI reference**: describe the command in `docs/CLI_REFERENCE.md`, then
   `python scripts/gen_cli_index.py` to regenerate the "Commands by stage and track" index.
7. **Help topic**: update the topic the command belongs to in `src/latris/server/help_topics/`
   (a new topic needs a line in `_order.txt` and a `place:` header).
8. **Other docs** the change makes wrong: `README.md`, `llms.txt`, the design doc for the area.

## Checks

```bash
python -m pytest tests/test_places.py tests/test_worked_example_coverage.py -n0
python -m pytest tests/server/test_routes_are_tested.py tests/cli/test_entry_verbs.py tests/server/test_one_vocabulary.py -n0
python -m pytest tests/operations/test_workflow_declarations.py -n0
```

If the API changed, say so in the pull request: the app regenerates its types when it pins the
release. Then finish with the `pr-ready` skill.
