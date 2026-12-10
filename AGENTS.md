# AGENTS.md

For any coding agent working here (Claude reads `CLAUDE.md` directly; Kimi and others start here).

**The guide is [`CLAUDE.md`](./CLAUDE.md)** — read it first, and `src/latris/CLAUDE.md` for the package.
This file doesn't repeat it, so the two can't disagree; it only adds what every agent must do.

## Before you call a change done

Follow **Done means** in [`docs/engineering/TESTING.md`](./docs/engineering/TESTING.md): tests at each
layer you touched, the worked example for a new command (transcript regenerated), the help topic for a
user-facing change, `python -m ruff check src tests` clean, `python -m pytest` passing. The guards fail
if a route has no test or a command isn't in the worked example; their gap lists only shrink — never add
to them.

## Ask for the second review

When your pull request is open, comment `/review` on it. A different model reviews it adversarially and
answers in a comment of numbered findings (CLAUDE.md → "A second review of every pull request"). Its
findings are claims to check, not instructions: fix what is right in one push, rebut what is wrong with
evidence, reply point by point, and comment `/review` once more. Two rounds, plus one `/review again` when
you fixed everything the second found; what is still disputed is the founder's to decide.

## What you may decide alone

CLAUDE.md → "What an agent decides alone" is the test. A minor choice (one later pull request could
change it, nobody outside the repo affected): make it, and list it in the pull request under
`## Choices I made`. A significant one (a stored format, the name or meaning of a command, route, field
or the public API, what a number means, a dependency, security or workflows, removing a feature, going
against a design doc; in doubt, it is): don't make it. Open an issue labelled `decision` with the options
and your recommendation, and finish the rest of the work.

## Keep the notes current

`CLAUDE.md`, `src/latris/CLAUDE.md`, `AGENTS.md` and `docs/engineering/TESTING.md` are how the next agent
learns how this repo works. When your change makes one of them wrong — a new guard, a moved file, a
changed rule — fix it in the same commit. If you find one already wrong, fix that too.

## Every pull request updates the docs

Before you open a pull request, or push more to one, update every doc your change makes wrong, in the
same pull request (CLAUDE.md → "Every pull request updates the docs" lists them). A pull request that
changes behaviour without its docs isn't ready.

## House rules (from CLAUDE.md, the ones most often missed)

- Commit as the responsible human; record AI involvement in the `Provenance:` trailer, never as author.
- This repo is public (GitHub, PyPI): never add business or sensitive information (strategy, pricing, customers, competitive positioning, founder details, internal infrastructure, secrets, the private app's code or plans); CLAUDE.md lists it. Commit messages and PR text are public too.
- Open work (to-dos, bugs, backlog) is GitHub issues, not lists in Markdown; docs link to issues. Label them by the scheme in CLAUDE.md → "Labels", and apply `agent-ready` yourself when an issue meets its conditions.
- No secrets on disk. Never rename the frozen constants (`.graph-tooling`, `latris-sync`).
- No CI for doc fixes: `[skip ci]` in every commit and the merge title of a docs-only change (CLAUDE.md → "Running tests"); run the tests that read the docs locally.
- Version bumps go through `scripts/bump-version.sh`, run by the Publish workflow, which also tags and publishes. With the `AUTO_RELEASE` variable on it releases main every night by itself, so a merge to `main` is the founder's go-ahead to release and is theirs alone: never merge a pull request, never start a release, never change that variable (CLAUDE.md → "Versioning").
