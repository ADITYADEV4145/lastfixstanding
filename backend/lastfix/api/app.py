from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import Field

from ..contracts.interfaces import Engine, EngineError
from ..contracts.models import (
    TERMINAL_EXPERIMENT_STATES,
    ApproveRequest,
    BoutRequest,
    Capabilities,
    Challenge,
    ChallengeCreate,
    ComparisonView,
    ConnectorEvidence,
    Contract,
    DemoReport,
    ErrorBody,
    ExperimentView,
    FailureMatch,
    FailureRecord,
    IssueImport,
    IssueRef,
    PlanRequest,
    Project,
    ProjectCreate,
    RunRequest,
    Timeline,
    TitleView,
)
from ..security.auth import (
    COOKIE,
    CSRF_HEADER,
    SESSION_SECONDS,
    InviteGate,
    InviteLimit,
    OwnerAuth,
)
from ..security.hashing import spec_digest

log = logging.getLogger("lastfix.api")
MAX_BODY = 64_000
_EVENT_ID = re.compile(r"[0-9]{1,15}")


class SignIn(Contract):
    passphrase: Annotated[str, Field(min_length=12, max_length=200)]


class SessionView(Contract):
    owner: bool


class PlanDigest(Contract):
    experiment_id: str
    spec_sha256: str


class Health(Contract):
    status: Literal["ok"] = "ok"
    mode: str


def secured(response: Response) -> Response:
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self' 'unsafe-inline'; connect-src 'self'; object-src 'none'; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    )
    return response


