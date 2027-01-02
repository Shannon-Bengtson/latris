"""The server knows which person each request is from (latris#580).

A request that passed the access-token check may carry the caller in headers, set by the trusted proxy in
front. Everything that request does is then done as that person: the commit's author and committer, and the
stored records that name who wrote them. Without the token check the headers are not read at all.
Design: ARCHITECTURE.md → "Trust boundary".
"""

from __future__ import annotations

import asyncio
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocket

from latris import caller
from latris.operations import provenance
from latris.repo import git
from latris.server.access import AccessTokenMiddleware
from latris.server.app import create_app

TOKEN = "s3cret-token"
ALICE = ("Alice Example", "alice@example.invalid")
BOB = ("Bob Example", "bob@example.invalid")


def _as(person: tuple[str, str] | None, **extra: str) -> dict[str, str]:
    headers = {"X-Latris-Token": TOKEN, **extra}
    if person is not None:
        headers["X-Latris-Person-Name"], headers["X-Latris-Person-Email"] = person
    return headers


@pytest.fixture
def project(empty_project_root: Path) -> Path:
    return empty_project_root


@pytest.fixture
def gated(project: Path) -> TestClient:
    return TestClient(create_app(project_root=project, access_token=TOKEN))


def _exclude(client: TestClient, statement: str, headers: dict[str, str]):
    return client.post(
        "/api/provenance/exclusions", json={"statement": statement, "rationale": "out of scope"}, headers=headers
    )


def _commits(root: Path) -> list[dict[str, str]]:
    """Every commit, newest first: its subject, author and committer."""
    out = git.run_git(["log", "--format=%s%x1f%an%x1f%ae%x1f%cn%x1f%ce"], cwd=root).stdout.splitlines()
    keys = ("subject", "author", "author_email", "committer", "committer_email")
    return [dict(zip(keys, line.split("\x1f"), strict=True)) for line in out]


def _stored_authors(root: Path) -> dict[str, tuple[str, str | None]]:
    """Each stored exclusion's statement and the author its file names."""
    return {e.statement: (e.author.name, e.author.email) for e in provenance.list_entries("exclusion", root=root)}


# ── Two people, one server ────────────────────────────────────────────


def test_two_requests_from_two_people_are_two_authors(gated: TestClient, project: Path, git_identity) -> None:
    first = _exclude(gated, "Alice's exclusion", _as(ALICE))
    second = _exclude(gated, "Bob's exclusion", _as(BOB))
    assert (first.status_code, second.status_code) == (200, 200)

    bob_commit, alice_commit = _commits(project)[:2]
    assert (alice_commit["author"], alice_commit["author_email"]) == ALICE
    assert (alice_commit["committer"], alice_commit["committer_email"]) == ALICE
    assert (bob_commit["author"], bob_commit["author_email"]) == BOB
    assert (bob_commit["committer"], bob_commit["committer_email"]) == BOB

    # The stored entries name their own author, in the answer and in the file.
    assert first.json()["result"]["author"]["name"] == ALICE[0]
    assert second.json()["result"]["author"]["name"] == BOB[0]
    assert _stored_authors(project) == {"Alice's exclusion": ALICE, "Bob's exclusion": BOB}


def test_overlapping_requests_are_never_attributed_to_the_other_person(
    gated: TestClient, project: Path, git_identity
) -> None:
    people = {"alice": ALICE, "bob": BOB}
    jobs = [(who, f"{who} excludes item {i}") for i in range(8) for who in people]
    before = len(_commits(project))

    def post(job: tuple[str, str]) -> int:
        who, statement = job
        return _exclude(gated, statement, _as(people[who])).status_code

    with ThreadPoolExecutor(len(jobs)) as pool:
        codes = list(pool.map(post, jobs))

    assert codes == [200] * len(jobs)
    stored = _stored_authors(project)
    assert len(stored) == len(jobs)
    for statement, author in stored.items():
        assert author == people[statement.split()[0]], statement
    made = _commits(project)[: len(_commits(project)) - before]
    assert len(made) == len(jobs)
    assert sorted(c["author"] for c in made) == sorted(people[who][0] for who, _ in jobs)
    for commit in made:
        assert commit["committer"] == commit["author"]
    # Each commit holds exactly one person's entry: the one its author wrote.
    for sha_line in git.run_git(["log", f"-{len(jobs)}", "--format=%H%x1f%an"], cwd=project).stdout.splitlines():
        sha, author = sha_line.split("\x1f")
        added = [
            line
            for line in git.run_git(["show", sha, "--format=", "-U0"], cwd=project).stdout.splitlines()
            if line.startswith("+") and "excludes item" in line
        ]
        assert len(added) == 1 and added[0].split("statement:")[1].split()[0].strip("'\"").title() in author, added
    # Nothing of either person was left in the server's own environment.
    assert os.environ["GIT_AUTHOR_NAME"] == git_identity[0]


