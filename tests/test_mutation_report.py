"""The weekly mutation report (``scripts/mutation_report.py``): mutmut is started with the encoding
warning on, which the test suite refuses to run without, and a mutmut run that failed and judged none of
the mutants asked for (it exited non-zero, or the timeout stopped it) is a failure, not an empty report,
nor a report of what earlier runs left on file. Hermetic: mutmut is a stand-in."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "mutation_report", Path(__file__).resolve().parents[1] / "scripts" / "mutation_report.py")
assert _spec and _spec.loader
mr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mr)

_MUTANT = "latris.operations._bn_canonical.x_expand_noisy_or__mutmut_{}"


class _Mutmut:
    """mutmut's answers: ``run`` exits with ``code``; ``results`` lists ``statuses``, one mutant each, once
    the run is over, and ``before`` (what earlier runs left on file; nothing by default) until then."""

    def __init__(self, code: int, statuses: list[str], before: list[str] | None = None, *,
                 timeout: bool = False):
        self.code, self.statuses, self.before, self.timeout = code, statuses, before or [], timeout
        self.ran = False
        self.calls: list[tuple[list[str], dict[str, str]]] = []

    def __call__(self, cmd, *, env, **kwargs):
        args = cmd[3:]  # python -m mutmut ...
        self.calls.append((args, env))
        if args[0] == "run":
            self.ran = True
            if self.timeout:  # what subprocess.run raises once the run's timeout is up
                raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"), output=b"mutmut said: still going\n",
                                                stderr=None)
            return subprocess.CompletedProcess(cmd, self.code, stdout="mutmut said: the tests failed\n",
                                               stderr="")
        if args[0] == "results":
            statuses = self.statuses if self.ran else self.before
            out = "".join(f"    {_MUTANT.format(i)}: {s}\n" for i, s in enumerate(statuses, 1))
            return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")


def _main(monkeypatch, fake: _Mutmut, *argv: str) -> int:
    monkeypatch.setattr(mr.subprocess, "run", fake)
    monkeypatch.setattr(sys, "argv", ["mutation_report.py", *argv])
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.delenv("PYTHONWARNDEFAULTENCODING", raising=False)
    return mr.main()


def test_mutmut_is_started_with_the_encoding_warning_on(monkeypatch, capsys):
    fake = _Mutmut(0, ["killed", "survived"])
    assert _main(monkeypatch, fake, "latris.operations._bn_canonical*") == 0
    assert fake.calls, "mutmut was never started"
    for args, env in fake.calls:
        assert env.get("PYTHONWARNDEFAULTENCODING") == "1", args
    assert ["run", "latris.operations._bn_canonical*"] in [args for args, _ in fake.calls]
    assert "1 of 2 changes to the code were caught" in capsys.readouterr().out


def test_a_failed_run_with_only_unjudged_mutants_is_a_failure(monkeypatch, capsys):
    # What mutmut leaves when its first, unchanged run of the tests fails: every mutant, none checked.
    fake = _Mutmut(1, ["not checked"] * 3)
    assert _main(monkeypatch, fake, "latris.operations._bn_canonical*") == 1
    out, err = capsys.readouterr()
    assert "mutmut said: the tests failed" in err
    assert "mutmut could not run" in err
    assert "No mutants were judged" not in out


def test_a_failed_run_with_nothing_on_file_is_a_failure(monkeypatch, capsys):
    assert _main(monkeypatch, _Mutmut(1, []), "latris.operations._bn_canonical*") == 1
    assert "mutmut could not run" in capsys.readouterr().err


def test_a_failed_run_that_judged_some_mutants_still_reports_them(monkeypatch, capsys):
    fake = _Mutmut(1, ["killed", "killed", "not checked"], before=["killed", "not checked", "not checked"])
    assert _main(monkeypatch, fake, "latris.operations._bn_canonical*") == 0
    out = capsys.readouterr().out
    assert "2 of 2 changes to the code were caught" in out
    assert "Not judged: 1 not checked." in out
    assert "mutmut stopped (exit code 1) after judging 1 of these in this run" in out


# What mutmut leaves when its first run of the tests fails after an earlier run judged the same mutants:
# mutmut exits 1 and the earlier results are still on file (seen with mutmut 3.10.0).
_EARLIER = ["killed", "survived", "not checked"]


def test_a_failed_run_is_not_hidden_by_earlier_results_of_the_same_module(monkeypatch, capsys):
    fake = _Mutmut(1, _EARLIER, before=_EARLIER)
    assert _main(monkeypatch, fake, "latris.operations._bn_canonical*") == 1
    out, err = capsys.readouterr()
    assert "mutmut could not run" in err
    assert "changes to the code were caught" not in out


def test_a_failed_run_of_every_module_is_not_hidden_by_earlier_results(monkeypatch, capsys):
    fake = _Mutmut(1, _EARLIER, before=_EARLIER)
    assert _main(monkeypatch, fake) == 1
    assert fake.calls[1][0] == ["run"]
    assert "mutmut could not run" in capsys.readouterr().err


def test_a_finished_run_reports_earlier_results_too(monkeypatch, capsys):
    # mutmut keeps what it judged between runs and judges only the rest: a run that ends well reports both.
    fake = _Mutmut(0, ["killed", "survived", "killed"], before=_EARLIER)
    assert _main(monkeypatch, fake, "latris.operations._bn_canonical*") == 0
    out = capsys.readouterr().out
    assert "2 of 3 changes to the code were caught" in out
    assert "mutmut stopped" not in out


def test_another_modules_judged_mutants_do_not_hide_a_failed_run(monkeypatch, capsys):
    # A failed run of one module isn't hidden by another module's earlier results on file.
    fake = _Mutmut(1, ["killed", "survived"])
    assert _main(monkeypatch, fake, "latris.operations._ft_engine*") == 1


# A run stopped by the timeout (subprocess.TimeoutExpired) is a failed run too: when it judged nothing new,
# the report would be empty, or only what earlier runs left on file, and exit 0 (#532).
@pytest.mark.parametrize("before", [[], ["not checked"] * 3, _EARLIER])
def test_a_run_stopped_by_the_timeout_before_judging_anything_is_a_failure(monkeypatch, capsys, before):
    fake = _Mutmut(0, before, before=before, timeout=True)
    assert _main(monkeypatch, fake, "--timeout", "5", "latris.operations._bn_canonical*") == 1
    out, err = capsys.readouterr()
    assert "mutmut said: still going" in err
    assert "mutmut could not run: it stopped (the timeout at 5s)" in err
    assert "No mutants were judged" not in out
    assert "changes to the code were caught" not in out


def test_a_run_stopped_by_the_timeout_after_judging_some_reports_them(monkeypatch, capsys):
    fake = _Mutmut(0, ["killed", "survived", "not checked"], before=["not checked"] * 3, timeout=True)
    assert _main(monkeypatch, fake, "--timeout", "5", "latris.operations._bn_canonical*") == 0
    out = capsys.readouterr().out
    assert "1 of 2 changes to the code were caught" in out
    assert "mutmut stopped (the timeout at 5s) after judging 2 of these in this run" in out


@pytest.mark.parametrize("statuses", [["not checked"], []])
def test_writing_up_the_last_run_again_never_fails(monkeypatch, capsys, statuses):
    fake = _Mutmut(1, statuses)
    assert _main(monkeypatch, fake, "--report-only") == 0
    assert all(args[0] != "run" for args, _ in fake.calls)
    assert "No mutants were judged" in capsys.readouterr().out
