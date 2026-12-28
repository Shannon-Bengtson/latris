"""A failed release opens the issue that gets it fixed (``scripts/release_report.py``): what it reads out
of a job's log, whose fault a job points at, what the issue says, and what goes to the app's repository
and not into this public one."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "release_report", Path(__file__).resolve().parents[1] / "scripts" / "release_report.py")
assert _spec and _spec.loader
release_report = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release_report)

LOG = """\
2026-12-08T10:02:11.1234567Z ##[group]Run python -m pytest -n auto
2026-12-08T10:08:22.1234567Z \x1b[31mFAILED\x1b[0m tests/operations/test_a.py::test_one[x] - AssertionError: .library_version
2026-12-08T10:08:22.2234567Z FAILED tests/operations/test_a.py::test_one[x] - AssertionError: .library_version
2026-12-08T10:08:22.3234567Z FAILED tests/test_b.py::test_two
2026-12-08T10:08:22.4234567Z ERROR tests/test_c.py::test_three - OSError: no such file
2026-12-08T10:08:23.1234567Z 3 failed, 6385 passed in 371.82s
2026-12-08T10:08:23.2234567Z ##[error]Process completed with exit code 1.
"""
TYPES = """\
2026-12-08T10:09:00.0000000Z ##[error]src/a/View.tsx(51,23): error TS2322: Type 'A[]' is not assignable to type 'B[]'.
2026-12-08T10:09:00.1000000Z ##[error]Process completed with exit code 2.
"""


def test_a_log_gives_its_failing_tests_and_errors_once_each():
    assert release_report.failures(LOG) == [
        "`tests/operations/test_a.py::test_one[x]`: AssertionError: .library_version",
        "`tests/test_b.py::test_two`",
        "`tests/test_c.py::test_three`: OSError: no such file",
    ]
    assert release_report.failures(TYPES) == [
        "src/a/View.tsx(51,23): error TS2322: Type 'A[]' is not assignable to type 'B[]'."]
    assert release_report.failures("2026-12-08T10:09:00.1Z ##[error]Process completed with exit code 2.\n") == []


@pytest.mark.parametrize(("job", "whose"), [
    ("the tests on this commit / tests (windows-latest, py3.11)", "library"),
    ("the tests on this commit / tests (windows-latest, py3.14), part 1/3", "library"),
    ("the tests on this commit / worked example (--slow)", "library"),
    ("the app and the examples against this latris / latris-app against this latris", "app"),
    ("the app and the examples against this latris / latris-examples against this latris", "examples"),
    ("build + publish to PyPI", "after"),
    ("ask the sibling repos for their follow-up PRs", "after"),
])
def test_each_job_points_at_one_side(job: str, whose: str):
    assert release_report.side(job) == whose


def _job(name: str, *items: str) -> dict:
    return {"name": name, "side": release_report.side(name), "failures": list(items)}


def test_the_library_issue_names_each_test_with_the_machines_it_failed_on():
    jobs = [
        _job("the tests on this commit / tests (ubuntu-latest, py3.11)", "`t::scipy`: AssertionError"),
        _job("the tests on this commit / tests (windows-latest, py3.11)", "`t::scipy`: AssertionError", "`t::enc`"),
        _job("the tests on this commit / tests (macos-latest, py3.14)"),
        _job("the tests on this commit / tests (windows-latest, py3.14), part 2/3", "`t::part`"),  # Windows runs in parts
    ]
    body = release_report.render_library("0.26.0", "https://example.invalid/run", "1b09add2c", jobs, ["the app's tests"])
    assert "releasing 0.26.0" in body and "`1b09add`" in body and "Nothing was published" in body
    assert "- `t::scipy`: AssertionError (ubuntu 3.11, windows 3.11)" in body
    assert "- `t::enc` (windows 3.11)" in body
    assert "- `t::part` (windows 3.14)" in body
    assert "- (the log names no failing test; see the run) (macos 3.14)" in body
    assert "Also failing in the same run: the app's tests" in body
    assert "No test is skipped" in body and "https://example.invalid/run" in body


def test_what_failed_in_the_app_goes_in_its_event_and_not_in_the_issue_here():
    library = [_job("the tests on this commit / tests (ubuntu-latest, py3.12)", "`t::one`")]
    app = _job("the app and the examples against this latris / latris-app against this latris",
               "`tests/private_area/test_x.py::test_y`: boom")
    body = release_report.render_library("0.26.0", "u", "abc1234", library, ["the app's tests"])
    assert "private_area" not in body
    sent = release_report.payload("0.26.0", "u", "abc1234", [app])
    assert sent["event_type"] == "latris-release-failed"
    assert sent["client_payload"]["failed"] == [
        {"side": "app", "failures": ["`tests/private_area/test_x.py::test_y`: boom"]}]
    assert sent["client_payload"]["version"] == "0.26.0"


def test_a_failure_after_the_checks_is_not_handed_to_an_agent():
    body = release_report.render_after("0.26.0", "u", [_job("build + publish to PyPI", "upload refused")])
    assert "half done" in body and "needs the founder" in body and "upload refused" in body


class Calls:
    """Stands in for ``gh``: answers the run's jobs, their logs and the issue list, and keeps the rest."""

    def __init__(self, jobs: dict[str, str], open_issue: int | None = None):
        self.jobs, self.open_issue, self.made = jobs, open_issue, []

    def __call__(self, *argv: str, token: str | None = None, stdin: str | None = None) -> str:
        if argv[0] == "api" and argv[-1].endswith("/jobs?per_page=100"):
            return json.dumps([{"jobs": [{"id": i, "name": name, "conclusion": "failure" if log else "success"}
                                         for i, (name, log) in enumerate(self.jobs.items())]}])
        if argv[0] == "api" and argv[-1].endswith("/logs"):
            return list(self.jobs.values())[int(argv[-1].split("/")[-2])]
        if argv[:2] == ("issue", "list"):
            return json.dumps([{"number": self.open_issue}] if self.open_issue else [])
        self.made.append((argv, token, stdin))
        return "https://example.invalid/issue/1"


def _stand_in(monkeypatch, gh: Calls) -> None:
    monkeypatch.setattr(release_report, "_gh", gh)
    monkeypatch.setattr(release_report, "job_log", lambda repo, job: gh("api", f"repos/{repo}/actions/jobs/{job}/logs"))


LIBRARY_JOB = "the tests on this commit / tests (ubuntu-latest, py3.11)"
APP_JOB = "the app and the examples against this latris / latris-app against this latris"


def test_a_library_failure_opens_a_priority_agent_ready_issue(monkeypatch):
    gh = Calls({LIBRARY_JOB: LOG, "the tests on this commit / tests (ubuntu-latest, py3.12)": ""})
    _stand_in(monkeypatch, gh)
    assert release_report.report("o/latris", "7", "0.26.0", "abc1234") == 0
    (argv, _, _), = gh.made
    assert argv[:2] == ("issue", "create")
    assert argv[argv.index("--label") + 1] == "release-failed,bug,priority,agent-ready"
    assert "test_one[x]" in argv[argv.index("--body") + 1]


def test_a_second_failure_rewrites_the_open_issue(monkeypatch):
    gh = Calls({LIBRARY_JOB: LOG}, open_issue=301)
    _stand_in(monkeypatch, gh)
    assert release_report.report("o/latris", "7", "0.26.0", "abc1234") == 0
    (argv, _, _), = gh.made
    assert argv[:3] == ("issue", "edit", "301")


def test_an_app_failure_is_sent_to_the_app_and_opens_nothing_here(monkeypatch):
    gh = Calls({APP_JOB: TYPES})
    _stand_in(monkeypatch, gh)
    monkeypatch.setenv("DISPATCH_TOKEN", "t")
    assert release_report.report("o/latris", "7", "0.26.0", "abc1234") == 0
    (argv, token, stdin), = gh.made
    assert argv[:3] == ("api", "-X", "POST") and argv[3] == "repos/Shannon-Bengtson/latris-app/dispatches"
    assert token == "t" and "TS2322" in json.loads(stdin)["client_payload"]["failed"][0]["failures"][0]


def test_without_the_token_an_app_failure_fails_the_job(monkeypatch):
    gh = Calls({APP_JOB: TYPES})
    _stand_in(monkeypatch, gh)
    monkeypatch.delenv("DISPATCH_TOKEN", raising=False)
    assert release_report.report("o/latris", "7", "0.26.0", "abc1234") == 1 and gh.made == []


def test_a_first_job_that_fails_is_handed_to_an_agent(monkeypatch):
    """The job that decides whether to release failed on three mornings and nothing said so (2026-12)."""
    name = "whether to release, and which version"
    assert release_report.side(name) == "start"
    gh = Calls({name: "2026-12-26T21:40:11.1Z ##[error]error: gh api graphql failed: Could not resolve\n"})
    _stand_in(monkeypatch, gh)
    assert release_report.report("o/latris", "9", "the next version", "abc") == 0
    ((argv, _, _),) = gh.made
    assert argv[:2] == ("issue", "create") and "release-failed,bug,priority,agent-ready" in argv
    body = argv[argv.index("--body") + 1]
    assert "Nothing was tested or published" in body and "Could not resolve" in body and "next_version.py" in body


def test_a_failure_after_the_checks_opens_an_issue_without_agent_ready(monkeypatch):
    gh = Calls({"build + publish to PyPI": "2026-12-08T10:09:00.0Z ##[error]upload refused\n"})
    _stand_in(monkeypatch, gh)
    assert release_report.report("o/latris", "7", "0.26.0", "abc1234") == 0
    (argv, _, _), = gh.made
    assert argv[argv.index("--label") + 1] == "release-failed,bug,priority"


class _Reply:
    def __init__(self, body: bytes):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self) -> bytes:
        return self.body


def test_a_log_is_fetched_from_the_signed_address_without_the_token(monkeypatch):
    """The API answers a log request with an address on another host. The token goes to the API only."""
    import email.message
    import urllib.error
    import urllib.request

    asked = []

    class Opener:
        def open(self, request, timeout=None):
            asked.append(("api", request.full_url, request.get_header("Authorization")))
            headers = email.message.Message()
            headers["Location"] = "https://logs.example.invalid/job-9?sig=abc"
            raise urllib.error.HTTPError(request.full_url, 302, "Found", headers, None)

    def urlopen(where, timeout=None):
        asked.append(("signed", where, None))
        return _Reply(b"FAILED tests/test_x.py::test_y - boom")

    monkeypatch.setenv("GH_TOKEN", "t0ken")
    monkeypatch.delenv("GITHUB_API_URL", raising=False)
    monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: Opener())
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert release_report.job_log("o/r", 9) == "FAILED tests/test_x.py::test_y - boom"
    assert asked == [("api", "https://api.github.com/repos/o/r/actions/jobs/9/logs", "Bearer t0ken"),
                     ("signed", "https://logs.example.invalid/job-9?sig=abc", None)]


def test_a_log_that_cannot_be_read_says_why_and_the_report_goes_on(monkeypatch, capsys):
    def refuse(repo, job):
        raise OSError("HTTP Error 403: Forbidden")

    monkeypatch.setattr(release_report, "job_log", refuse)
    assert release_report.log_or_nothing("o/r", {"id": 9, "name": "tests (ubuntu-latest, py3.14)"}) == ""
    assert "couldn't read the log" in capsys.readouterr().err and "403" not in capsys.readouterr().out
    monkeypatch.setattr(release_report, "job_log", lambda repo, job: "")
    assert release_report.log_or_nothing("o/r", {"id": 9, "name": "gui tests"}) == ""
    assert "came back empty" in capsys.readouterr().err