# ── When the headers are believed ─────────────────────────────────────


def test_headers_are_ignored_when_the_server_has_no_token(project: Path, git_identity) -> None:
    client = TestClient(create_app(project_root=project))  # no access token: anyone could set the headers
    headers = {"X-Latris-Person-Name": ALICE[0], "X-Latris-Person-Email": ALICE[1]}
    resp = _exclude(client, "Open server", headers)
    assert resp.status_code == 200
    assert resp.json()["result"]["author"]["name"] == git_identity[0]
    newest = _commits(project)[0]
    assert (newest["author"], newest["author_email"]) == git_identity
    assert client.get("/api/identity", headers=headers).json() == {"name": git_identity[0], "email": git_identity[1]}


def test_a_request_with_no_headers_commits_as_the_configured_identity(
    gated: TestClient, project: Path, git_identity
) -> None:
    resp = _exclude(gated, "Nobody named", _as(None))
    assert resp.status_code == 200
    newest = _commits(project)[0]
    assert (newest["author"], newest["author_email"]) == git_identity
    assert (newest["committer"], newest["committer_email"]) == git_identity
    assert _stored_authors(project) == {"Nobody named": git_identity}


def test_headers_with_a_wrong_token_do_nothing(gated: TestClient, project: Path, git_identity) -> None:
    before = _commits(project)
    headers = {**_as(ALICE), "X-Latris-Token": "wrong"}
    assert _exclude(gated, "Not let in", headers).status_code == 401
    assert _commits(project) == before


def test_the_agent_and_the_role_alone_leave_the_configured_person(
    gated: TestClient, project: Path, git_identity
) -> None:
    resp = _exclude(gated, "Agent only", _as(None, **{"X-Latris-Agent": "some-agent", "X-Latris-Role": "editor"}))
    assert resp.status_code == 200
    assert _commits(project)[0]["author"] == git_identity[0]


def test_the_caller_does_not_outlive_its_request(gated: TestClient, git_identity) -> None:
    assert _exclude(gated, "Alice's", _as(ALICE)).status_code == 200
    assert caller.current() is None
    assert gated.get("/api/identity", headers=_as(None)).json()["name"] == git_identity[0]


# ── The identity guard, and who the server says is calling ────────────


@pytest.mark.parametrize(
    ("name", "email", "says"),
    [
        ("", "alice@example.invalid", "no name"),
        ("   ", "alice@example.invalid", "no name"),
        ("root", "alice@example.invalid", "generic"),
        ("Alice Example", "you@example.com", "generic"),
        ("Alice Example", "", "no email"),
    ],
)
def test_the_identity_guard_applies_to_the_carried_person(
    gated: TestClient, project: Path, git_identity, name: str, email: str, says: str
) -> None:
    before = _commits(project)
    resp = _exclude(gated, "Refused", _as((name, email)))
    assert resp.status_code == 403
    assert resp.json()["error"] == "identity_error"
    assert says in resp.json()["detail"] and "git config" not in resp.json()["detail"]
    assert _commits(project) == before
    assert git.run_git(["status", "--porcelain"], cwd=project).stdout.strip() == ""


def test_a_name_without_an_email_is_not_completed_from_the_configured_identity(
    gated: TestClient, project: Path, git_identity
) -> None:
    before = _commits(project)
    resp = _exclude(gated, "Half a person", {"X-Latris-Token": TOKEN, "X-Latris-Person-Name": ALICE[0]})
    assert resp.status_code == 403 and "no email" in resp.json()["detail"]
    assert _commits(project) == before


def test_identity_answers_with_the_caller(gated: TestClient, git_identity) -> None:
    assert gated.get("/api/identity", headers=_as(BOB)).json() == {"name": BOB[0], "email": BOB[1]}
    assert gated.get("/api/identity", headers=_as(None)).json() == {"name": git_identity[0], "email": git_identity[1]}


ZOE = ("Zoë Łukasiewicz 李", "zoe@example.invalid")


