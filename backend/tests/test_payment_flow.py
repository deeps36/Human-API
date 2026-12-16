"""Phase 1 acceptance: the payment example with hand-entered fields."""

import pytest

from human_api.adapters.jira_fake import InMemoryJira
from human_api.core.drafting import DraftStatus
from human_api.core.errors import InvalidTransition, PermissionDenied
from human_api.core.thread import Thread
from human_api.core.types import ThreadStatus
from human_api.core.workflow import ActionKind, next_action
from tests.conftest import ARJUN, LEE, MAYA, SAM


def test_payment_issue_end_to_end(thread: Thread) -> None:
    jira = InMemoryJira()

    # m1, Maya: "payment issue is failing"
    thread.propose_fact("service", "payments-api", by=MAYA.id, source_message_id="m1")
    action = next_action(thread)
    assert action.kind is ActionKind.ASK_CLARIFICATION
    thread.record_clarification_asked(action.fields)

    # m2, Maya answers part of it.
    thread.propose_fact("environment", "prod", by=MAYA.id, source_message_id="m2")
    thread.propose_fact("since_when", "since 9am", by=MAYA.id, source_message_id="m2")
    action = next_action(thread)
    assert action.fields == ("user_impact", "owner")
    thread.record_clarification_asked(action.fields)

    # m3, Lee (QA) says it is staging: a conflict with Maya's proposal.
    outcome = thread.propose_fact("environment", "staging", by=LEE.id, source_message_id="m3")
    assert outcome.conflict is not None

    # m4, Maya fills the rest; the thread is complete but the conflict blocks progress.
    thread.propose_fact(
        "user_impact", "all card checkouts fail", by=MAYA.id, source_message_id="m4"
    )
    thread.propose_fact("owner", "payments team", by=MAYA.id, source_message_id="m4")
    assert thread.readiness().complete
    action = next_action(thread)
    assert action.kind is ActionKind.RESOLVE_CONFLICTS
    assert action.conflict_ids == (outcome.conflict.id,)
    with pytest.raises(InvalidTransition):
        thread.create_draft()

    # m5, Arjun (assignee) checks and confirms it is production.
    thread.resolve_conflict(outcome.conflict.id, "production", by=ARJUN.id, source_message_id="m5")

    # Maya confirms everything else in one summary.
    action = next_action(thread)
    assert action.kind is ActionKind.REQUEST_CONFIRMATION
    assert "environment" not in action.snapshot  # already agreed via resolution
    result = thread.confirm_summary(MAYA.id, action.snapshot)
    assert set(f.field for f in result.confirmed) == {
        "service",
        "since_when",
        "user_impact",
        "owner",
    }

    assert thread.status is ThreadStatus.READY
    assert next_action(thread).kind is ActionKind.DRAFT_TICKET
    draft = thread.create_draft()

    assert draft.summary == "payments-api: all card checkouts fail"
    assert draft.priority == "P1"
    assert draft.assignee_id == ARJUN.id and draft.reporter_id == MAYA.id
    assert draft.citations["environment"] == "m5"
    assert draft.citations["service"] == "m1"
    assert "- Environment: production [source: m5]" in draft.description
    assert draft.labels == ["production_incident", "production"]
    assert not draft.incomplete

    # Only the reporter (or an admin) approves; approval is required before publishing.
    assert next_action(thread).kind is ActionKind.AWAIT_APPROVAL
    with pytest.raises(PermissionDenied):
        thread.approve_draft(draft.id, by=SAM.id)
    thread.edit_draft(draft.id, by=MAYA.id, summary="Card checkout failing in production")
    thread.approve_draft(draft.id, by=MAYA.id)
    assert next_action(thread).kind is ActionKind.PUBLISH

    published = thread.publish(draft.id, jira)

    assert published.status is DraftStatus.PUBLISHED
    assert jira.issues[published.jira_key].summary == "Card checkout failing in production"
    assert thread.status is ThreadStatus.PUBLISHED
    assert next_action(thread).kind is ActionKind.NONE

    actions = [e.action for e in thread.audit]
    for expected in (
        "fact.proposed",
        "clarification.asked",
        "conflict.resolved",
        "facts.confirmed_summary",
        "draft.created",
        "draft.edited",
        "draft.approved",
        "ticket.published",
    ):
        assert expected in actions


def test_new_conflict_after_drafting_blocks_approval(thread: Thread) -> None:
    for field, value in {
        "service": "payments-api",
        "environment": "production",
        "since_when": "since 9am",
        "user_impact": "checkout fails",
        "owner": "payments team",
    }.items():
        thread.propose_fact(field, value, by=MAYA.id)
    thread.confirm_summary(MAYA.id, thread.ledger.summary_snapshot())
    draft = thread.create_draft()

    thread.propose_fact("since_when", "since yesterday", by=LEE.id)

    assert next_action(thread).kind is ActionKind.RESOLVE_CONFLICTS
    with pytest.raises(InvalidTransition):
        thread.approve_draft(draft.id, by=MAYA.id)


def test_rejected_draft_returns_to_ready_and_can_be_redrafted(thread: Thread) -> None:
    for field, value in {
        "service": "payments-api",
        "environment": "production",
        "since_when": "since 9am",
        "user_impact": "checkout fails",
        "owner": "payments team",
    }.items():
        thread.propose_fact(field, value, by=MAYA.id)
    thread.confirm_summary(MAYA.id, thread.ledger.summary_snapshot())
    first = thread.create_draft()
    thread.reject_draft(first.id, by=MAYA.id, reason="wrong owner")
    assert thread.status is ThreadStatus.READY
    assert thread.create_draft().id == "d2"


def test_cannot_change_facts_after_publishing(thread: Thread) -> None:
    thread.status = ThreadStatus.PUBLISHED
    with pytest.raises(InvalidTransition):
        thread.propose_fact("service", "x", by=MAYA.id)
