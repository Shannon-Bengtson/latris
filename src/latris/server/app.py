"""FastAPI application factory.

The server wraps ``latris.operations`` over HTTP so the React GUI
can talk to the same business logic the CLI uses.  The Python backend is
always the source of truth; React state is a disposable read cache.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import latris
from latris.ai.adapters import mock_enabled
from latris.ai.adapters.base import LLMCallError
from latris.operations.errors import NotFoundError, ResolveError
from latris.operations.gates import GateBlockedError
from latris.operations.recipe_runner import RunnerError
from latris.operations.spec import to_json
from latris.operations.sync import SyncError
from latris.repo.git import GitError, IdentityError
from latris.repo.layout import ProjectPaths
from latris.repo.project import NotAProjectError, SchemaVersionError
from latris.server.access import AccessTokenMiddleware, configured_token
from latris.server.deps import Root, log_unhandled, serialise_writes
from latris.server.perf import PerfMiddleware
from latris.server.routes import (
    activity,
    ai,
    analyses,
    analysis,
    annotations,
    attributes,
    build,
    challenges,
    checkpoints,
    checks,
    completeness,
    compose,
    configure,
    contract,
    datasets,
    edges,
    elicitations,
    evidence,
    export,
    findings,
    gates,
    history,
    import_,
    interpret,
    layout,
    library,
    lineage,
    link,
    maturity,
    model_tests,
    model_types,
    nodes,
    project,
    provenance,
    ranges,
    references,
    replicate,
    report_config,
    results,
    scenarios,
    sync,
    telemetry,
    thresholds,
    views,
    workflow,
)
from latris.server.routes import (
    help as help_routes,
)
from latris.server.routes._envelope import Response
from latris.server.state import ProjectState, load_project_state
from latris.server.watch import manager, watch_project

# Where each route defined here sits in the workflow (schema/workflow.py; rules in
# docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "project"


PLUGIN_ENTRY_POINT_GROUP = "latris.server_plugins"


def _register_plugins(app: FastAPI) -> None:
    """Let installed packages add routes to the server.

    Each entry point in the ``latris.server_plugins`` group must resolve to a
    callable taking the ``FastAPI`` app. ``LATRIS_SERVER_PLUGINS`` (comma-
    separated ``module:function``) names more, for builds where package
    metadata isn't available (frozen apps, slim containers). Plugins run after
    the built-in routers. A plugin that fails to load raises: a half-registered
    server is worse than one that refuses to start.
    """
    import importlib
    from importlib.metadata import entry_points

    loaded: set[str] = set()
    for ep in entry_points(group=PLUGIN_ENTRY_POINT_GROUP):
        ep.load()(app)
        loaded.add(ep.value)
    for spec in os.environ.get("LATRIS_SERVER_PLUGINS", "").split(","):
        spec = spec.strip()
        if not spec or spec in loaded:
            continue
        module, _, attr = spec.partition(":")
        getattr(importlib.import_module(module), attr or "register")(app)
        loaded.add(spec)


def _include_formalism_routers(app: FastAPI) -> None:
    """Each registered formalism's routes (``operations/formalisms``), in registration order."""
    import importlib

    from latris.operations import formalisms

    for f in formalisms.all_formalisms():
        if f.routes:
            app.include_router(importlib.import_module(f.routes).router)


def _stamp_places(app: FastAPI) -> None:
    """Write each route's workflow place (operations/places.py) into its OpenAPI entry as ``x-latris-place``,
    so a surface reading the API document can group routes the same way. A plugin's route is stamped only
    if its module declares ``PLACE``."""
    from fastapi.routing import APIRoute

    from latris.operations.places import declared_place

    def walk(routes: Any) -> None:
        for route in routes:
            if isinstance(route, APIRoute):
                extra = dict(route.openapi_extra or {})
                place = extra.get("x-latris-place") or declared_place(route.endpoint)
                if place:
                    extra["x-latris-place"] = place
                    route.openapi_extra = extra
                continue
            inner = getattr(route, "original_router", None) or getattr(route, "router", None)
            if inner is not None and getattr(inner, "routes", None) is not None:
                walk(inner.routes)

    walk(app.router.routes)


class Health(Response):
    """The server is up: its latris version and the project it serves (None when it serves none)."""

    status: Literal["ok"]
    version: str
    project_root: str | None


class Identity(Response):
    """The name and email git will commit as in this project."""

    name: str
    email: str


