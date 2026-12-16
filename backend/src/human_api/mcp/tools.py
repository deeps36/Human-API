"""Tool logic behind the MCP server, independent of the MCP transport.

Reads (`search_threads`, `get_thread_summary`, `get_request_status`) run at once.
Writes (`add_thread_comment`, `create_jira_draft`, `publish_jira_ticket`) never run
when an agent calls them: they are checked, stored as a pending request and audit
logged. A human approves or rejects the request in the web app (REST), and only then
does the write run, through the normal ThreadService path and its permission checks,
with the approver as the acting user for drafting and publishing. No MCP tool can
approve a request, so an agent cannot approve its own writes.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from human_api.core.errors import DomainError, InvalidTransition, PermissionDenied, UnknownUser
from human_api.core.thread import Thread
from human_api.core.types import ThreadStatus
from human_api.db import repository as repo
from human_api.db.models import AuditLogRow, ToolRequestRow
from human_api.services.threads import ThreadService

WRITE_TOOLS = ("add_thread_comment", "create_jira_draft", "publish_jira_ticket")
AUDIT_TARGET = "mcp"  # kept apart from thread targets, whose audit rows are versioned


class NotFound(DomainError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat()


def request_view(row: ToolRequestRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "tool": row.tool,
        "thread_id": row.thread_id,
        "arguments": row.arguments,
        "requested_by": row.requested_by,
        "status": row.status,
        "decided_by": row.decided_by,
        "result": row.result,
        "created_at": _iso(row.created_at),
        "decided_at": _iso(row.decided_at),
    }


class HumanApiTools:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        threads: ThreadService,
        refresh_index: Callable[[], Any] | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.threads = threads
        # Another process (the web app) may have changed threads since startup.
        self.refresh_index = refresh_index

    # ----- audit ---------------------------------------------------------------

    def _audit(self, actor: str, action: str, details: dict[str, Any]) -> None:
        with self.session_factory.begin() as session:
            session.add(
                AuditLogRow(
                    seq=0,
                    actor=actor,
                    action=action,
                    target=AUDIT_TARGET,
                    details=details,
                    created_at=_now(),
                )
            )

    def _audited(self, user_id: str, tool: str, args: dict[str, Any], run: Callable[[], Any]):
        try:
            result = run()
        except DomainError as exc:
            self._audit(
                user_id,
                f"mcp.{tool}",
                {"arguments": args, "outcome": "refused", "error": str(exc)},
            )
            raise
        outcome = result.get("status", "ok") if isinstance(result, dict) else "ok"
        self._audit(user_id, f"mcp.{tool}", {"arguments": args, "outcome": outcome})
        return result

    # ----- helpers -------------------------------------------------------------

    def _require_user(self, user_id: str) -> None:
        with self.session_factory() as session:
            if repo.get_user(session, user_id) is None:
                raise UnknownUser(user_id)

    def _load(self, thread_id: str) -> Thread:
        try:
            return self.threads.load(thread_id)
        except KeyError as exc:
            raise NotFound(f"unknown thread {thread_id}") from exc

    def _require_participant(self, thread: Thread, user_id: str) -> None:
        try:
            thread.actor(user_id)
        except UnknownUser as exc:
            raise PermissionDenied(f"{user_id} is not a participant of {thread.id}") from exc

    def _require_authority(self, thread: Thread, user_id: str, what: str) -> None:
        self._require_participant(thread, user_id)
        if not thread.actor(user_id).is_authority:
            raise PermissionDenied(f"only the reporter, assignee or an admin can {what}")

    # ----- reads ---------------------------------------------------------------

    def search_threads(self, user_id: str, query: str, limit: int = 5) -> dict[str, Any]:
        args = {"query": query, "limit": limit}

        def run() -> dict[str, Any]:
            self._require_user(user_id)
            if self.refresh_index is not None:
                self.refresh_index()
            hits = self.threads.duplicates.index.search(query, k=max(1, min(limit, 20)))
            results = []
            for hit in hits:
                thread = self._load(hit.doc.thread_id)
                results.append(
                    {
                        "thread_id": thread.id,
                        "title": thread.title,
                        "status": thread.status.value,
                        "issue_type": thread.issue_type.value,
                        "semantic": round(hit.semantic, 4),
                        "keyword": round(hit.bm25, 4),
                    }
                )
            return {"query": query, "results": results}

        return self._audited(user_id, "search_threads", args, run)

    def get_thread_summary(self, user_id: str, thread_id: str) -> dict[str, Any]:
        def run() -> dict[str, Any]:
            self._require_user(user_id)
            thread = self._load(thread_id)
            summary = self.threads.summary(thread_id)
            draft = thread.current_draft
            return {
                "thread_id": thread_id,
                "title": thread.title,
                "status": thread.status.value,
                "readiness": round(thread.readiness().score, 3),
                "missing_fields": list(thread.readiness().missing_required),
                "draft": None
                if draft is None
                else {"id": draft.id, "status": draft.status.value, "jira_key": draft.jira_key},
                "summary": summary,
            }

        return self._audited(user_id, "get_thread_summary", {"thread_id": thread_id}, run)

    def get_request_status(self, user_id: str, request_id: str) -> dict[str, Any]:
        def run() -> dict[str, Any]:
            with self.session_factory() as session:
                row = session.get(ToolRequestRow, request_id)
                if row is None or row.requested_by != user_id:
                    raise NotFound(f"unknown request {request_id}")
                return request_view(row)

        return self._audited(user_id, "get_request_status", {"request_id": request_id}, run)

    # ----- writes: request ------------------------------------------------------

    def _request(self, user_id: str, tool: str, thread_id: str, args: dict[str, Any]):
        with self.session_factory.begin() as session:
            row = ToolRequestRow(
                id=f"R-{secrets.token_hex(4)}",
                tool=tool,
                thread_id=thread_id,
                arguments=args,
                requested_by=user_id,
                status="pending",
                result={},
                created_at=_now(),
            )
            session.add(row)
            session.flush()
            return {**request_view(row), "message": "waiting for human approval in the web app"}

    def add_thread_comment(self, user_id: str, thread_id: str, text: str) -> dict[str, Any]:
        args = {"thread_id": thread_id, "text": text}

        def run() -> dict[str, Any]:
            if not text.strip():
                raise InvalidTransition("comment text is empty")
            thread = self._load(thread_id)
            self._require_participant(thread, user_id)
            return self._request(user_id, "add_thread_comment", thread_id, args)

        return self._audited(user_id, "add_thread_comment", args, run)

    def create_jira_draft(self, user_id: str, thread_id: str) -> dict[str, Any]:
        args = {"thread_id": thread_id}

        def run() -> dict[str, Any]:
            thread = self._load(thread_id)
            self._require_participant(thread, user_id)
            draft = thread.current_draft
            if draft is not None and draft.status.value in ("draft", "approved"):
                return {"status": "exists", "draft_id": draft.id, "thread_id": thread_id}
            if thread.status is not ThreadStatus.NEEDS_INFO:
                missing = ", ".join(thread.readiness().missing_required) or "none"
                raise InvalidTransition(
                    f"thread is {thread.status.value}; drafts are made automatically when "
                    f"ready, or on request in needs_info (missing: {missing})"
                )
            return self._request(user_id, "create_jira_draft", thread_id, args)

        return self._audited(user_id, "create_jira_draft", args, run)

    def publish_jira_ticket(self, user_id: str, thread_id: str, draft_id: str) -> dict[str, Any]:
        args = {"thread_id": thread_id, "draft_id": draft_id}

        def run() -> dict[str, Any]:
            thread = self._load(thread_id)
            self._require_participant(thread, user_id)
            draft = thread.current_draft
            if draft is None or draft.id != draft_id or draft.status.value != "draft":
                raise InvalidTransition(f"draft {draft_id} is not awaiting approval")
            return self._request(user_id, "publish_jira_ticket", thread_id, args)

        return self._audited(user_id, "publish_jira_ticket", args, run)

    # ----- writes: human decision (REST only, never an MCP tool) ----------------

    def list_requests(self, status: str | None = "pending") -> list[dict[str, Any]]:
        with self.session_factory() as session:
            stmt = select(ToolRequestRow).order_by(ToolRequestRow.created_at.desc())
            if status:
                stmt = stmt.where(ToolRequestRow.status == status)
            return [request_view(r) for r in session.scalars(stmt)]

    def _pending(self, request_id: str) -> ToolRequestRow:
        with self.session_factory() as session:
            row = session.get(ToolRequestRow, request_id)
            if row is None:
                raise NotFound(f"unknown request {request_id}")
            if row.status != "pending":
                raise InvalidTransition(f"request {request_id} is already {row.status}")
            session.expunge(row)
            return row

    def _finish(self, request_id: str, status: str, by: str, result: dict[str, Any]) -> dict:
        with self.session_factory.begin() as session:
            row = session.get(ToolRequestRow, request_id)
            assert row is not None
            row.status, row.decided_by, row.result, row.decided_at = status, by, result, _now()
            session.flush()
            view = request_view(row)
        self._audit(by, f"mcp.request.{status}", {"request_id": request_id, "tool": view["tool"]})
        return view

    def approve(self, request_id: str, approver_id: str) -> dict[str, Any]:
        row = self._pending(request_id)
        thread = self._load(row.thread_id)
        args = row.arguments
        if row.tool == "add_thread_comment":
            self._require_authority(thread, approver_id, "approve agent comments")
            detail = self.threads.post_message(row.thread_id, row.requested_by, args["text"])
            result = {"message_id": detail["messages"][-1]["id"]} if detail["messages"] else {}
        elif row.tool == "create_jira_draft":
            # The core checks the approver may draft anyway (reporter, assignee, admin).
            detail = self.threads.draft_anyway(row.thread_id, approver_id)
            result = {"draft_id": detail["drafts"][-1]["id"]}
        elif row.tool == "publish_jira_ticket":
            # The core checks the approver may approve (reporter or admin).
            detail = self.threads.approve_and_publish(row.thread_id, approver_id, args["draft_id"])
            result = {"jira_key": detail["drafts"][-1]["jira_key"]}
        else:  # pragma: no cover - rows are only written by this class
            raise InvalidTransition(f"unknown tool {row.tool}")
        return self._finish(request_id, "executed", approver_id, result)

    def reject(self, request_id: str, approver_id: str, reason: str = "") -> dict[str, Any]:
        row = self._pending(request_id)
        thread = self._load(row.thread_id)
        self._require_authority(thread, approver_id, "reject agent requests")
        return self._finish(request_id, "rejected", approver_id, {"reason": reason})
