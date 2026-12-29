---
name: pr-ready
description: Check a latris change against "Done means" before committing, pushing or opening a pull request - tests for what changed, docs, public-content rules, lint, the guards, and whether CI should run. Use at the end of any change, and before pushing more to an open pull request.
---

# Is this change ready?

`docs/engineering/TESTING.md` → "Done means" is the definition. This is the order to check it in.
Report each step as passed, failed (with the output) or not applicable; don't summarise a failure
as a pass.

1. **What changed**: `git status --short` and `git diff --stat origin/main...HEAD` (plus the
   working tree). Sort the files into schema, operations, CLI, routes, help topics, docs, tests.
2. **Each kind has its test** (TESTING.md lists them): schema → round-trip test; operation →
   `tests/operations/`; route → `tests/server/`; CLI command → a worked-example step and the
   regenerated transcript; a new command, route or help topic → its place in the workflow.
3. **Docs** the change makes wrong, in this change: the help topic for anything user-facing,
   `README.md`, `docs/CLI_REFERENCE.md` (`python scripts/gen_cli_index.py`), the design doc for the
   area in `docs/engineering/`, `llms.txt`, `CLAUDE.md`, `src/latris/CLAUDE.md`, `TESTING.md`.
   Search the docs for the names you changed (`grep -rn "<old name>" docs README.md llms.txt src/latris/server/help_topics`).
4. **Public content**: this repository is public, and so are commit messages and pull-request
   text. Reread the diff and your messages against CLAUDE.md → "This repo is public".
   `python scripts/check_public_content.py --self-test` proves the scanner works; the scan itself
   runs in CI against a private list.
5. **Words**: "model map", not "substrate", in anything a person or a prompt reads; nothing called
   causal that isn't; no fallback to `"cld"`.
6. **Lint and the guards**:
   ```bash
   python -m ruff check src tests
   python -m pytest tests/test_places.py tests/test_complexity_guard.py tests/test_type_check_guard.py tests/test_no_type_branches.py -n0
   ```
7. **The suite**: targeted files while working, then once in full: `python -m pytest`.
   The worked example when a command or its output changed:
   `python -m pytest tests/test_worked_example.py --slow -n0`.
8. **Ratchets**: no list grew (`tests/complexity_exceptions.txt`, `tests/type_errors.txt`,
   `tests/server/untested_routes.txt`, `tests/server/untyped_responses.txt`, `worked_example/not_in_worked_example.txt`). If your change
   fixed a listed item, take it off. If coverage rose, raise `fail_under`. If the change added a
   dependency or changed a range in `pyproject.toml`, pin it for CI:
   `python scripts/refresh_constraints.py --keep` (TESTING.md → "What CI installs").
9. **CI or not**: a change that touches only documentation (Markdown, help topics, `llms.txt`,
   these notes, this folder) gets `[skip ci]` in every commit message and in the squash-merge
   title; run the tests that read docs locally first
   (`python -m pytest tests/operations/test_foundations.py tests/test_places.py tests/server/test_help_topics.py`).
   Anything else runs CI: check its commit messages (and the squash-merge message, which
   GitHub fills from them) don't contain the marker anywhere, even in a sentence about it.
   GitHub skips the run on the text alone.
10. **Issues and choices**: close the issue the change finishes (`Closes #n` in the pull
    request) only when everything left is in a linked issue. What you found and left goes under
    `## Noticed` in the pull request; open an issue only for a bug you reproduced or a follow-up the
    change needs, written from the template and opened with `python scripts/issue_gate.py propose`
    (CLAUDE.md → "What an issue says"). Never apply
    `agent-ready` yourself: if the founder approved the issue in this session, run
    `python scripts/issue_gate.py approve` with their words. List each choice you made under
    `## Choices I made`; a significant one isn't yours to
    make (CLAUDE.md → "What an agent decides alone"): take it out and open a `decision` issue.
11. **Commit** everything; never to `main`. Don't bump the version, tag or release: that is the
    founder's call.
12. **Second review**: once the pull request is open, comment `/review` on it and answer what comes
    back (CLAUDE.md → "A second review of every pull request"): fix or rebut each finding, reply
    point by point, `/review` once more; `/review again`, once, if you fixed what round two found.