def create_app(*, project_root: Path | None = None, access_token: str | None = None) -> FastAPI:
    """Create and configure the FastAPI application.

    Parameters
    ----------
    project_root:
        Explicit project directory. Falls back to the ``LATRIS_PROJECT_ROOT``
        env var, then ``find_project_root()`` from the server's cwd.
    """
    # Allow env-var override (used by dev-server.sh with uvicorn --factory --reload).
    if project_root is None:
        env_root = os.environ.get("LATRIS_PROJECT_ROOT")
        if env_root:
            project_root = Path(env_root)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):  # noqa: ANN202
        # Register mock AI responses when running in mock mode (GUI dev).
        if mock_enabled():
            from latris.ai.adapters.mock_fixtures import register_gui_defaults

            register_gui_defaults()

        # Start file watcher as a background task if project root is known.
        stop = asyncio.Event()
        task = None
        if project_root is not None and ProjectPaths(project_root.resolve()).version_file.is_file():
            task = asyncio.create_task(watch_project(project_root.resolve(), stop))
        yield
        stop.set()
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    app = FastAPI(
        title="latris API",
        version=latris.__version__,
        lifespan=lifespan,
        dependencies=[Depends(serialise_writes)],
    )

    # Perf telemetry — no-ops unless ``LATRIS_PERF=1`` is set. Installed
    # before CORS so it sees raw timing without preflight overhead.
    app.add_middleware(PerfMiddleware)

    # Optional shared-secret gate (LATRIS_SERVER_TOKEN). Added before CORS so
    # CORS stays outermost: preflights are answered and 401s carry headers.
    token = access_token if access_token is not None else configured_token()
    if token:
        app.add_middleware(AccessTokenMiddleware, token=token)

    # CORS — allow localhost origins for the Vite dev server only.
    # Never "null": sandboxed iframes on *any* website send Origin: null,
    # so allowing it lets arbitrary pages drive this API. (It was for the
    # packaged Electron app's file:// pages; that app is retired.)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",  # Vite dev
            "http://localhost:8741",
            "http://127.0.0.1:5173",
            "http://127.0.0.1:8741",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Store the project root so the dependency (get_project_root) can read it.
    # Resolve to an absolute path once so every request gets a stable root
    # regardless of the process working directory.
    app.state.project_root = project_root.resolve() if project_root is not None else None

    # ── Exception handlers ────────────────────────────────────────────
    @app.exception_handler(SchemaVersionError)
    async def _schema_version(_request: Request, exc: SchemaVersionError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"error": "schema_version", "detail": str(exc)})

    @app.exception_handler(NotAProjectError)
    async def _not_a_project(_request: Request, exc: NotAProjectError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"error": "not_a_project", "detail": str(exc)})

    @app.exception_handler(IdentityError)
    async def _identity_error(_request: Request, exc: IdentityError) -> JSONResponse:
        return JSONResponse(status_code=403, content={"error": "identity_error", "detail": str(exc)})

    @app.exception_handler(ResolveError)
    async def _resolve_error(_request: Request, exc: ResolveError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"error": "resolve_error", "detail": str(exc)})

    @app.exception_handler(GateBlockedError)
    async def _gate_blocked(_request: Request, exc: GateBlockedError) -> JSONResponse:
        # A stage refused while the gate into it has an item that blocks (prose while the gate into
        # Interpret is red): 409, with the items, so the app can show what to do.
        return JSONResponse(status_code=409, content={"detail": {
            "error": "gate_blocked", "stage": exc.gate.to_stage, "message": str(exc),
            "items": [to_json(i) for i in exc.items]}})

    @app.exception_handler(SyncError)
    async def _sync_error(_request: Request, exc: SyncError) -> JSONResponse:
        # A sync refusal with its reason ("not signed in to Latris", "this project is not shared yet").
        return JSONResponse(status_code=400, content={"error": "sync_error", "detail": str(exc)})

    @app.exception_handler(ValueError)
    async def _value_error(_request: Request, exc: ValueError) -> JSONResponse:
        # A refusal from the domain ("only a leaf takes a probability").
        # (Malformed request bodies are answered 422 by FastAPI before this.)
        return JSONResponse(status_code=422, content={"error": "validation_error", "detail": str(exc)})

    @app.exception_handler(LookupError)
    async def _lookup_error(_request: Request, exc: LookupError) -> JSONResponse:
        # A deliberate not-found is a NotFoundError (or a KeyError raised with a message). A bare KeyError or
        # IndexError that strays here is a bug answering 404: log it, so it can be found.
        if not isinstance(exc, NotFoundError):
            logging.getLogger("latris.server").warning(
                "%s answered 404 on %s %s", type(exc).__name__, _request.method, _request.url.path, exc_info=exc)
        return JSONResponse(status_code=404, content={"error": "not_found", "detail": str(exc)})

    @app.exception_handler(LLMCallError)
    async def _llm_error(_request: Request, exc: LLMCallError) -> JSONResponse:
        return JSONResponse(status_code=502, content={"error": "llm_error", "detail": str(exc)})

    @app.exception_handler(RunnerError)
    async def _runner_error(_request: Request, exc: RunnerError) -> JSONResponse:
        # The host's runner for recipes failed or answered badly (server/recipe_runner.py): the fault is
        # behind this server, as a failed model call is.
        return JSONResponse(status_code=502, content={"error": "runner_error", "detail": str(exc)})

    @app.exception_handler(GitError)
    async def _git_error(_request: Request, exc: GitError) -> JSONResponse:
        error_id = log_unhandled(exc, "git failed")
        return JSONResponse(
            status_code=500,
            content={"error": "git_error", "detail": f"Saving the change failed (error id {error_id})."},
        )

    @app.exception_handler(RuntimeError)
    async def _runtime_error(_request: Request, exc: RuntimeError) -> JSONResponse:
        # Raised with a message meant for the person ("needs the 'quant' extra").
        return JSONResponse(status_code=500, content={"error": "runtime_error", "detail": str(exc)})

    @app.exception_handler(Exception)
    async def _unhandled_error(_request: Request, exc: Exception) -> JSONResponse:
        """Catch-all: JSON with a short message and an error id.

        The traceback goes to the server log under that id, never to the
        client — it exposes paths, code and environment details.
        """
        error_id = log_unhandled(exc)
        return JSONResponse(
            status_code=500,
            content={"error": "internal_error", "detail": f"{type(exc).__name__}: {exc}", "error_id": error_id},
        )

    # ── Mutation route modules ────────────────────────────────────────
    app.include_router(activity.router)
    app.include_router(ai.router)
    app.include_router(analyses.router)
    app.include_router(analysis.router)
    app.include_router(annotations.router)
    app.include_router(checks.router)
    app.include_router(checkpoints.router)
    app.include_router(gates.router)
    app.include_router(nodes.router)
    app.include_router(edges.router)
    app.include_router(attributes.router)
    app.include_router(references.router)
    app.include_router(evidence.router)
    app.include_router(elicitations.router)
    app.include_router(provenance.router)
    app.include_router(ranges.router)
    app.include_router(replicate.router)
    app.include_router(challenges.router)
    app.include_router(views.router)
    app.include_router(model_types.router)
    app.include_router(project.router)
    app.include_router(export.router)
    app.include_router(import_.router)
    app.include_router(report_config.router)
    app.include_router(sync.router)
    app.include_router(telemetry.router)
    _include_formalism_routers(app)
    app.include_router(results.router)
    app.include_router(scenarios.router)
    app.include_router(thresholds.router)
    app.include_router(history.router)
    app.include_router(history.changes)
    app.include_router(layout.router)
    app.include_router(lineage.router)
    app.include_router(library.router)
    app.include_router(contract.router)
    app.include_router(contract.predict_router)
    app.include_router(model_tests.router)
    app.include_router(maturity.router)
    app.include_router(datasets.router)
    app.include_router(findings.router)
    app.include_router(build.router)
    app.include_router(link.router)
    app.include_router(interpret.router)
    app.include_router(completeness.router)
    app.include_router(compose.router)
    app.include_router(configure.router)
    app.include_router(help_routes.router)
    app.include_router(workflow.router)
    _register_plugins(app)

    # ── Read-only endpoints ───────────────────────────────────────────
    @app.get("/api/health")
    def health() -> Health:
        root = app.state.project_root
        return Health(status="ok", version=latris.__version__, project_root=str(root) if root else None)

    @app.get("/api/identity")
    def get_identity(root: Root) -> Identity:
        from latris.repo.git import get_effective_identity

        name, email = get_effective_identity(root)
        return Identity(name=name, email=email)

    # /api/references and /api/challenges are handled by their route modules.

    @app.get("/api/state", response_model=ProjectState)
    def full_state(root: Root) -> ProjectState:
        return load_project_state(ProjectPaths(root))

    # ── WebSocket ─────────────────────────────────────────────────────
    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        await manager.connect(ws)
        try:
            while True:
                # Keep the connection alive; client can send pings.
                await ws.receive_text()
        except Exception:  # noqa: BLE001
            manager.disconnect(ws)

    _stamp_places(app)
    return app
