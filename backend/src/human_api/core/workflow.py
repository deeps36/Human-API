"""What should happen next: a pure function of thread state.

Edges are deterministic, never LLM choices. In Phase 5 a LangGraph graph wraps
this function instead of re-implementing it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from human_api.core.thread import Thread
from human_api.core.types import ThreadStatus


class ActionKind(StrEnum):
    ASK_CLARIFICATION = "ask_clarification"
    WAIT_FOR_ANSWER = "wait_for_answer"
    ENTER_NEEDS_INFO = "enter_needs_info"
    WAIT_FOR_INFO = "wait_for_info"
    RESOLVE_CONFLICTS = "resolve_conflicts"
    REQUEST_CONFIRMATION = "request_confirmation"
    DRAFT_TICKET = "draft_ticket"
    AWAIT_APPROVAL = "await_approval"
    PUBLISH = "publish"
    NONE = "none"


@dataclass(frozen=True)
class Action:
    kind: ActionKind
    fields: tuple[str, ...] = ()
    conflict_ids: tuple[str, ...] = ()
    notify: tuple[str, ...] = ()
    snapshot: Mapping[str, int] = field(default_factory=dict)
    draft_id: str | None = None


def next_action(thread: Thread) -> Action:
    status = thread.status
    if status in (ThreadStatus.PUBLISHED, ThreadStatus.DUPLICATE, ThreadStatus.RESOLVED):
        return Action(ActionKind.NONE)

    open_conflicts = thread.ledger.open_conflicts()
    if open_conflicts:
        return Action(
            ActionKind.RESOLVE_CONFLICTS,
            fields=tuple(dict.fromkeys(c.field for c in open_conflicts)),
            conflict_ids=tuple(c.id for c in open_conflicts),
            notify=thread.needs_info_recipients(),
        )

    draft = thread.current_draft
    if status is ThreadStatus.DRAFTED:
        return Action(ActionKind.AWAIT_APPROVAL, draft_id=draft.id if draft else None)
    if status is ThreadStatus.APPROVED:
        return Action(ActionKind.PUBLISH, draft_id=draft.id if draft else None)

    report = thread.readiness()
    to_ask = tuple(report.blocking_fields or report.missing_optional)

    if status is ThreadStatus.NEEDS_INFO:
        return Action(ActionKind.WAIT_FOR_INFO, fields=to_ask)

    if status is ThreadStatus.CLARIFYING:
        if thread.awaiting_answer:
            return Action(ActionKind.WAIT_FOR_ANSWER, fields=to_ask)
        if thread.clarification_rounds < thread.max_clarification_rounds:
            return Action(ActionKind.ASK_CLARIFICATION, fields=to_ask)
        return Action(
            ActionKind.ENTER_NEEDS_INFO, fields=to_ask, notify=thread.needs_info_recipients()
        )

    if status is ThreadStatus.AWAITING_CONFIRMATION:
        return Action(
            ActionKind.REQUEST_CONFIRMATION,
            fields=tuple(report.unconfirmed_required),
            notify=(thread.reporter_id,),
            snapshot=thread.ledger.summary_snapshot(),
        )

    if status is ThreadStatus.READY:
        return Action(ActionKind.DRAFT_TICKET)

    return Action(ActionKind.NONE)
