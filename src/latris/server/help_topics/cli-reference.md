---
title: CLI and Developer Reference
category: developer
summary: Where the command-line tools fit with the GUI and how to find deeper developer docs.
place: project
---

## CLI and GUI share the same core

The GUI talks to a FastAPI server that uses the same operations layer as the `latris` CLI. The CLI remains useful for scripting, inspection, and project maintenance.

## Common CLI flow

```bash
latris init my-project --question "What drives X?"
cd my-project
latris node add "Pressure"
latris node add "Outcome"
latris edge add <source> <target>     # a general link until a model type is chosen; --kind to say
latris status
latris log
```

## Deeper docs

`latris --help` and `latris <group> --help` give every command's flags, and `latris docs` prints the guide for agents with no network. The repository docs (github.com/Shannon-Bengtson/latris) have the implementation detail:

- `docs/engineering/CLI_REFERENCE.md` — every command, by workflow stage
- `docs/engineering/ARCHITECTURE.md`
- `docs/engineering/SCHEMA_NOTES.md`
- `docs/engineering/AI_LAYER.md`
- `docs/engineering/GIT_INTEGRATION.md` — commits, versions and undo
- `docs/engineering/PREDICT.md` — calling a model from Python
- `docs/FOUNDATIONS.md` — the methods and their limits