def create_app(
    engine: Engine,
    auth: OwnerAuth,
    *,
    invites: InviteGate | None = None,
    web_dir: Path | None = None,
    secure_cookies: bool = True,
    lifespan: Any = None,
) -> FastAPI:
    app = FastAPI(
        title="Last Fix Standing",
        version="0.1.0",
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )

    def fail(code: str, message: str, status: int) -> JSONResponse:
        return JSONResponse(ErrorBody(code=code, message=message).model_dump(), status_code=status)

    @app.exception_handler(EngineError)
    async def engine_error(_: Request, exc: EngineError) -> JSONResponse:
        return fail(exc.code, exc.message, exc.status)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        where = ", ".join(".".join(str(p) for p in e["loc"]) for e in exc.errors()[:5])
        return fail("invalid_request", f"These fields are not valid: {where}", 422)

    @app.exception_handler(Exception)
    async def unexpected(_: Request, exc: Exception) -> Response:
        log.error("unhandled error: %s", type(exc).__name__)
        return secured(fail("internal_error", "Something went wrong on the server.", 500))

    @app.middleware("http")
    async def guard(request: Request, call_next):  # type: ignore[no-untyped-def]
        length = request.headers.get("content-length")
        if length and (not length.isdigit() or int(length) > MAX_BODY):
            return fail("too_large", "The request is too large.", 413)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            if length is None and "transfer-encoding" in request.headers:
                return fail("length_required", "A content length is required.", 411)
            if request.headers.get(CSRF_HEADER) != "1":
                return fail("csrf", "The request header is missing.", 403)
        response = secured(await call_next(request))
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    def is_owner(request: Request) -> bool:
        return auth.check(request.cookies.get(COOKIE))

    def owner(request: Request) -> str:
        if not is_owner(request):
            raise EngineError("unauthorized", "Sign in as the owner first.", 401)
        return auth.owner_id

    gate = invites or InviteGate(None)
    public = APIRouter()
    private = APIRouter(dependencies=[Depends(owner)])

    @public.get("/health")
    async def health() -> Health:
        return Health(mode=engine.mode.value)

    @public.get("/api/capabilities")
    async def capabilities(request: Request) -> Capabilities:
        signed_in = is_owner(request)
        items = await engine.capabilities()
        if not signed_in:
            items = [i.model_copy(update={"detail": ""}) for i in items]
        return Capabilities(
            mode=engine.mode, owner_authenticated=signed_in, can_execute=signed_in, items=items
        )

    @public.get("/api/demo/latest", responses={404: {"model": ErrorBody}})
    async def demo() -> DemoReport:
        report = await engine.latest_demo()
        if report is None:
            raise EngineError("no_demo", "No finished experiment has been published yet.", 404)
        return report

    @public.get("/api/title", responses={404: {"model": ErrorBody}})
    async def title() -> TitleView:
        published = await engine.published_title()
        if published is None:
            raise EngineError("no_title", "No title has been published yet.", 404)
        return published

    @public.post(
        "/api/challenges",
        status_code=201,
        responses={code: {"model": ErrorBody} for code in (403, 404, 429)},
    )
    async def challenge(body: ChallengeCreate, request: Request) -> Challenge:
        """Queues the text and nothing else. Only the owner can turn it into an experiment."""
        if not gate.open:
            raise EngineError("challenges_closed", "Challenges are not open here.", 404)
        try:
            admitted = gate.admits(body.invite, owner=is_owner(request))
        except InviteLimit as exc:
            raise EngineError(
                "invite_paused", "Too many wrong invite codes were tried. Try again later.", 429
            ) from exc
        if not admitted:
            raise EngineError("invite", "That invite code is not right.", 403)
        return await engine.add_challenge(body.text, body.name)

    @public.get("/api/session")
    async def session(request: Request) -> SessionView:
        return SessionView(owner=is_owner(request))

    @public.post("/api/session")
    async def sign_in(body: SignIn, response: Response) -> SessionView:
        token = auth.sign_in(body.passphrase)
        if token is None:
            await asyncio.sleep(auth.penalty_seconds())
            raise EngineError("unauthorized", "That passphrase is not right.", 401)
        response.set_cookie(
            COOKIE,
            token,
            max_age=SESSION_SECONDS,
            httponly=True,
            secure=secure_cookies,
            samesite="strict",
            path="/",
        )
        return SessionView(owner=True)

    @public.delete("/api/session")
    async def sign_out(request: Request, response: Response) -> SessionView:
        auth.sign_out(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/")
        return SessionView(owner=False)

    @private.post("/api/projects", status_code=201)
    async def create_project(body: ProjectCreate) -> Project:
        return await engine.create_project(auth.owner_id, body)

    @private.get("/api/projects")
    async def list_projects() -> list[Project]:
        return await engine.list_projects()

    @private.get("/api/projects/{project_id}")
    async def get_project(project_id: str) -> Project:
        return await engine.get_project(project_id)

    @private.post("/api/projects/{project_id}/issue-import")
    async def import_issue(project_id: str, body: IssueImport) -> IssueRef:
        return await engine.import_issue(project_id, body.issue_number)

    @private.post("/api/experiments/plan", status_code=201)
    async def plan(body: PlanRequest) -> ExperimentView:
        return await engine.plan(body)

    @private.get("/api/experiments")
    async def experiments() -> list[ExperimentView]:
        return await engine.list_experiments()

    @private.get("/api/experiments/{experiment_id}")
    async def experiment(experiment_id: str) -> ExperimentView:
        return await engine.get(experiment_id)

    @private.get("/api/experiments/{experiment_id}/digest")
    async def digest(experiment_id: str) -> PlanDigest:
        view = await engine.get(experiment_id)
        return PlanDigest(experiment_id=experiment_id, spec_sha256=spec_digest(view.spec))

    @private.post("/api/experiments/{experiment_id}/approve")
    async def approve(experiment_id: str, body: ApproveRequest) -> ExperimentView:
        return await engine.approve(experiment_id, auth.owner_id, body.spec_sha256)

    @private.post("/api/experiments/{experiment_id}/run", status_code=202)
    async def run(experiment_id: str, body: RunRequest) -> ExperimentView:
        return await engine.run(experiment_id, body.idempotency_key)

    @private.post("/api/experiments/{experiment_id}/cancel", status_code=202)
    async def cancel(experiment_id: str) -> ExperimentView:
        return await engine.cancel(experiment_id)

    @private.get("/api/title/live")
    async def live_title() -> TitleView:
        return await engine.title()

    @private.get("/api/challenges")
    async def challenges() -> list[Challenge]:
        return await engine.list_challenges()

    @private.post("/api/challenges/{challenge_id}/decline")
    async def decline(challenge_id: str) -> Challenge:
        return await engine.decline_challenge(challenge_id)

    @private.post("/api/challenges/{challenge_id}/plan", status_code=201)
    async def plan_challenge(challenge_id: str, body: BoutRequest) -> ExperimentView:
        return await engine.plan_challenge(challenge_id, body)

    @private.get("/api/experiments/{experiment_id}/timelines")
    async def timelines(experiment_id: str) -> list[Timeline]:
        return (await engine.get(experiment_id)).timelines

    @private.get("/api/experiments/{experiment_id}/comparison")
    async def comparison(experiment_id: str) -> ComparisonView:
        return await engine.comparison(experiment_id)

    @private.get("/api/experiments/{experiment_id}/artifacts/{artifact_id}")
    async def artifact(experiment_id: str, artifact_id: str) -> Response:
        ref, body = await engine.read_artifact(experiment_id, artifact_id)
        return Response(
            body,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": f'attachment; filename="{ref.filename}"',
                "X-Artifact-Sha256": ref.sha256,
            },
        )

    @private.post("/api/experiments/{experiment_id}/export")
    async def export(experiment_id: str) -> list[ConnectorEvidence]:
        return await engine.export(experiment_id)

    @private.get("/api/memory/search")
    async def memory(
        project_id: str, q: Annotated[str, Query(min_length=3, max_length=500)]
    ) -> list[FailureMatch]:
        return await engine.search_memory(project_id, q)

    @private.get("/api/memory")
    async def memory_records(project_id: str) -> list[FailureRecord]:
        return await engine.list_memory(project_id)

    @private.get("/api/experiments/{experiment_id}/events")
    async def events(
        experiment_id: str,
        request: Request,
        after: Annotated[int, Query(ge=0, lt=10**15)] = 0,
        last_event_id: Annotated[str | None, Header()] = None,
    ) -> StreamingResponse:
        await engine.get(experiment_id)
        cursor = after
        if last_event_id and _EVENT_ID.fullmatch(last_event_id):
            cursor = int(last_event_id)

        async def stream() -> AsyncIterator[str]:
            seq = cursor
            yield "retry: 2000\n\n"
            while not await request.is_disconnected():
                if not is_owner(request):
                    yield "event: signed-out\ndata: {}\n\n"
                    return
                batch = await engine.events_after(experiment_id, seq)
                for event in batch:
                    seq = event.seq
                    yield f"id: {seq}\nevent: lastfix\ndata: {event.model_dump_json()}\n\n"
                if batch:
                    continue
                if (await engine.get(experiment_id)).state in TERMINAL_EXPERIMENT_STATES:
                    if not await engine.events_after(experiment_id, seq, 1):
                        yield "event: end\ndata: {}\n\n"
                        return
                    continue
                if not await engine.wait_for_event(experiment_id, seq, 15.0):
                    yield ": keep-alive\n\n"

        return StreamingResponse(
            stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
        )

    app.include_router(public)
    app.include_router(private)

    if web_dir is not None:
        root = web_dir.resolve()

        @app.get("/{path:path}", include_in_schema=False)
        async def web(path: str) -> Response:
            if path.startswith("api/"):
                raise EngineError("not_found", "No such route.", 404)
            if "\0" in path or len(path) > 512:
                raise EngineError("not_found", "No such page.", 404)
            for name in (path, f"{path}.html", f"{path.rstrip('/')}/index.html".lstrip("/")):
                target = (root / name).resolve()
                if target.is_relative_to(root) and target.is_file():
                    return FileResponse(target)
            missing = root / "404.html"
            if missing.is_file():
                return FileResponse(missing, status_code=404)
            raise EngineError("not_found", "No such page.", 404)

    return app
