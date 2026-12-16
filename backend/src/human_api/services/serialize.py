"""JSON views of the core objects, shared by the REST API, WebSocket and MCP server."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from human_api.core.drafting import TicketDraft
from human_api.core.facts import Conflict, FactLedger, FieldVersion
from human_api.core.readiness import ReadinessReport
from human_api.core.thread import Thread
from human_api.core.types import User
from human_api.core.workflow import Action, next_action
from human_api.db.models import MessageRow, ThreadRow


def iso(value: datetime | None) -> str | None:
    """ISO 8601 with a UTC offset. SQLite drops tzinfo on load; stored times are UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat()


def user_view(user: User) -> dict[str, Any]:
    return {"id": user.id, "name": user.name, "email": user.email, "role": user.role.value}


def version_view(v: FieldVersion) -> dict[str, Any]:
    return {
        "version": v.version,
        "value": v.value,
        "normalized": v.normalized,
        "status": v.status.value,
        "reason": v.reason.value,
        "set_by": v.set_by,
        "source_message_id": v.source_message_id,
        "supporters": sorted(v.supporters),
        "created_at": iso(v.created_at),
    }


def _stated_by(ledger: FactLedger, field: str, version: int) -> str | None:
    """Who stated a value: the start of the run of versions carrying that value.

    Corroboration and confirmation append versions set by someone else, so the version
    number alone would name the confirmer rather than the person who said it.
    """
    history = [v for v in ledger.history(field) if v.version <= version]
    if not history:
        return None
    stated = history[-1]
    for v in reversed(history[:-1]):
        if v.normalized != stated.normalized:
            break
        stated = v
    return stated.set_by


def conflict_view(c: Conflict, ledger: FactLedger | None = None) -> dict[str, Any]:
    return {
        "id": c.id,
        "field": c.field,
        "existing_value": c.existing_value,
        "existing_source": c.existing_source,
        "existing_by": _stated_by(ledger, c.field, c.existing_version) if ledger else None,
        "proposed_value": c.proposed_value,
        "proposed_by": c.proposed_by,
        "proposed_source": c.proposed_source,
        "status": c.status.value,
        "resolved_by": c.resolved_by,
        "resolution": c.resolution,
    }


def draft_view(d: TicketDraft) -> dict[str, Any]:
    return {
        "id": d.id,
        "summary": d.summary,
        "description": d.description,
        "reporter_id": d.reporter_id,
        "assignee_id": d.assignee_id,
        "priority": d.priority,
        "priority_reason": d.priority_reason,
        "labels": list(d.labels),
        "citations": dict(d.citations),
        "incomplete": d.incomplete,
        "missing_fields": list(d.missing_fields),
        "status": d.status.value,
        "jira_key": d.jira_key,
        "rejection_reason": d.rejection_reason,
    }


def readiness_view(r: ReadinessReport) -> dict[str, Any]:
    return {
        "issue_type": r.issue_type.value,
        "score": r.score,
        "threshold": r.threshold,
        "complete": r.complete,
        "ready_to_draft": r.ready_to_draft,
        "missing_required": r.missing_required,
        "unconfirmed_required": r.unconfirmed_required,
        "invalid": r.invalid,
        "fields": [
            {
                "name": f.name,
                "weight": f.weight,
                "earned": f.earned,
                "required": f.required,
                "state": f.state.value,
                "agreed": f.agreed,
                "reason": f.reason,
            }
            for f in r.fields
        ],
        "explain": r.explain(),
    }


def action_view(a: Action) -> dict[str, Any]:
    return {
        "kind": a.kind.value,
        "fields": list(a.fields),
        "conflict_ids": list(a.conflict_ids),
        "notify": list(a.notify),
        "draft_id": a.draft_id,
    }


def message_view(m: MessageRow) -> dict[str, Any]:
    return {
        "id": m.id,
        "author_id": m.author_id,
        "kind": m.kind,
        "body": m.body,
        "data": m.data or {},
        "created_at": iso(m.created_at),
    }


def permissions_view(thread: Thread, viewer_id: str | None) -> dict[str, bool]:
    if viewer_id is None or viewer_id not in thread.users:
        return {
            k: False
            for k in (
                "is_reporter",
                "is_assignee",
                "is_admin",
                "can_resolve",
                "can_confirm_field",
                "can_approve",
            )
        }
    actor = thread.actor(viewer_id)
    return {
        "is_reporter": actor.is_reporter,
        "is_assignee": actor.is_assignee,
        "is_admin": actor.is_admin,
        "can_resolve": actor.is_authority,
        "can_confirm_field": actor.is_assignee or actor.is_admin,
        "can_approve": actor.is_reporter or actor.is_admin,
    }


def thread_summary_view(thread: Thread, row: ThreadRow | None = None) -> dict[str, Any]:
    """`row` supplies the stored timestamps; without it they are null."""
    return {
        "id": thread.id,
        "title": thread.title,
        "issue_type": thread.issue_type.value,
        "status": thread.status.value,
        "reporter_id": thread.reporter_id,
        "assignee_id": thread.assignee_id,
        "canonical_thread_id": thread.canonical_thread_id,
        "has_open_conflicts": thread.ledger.has_open_conflicts,
        "score": thread.readiness().score,
        "created_at": iso(row.created_at) if row else None,
        "updated_at": iso(row.updated_at) if row else None,
    }


def thread_detail_view(
    thread: Thread,
    messages: list[MessageRow],
    viewer_id: str | None = None,
    row: ThreadRow | None = None,
) -> dict[str, Any]:
    facts = []
    for name, current in thread.facts().items():
        facts.append(
            {
                "field": name,
                **version_view(current),
                "history": [version_view(v) for v in thread.ledger.history(name)],
            }
        )
    return {
        **thread_summary_view(thread, row),
        "clarification_rounds": thread.clarification_rounds,
        "max_clarification_rounds": thread.max_clarification_rounds,
        "awaiting_answer": thread.awaiting_answer,
        "pending_summary": thread.pending_summary,
        "participants": [user_view(u) for u in thread.users.values()],
        "messages": [message_view(m) for m in messages],
        "facts": facts,
        "readiness": readiness_view(thread.readiness()),
        "conflicts": [conflict_view(c, thread.ledger) for c in thread.ledger.conflicts()],
        "drafts": [draft_view(d) for d in thread.drafts],
        "next_action": action_view(next_action(thread)),
        "permissions": permissions_view(thread, viewer_id),
        "audit": [
            {"at": iso(e.at), "actor": e.actor, "action": e.action, "details": e.details}
            for e in thread.audit
        ],
    }
