---
name: add-replication
description: Add a textbook or published model to latris's replications (and so to the library) with the results it must reproduce. Use when asked to add a replication, a library model, or to validate an engine against a published result.
---

# Add a replication

The record is `docs/engineering/REPLICATIONS.md` → "How one is made" and "Adding one". Read it
first; it wins over this file.

## The rule that matters

An expected value is only worth checking if it was not produced by the code under test. Three
separate things must agree: the source, Latris, and a recomputation that uses neither Latris nor
the manifest's own numbers.

- Take each number from the source itself, and write its page, table or figure in `where`.
  If you could not read the source (only a reprint, or "as commonly cited"), say so in the table
  in REPLICATIONS.md. Never write a value from memory as `published`.
- Set `checked: ai` only when you read a copy of the source in this session. Never `person`:
  only a person sets that.
- If Latris disagrees with the source, do not adjust the expected value or the tolerance to pass.
  Work out which is wrong. An error in the source goes in REPLICATIONS.md's errors section; a gap
  in Latris gets a GitHub issue, the manifest's `notes` link to it, and the value that can't be
  matched is left unchecked.

## Steps

1. Read the source. Note each number's location.
2. Create `src/latris/replications/<id>/spec.json` (a build spec with the model and its analyses).
   Run `latris replicate build <id> <dir>` and read the recorded results to find each value's path.
3. Write `replication.yaml` (`schema/replication.py`): the source, then each check's measure,
   expected value, tolerance, `basis` (`published`, `closed_form` or `exact`), `where`, `checked`.
   Published values first, then exact values at full precision.
4. Data: ship `data/*.csv` only when the licence allows; otherwise `external_data` with a pinned
   URL and SHA-256.
5. **Independent recomputation** in `tests/operations/test_replications.py`: compute every expected
   value without Latris (enumeration, closed form, cohort arithmetic, roll-back, cut sets, least
   squares), and add the id to `test_every_replication_is_recomputed_here`. Best done by a fresh
   subagent given only the source and the published inputs, not the Latris model or its output,
   so it cannot copy the answer.
6. If it runs a kind of analysis no library model ran before, add its extras to `ANALYSIS_EXTRAS`
   in `operations/library.py`.
7. Docs: a row in REPLICATIONS.md's table (source, what was read, what was checked); its row in the
   link-sourcing table (`python scripts/gen_link_sourcing.py`; quote each link's source where you
   can, REPLICATIONS.md → "How well the links are sourced"); the lists in `CLAUDE.md`,
   `docs/FOUNDATIONS.md` and the `replications` help topic.

## Checks

```bash
latris replicate check <id>
python -m pytest tests/operations/test_replications.py -n0
python -m pytest tests/operations/test_foundations.py tests/operations/test_library.py -n0
```

Then finish with the `pr-ready` skill. In the pull request, say what was read (copy, reprint, or
not read) and list any disagreement found.
