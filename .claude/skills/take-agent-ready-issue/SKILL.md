---
name: take-agent-ready-issue
description: Pick one open latris issue labelled agent-ready and carry it to a draft pull request, or work a named one. Use when asked to work the backlog, take an agent-ready issue, or by the scheduled backlog agent.
---

# Take an agent-ready issue

`agent-ready` marks an issue an agent can take without asking: its done-criteria are clear and no
design decision is open. The founder sets the label; an agent may propose it in a comment, not
apply it to its own find.

## Choose one

1. List them: `gh api "repos/Shannon-Bengtson/latris/issues?labels=agent-ready&state=open&per_page=100"`.
2. Skip any that already has an open pull request (search the open pull requests for `#<n>` in
   title or body, and for a branch named `agent/issue-<n>`) or a comment from the last fortnight
   saying someone is on it. Prefer `priority`, then the oldest.
3. One issue per run. If none is free, say so and stop.

## Before writing code

Read the whole issue and what it links to, then the design doc for the area
(`docs/engineering/`). If, on reading, a design decision turns out to be open, or the work is much
larger than the issue says, don't guess: comment on the issue with the question, and stop. That
is a good outcome, not a failure.

## Do the work

- Branch `agent/issue-<n>` from the latest `main`. Never push to `main`.
- Follow CLAUDE.md and the skill that fits (`add-cli-command`, `add-replication`,
  `add-formalism`).
- Where the issue names a published figure (a replication's, a table's), that figure is the test:
  compute it without Latris in the test suite, then make Latris agree.
- Finish with `pr-ready`: every step, with the full suite and the worked example where a command
  changed.

## Hand over

- Open a **draft** pull request: what changed, how it was tested (the commands and their
  results), anything left out and why, `Closes #<n>`. Follow the repository's pull-request
  conventions and the public-content rule.
- Comment on the issue with the pull request's link.
- Don't merge, mark ready for review, bump the version or release. If CI fails, fix it on the
  branch; never skip or weaken a test to get it green.
- If you stopped part-way, push what is sound, open the draft anyway and say exactly what is
  unfinished.
