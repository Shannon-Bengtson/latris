"""``/api/data/store`` and ``/api/data/store/verify``, and their commands (#355)."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from latris.cli.app import app as cli
from latris.repo import store
from latris.server.app import create_app


@pytest.fixture
def client(empty_project_root: Path) -> TestClient:
    return TestClient(create_app(project_root=empty_project_root))


def _corrupt(root: Path, fingerprint: str) -> None:
    obj = store.path(root, fingerprint)
    os.chmod(obj, stat.S_IRUSR | stat.S_IWUSR)
    obj.write_bytes(b"changed")


def test_status_of_an_empty_store(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LATRIS_STORE_LIMIT", raising=False)
    r = client.get("/api/data/store")
    assert r.status_code == 200
    assert r.json() == {"location": ".graph-tooling/store", "objects": 0, "total_bytes": 0, "limit_bytes": None,
                        "needed": [], "missing": []}
    monkeypatch.setenv("LATRIS_STORE_LIMIT", "2GiB")  # this machine's limit, when it has one (#379)
    assert client.get("/api/data/store").json()["limit_bytes"] == 2 * 1024**3


def test_status_and_verify_with_objects(client: TestClient, empty_project_root: Path) -> None:
    store.put_bytes(empty_project_root, b"abc")
    store.put_bytes(empty_project_root, b"defg")
    assert client.get("/api/data/store").json()["objects"] == 2
    assert client.get("/api/data/store").json()["total_bytes"] == 7
    assert client.get("/api/data/store/verify").json() == {"ok": True, "checked": 2, "problems": []}


def test_verify_names_a_corrupted_object(client: TestClient, empty_project_root: Path) -> None:
    fp = store.put_bytes(empty_project_root, b"original")
    _corrupt(empty_project_root, fp)
    body = client.get("/api/data/store/verify").json()
    assert body["ok"] is False and body["checked"] == 1
    assert body["problems"] == [
        {"fingerprint": fp, "kind": "hash_mismatch", "message": "its content no longer matches its fingerprint"}
    ]


def test_the_commands_and_their_exit_codes(empty_project_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(empty_project_root)
    runner = CliRunner()
    fp = store.put_bytes(empty_project_root, b"hello")

    status = runner.invoke(cli, ["data", "store", "status"])
    assert status.exit_code == 0, status.output
    assert "1 object" in status.output and "5 bytes" in status.output

    ok = runner.invoke(cli, ["--json", "data", "store", "verify"])
    assert ok.exit_code == 0, ok.output
    assert json.loads(ok.output)["result"] == {"ok": True, "checked": 1, "problems": []}

    _corrupt(empty_project_root, fp)
    bad = runner.invoke(cli, ["data", "store", "verify"])
    assert bad.exit_code == 1
    assert fp in bad.output.replace("\n", "") and "hash_mismatch" in bad.output
    assert "changed" not in bad.output
