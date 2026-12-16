"""Maps the core Thread aggregate to and from the relational tables.

Writes are append-or-upsert: field versions and audit events are only ever inserted,
conflicts and drafts are upserted by their per-thread id.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from human_api.core.drafting import DraftStatus, TicketDraft
from human_api.core.facts import (
    Conflict,
    ConflictStatus,
    FactLedger,
    FactStatus,
    FieldVersion,
    VersionReason,
)
from human_api.core.readiness import ReadinessRules
from human_api.core.thread import Thread
from human_api.core.types import AuditEvent, GlobalRole, IssueType, ThreadStatus, User
from human_api.db.models import (
    AuditLogRow,
    ConflictRow,
    IssueFieldRow,
    MessageRow,
    ThreadParticipantRow,
    ThreadRow,
    TicketDraftRow,
    UserRow,
)


def _aware(value: datetime | None) -> datetime | None:
    """SQLite drops tzinfo; everything in the core is UTC."""
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


# ----- users -------------------------------------------------------------------


def to_user(row: UserRow) -> User:
    return User(row.id, row.name, row.email, GlobalRole(row.role))


def get_user(session: Session, user_id: str) -> User | None:
    row = session.get(UserRow, user_id)
    return to_user(row) if row else None


def list_users(session: Session) -> list[User]:
    return [to_user(r) for r in session.scalars(select(UserRow).order_by(UserRow.name))]


def upsert_users(session: Session, users: Iterable[User]) -> None:
    for user in users:
        session.merge(UserRow(id=user.id, name=user.name, email=user.email, role=user.role.value))


# ----- messages ----------------------------------------------------------------


def add_message(
    session: Session,
    *,
    message_id: str,
    thread_id: str,
    author_id: str | None,
    body: str,
    kind: str = "user",
    data: dict | None = None,
) -> MessageRow:
    seq = session.scalar(
        select(func.coalesce(func.max(MessageRow.seq), 0)).where(MessageRow.thread_id == thread_id)
    )
    row = MessageRow(
        id=message_id,
        thread_id=thread_id,
        author_id=author_id,
        is_system=author_id is None,
        kind=kind,
        body=body,
        data=data or {},
        seq=(seq or 0) + 1,
        created_at=datetime.now(UTC),
    )
    session.add(row)
    return row


def list_messages(session: Session, thread_id: str) -> list[MessageRow]:
    return list(
        session.scalars(
            select(MessageRow).where(MessageRow.thread_id == thread_id).order_by(MessageRow.seq)
        )
    )


# ----- threads -----------------------------------------------------------------


def save_thread(session: Session, thread: Thread) -> None:
    now = datetime.now(UTC)
    thread_row = session.get(ThreadRow, thread.id)
    if thread_row is None:
        thread_row = ThreadRow(id=thread.id, created_at=now)
        session.add(thread_row)
    thread_row.title = thread.title
    thread_row.issue_type = thread.issue_type.value
    thread_row.status = thread.status.value
    thread_row.reporter_id = thread.reporter_id
    thread_row.assignee_id = thread.assignee_id
    thread_row.canonical_thread_id = thread.canonical_thread_id
    thread_row.clarification_rounds = thread.clarification_rounds
    thread_row.awaiting_answer = thread.awaiting_answer
    thread_row.pending_summary = thread.pending_summary
    thread_row.duplicates_seen = list(thread.duplicates_seen)
    # Set explicitly: every save is activity, even when no column changed, and the
    # server default has only second precision on SQLite.
    thread_row.updated_at = now
    session.flush()

    existing_participants = set(
        session.scalars(
            select(ThreadParticipantRow.user_id).where(ThreadParticipantRow.thread_id == thread.id)
        )
    )
    for user_id in thread.users:
        if user_id not in existing_participants:
            session.add(ThreadParticipantRow(thread_id=thread.id, user_id=user_id))

    stored_versions = {
        (f, v)
        for f, v in session.execute(
            select(IssueFieldRow.field, IssueFieldRow.version).where(
                IssueFieldRow.thread_id == thread.id
            )
        )
    }
    for name in thread.ledger.current_values():
        for version in thread.ledger.history(name):
            if (name, version.version) in stored_versions:
                continue
            session.add(
                IssueFieldRow(
                    thread_id=thread.id,
                    field=name,
                    version=version.version,
                    value=version.value,
                    normalized=version.normalized,
                    status=version.status.value,
                    reason=version.reason.value,
                    agreed=version.agreed,
                    supporters=sorted(version.supporters),
                    source_message_id=version.source_message_id,
                    updated_by=version.set_by,
                    updated_at=version.created_at,
                )
            )

    conflict_rows = {
        r.local_id: r
        for r in session.scalars(select(ConflictRow).where(ConflictRow.thread_id == thread.id))
    }
    for c in thread.ledger.conflicts():
        row = conflict_rows.get(c.id) or ConflictRow(thread_id=thread.id, local_id=c.id)
        row.field = c.field
        row.existing_version = c.existing_version
        row.existing_value = c.existing_value
        row.existing_source = c.existing_source
        row.proposed_value = c.proposed_value
        row.proposed_normalized = c.proposed_normalized
        row.proposed_by = c.proposed_by
        row.proposed_source = c.proposed_source
        row.status = c.status.value
        row.resolved_by = c.resolved_by
        row.resolution = c.resolution
        row.created_at = c.created_at
        row.resolved_at = c.resolved_at
        session.add(row)

    draft_rows = {
        r.local_id: r
        for r in session.scalars(
            select(TicketDraftRow).where(TicketDraftRow.thread_id == thread.id)
        )
    }
    for d in thread.drafts:
        row = draft_rows.get(d.id) or TicketDraftRow(thread_id=thread.id, local_id=d.id)
        row.issue_type = d.issue_type.value
        row.summary = d.summary
        row.description = d.description
        row.assignee_id = d.assignee_id
        row.reporter_id = d.reporter_id
        row.priority = d.priority
        row.priority_reason = d.priority_reason
        row.labels = list(d.labels)
        row.citations = dict(d.citations)
        row.incomplete = d.incomplete
        row.missing_fields = list(d.missing_fields)
        row.status = d.status.value
        row.jira_key = d.jira_key
        row.rejection_reason = d.rejection_reason
        session.add(row)

    stored_events = session.scalar(
        select(func.count()).select_from(AuditLogRow).where(AuditLogRow.target == thread.id)
    )
    for seq, event in enumerate(thread.audit[stored_events or 0 :], start=(stored_events or 0)):
        session.add(
            AuditLogRow(
                seq=seq,
                actor=event.actor,
                action=event.action,
                target=event.target,
                details=event.details,
                created_at=event.at,
            )
        )
    session.flush()


def load_thread(session: Session, thread_id: str, rules: ReadinessRules) -> Thread:
    row = session.get(ThreadRow, thread_id)
    if row is None:
        raise KeyError(thread_id)

    participant_ids = list(
        session.scalars(
            select(ThreadParticipantRow.user_id).where(ThreadParticipantRow.thread_id == thread_id)
        )
    )
    users = [
        to_user(u) for u in session.scalars(select(UserRow).where(UserRow.id.in_(participant_ids)))
    ]

    history: dict[str, list[FieldVersion]] = defaultdict(list)
    for f in session.scalars(select(IssueFieldRow).where(IssueFieldRow.thread_id == thread_id)):
        history[f.field].append(
            FieldVersion(
                field=f.field,
                version=f.version,
                value=f.value,
                normalized=f.normalized,
                status=FactStatus(f.status),
                reason=VersionReason(f.reason),
                set_by=f.updated_by,
                source_message_id=f.source_message_id,
                supporters=frozenset(f.supporters),
                created_at=_aware(f.updated_at),
            )
        )

    conflicts = [
        Conflict(
            id=c.local_id,
            field=c.field,
            existing_version=c.existing_version,
            existing_value=c.existing_value,
            existing_source=c.existing_source,
            proposed_value=c.proposed_value,
            proposed_normalized=c.proposed_normalized,
            proposed_by=c.proposed_by,
            proposed_source=c.proposed_source,
            created_at=_aware(c.created_at),
            status=ConflictStatus(c.status),
            resolved_by=c.resolved_by,
            resolution=c.resolution,
            resolved_at=_aware(c.resolved_at),
        )
        for c in session.scalars(select(ConflictRow).where(ConflictRow.thread_id == thread_id))
    ]

    drafts = [
        TicketDraft(
            id=d.local_id,
            thread_id=thread_id,
            issue_type=IssueType(d.issue_type),
            summary=d.summary,
            description=d.description,
            reporter_id=d.reporter_id,
            assignee_id=d.assignee_id,
            priority=d.priority,
            priority_reason=d.priority_reason,
            labels=list(d.labels),
            citations=dict(d.citations),
            incomplete=d.incomplete,
            missing_fields=list(d.missing_fields),
            status=DraftStatus(d.status),
            jira_key=d.jira_key,
            rejection_reason=d.rejection_reason,
        )
        for d in session.scalars(
            select(TicketDraftRow)
            .where(TicketDraftRow.thread_id == thread_id)
            .order_by(TicketDraftRow.id)
        )
    ]

    audit = [
        AuditEvent(_aware(a.created_at), a.actor, a.action, a.target, dict(a.details))
        for a in session.scalars(
            select(AuditLogRow).where(AuditLogRow.target == thread_id).order_by(AuditLogRow.seq)
        )
    ]

    return Thread.restore(
        thread_id=row.id,
        issue_type=IssueType(row.issue_type),
        reporter_id=row.reporter_id,
        assignee_id=row.assignee_id,
        users=users,
        rules=rules,
        status=ThreadStatus(row.status),
        clarification_rounds=row.clarification_rounds,
        awaiting_answer=row.awaiting_answer,
        pending_summary=dict(row.pending_summary) if row.pending_summary else None,
        ledger=FactLedger.restore(history, conflicts),
        drafts=drafts,
        audit=audit,
        title=row.title,
        canonical_thread_id=row.canonical_thread_id,
        duplicates_seen=list(row.duplicates_seen or []),
    )


def list_thread_rows(session: Session) -> list[ThreadRow]:
    """Most recently active first."""
    return list(
        session.scalars(
            select(ThreadRow).order_by(ThreadRow.updated_at.desc(), ThreadRow.created_at.desc())
        )
    )


def get_thread_row(session: Session, thread_id: str) -> ThreadRow | None:
    return session.get(ThreadRow, thread_id)


def audit_log(session: Session, limit: int = 200) -> list[AuditLogRow]:
    return list(session.scalars(select(AuditLogRow).order_by(AuditLogRow.id.desc()).limit(limit)))