def test_a_name_outside_ascii_travels_as_utf8(gated: TestClient, project: Path, git_identity) -> None:
    """A name outside ASCII is sent as its UTF-8 bytes and recorded as it is (latris#595)."""
    headers = [
        (b"x-latris-token", TOKEN.encode()),
        (b"x-latris-person-name", ZOE[0].encode("utf-8")),
        (b"x-latris-person-email", ZOE[1].encode("utf-8")),
    ]
    resp = gated.post("/api/provenance/exclusions", json={"statement": "Named", "rationale": "r"}, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["result"]["author"]["name"] == ZOE[0]
    newest = _commits(project)[0]
    assert (newest["author"], newest["author_email"]) == ZOE
    assert (newest["committer"], newest["committer_email"]) == ZOE
    assert _stored_authors(project) == {"Named": ZOE}
    assert gated.get("/api/identity", headers=headers).json() == {"name": ZOE[0], "email": ZOE[1]}


@pytest.mark.parametrize(
    ("header", "value"),
    [
        (b"x-latris-person-name", "Zoë Example".encode("latin-1")),  # Latin-1: never guessed at
        (b"x-latris-person-name", b"Zo\xc3"),  # a UTF-8 sequence cut short
        (b"x-latris-agent", b"agent-\xff"),
        (b"x-latris-role", b"\xc0\xafeditor"),  # an overlong encoding
    ],
)
def test_a_value_that_is_not_utf8_is_refused(project: Path, git_identity, header: bytes, value: bytes) -> None:
    """Sent straight to the app as raw ASGI headers: the test client would mend the bytes on the way."""
    before = _commits(project)
    headers = [
        (b"x-latris-token", TOKEN.encode()),
        (b"x-latris-person-name", b"Zoe Example"),
        (b"x-latris-person-email", b"zoe@example.invalid"),
        (b"content-type", b"application/json"),
    ]
    headers = [(k, v) for k, v in headers if k != header] + [(header, value)]
    status, body = _raw_post(
        create_app(project_root=project, access_token=TOKEN),
        "/api/provenance/exclusions",
        headers,
        json.dumps({"statement": "Named", "rationale": "r"}).encode(),
    )
    assert status == 400
    assert body["error"] == "bad_caller" and "UTF-8" in body["detail"]
    assert header.decode() in body["detail"]
    assert _commits(project) == before


def _raw_post(app, path: str, headers: list[tuple[bytes, bytes]], body: bytes) -> tuple[int, dict]:
    """POST to an ASGI app with exactly these header bytes; the status and the JSON answer."""
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [*headers, (b"content-length", str(len(body)).encode())],
        "client": ("127.0.0.1", 1),
        "server": ("testserver", 80),
    }
    sent: list[dict] = []

    async def receive() -> dict:
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message: dict) -> None:
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    payload = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], json.loads(payload)


def test_a_header_sent_twice_is_refused(gated: TestClient, project: Path, git_identity) -> None:
    before = _commits(project)
    headers = [
        (b"x-latris-token", TOKEN.encode()),
        (b"x-latris-person-name", b"Mallory"),  # what an outside request carried, left in by a careless proxy
        (b"x-latris-person-name", ALICE[0].encode()),
        (b"x-latris-person-email", ALICE[1].encode()),
    ]
    resp = gated.post("/api/provenance/exclusions", json={"statement": "Twice", "rationale": "r"}, headers=headers)
    assert resp.status_code == 400
    assert resp.json()["error"] == "bad_caller"
    assert _commits(project) == before


# ── WebSocket ─────────────────────────────────────────────────────────


def _who_app(*, token: str | None) -> Starlette:
    async def who(ws: WebSocket) -> None:
        await ws.accept()
        now = caller.current()
        await ws.send_json(None if now is None else [now.name, now.email, now.agent, now.role])
        await ws.close()

    app = Starlette(routes=[WebSocketRoute("/who", who)])
    if token:
        app.add_middleware(AccessTokenMiddleware, token=token)
    return app


def test_a_websocket_connection_has_its_caller() -> None:
    client = TestClient(_who_app(token=TOKEN))
    headers = _as(ALICE, **{"X-Latris-Agent": "some-agent", "X-Latris-Role": "editor"})
    with client.websocket_connect("/who", headers=headers) as ws:
        assert ws.receive_json() == [*ALICE, "some-agent", "editor"]
    with client.websocket_connect("/who", headers=_as(None)) as ws:
        assert ws.receive_json() is None


def test_a_websocket_on_a_server_with_no_token_has_no_caller() -> None:
    client = TestClient(_who_app(token=None))
    with client.websocket_connect("/who", headers=_as(ALICE)) as ws:
        assert ws.receive_json() is None


def test_the_servers_own_websocket_still_connects_with_a_caller(gated: TestClient) -> None:
    with gated.websocket_connect("/ws", headers=_as(ALICE)) as ws:
        ws.send_text("ping")
