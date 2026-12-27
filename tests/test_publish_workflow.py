"""What the Publish workflow may never lose (CLAUDE.md → "Versioning").

A release starts only as a run of the workflow (the morning's, or one started by hand): a pushed tag
starts nothing. The job that uploads runs in the environment named ``pypi``, which is what the package
index's publisher names and where the repository's settings say which branches may release. And an
action from outside GitHub that runs in that job is pinned to a full commit, with its version beside it.

The checks read the workflow as text and as YAML; nothing is run. Each is also tried on a copy of the
workflow with the thing taken away, so a check that stopped looking would fail here too.
"""

from __future__ import annotations

import re
from pathlib import Path

from ruamel.yaml import YAML

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "publish.yml"
ENVIRONMENT = "pypi"
STARTS = {"schedule", "workflow_dispatch"}
USES = re.compile(r"^\s*(?:-\s+)?uses:\s*(?P<action>\S+)(?P<rest>.*)$", re.M)
PINNED = re.compile(r"[^@\s]+@[0-9a-f]{40}")
VERSION_NOTE = re.compile(r"\s+#\s*v\d+(\.\d+)*\s*")


def _load(text: str) -> dict:
    data = YAML(typ="safe").load(text)
    # YAML 1.1 readers turn the key `on` into True; either way it is the triggers.
    data["on"] = data.pop("on", None) or data.pop(True, None) or {}
    return data


def _environment(job: dict) -> str | None:
    env = job.get("environment")
    return env.get("name") if isinstance(env, dict) else env


def _starts(data: dict) -> set[str]:
    on = data["on"]
    return {on} if isinstance(on, str) else set(on)


def _outside(action: str) -> bool:
    """An action that isn't this repository's own file or one of GitHub's (`actions/…`)."""
    return not action.startswith(("./", "actions/", "github/"))


def problems(text: str) -> list[str]:
    data = _load(text)
    out = []
    extra = _starts(data) - STARTS
    if extra:
        out.append(f"Publish can be started by {', '.join(sorted(extra))}: only a run of the workflow releases")
    jobs = data.get("jobs", {})
    if _environment(jobs.get("publish", {})) != ENVIRONMENT:
        out.append(f"the `publish` job doesn't run in the `{ENVIRONMENT}` environment")
    for name, job in jobs.items():
        # The right to ask for the index's upload token is `id-token: write`: no job has it outside the
        # environment. (A workflow-level grant would give it to every job.)
        if (job.get("permissions") or {}).get("id-token") == "write" and _environment(job) != ENVIRONMENT:
            out.append(f"the `{name}` job may ask for an upload token outside the `{ENVIRONMENT}` environment")
    if (data.get("permissions") or {}).get("id-token") == "write":
        out.append("the workflow gives every job the right to ask for an upload token")
    for match in USES.finditer(text):
        action = match["action"].strip("\"'")
        if not _outside(action):
            continue
        if not PINNED.fullmatch(action):
            out.append(f"`{action}` isn't pinned to a full commit")
        elif not VERSION_NOTE.fullmatch(match["rest"]):
            out.append(f"`{action}` has no version in a comment beside it")
    return out


def _text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def test_publish_holds_what_it_must():
    assert problems(_text()) == []


def test_the_upload_action_is_there_to_be_checked():
    # The pin check passes on a file with no outside action at all; the upload is one.
    actions = [m["action"] for m in USES.finditer(_text())]
    assert any(action.startswith("pypa/gh-action-pypi-publish@") for action in actions)


def test_losing_the_environment_is_caught():
    text = _text()
    assert f"    environment: {ENVIRONMENT}\n" in text
    found = problems(text.replace(f"    environment: {ENVIRONMENT}\n", ""))
    assert any("`publish` job doesn't run in" in p for p in found)
    assert any("upload token outside" in p for p in found)
    other = problems(text.replace(f"    environment: {ENVIRONMENT}\n", "    environment: staging\n"))
    assert any("`publish` job doesn't run in" in p for p in other)


def test_an_environment_written_as_a_mapping_counts():
    text = _text().replace(f"    environment: {ENVIRONMENT}\n", f"    environment:\n      name: {ENVIRONMENT}\n")
    assert problems(text) == []


def test_a_tag_trigger_is_caught():
    text = _text()
    assert "\non:\n  schedule:" in text
    with_tag = text.replace("\non:\n  schedule:", '\non:\n  push:\n    tags:\n      - "v*"\n  schedule:')
    assert any("started by push" in p for p in problems(with_tag))
    with_release = text.replace("\non:\n  schedule:", "\non:\n  release:\n    types: [published]\n  schedule:")
    assert any("started by release" in p for p in problems(with_release))


def test_an_unpinned_action_is_caught():
    text = _text()
    line = next(m.group(0) for m in USES.finditer(text) if "pypa/gh-action-pypi-publish@" in m.group(0))
    indent = line[: len(line) - len(line.lstrip())]
    by_branch = text.replace(line, f"{indent}uses: pypa/gh-action-pypi-publish@release/v1")
    assert any("isn't pinned to a full commit" in p for p in problems(by_branch))
    by_tag = text.replace(line, f"{indent}uses: pypa/gh-action-pypi-publish@v1.14.3  # v1.14.3")
    assert any("isn't pinned to a full commit" in p for p in problems(by_tag))
    no_note = text.replace(line, line.split("#")[0].rstrip())
    assert any("no version in a comment" in p for p in problems(no_note))


def test_a_token_right_for_every_job_is_caught():
    text = _text().replace("\nconcurrency:", "\npermissions:\n  id-token: write\n\nconcurrency:", 1)
    assert any("every job" in p for p in problems(text))


def test_a_first_job_that_fails_is_reported_when_the_run_chose_its_own_version():
    """Not when a person typed the version or started it off main: they are looking at that run."""
    report = YAML(typ="safe").load(_text())["jobs"]["report"]
    condition = " ".join(str(report["if"]).split())
    assert "needs.plan.result == 'failure' && github.ref == 'refs/heads/main' && !inputs.version" in condition
    assert "plan" in report["needs"]
