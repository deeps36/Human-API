"""Thread application service: load, change through the core, save, announce.

Every change runs inside one database transaction under a per-thread lock, so two
people posting at once cannot overwrite each other's facts.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, Protocol

from sqlalchemy.orm import Session, sessionmaker

from human_api.core.errors import UnknownUser
from human_api.core.readiness import ReadinessRules
from human_api.core.thread import Thread, TicketGateway
from human_api.core.types import IssueType
from human_api.db import repository as repo
from human_api.services.duplicates import DuplicateService, cited_summary
from human_api.services.intake import BotMessage, IntakeService, draft_message
from human_api.services.serialize import thread_detail_view, thread_summary_view


class EventSink(Protocol):
    def publish(self, event: dict[str, Any]) -> None: ...


class NullSink:
    def publish(self, event: dict[str, Any]) -> None:
        pass


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


class ThreadService:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        rules: ReadinessRules,
        intake: IntakeService,
        gateway: TicketGateway,
        events: EventSink | None = None,
        duplicates: DuplicateService | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.rules = rules
        self.intake = intake
        self.gateway = gateway
        self.events = events or NullSink()
        self.duplicates = duplicates
        # Set when orchestration runs on LangGraph: approvals become durable graph runs.
        self.approvals: Any = None
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        # Hooks for later phases (duplicate detection, indexing) run after each change.
        self.after_change: list[Callable[[Session, Thread, list[BotMessage]], None]] = []
        if duplicates is not None:
            self.after_change.append(duplicates.after_change)

    # ----- plumbing ----------------------------------------------------------

    def _lock(self, thread_id: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(thread_id, threading.Lock())

    @contextmanager
    def _session(self) -> Iterator[Session]:
        session = self.session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def _post_bot(self, session: Session, thread_id: str, messages: list[BotMessage]) -> None:
        for m in messages:
            repo.add_message(
                session,
                message_id=new_id("m"),
                thread_id=thread_id,
                author_id=None,
                body=m.body,
                kind=m.kind,
                data=m.data,
            )

    def _finish(self, session: Session, thread: Thread, bot: list[BotMessage]) -> None:
        for hook in self.after_change:
            hook(session, thread, bot)
        self._post_bot(session, thread.id, bot)
        repo.save_thread(session, thread)

    def _change(
        self,
        thread_id: str,
        actor_id: str,
        change: Callable[[Thread, Session], Any],
        announce: Callable[[Any], list[BotMessage]] | None = None,
    ) -> dict[str, Any]:
        """Apply a human change. `announce` turns its result into bot messages, if any."""
        with self._lock(thread_id), self._session() as session:
            thread = repo.load_thread(session, thread_id, self.rules)
            thread.actor(actor_id)  # must be a participant
            result = change(thread, session)
            bot = announce(result) if announce else []
            bot += self.intake.advance(thread)
            self._finish(session, thread, bot)
            view = self._detail(session, thread, actor_id)
        self._start_approval(thread)
        self.events.publish({"type": "thread.updated", "thread_id": thread_id})
        return view

    def _start_approval(self, thread: Thread) -> None:
        draft = thread.current_draft
        if self.approvals is not None and draft is not None and draft.status.value == "draft":
            self.approvals.start(thread.id, draft.id)

    def apply_decision(self, thread_id: str, draft_id: str, decision: dict[str, str]) -> None:
        """Called by the approval graph once a human decides."""
        actor_id = decision["by"]
        if decision["action"] == "approve":

            def approve(thread: Thread, session: Session) -> None:
                thread.approve_draft(draft_id, actor_id)
                thread.publish(draft_id, self.gateway)

            self._change(thread_id, actor_id, approve)
        else:
            reason = decision.get("reason", "")
            self._change(
                thread_id, actor_id, lambda t, s: t.reject_draft(draft_id, actor_id, reason)
            )

    def _detail(self, session: Session, thread: Thread, viewer_id: str | None) -> dict[str, Any]:
        return thread_detail_view(
            thread,
            repo.list_messages(session, thread.id),
            viewer_id,
            repo.get_thread_row(session, thread.id),
        )

    # ----- reads -------------------------------------------------------------

    def get(self, thread_id: str, viewer_id: str | None = None) -> dict[str, Any]:
        with self._session() as session:
            thread = repo.load_thread(session, thread_id, self.rules)
            return self._detail(session, thread, viewer_id)

    def load(self, thread_id: str) -> Thread:
        with self._session() as session:
            return repo.load_thread(session, thread_id, self.rules)

    def list(self) -> list[dict[str, Any]]:
        with self._session() as session:
            return [
                thread_summary_view(repo.load_thread(session, row.id, self.rules), row)
                for row in repo.list_thread_rows(session)
            ]

    # ----- writes ------------------------------------------------------------

    def create_thread(self, reporter_id: str, text: str) -> dict[str, Any]:
        thread_id = new_id("T")
        message_id = new_id("m")
        with self._lock(thread_id), self._session() as session:
            reporter = repo.get_user(session, reporter_id)
            if reporter is None:
                raise UnknownUser(reporter_id)
            thread, result = self.intake.start_thread(thread_id, reporter, text, message_id)
            thread.title = text.strip().splitlines()[0][:120]
            repo.save_thread(session, thread)  # the row must exist before its messages
            repo.add_message(
                session,
                message_id=message_id,
                thread_id=thread_id,
                author_id=reporter_id,
                body=text,
            )
            self._finish(session, thread, list(result.bot_messages))
            view = self._detail(session, thread, reporter_id)
        self._start_approval(thread)
        self.events.publish({"type": "thread.created", "thread_id": thread_id})
        return view

    def post_message(self, thread_id: str, author_id: str, text: str) -> dict[str, Any]:
        with self._lock(thread_id), self._session() as session:
            thread = repo.load_thread(session, thread_id, self.rules)
            if author_id not in thread.users:
                user = repo.get_user(session, author_id)
                if user is None:
                    raise UnknownUser(author_id)
                thread.add_participant(user)
            message_id = new_id("m")
            repo.add_message(
                session, message_id=message_id, thread_id=thread_id, author_id=author_id, body=text
            )
            result = self.intake.handle_message(thread, author_id, message_id, text)
            self._finish(session, thread, list(result.bot_messages))
            view = self._detail(session, thread, author_id)
        self._start_approval(thread)
        self.events.publish({"type": "thread.updated", "thread_id": thread_id})
        return view

    def assign(self, thread_id: str, actor_id: str, assignee_id: str) -> dict[str, Any]:
        def change(thread: Thread, session: Session) -> None:
            if assignee_id not in thread.users:
                user = repo.get_user(session, assignee_id)
                if user is None:
                    raise UnknownUser(assignee_id)
                thread.add_participant(user)
            thread.assign(assignee_id, by=actor_id)

        return self._change(thread_id, actor_id, change)

    def set_issue_type(self, thread_id: str, actor_id: str, issue_type: IssueType) -> dict:
        return self._change(
            thread_id, actor_id, lambda t, s: t.set_issue_type(issue_type, actor_id)
        )

    def confirm_summary(self, thread_id: str, actor_id: str) -> dict[str, Any]:
        def change(thread: Thread, session: Session) -> None:
            snapshot = thread.pending_summary or thread.ledger.summary_snapshot()
            thread.confirm_summary(actor_id, snapshot)

        return self._change(thread_id, actor_id, change)

    def confirm_field(self, thread_id: str, actor_id: str, field: str) -> dict[str, Any]:
        return self._change(thread_id, actor_id, lambda t, s: t.confirm_field(field, actor_id))

    def resolve_conflict(
        self, thread_id: str, actor_id: str, conflict_id: str, value: str
    ) -> dict[str, Any]:
        return self._change(
            thread_id, actor_id, lambda t, s: t.resolve_conflict(conflict_id, value, actor_id)
        )

    def reopen(self, thread_id: str, actor_id: str) -> dict[str, Any]:
        return self._change(thread_id, actor_id, lambda t, s: t.reopen_clarification(actor_id))

    def draft_anyway(self, thread_id: str, actor_id: str) -> dict[str, Any]:
        return self._change(
            thread_id,
            actor_id,
            lambda t, s: t.draft_anyway(actor_id),
            announce=lambda draft: [draft_message(draft)],
        )

    def edit_draft(
        self, thread_id: str, actor_id: str, draft_id: str, changes: dict[str, Any]
    ) -> dict[str, Any]:
        return self._change(
            thread_id, actor_id, lambda t, s: t.edit_draft(draft_id, actor_id, **changes)
        )

    def approve_and_publish(self, thread_id: str, actor_id: str, draft_id: str) -> dict:
        """Approval is the human gate; publishing follows it immediately."""

        if self.approvals is not None:
            self.approvals.decide(thread_id, draft_id, {"action": "approve", "by": actor_id})
            return self.get(thread_id, actor_id)

        def change(thread: Thread, session: Session) -> None:
            thread.approve_draft(draft_id, actor_id)
            thread.publish(draft_id, self.gateway)

        return self._change(thread_id, actor_id, change)

    def reject_draft(
        self, thread_id: str, actor_id: str, draft_id: str, reason: str
    ) -> dict[str, Any]:
        if self.approvals is not None:
            decision = {"action": "reject", "by": actor_id, "reason": reason}
            self.approvals.decide(thread_id, draft_id, decision)
            return self.get(thread_id, actor_id)
        return self._change(
            thread_id, actor_id, lambda t, s: t.reject_draft(draft_id, actor_id, reason)
        )

    # ----- duplicates ----------------------------------------------------------

    def summary(self, thread_id: str) -> dict[str, Any]:
        with self._session() as session:
            thread = repo.load_thread(session, thread_id, self.rules)
            return cited_summary(thread, repo.list_messages(session, thread_id))

    def confirm_duplicate(self, thread_id: str, actor_id: str, canonical_id: str) -> dict:
        """Redirect the reporter to the canonical thread. No new ticket is created."""
        first, second = sorted([thread_id, canonical_id])
        with self._lock(first), self._lock(second), self._session() as session:
            thread = repo.load_thread(session, thread_id, self.rules)
            canonical = repo.load_thread(session, canonical_id, self.rules)
            if canonical.canonical_thread_id:
                raise ValueError(f"{canonical_id} is itself a duplicate; pick its canonical thread")
            thread.mark_duplicate(canonical_id, actor_id)
            summary = cited_summary(canonical, repo.list_messages(session, canonical_id))
            self._post_bot(
                session,
                thread_id,
                [
                    BotMessage(
                        "duplicate_summary",
                        summary["text"],
                        {"canonical_thread_id": canonical_id, "citations": summary["citations"]},
                    )
                ],
            )
            reporter = thread.users[thread.reporter_id]
            if reporter.id not in canonical.users:
                canonical.add_participant(reporter)
            self._post_bot(
                session,
                canonical_id,
                [
                    BotMessage(
                        "info",
                        f"{reporter.name} reported the same issue in {thread_id}.",
                        {"duplicate_thread_id": thread_id},
                    )
                ],
            )
            repo.save_thread(session, canonical)
            self._finish(session, thread, [])
            view = self._detail(session, thread, actor_id)
        self.events.publish({"type": "thread.updated", "thread_id": thread_id})
        self.events.publish({"type": "thread.updated", "thread_id": canonical_id})
        return view

    def dismiss_duplicate(self, thread_id: str, actor_id: str) -> dict[str, Any]:
        def change(thread: Thread, session: Session) -> None:
            thread.dismiss_duplicates(actor_id)
            # Mark the open suggestions so clients can show them as dismissed.
            for message in repo.list_messages(session, thread_id):
                data = message.data or {}
                if message.kind == "duplicate_suggestion" and not data.get("dismissed"):
                    message.data = {**data, "dismissed": True, "dismissed_by": actor_id}

        return self._change(thread_id, actor_id, change)
