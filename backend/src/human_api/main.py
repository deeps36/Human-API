"""FastAPI application: REST, WebSocket, auth, error mapping."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from human_api.adapters.jira_fake import InMemoryJira
from human_api.api.auth import AuthError, issue_token, read_token
from human_api.api.events import Broadcaster
from human_api.api.tool_requests import register as register_tool_requests
from human_api.config import Settings
from human_api.config import settings as default_settings
from human_api.core.errors import InvalidTransition, PermissionDenied, UnknownUser
from human_api.core.readiness import load_rules
from human_api.core.types import IssueType
from human_api.db import repository as repo
from human_api.db.session import create_schema, make_engine, make_session_factory
from human_api.extraction.extractor import Extractor
from human_api.extraction.factory import build_extractor
from human_api.retrieval.duplicates import DuplicateDetector, Thresholds
from human_api.retrieval.embed import HashingEmbedder
from human_api.retrieval.index import HybridIndex
from human_api.seed import seed_demo_threads, seed_users
from human_api.services.duplicates import DuplicateService
from human_api.services.intake import IntakeService
from human_api.services.serialize import iso, user_view
from human_api.services.threads import ThreadService


class LoginBody(BaseModel):
    user_id: str


class TextBody(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class AssignBody(BaseModel):
    assignee_id: str


class IssueTypeBody(BaseModel):
    issue_type: IssueType


class ResolveBody(BaseModel):
    value: str = Field(min_length=1)


class DraftEditBody(BaseModel):
    summary: str | None = None
    description: str | None = None
    priority: str | None = None
    labels: list[str] | None = None


class CanonicalBody(BaseModel):
    canonical_thread_id: str


class RejectBody(BaseModel):
    reason: str = ""


def create_app(
    settings: Settings | None = None,
    *,
    extractor: Extractor | None = None,
    seed: bool = True,
) -> FastAPI:
    settings = settings or default_settings
    engine = make_engine(settings.database_url)
    create_schema(engine)
    session_factory = make_session_factory(engine)
    rules = load_rules()
    broadcaster = Broadcaster()
    jira = InMemoryJira()
    intake: Any = IntakeService(rules, extractor or build_extractor(settings))
    if settings.orchestrator == "langgraph":
        from human_api.orchestration.graph import GraphIntake

        intake = GraphIntake(intake)
    if settings.retrieval_backend == "pgvector":
        from human_api.retrieval.pg import PgVectorIndex

        index = PgVectorIndex(engine, HashingEmbedder())
    else:
        index = HybridIndex(HashingEmbedder())
    thresholds = Thresholds(settings.duplicate_strong, settings.duplicate_possible)
    duplicates = DuplicateService(index, DuplicateDetector(index, thresholds))
    threads = ThreadService(session_factory, rules, intake, jira, broadcaster, duplicates)
    if settings.orchestrator == "langgraph":
        from human_api.orchestration.graph import ApprovalWorkflow

        threads.approvals = ApprovalWorkflow(settings.checkpoint_path, threads.apply_decision)

    if seed:
        with session_factory.begin() as session:
            seed_users(session)
            if settings.seed_demo_threads:
                seed_demo_threads(session, rules, jira)
    duplicates.rebuild(session_factory, rules)
    from human_api.evals.store import import_committed_results

    import_committed_results(session_factory)
    from human_api.mcp.tools import HumanApiTools, NotFound

    mcp_tools = HumanApiTools(
        session_factory, threads, refresh_index=lambda: duplicates.rebuild(session_factory, rules)
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        broadcaster.bind(asyncio.get_running_loop())
        yield
        if threads.approvals is not None:
            threads.approvals.close()

    app = FastAPI(title="Human API", version="0.3.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.rules = rules
    app.state.threads = threads
    app.state.jira = jira
    app.state.broadcaster = broadcaster
    app.state.mcp_tools = mcp_tools

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ----- errors --------------------------------------------------------------

    def _error(status: int, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=status, content={"detail": str(exc).strip("'")})

    @app.exception_handler(PermissionDenied)
    async def _forbidden(_: Request, exc: PermissionDenied) -> JSONResponse:
        return _error(403, exc)

    @app.exception_handler(UnknownUser)
    async def _unknown_user(_: Request, exc: UnknownUser) -> JSONResponse:
        return _error(403, Exception(f"not a participant: {exc}"))

    @app.exception_handler(InvalidTransition)
    async def _conflict(_: Request, exc: InvalidTransition) -> JSONResponse:
        return _error(409, exc)

    @app.exception_handler(NotFound)
    async def _tool_not_found(_: Request, exc: NotFound) -> JSONResponse:
        return _error(404, exc)

    @app.exception_handler(KeyError)
    async def _not_found(_: Request, exc: KeyError) -> JSONResponse:
        return _error(404, Exception(f"not found: {exc}"))

    @app.exception_handler(ValueError)
    async def _invalid(_: Request, exc: ValueError) -> JSONResponse:
        return _error(422, exc)

    # ----- auth ----------------------------------------------------------------

    def current_user(authorization: Annotated[str | None, Header()] = None) -> str:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(401, "missing bearer token")
        try:
            user_id = read_token(authorization.split(" ", 1)[1], settings.jwt_secret)
        except AuthError as exc:
            raise HTTPException(401, str(exc)) from exc
        with session_factory() as session:
            if repo.get_user(session, user_id) is None:
                raise HTTPException(401, "unknown user")
        return user_id

    Me = Annotated[str, Depends(current_user)]
    register_tool_requests(app, mcp_tools, Me)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/users")
    def users() -> list[dict[str, Any]]:
        with session_factory() as session:
            return [user_view(u) for u in repo.list_users(session)]

    @app.post("/auth/login")
    def login(body: LoginBody) -> dict[str, Any]:
        with session_factory() as session:
            user = repo.get_user(session, body.user_id)
        if user is None:
            raise HTTPException(401, "unknown user")
        token = issue_token(user.id, settings.jwt_secret, settings.jwt_ttl_minutes)
        return {"token": token, "user": user_view(user)}

    @app.get("/auth/me")
    def me(user_id: Me) -> dict[str, Any]:
        with session_factory() as session:
            return user_view(repo.get_user(session, user_id))

    # ----- threads ---------------------------------------------------------------

    @app.get("/threads")
    def list_threads(_: Me) -> list[dict[str, Any]]:
        return threads.list()

    @app.post("/threads", status_code=201)
    def create_thread(body: TextBody, user_id: Me) -> dict[str, Any]:
        return threads.create_thread(user_id, body.text)

    @app.get("/threads/{thread_id}")
    def get_thread(thread_id: str, user_id: Me) -> dict[str, Any]:
        return threads.get(thread_id, user_id)

    @app.post("/threads/{thread_id}/messages")
    def post_message(thread_id: str, body: TextBody, user_id: Me) -> dict[str, Any]:
        return threads.post_message(thread_id, user_id, body.text)

    @app.post("/threads/{thread_id}/assign")
    def assign(thread_id: str, body: AssignBody, user_id: Me) -> dict[str, Any]:
        return threads.assign(thread_id, user_id, body.assignee_id)

    @app.post("/threads/{thread_id}/issue-type")
    def set_issue_type(thread_id: str, body: IssueTypeBody, user_id: Me) -> dict[str, Any]:
        return threads.set_issue_type(thread_id, user_id, body.issue_type)

    @app.post("/threads/{thread_id}/confirm-summary")
    def confirm_summary(thread_id: str, user_id: Me) -> dict[str, Any]:
        return threads.confirm_summary(thread_id, user_id)

    @app.post("/threads/{thread_id}/facts/{field}/confirm")
    def confirm_field(thread_id: str, field: str, user_id: Me) -> dict[str, Any]:
        return threads.confirm_field(thread_id, user_id, field)

    @app.post("/threads/{thread_id}/conflicts/{conflict_id}/resolve")
    def resolve(thread_id: str, conflict_id: str, body: ResolveBody, user_id: Me) -> dict:
        return threads.resolve_conflict(thread_id, user_id, conflict_id, body.value)

    @app.post("/threads/{thread_id}/reopen")
    def reopen(thread_id: str, user_id: Me) -> dict[str, Any]:
        return threads.reopen(thread_id, user_id)

    @app.post("/threads/{thread_id}/draft-anyway")
    def draft_anyway(thread_id: str, user_id: Me) -> dict[str, Any]:
        return threads.draft_anyway(thread_id, user_id)

    @app.patch("/threads/{thread_id}/drafts/{draft_id}")
    def edit_draft(thread_id: str, draft_id: str, body: DraftEditBody, user_id: Me) -> dict:
        changes = body.model_dump(exclude_none=True)
        return threads.edit_draft(thread_id, user_id, draft_id, changes)

    @app.post("/threads/{thread_id}/drafts/{draft_id}/approve")
    def approve(thread_id: str, draft_id: str, user_id: Me) -> dict[str, Any]:
        return threads.approve_and_publish(thread_id, user_id, draft_id)

    @app.post("/threads/{thread_id}/drafts/{draft_id}/reject")
    def reject(thread_id: str, draft_id: str, body: RejectBody, user_id: Me) -> dict:
        return threads.reject_draft(thread_id, user_id, draft_id, body.reason)

    @app.get("/threads/{thread_id}/summary")
    def thread_summary(thread_id: str, _: Me) -> dict[str, Any]:
        return threads.summary(thread_id)

    @app.get("/threads/{thread_id}/duplicates")
    def duplicate_candidates(thread_id: str, _: Me) -> list[dict[str, Any]]:
        with session_factory() as session:
            thread = repo.load_thread(session, thread_id, rules)
            return [c.as_dict() for c in duplicates.candidates(session, thread)]

    @app.post("/threads/{thread_id}/duplicate/confirm")
    def confirm_duplicate(thread_id: str, body: CanonicalBody, user_id: Me) -> dict[str, Any]:
        return threads.confirm_duplicate(thread_id, user_id, body.canonical_thread_id)

    @app.post("/threads/{thread_id}/duplicate/dismiss")
    def dismiss_duplicate(thread_id: str, user_id: Me) -> dict[str, Any]:
        return threads.dismiss_duplicate(thread_id, user_id)

    @app.get("/audit")
    def audit(_: Me, limit: int = 200) -> list[dict[str, Any]]:
        with session_factory() as session:
            return [
                {
                    "at": iso(r.created_at),
                    "actor": r.actor,
                    "action": r.action,
                    "target": r.target,
                    "details": r.details,
                }
                for r in repo.audit_log(session, limit)
            ]

    @app.get("/evals/runs")
    def eval_runs(user: Me, limit: int = 20) -> list[dict[str, Any]]:
        from human_api.evals.store import list_runs

        return list_runs(session_factory, limit)

    @app.get("/jira/issues")
    def jira_issues(_: Me) -> list[dict[str, Any]]:
        return [
            {
                "key": key,
                "summary": d.summary,
                "priority": d.priority,
                "labels": d.labels,
                "assignee_id": d.assignee_id,
                "reporter_id": d.reporter_id,
                "thread_id": d.thread_id,
                "incomplete": d.incomplete,
            }
            for key, d in jira.issues.items()
        ]

    @app.websocket("/ws")
    async def websocket(ws: WebSocket, token: str = "") -> None:
        try:
            read_token(token, settings.jwt_secret)
        except AuthError:
            await ws.close(code=4401)
            return
        await ws.accept()
        broadcaster.add(ws)
        try:
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            broadcaster.remove(ws)

    return app
