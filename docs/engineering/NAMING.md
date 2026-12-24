# Naming

How Latris names what people and programs rely on: commands, options, routes,
the fields of a JSON answer, and the keys of a stored file. A name that
follows this page, and reads like the names beside it, is an agent's to
choose ("What an agent decides alone" in [CLAUDE.md](../../CLAUDE.md)). A
name this page doesn't settle is the founder's.

It was written on 2026-12-21 from the names the founder had confirmed until
then (latris#377, #385, #416, #419, #422, #423, #439, #445). Each of them was
kept as built, because it followed the names around it. When the founder
answers a naming question this page didn't settle, add the rule their answer
sets here, in the same pull request.

## Who chooses

**An agent chooses, and lists it**, when it names something new and both of
these hold:

- this page's rules settle the name;
- a reader who knows the sibling commands, routes or fields would guess it.

Each name goes under `## Choices I made` in the hand-over or pull request:
the name, the sibling names it follows, and the other name it could have
been. The founder confirms it by merging, or asks for the other name in a
comment, and the piece is renamed before it merges. That costs nothing:
until a release, nobody outside these repositories depends on it.

**The founder chooses** (a `decision` issue), when:

- a name people already have would change or go: renaming or removing a
  released command, option, route, field or stored key, and keeping a
  second name for an old one;
- it is a new word for a concept, one a person reads in the app, the help or
  a report that isn't already one of Latris's words (the schema's names, the
  model types, the workflow's stages and tracks);
- this page doesn't settle the name, or two of its rules point different
  ways;
- the shape of a stored file changes: a new file, a new section, a different
  nesting, a schema version. Naming a key, once the task has settled that it
  is stored and what it holds, is an agent's to choose.

## One word for one thing

- **Use the word Latris already uses.** The schema's names are the
  vocabulary: `rationale` for why, `statement` for what an entry says,
  `target_id` with `attribute` for what it is about, `origin`, `source_id`,
  `author`, `checked` (PROVENANCE.md → "Words", and its "Guards"). Never another word
  for one of them: `reason`, `why`, `because` and `--about` are refused by
  `tests/cli/test_entry_verbs.py` and `tests/server/test_one_vocabulary.py`.
- **The same thing has the same name everywhere**: the option that sets it,
  the route's parameter, the field in the answer, the key in the stored file
  and the word in the help. Only the case changes (`--time-units`,
  `time_units`).
- **No second names.** No alias for an option, and no field kept under an
  old name beside a new one (latris#445, #446).
- **Whole, plain words**: `already_there`, not `existing_cnt`. Abbreviations
  only where Latris already uses them: `id`, a model type's id (`cld`, `bn`,
  `sd`), and the established terms of a method (`cpt`, `d-separation`).
- **Say what it is, not how it is built**: `listed`, not `top_k`.

## Commands

- `latris <group> [<subgroup>] <verb> [arguments]`: the thing first, the
  verb last (`latris scenario rename`). A group is named for the thing it
  works on, as the group beside it is.
- **Verbs** are the ones the siblings use: `add`, `list`, `show`, `edit`,
  `close` and `remove` for anything kept as an entry (`ENTRY_VERBS` in
  `schema/provenance.py`); `run`, `set` and `rename` where a group already
  has them. A command that only reads is named for what it shows (`data
  view`).
- **Positional arguments** name what is acted on, in order from the outside
  in: `<recipe> <step>`.

## Options

- Lowercase, words joined by hyphens: `--time-units`.
- A value is named for what it holds: `--column`, `--units`, `--kind`.
- A switch is a plain word, on when given: `--apply`, `--checked`. No
  `--no-…` unless the switch's default is on.
- A number of things is named for the things: `--sample N`, `--listed N`,
  `--runs N`. Give the default and the most allowed in the option's help.
- The shared options keep their shared names on every command that takes
  them: `--origin`, `--source`, `--rationale`, `--checked`, `--json`.

## Routes

- Under `/api/`, beside the routes of the same CLI group, as the
  operation's `@operation` declaration gives both (ARCHITECTURE.md →
  "Operations, described once"). The nearest sibling route settles the
  word, singular or plural: `scenario rename` is `/api/scenarios/rename`.
  The route and the command answer the same JSON.
- Nested the way the siblings nest: a step's view is
  `/api/data/recipes/{recipe}/steps/{step}/view`. Path words are lowercase,
  joined by hyphens; a parameter is named as the CLI's argument is
  (`{recipe}`, `{step}`).
- `GET` reads, `POST` creates, runs or changes, and `DELETE` removes. A
  command's options are a `GET`'s query parameters or a `POST`'s body
  fields, under the same names.

## Fields of an answer, and keys of a stored file

- `snake_case`, the option's name with underscores (`time_units`).
- An id ends `_id` (`step_id`, `run_id`). A time ends `_at` (`ran_at`), as
  an ISO 8601 time in UTC.
- A list is a plural noun (`copied`, `refused`); a count is named for what
  it counts (`needed`, `already_there`).
- Yes-or-no is an adjective or a participle (`ok`, `contested`, `uncommitted`),
  never `is_…`; where the schema already has the word (`verified`, `checked`),
  that word.
- Which thing an answer is about comes first, with the names its command
  takes (`recipe`, `step`, `run_id`, `ran_at`), as `data view` does.

## Environment variables

One is settled, by the founder's answer to latris#454, and kept as built:

- `LATRIS_STORE_LIMIT`, the size a machine's data store is kept under
  (DATA.md → "No data in git"). It reads like the variables beside it:
  `LATRIS_`, the thing, then what about it, in capitals joined by
  underscores (`LATRIS_CACHE_DIR`, `LATRIS_SERVER_PORT`).
- Its value is a size: a number of bytes, or a number with a unit (`KB`,
  `MB`, `GB`, `TB` in thousands; `KiB`, `MiB`, `GiB`, `TiB` in 1024s).
  Anything else is refused in words, naming the variable.

That answer confirmed one name and set no wider rule, so the name of another
new environment variable is still the founder's to choose.

## Checking a name

Search the [CLI reference](CLI_REFERENCE.md), the schema
(`src/latris/schema/`) and the help topics for the word before using it: if
it means something already, use it for that and nothing else. The guards
named above, `tests/test_operation_parity.py` and `tests/test_docs_guard.py`
catch part of this; the rest is reading the siblings.
