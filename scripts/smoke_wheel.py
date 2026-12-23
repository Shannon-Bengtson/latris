"""Smoke-test an installed latris: the files a wheel must carry are there, and it works end to end.

The test suite runs from the source tree, where every file is present whether or not the wheel packs
it. This runs against an installed wheel, from an empty directory, and uses what only packaging can
lose: the help topics, the library's models, the example projects and the bundled guide, plus the CLI
entry point and the server. CI's build job runs it on the wheel it has just built (TESTING.md →
"The built wheel").

    python -m venv /tmp/smoke && /tmp/smoke/bin/pip install "dist/latris-X.Y.Z-py3-none-any.whl[server,data]"
    cd /tmp && /tmp/smoke/bin/python /path/to/scripts/smoke_wheel.py

Exits non-zero, naming what failed, on the first thing that doesn't work.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def step(what: str) -> None:
    print(f"  {what}", flush=True)


def cli(*args: str, cwd: Path) -> str:
    """Run the installed ``latris`` console script (beside this interpreter) and return what it printed."""
    exe = Path(sys.executable).parent / ("latris.exe" if os.name == "nt" else "latris")
    done = subprocess.run([str(exe), *args], cwd=cwd, capture_output=True, text=True, check=False, encoding="utf-8")
    if done.returncode != 0:
        raise SystemExit(f"`latris {' '.join(args)}` exited {done.returncode}:\n{done.stdout}\n{done.stderr}")
    return done.stdout


def main() -> int:
    import latris

    installed = Path(latris.__file__).resolve()
    if HERE.parent in installed.parents:
        raise SystemExit(f"latris is imported from the source tree ({installed}): install the wheel, and run "
                         "this from another directory.")
    print(f"latris {latris.__version__} from {installed.parent}")

    os.environ.setdefault("LATRIS_AI_MOCK", "1")
    for who in ("AUTHOR", "COMMITTER"):
        os.environ.setdefault(f"GIT_{who}_NAME", "smoke")
        os.environ.setdefault(f"GIT_{who}_EMAIL", "smoke@example.invalid")
    os.environ.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="commit.gpgsign", GIT_CONFIG_VALUE_0="false")

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)

        step("the console script runs and says the same version")
        assert latris.__version__ in cli("--version", cwd=work)

        step("the bundled guide (README, llms.txt, FOUNDATIONS.md)")
        for doc in ("readme", "llms", "foundations"):
            assert cli("docs", doc, cwd=work).strip(), f"`latris docs {doc}` printed nothing"
        assert json.loads(cli("foundations", "--json", cwd=work)), "the methods registry is empty"

        step("the library's models")
        from latris.operations import library

        models = library.list_library()
        assert models, "the library is empty: src/latris/replications/ isn't in the wheel"
        first = models[0].id

        step(f"a project started from the library ({first}), its checks, and its report")
        cli("init", "model", "--from", first, cwd=work)
        cli("replicate", "check", first, cwd=work)
        for pack in ("client", "audit"):
            report = cli("export", "md", "--pack", pack, "--no-ai", cwd=work / "model")
            assert report.lstrip().startswith("#"), f"the {pack} report has no title"

        step("the step templates, and the tests each ships with (step_templates/_tests.yaml)")
        from latris.operations import model_tests, recipe_edit, step_tests
        from latris.repo.layout import ProjectPaths

        templates = recipe_edit.template_names()
        assert templates, "no step templates: src/latris/step_templates/ isn't in the wheel"
        bare = [name for name in templates if not step_tests.template_tests(name)]
        assert not bare, f"templates with no tests: step_templates/_tests.yaml isn't in the wheel ({bare[:3]})"
        (work / "rain.csv").write_text("day,mm\n1,2.0\n2,\n", encoding="utf-8")
        cli("data", "add", str(work / "rain.csv"), "--name", "rain", cwd=work / "model")
        cli("data", "recipe", "new", "smoke", cwd=work / "model")
        cli("data", "recipe", "add-dataset", "smoke", "rain", cwd=work / "model")
        before = len(model_tests.load(ProjectPaths(work / "model")).tests)
        cli("data", "step", "add", "smoke", "filled", "--template", "fill_value", "--input", "table=rain",
            "--set", "column=mm", "--set", "value=0", cwd=work / "model")
        came = model_tests.load(ProjectPaths(work / "model")).tests[before:]
        assert len(came) == len(step_tests.template_tests("fill_value")), "the template's tests didn't come with it"
        assert "passed" in cli("test", "run", *(t.id for t in came), cwd=work / "model")

        step("the example projects (latris.testing)")
        from latris.testing import EXAMPLES, build_example

        for name, example in EXAMPLES.items():
            assert example.spec_path.is_file(), f"example {name}'s build spec isn't in the wheel"
        build_example("mcda", work / "example")

        step("the server: health, help topics, library, the project's state")
        from fastapi.testclient import TestClient

        from latris.server.app import create_app

        with TestClient(create_app(project_root=work / "model")) as client:
            for path in ("/api/health", "/api/help/topics", "/api/library", "/api/state"):
                response = client.get(path)
                assert response.status_code == 200, f"GET {path} gave {response.status_code}"
            assert client.get("/api/help/topics").json(), "no help topics: help_topics/*.md isn't in the wheel"

    print("ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
