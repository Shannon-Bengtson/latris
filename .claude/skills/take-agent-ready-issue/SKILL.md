---
name: take-agent-ready-issue
description: Pick one open latris issue labelled agent-ready and carry it to a draft pull request, or work a named one. Use when asked to work the backlog, take an agent-ready issue, or by the scheduled backlog agent.
---

# Take an agent-ready issue

`agent-ready` marks an issue an agent can take without asking. Its conditions, and who applies
it, are in CLAUDE.md → "Labels".

## The repos are connected

latris has three sibling repos that depend on it: the app pins a released latris and plugs into its
server, latris-examples pins latris, and latris-site generates pages from it. Read CLAUDE.md → "The
four repos and a release" before choosing. A change here that passes every test in this repo can
still break a sibling, and then the next release stops at its `siblings` check.

## Service open drafts first

A scheduled run starts with the agent pull requests already open (branches `agent/…`, all four
repos) before any new issue; each copy takes those whose number leaves its remainder when
divided by six. A draft needs it when a comment newer than the last agent reply asks for
something (do it, or answer, and reply saying which commit; a design question goes back to the
founder with the options), when a check failed (fix the cause, never the test), or when it
conflicts with or has fallen behind its base (`git merge origin/<base>`, no force-push). Same
checks as new work before pushing; it stays a draft. Servicing doesn't count against the draft
limit.

## Choose one

1. List them: `gh api "repos/Shannon-Bengtson/latris/issues?labels=agent-ready&state=open&per_page=100"`.
2. Skip any that already has an open pull request (search the open pull requests for `#<n>` in
   title or body, and for a branch named `agent/issue-<n>`) or a comment from the last fortnight
   saying someone is on it. Prefer `priority`, then the oldest.
3. One issue per run, or up to three small ones in the same area that one pull request can
   carry (branch `agent/issue-<n>` after the first). If none is free, say so and stop. Also stop
   if eight or more draft pull requests from branches starting `agent/` are already open in this
   repo or its siblings.
4. Claim it before reading in depth, since other sessions may choose at the same moment:
   `git push origin HEAD:refs/heads/agent/issue-<n>` from the latest `main`. If the branch already
   exists, someone else has it: choose the next. A branch with no open pull request and no commit
   in 24 hours is abandoned and can be taken over.

## Before writing code

Read the whole issue and what it links to, then the design doc for the area
(`docs/engineering/`). Then work out whether the change reaches a sibling: server routes or
response shapes, the schema, the `latris.server_plugins` hook, CLI output, help topics, the
changelog, or anything latris-site generates. If, on reading, a design decision turns out to be open, or the work is much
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
- Check the siblings: `gh workflow run siblings.yml --ref agent/issue-<n>`, then `gh run watch`.
  It tries the branch against the app and the examples and changes nothing in any repo. Where the
  siblings are checked out beside this one, also run their tests against the branch installed
  editable. A sibling change that can land now goes on the same branch name there as a draft pull
  request; one that has to wait for a release (a pin) is described in this pull request.

## Hand over

- Open a **draft** pull request: what changed, how it was tested (the commands and their
  results), anything left out and why, `Closes #<n>`, and a "Sibling repos" section: for each of
  the app, latris-site and latris-examples, affected or not and why, what was run, and what has to
  follow (release, pin, regenerated pages) in which order. Follow the repository's pull-request
  conventions and the public-content rule.
- Comment on the issue with the pull request's link.
- Don't merge, mark ready for review, bump the version or release. The siblings check is the
  only workflow to start. If CI fails, fix it on the
  branch; never skip or weaken a test to get it green.
- If you stopped part-way, push what is sound, open the draft anyway and say exactly what is
  unfinished.
- Commits and pull requests carry no link to a Claude session (no `Claude-Session:` trailer):
  this repo is public, and a commit with a session link is refused.
- If a command is refused by the session's permission check, fix what you were sending (the
  message, a file) and retry; never route around the check. Where the app repo is checked out
  beside this one, its `diagnose-refusal` skill lists the known causes and where to report one
  that can't be fixed. Report it there, not here: the evidence can name a private term.
