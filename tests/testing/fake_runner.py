"""A runner for recipes that tests drive by hand (``operations/recipe_runner.Runner``).

It keeps what it is handed (the request, and its inputs' bytes), and does nothing until a test says:
``start`` moves the next queued run to running, ``finish`` carries it out with ``run_request`` in a folder
of its own, as a host's sandbox would. ``change`` lets a test alter the results it gives, and ``corrupt``
the bytes of an output, to see that the server refuses them.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

from latris.operations import recipe_runner
from latris.schema.hosted_runs import RunRequest, RunResults, RunState


class FakeRunner:
    def __init__(self, folder: Path, *, isolated: bool = True) -> None:
        self.folder = folder
        self.isolated = isolated
        self.requests: dict[str, RunRequest] = {}
        self.inputs: dict[str, dict[str, bytes]] = {}
        self.states: dict[str, RunState] = {}
        self.made: dict[str, RunResults] = {}
        self.change: Callable[[RunResults], RunResults] = lambda results: results
        self.corrupt: set[str] = set()  # fingerprints whose bytes it gives changed
        self.asked_for: list[str] = []  # the outputs it was asked the bytes of
        self.broken: str | None = None  # when set, every call raises this

    def _check(self) -> None:
        if self.broken is not None:
            raise ConnectionError(self.broken)

    def submit(self, request: RunRequest, read: recipe_runner.ReadObject) -> str:
        self._check()
        run_id = f"run-{len(self.requests) + 1}"
        self.requests[run_id] = RunRequest.model_validate_json(request.model_dump_json())  # as over a wire
        self.inputs[run_id] = {fingerprint: b"".join(read(fingerprint)) for item in request.inputs.values()
                               for fingerprint in [item.fingerprint, *item.objects]}
        self.states[run_id] = RunState(run_id=run_id, state="queued")
        return run_id

    def state(self, run_id: str) -> RunState:
        self._check()
        state = self.states[run_id]
        if state.state == "queued":
            waiting = [i for i, s in self.states.items() if s.state == "queued"]
            return state.model_copy(update={"place": waiting.index(run_id) + 1})
        return state

    def start(self, run_id: str) -> None:
        request = self.requests[run_id]
        self.states[run_id] = RunState(run_id=run_id, state="running", step=request.to_run.steps[0].name)

    def finish(self, run_id: str) -> None:
        request = self.requests[run_id]
        held = self.inputs[run_id]
        try:
            results = recipe_runner.run_request(request, lambda fingerprint: iter([held[fingerprint]]),
                                                self.folder / run_id, isolated=self.isolated)
        except Exception as exc:  # noqa: BLE001 - a run that can't be carried out is a failed one
            self.states[run_id] = RunState(run_id=run_id, state="failed", error=f"{type(exc).__name__}: {exc}")
            return
        self.made[run_id] = results.model_copy(update={"run_id": run_id})
        self.states[run_id] = RunState(run_id=run_id, state="finished")

    def results(self, run_id: str) -> RunResults:
        self._check()
        return self.change(self.made[run_id])

    def output(self, run_id: str, fingerprint: str) -> Iterator[bytes]:
        self._check()
        self.asked_for.append(fingerprint)
        data = recipe_runner.output_file(self.folder / run_id, fingerprint).read_bytes()
        yield data[:-1] + bytes([data[-1] ^ 1]) if fingerprint in self.corrupt else data

    def cancel(self, run_id: str) -> RunState:
        self._check()
        if self.states[run_id].state in ("queued", "running"):
            self.states[run_id] = RunState(run_id=run_id, state="cancelled")
        return self.states[run_id]
