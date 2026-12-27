"""The weekly mutation report (``scripts/mutation_report.py``): mutmut is started with the encoding
warning on, which the test suite refuses to run without, and a mutmut run that failed and judged none of
the mutants asked for is a failure, not an empty report. Hermetic: mutmut is a stand-in."""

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
    """mutmut's answers: ``run`` exits with ``code``; ``results`` lists ``statuses``, one mutant each."""

    def __init__(self, code: int, statuses: list[str]):
        self.code, self.statuses = code, statuses
        self.calls: list[tuple[list[str], dict[str, str]]] = []

    def __call__(self, cmd, *, env, **kwargs):
        args = cmd[3:]  # python -m mutmut ...
        self.calls.append((args, env))
        if args[0] == "run":
            return subprocess.CompletedProcess(cmd, self.code, stdout="mutmut said: the tests failed\n",
                                               stderr="")
        if args[0] == "results":
            out = "".join(f"    {_MUTANT.format(i)}: {s}\n" for i, s in enumerate(self.statuses, 1))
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
    assert fake.calls[0][0] == ["run", "latris.operations._bn_canonical*"]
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
    fake = _Mutmut(1, ["killed", "killed", "not checked"])
    assert _main(monkeypatch, fake, "latris.operations._bn_canonical*") == 0
    out = capsys.readouterr().out
    assert "2 of 2 changes to the code were caught" in out
    assert "Not judged: 1 not checked." in out


def test_another_modules_judged_mutants_do_not_hide_a_failed_run(monkeypatch, capsys):
    # A failed run of one module isn't hidden by another module's earlier results on file.
    fake = _Mutmut(1, ["killed", "survived"])
    assert _main(monkeypatch, fake, "latris.operations._ft_engine*") == 1


@pytest.mark.parametrize("statuses", [["not checked"], []])
def test_writing_up_the_last_run_again_never_fails(monkeypatch, capsys, statuses):
    fake = _Mutmut(1, statuses)
    assert _main(monkeypatch, fake, "--report-only") == 0
    assert all(args[0] != "run" for args, _ in fake.calls)
    assert "No mutants were judged" in capsys.readouterr().out
