"""The thread aggregate: facts, clarification rounds, drafts, audit log.

Every mutation goes through a method here, checks permissions and state, and is
written to the audit log. Decisions about what to do next live in workflow.py.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from human_api.core.drafting import DraftStatus, TicketDraft, build_draft
from human_api.core.errors import InvalidTransition, PermissionDenied, UnknownUser
from human_api.core.facts import ConfirmationOutcome, FactLedger, FieldVersion, ProposalOutcome
from human_api.core.readiness import ReadinessReport, ReadinessRules, evaluate
from human_api.core.types import (
    PRE_DRAFT_STATUSES,
    Actor,
    AuditEvent,
    GlobalRole,
    IssueType,
    ThreadStatus,
    User,
    utcnow,
)

SYSTEM = "system"
DEFAULT_MAX_CLARIFICATION_ROUNDS = 3
_EDITABLE_DRAFT_FIELDS = frozenset({"summary", "description", "priority", "labels"})


class TicketGateway(Protocol):
    def create_issue(self, draft: TicketDraft) -> str: ...


@dataclass(frozen=True)
class NeedsInfoNotice:
    thread_id: str
    missing_fields: tuple[str, ...]
    notify: tuple[str, ...]
    message: str


class Thread:
    def __init__(
        self,
        thread_id: str,
        issue_type: IssueType,
        reporter: User,
        rules: ReadinessRules,
        *,
        participants: Iterable[User] = (),
        max_clarification_rounds: int = DEFAULT_MAX_CLARIFICATION_ROUNDS,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.id = thread_id
        self.issue_type = issue_type
        self.reporter_id = reporter.id
        self.assignee_id: str | None = None
        self.users: dict[str, User] = {reporter.id: reporter}
        for user in participants:
            self.users[user.id] = user
        self.rules = rules
        self.max_clarification_rounds = max_clarification_rounds
        self.clarification_rounds = 0
        self.awaiting_answer = False
        # The field -> version snapshot last shown to the reporter for batch confirmation.
        self.pending_summary: dict[str, int] | None = None
        self.status = ThreadStatus.CLARIFYING
        self.ledger = FactLedger(clock)
        self.drafts: list[TicketDraft] = []
        self.audit: list[AuditEvent] = []
        self.title = ""
        self.canonical_thread_id: str | None = None
        # Threads already suggested as duplicates, so each is suggested only once.
        self.duplicates_seen: list[str] = []
        self._clock = clock
        self._log(reporter.id, "thread.created", {"issue_type": issue_type.value})

    @classmethod
    def restore(
        cls,
        *,
        thread_id: str,
        issue_type: IssueType,
        reporter_id: str,
        assignee_id: str | None,
        users: Iterable[User],
        rules: ReadinessRules,
        status: ThreadStatus,
        clarification_rounds: int,
        awaiting_answer: bool,
        pending_summary: dict[str, int] | None,
        ledger: FactLedger,
        drafts: list[TicketDraft],
        audit: list[AuditEvent],
        title: str = "",
        canonical_thread_id: str | None = None,
        duplicates_seen: list[str] | None = None,
        max_clarification_rounds: int = DEFAULT_MAX_CLARIFICATION_ROUNDS,
        clock: Callable[[], datetime] = utcnow,
    ) -> Thread:
        """Rebuild a stored thread without re-running creation side effects."""
        thread = cls.__new__(cls)
        thread.id = thread_id
        thread.issue_type = issue_type
        thread.reporter_id = reporter_id
        thread.assignee_id = assignee_id
        thread.users = {u.id: u for u in users}
        thread.rules = rules
        thread.max_clarification_rounds = max_clarification_rounds
        thread.clarification_rounds = clarification_rounds
        thread.awaiting_answer = awaiting_answer
        thread.pending_summary = pending_summary
        thread.status = status
        thread.ledger = ledger
        thread.drafts = drafts
        thread.audit = audit
        thread.title = title
        thread.canonical_thread_id = canonical_thread_id
        thread.duplicates_seen = list(duplicates_seen or [])
        thread._clock = clock
        return thread

    # ----- people ----------------------------------------------------------

    def actor(self, user_id: str) -> Actor:
        user = self.users.get(user_id)
        if user is None:
            raise UnknownUser(user_id)
        return Actor(
            user_id=user_id,
            is_reporter=user_id == self.reporter_id,
            is_assignee=user_id == self.assignee_id,
            is_admin=user.role is GlobalRole.ADMIN,
        )

    def add_participant(self, user: User) -> None:
        self.users[user.id] = user
        self._log(user.id, "participant.joined", {})

    def assign(self, assignee_id: str, by: str) -> None:
        actor = self.actor(by)
        if not actor.is_authority:
            raise PermissionDenied("only the reporter, assignee or an admin can assign")
        self.actor(assignee_id)  # must be a participant
        self.assignee_id = assignee_id
        self._log(by, "thread.assigned", {"assignee": assignee_id})

    # ----- facts -----------------------------------------------------------

    def readiness(self) -> ReadinessReport:
        return evaluate(self.rules, self.issue_type, self.ledger.current_values())

    def facts(self) -> dict[str, FieldVersion]:
        return self.ledger.current_values()

    def propose_fact(
        self, field: str, value: str, by: str, source_message_id: str | None = None
    ) -> ProposalOutcome:
        actor = self.actor(by)
        self._require_not_published()
        self._require_not_duplicate()
        outcome = self.ledger.propose(field, value, actor, source_message_id)
        self.awaiting_answer = False
        details: dict[str, Any] = {"field": field, "value": value, "result": outcome.result.value}
        if outcome.conflict is not None:
            details["conflict"] = outcome.conflict.id
        self._log(by, "fact.proposed", details, source_message_id)
        self._refresh_status()
        return outcome

    def confirm_summary(self, by: str, snapshot: Mapping[str, int]) -> ConfirmationOutcome:
        outcome = self.ledger.confirm_summary(self.actor(by), snapshot)
        self.pending_summary = None
        self._log(
            by,
            "facts.confirmed_summary",
            {"confirmed": [v.field for v in outcome.confirmed], "skipped": dict(outcome.skipped)},
        )
        self._refresh_status()
        return outcome

    def confirm_field(self, field: str, by: str) -> FieldVersion:
        version = self.ledger.confirm_field(field, self.actor(by))
        self._log(by, "fact.confirmed", {"field": field, "version": version.version})
        self._refresh_status()
        return version

    def resolve_conflict(
        self, conflict_id: str, value: str, by: str, source_message_id: str | None = None
    ) -> FieldVersion:
        version = self.ledger.resolve_conflict(
            conflict_id, value, self.actor(by), source_message_id
        )
        self._log(
            by,
            "conflict.resolved",
            {"conflict": conflict_id, "field": version.field, "value": value},
            source_message_id,
        )
        self._refresh_status()
        return version

    def set_issue_type(self, issue_type: IssueType, by: str) -> None:
        if not self.actor(by).is_authority:
            raise PermissionDenied("only the reporter, assignee or an admin can change the type")
        self._require_status(*PRE_DRAFT_STATUSES)
        old = self.issue_type
        self.issue_type = issue_type
        self._log(by, "thread.issue_type_changed", {"from": old.value, "to": issue_type.value})
        self._refresh_status()

    # ----- clarification ---------------------------------------------------

    def note_reply(self, by: str, source_message_id: str | None = None) -> None:
        """A participant replied, with or without usable facts."""
        self.actor(by)
        self.awaiting_answer = False
        self._log(by, "message.reply", {}, source_message_id)

    def record_clarification_asked(self, fields: Iterable[str]) -> int:
        self._require_status(ThreadStatus.CLARIFYING)
        if self.awaiting_answer:
            raise InvalidTransition("still waiting for an answer to the previous round")
        if self.clarification_rounds >= self.max_clarification_rounds:
            raise InvalidTransition("clarification limit reached")
        self.clarification_rounds += 1
        self.awaiting_answer = True
        self._log(
            SYSTEM,
            "clarification.asked",
            {"round": self.clarification_rounds, "fields": list(fields)},
        )
        return self.clarification_rounds

    def needs_info_recipients(self) -> tuple[str, ...]:
        recipients = [self.reporter_id]
        if self.assignee_id and self.assignee_id != self.reporter_id:
            recipients.append(self.assignee_id)
        return tuple(recipients)

    def enter_needs_info(self) -> NeedsInfoNotice:
        """Stop asking after the round limit. Posts one summary; never drafts."""
        self._require_status(ThreadStatus.CLARIFYING)
        if self.clarification_rounds < self.max_clarification_rounds:
            raise InvalidTransition("clarification rounds remain")
        report = self.readiness()
        if report.complete and report.meets_threshold:
            raise InvalidTransition("nothing is missing")
        missing = tuple(report.blocking_fields or report.missing_optional)
        notify = self.needs_info_recipients()
        message = (
            f"Still missing after {self.clarification_rounds} clarification rounds: "
            f"{', '.join(missing)}. Answers are welcome any time."
        )
        self._set_status(ThreadStatus.NEEDS_INFO, SYSTEM)
        self.awaiting_answer = False
        self._log(SYSTEM, "needs_info.notified", {"missing": list(missing), "notify": list(notify)})
        return NeedsInfoNotice(self.id, missing, notify, message)

    def reopen_clarification(self, by: str) -> None:
        """The only way to reset the clarification counter."""
        if not self.actor(by).is_authority:
            raise PermissionDenied("only the reporter, assignee or an admin can reopen")
        self._require_status(ThreadStatus.NEEDS_INFO)
        self.clarification_rounds = 0
        self.awaiting_answer = False
        self._set_status(ThreadStatus.CLARIFYING, by)
        self._log(by, "clarification.reopened", {})
        self._refresh_status()

    # ----- duplicates ------------------------------------------------------

    def note_duplicates_suggested(
        self, thread_ids: Iterable[str], scores: Mapping[str, float]
    ) -> None:
        new = [t for t in thread_ids if t not in self.duplicates_seen]
        self.duplicates_seen.extend(new)
        self._log(SYSTEM, "duplicate.suggested", {"candidates": {t: scores[t] for t in new}})

    def mark_duplicate(self, canonical_thread_id: str, by: str) -> None:
        """The reporter (or an admin) confirms this report duplicates an existing thread."""
        actor = self.actor(by)
        if not (actor.is_reporter or actor.is_admin):
            raise PermissionDenied("only the reporter or an admin can confirm a duplicate")
        if canonical_thread_id == self.id:
            raise ValueError("a thread cannot duplicate itself")
        self._require_status(*PRE_DRAFT_STATUSES)
        self.canonical_thread_id = canonical_thread_id
        self.pending_summary = None
        self.awaiting_answer = False
        self._set_status(ThreadStatus.DUPLICATE, by)
        self._log(by, "duplicate.confirmed", {"canonical_thread": canonical_thread_id})

    def dismiss_duplicates(self, by: str) -> None:
        actor = self.actor(by)
        if not (actor.is_reporter or actor.is_admin):
            raise PermissionDenied("only the reporter or an admin can dismiss a duplicate")
        self._log(by, "duplicate.dismissed", {"candidates": list(self.duplicates_seen)})

    def mark_resolved(self, by: str) -> None:
        if not self.actor(by).is_authority:
            raise PermissionDenied("only the reporter, assignee or an admin can resolve")
        self._require_status(ThreadStatus.PUBLISHED)
        self._set_status(ThreadStatus.RESOLVED, by)

    # ----- drafts ----------------------------------------------------------

    @property
    def current_draft(self) -> TicketDraft | None:
        for draft in reversed(self.drafts):
            if draft.status in (DraftStatus.DRAFT, DraftStatus.APPROVED, DraftStatus.PUBLISHED):
                return draft
        return None

    def create_draft(self) -> TicketDraft:
        """Normal path: the system drafts once the thread is ready and conflict free."""
        self._require_status(ThreadStatus.READY)
        self._require_no_conflicts("drafting")
        return self._make_draft(SYSTEM, incomplete=False)

    def draft_anyway(self, by: str) -> TicketDraft:
        """Explicit human choice after the clarification limit: an incomplete draft."""
        if not self.actor(by).is_authority:
            raise PermissionDenied("only the reporter, assignee or an admin can draft anyway")
        self._require_status(ThreadStatus.NEEDS_INFO)
        self._require_no_conflicts("drafting")
        return self._make_draft(by, incomplete=True)

    def edit_draft(self, draft_id: str, by: str, **changes: Any) -> TicketDraft:
        self._require_draft_owner(by)
        draft = self._draft(draft_id, DraftStatus.DRAFT)
        unknown = set(changes) - _EDITABLE_DRAFT_FIELDS
        if unknown:
            raise ValueError(f"cannot edit: {sorted(unknown)}")
        for key, value in changes.items():
            setattr(draft, key, value)
        self._log(by, "draft.edited", {"draft": draft_id, "fields": sorted(changes)})
        return draft

    def approve_draft(self, draft_id: str, by: str) -> TicketDraft:
        self._require_draft_owner(by)
        draft = self._draft(draft_id, DraftStatus.DRAFT)
        self._require_no_conflicts("approval")
        draft.status = DraftStatus.APPROVED
        self._set_status(ThreadStatus.APPROVED, by)
        self._log(by, "draft.approved", {"draft": draft_id})
        return draft

    def reject_draft(self, draft_id: str, by: str, reason: str = "") -> TicketDraft:
        self._require_draft_owner(by)
        draft = self._draft(draft_id, DraftStatus.DRAFT)
        draft.status = DraftStatus.REJECTED
        draft.rejection_reason = reason or None
        self._log(by, "draft.rejected", {"draft": draft_id, "reason": reason})
        back_to = ThreadStatus.NEEDS_INFO if draft.incomplete else ThreadStatus.READY
        self._set_status(back_to, by)
        self._refresh_status()
        return draft

    def publish(self, draft_id: str, gateway: TicketGateway) -> TicketDraft:
        self._require_status(ThreadStatus.APPROVED)
        draft = self._draft(draft_id, DraftStatus.APPROVED)
        self._require_no_conflicts("publishing")
        draft.jira_key = gateway.create_issue(draft)
        draft.status = DraftStatus.PUBLISHED
        self._set_status(ThreadStatus.PUBLISHED, SYSTEM)
        self._log(SYSTEM, "ticket.published", {"draft": draft_id, "jira_key": draft.jira_key})
        return draft

    # ----- internals -------------------------------------------------------

    def _make_draft(self, by: str, *, incomplete: bool) -> TicketDraft:
        draft = build_draft(
            draft_id=f"d{len(self.drafts) + 1}",
            thread_id=self.id,
            issue_type=self.issue_type,
            facts=self.facts(),
            report=self.readiness(),
            reporter_id=self.reporter_id,
            assignee_id=self.assignee_id,
            incomplete=incomplete,
            title=self.title,
        )
        self.drafts.append(draft)
        self._set_status(ThreadStatus.DRAFTED, by)
        self._log(
            by,
            "draft.created",
            {"draft": draft.id, "incomplete": incomplete, "missing": draft.missing_fields},
        )
        return draft

    def _refresh_status(self) -> None:
        """Recompute progress for pre-draft threads. Conflicts are a separate flag."""
        if self.status not in PRE_DRAFT_STATUSES:
            return
        report = self.readiness()
        complete = report.complete and report.meets_threshold
        if self.status is ThreadStatus.NEEDS_INFO and not complete:
            return
        if not complete:
            new = ThreadStatus.CLARIFYING
        elif report.unconfirmed_required:
            new = ThreadStatus.AWAITING_CONFIRMATION
        else:
            new = ThreadStatus.READY
        self._set_status(new, SYSTEM)

    def _set_status(self, new: ThreadStatus, by: str) -> None:
        if new is self.status:
            return
        old = self.status
        self.status = new
        self._log(by, "thread.status_changed", {"from": old.value, "to": new.value})

    def _require_status(self, *allowed: ThreadStatus) -> None:
        if self.status not in allowed:
            names = ", ".join(s.value for s in allowed)
            raise InvalidTransition(f"thread is {self.status.value}; needs one of: {names}")

    def _require_not_published(self) -> None:
        if self.status in (ThreadStatus.PUBLISHED, ThreadStatus.RESOLVED):
            raise InvalidTransition("thread is already published")

    def _require_not_duplicate(self) -> None:
        if self.status is ThreadStatus.DUPLICATE:
            raise InvalidTransition(
                f"thread is a duplicate of {self.canonical_thread_id}; post there instead"
            )

    def _require_no_conflicts(self, what: str) -> None:
        if self.ledger.has_open_conflicts:
            ids = ", ".join(c.id for c in self.ledger.open_conflicts())
            raise InvalidTransition(f"open conflicts block {what}: {ids}")

    def _require_draft_owner(self, by: str) -> None:
        actor = self.actor(by)
        if not (actor.is_reporter or actor.is_admin):
            raise PermissionDenied("only the reporter or an admin can approve, edit or reject")

    def _draft(self, draft_id: str, expected: DraftStatus) -> TicketDraft:
        for draft in self.drafts:
            if draft.id == draft_id:
                if draft.status is not expected:
                    raise InvalidTransition(
                        f"draft {draft_id} is {draft.status.value}, expected {expected.value}"
                    )
                return draft
        raise KeyError(draft_id)

    def _log(
        self,
        actor: str,
        action: str,
        details: dict[str, Any],
        source_message_id: str | None = None,
    ) -> None:
        if source_message_id:
            details = {**details, "source_message": source_message_id}
        self.audit.append(AuditEvent(self._clock(), actor, action, self.id, details))
