"""Clarification limit rules, SPEC.md "Clarification limit"."""

import pytest

from human_api.adapters.jira_fake import InMemoryJira
from human_api.core.errors import InvalidTransition, PermissionDenied
from human_api.core.thread import Thread
from human_api.core.types import ThreadStatus
from human_api.core.workflow import ActionKind, next_action
from tests.conftest import ADA, ARJUN, INCIDENT_REQUIRED, LEE, MAYA, SAM, fill


def run_rounds_without_answers(thread: Thread, rounds: int = 3) -> None:
    for _ in range(rounds):
        action = next_action(thread)
        assert action.kind is ActionKind.ASK_CLARIFICATION
        thread.record_clarification_asked(action.fields)
        thread.note_reply(MAYA.id)  # replies, but gives nothing usable


def exhaust(thread: Thread) -> None:
    thread.propose_fact("service", "payments-api", by=MAYA.id, source_message_id="m1")
    run_rounds_without_answers(thread)


def test_asks_only_for_missing_fields(thread: Thread) -> None:
    thread.propose_fact("service", "payments-api", by=MAYA.id)
    action = next_action(thread)
    assert action.kind is ActionKind.ASK_CLARIFICATION
    assert action.fields == ("environment", "since_when", "user_impact", "owner")


def test_waits_for_an_answer_before_asking_again(thread: Thread) -> None:
    thread.record_clarification_asked(["service"])
    assert next_action(thread).kind is ActionKind.WAIT_FOR_ANSWER
    with pytest.raises(InvalidTransition):
        thread.record_clarification_asked(["service"])


def test_partial_answers_are_accepted_and_reduce_what_is_asked(thread: Thread) -> None:
    thread.record_clarification_asked(next_action(thread).fields)
    thread.propose_fact("environment", "prod", by=MAYA.id)
    action = next_action(thread)
    assert action.kind is ActionKind.ASK_CLARIFICATION
    assert "environment" not in action.fields


def test_after_three_rounds_stop_asking_and_notify_reporter_and_assignee(thread: Thread) -> None:
    exhaust(thread)
    action = next_action(thread)
    assert action.kind is ActionKind.ENTER_NEEDS_INFO
    assert action.notify == (MAYA.id, ARJUN.id)

    notice = thread.enter_needs_info()

    assert thread.status is ThreadStatus.NEEDS_INFO
    assert notice.notify == (MAYA.id, ARJUN.id)
    assert notice.missing_fields == ("environment", "since_when", "user_impact", "owner")
    assert "environment, since_when, user_impact, owner" in notice.message
    with pytest.raises(InvalidTransition):
        thread.record_clarification_asked(["environment"])


def test_notice_without_assignee_goes_to_reporter_only(make_thread) -> None:
    thread = make_thread(assign=False)
    exhaust(thread)
    assert thread.enter_needs_info().notify == (MAYA.id,)


def test_needs_info_posts_exactly_one_summary(thread: Thread) -> None:
    exhaust(thread)
    thread.enter_needs_info()
    assert next_action(thread).kind is ActionKind.WAIT_FOR_INFO
    with pytest.raises(InvalidTransition):
        thread.enter_needs_info()
    assert sum(e.action == "needs_info.notified" for e in thread.audit) == 1


def test_cannot_enter_needs_info_before_the_limit(thread: Thread) -> None:
    run_rounds_without_answers(thread, rounds=2)
    with pytest.raises(InvalidTransition):
        thread.enter_needs_info()


def test_needs_info_never_drafts_automatically_and_keeps_the_thread(thread: Thread) -> None:
    exhaust(thread)
    thread.enter_needs_info()
    assert next_action(thread).kind is not ActionKind.DRAFT_TICKET
    with pytest.raises(InvalidTransition):
        thread.create_draft()
    assert thread.drafts == []
    assert thread.ledger.current("service") is not None  # nothing discarded


def test_late_answers_are_accepted_and_the_thread_proceeds_normally(thread: Thread) -> None:
    exhaust(thread)
    thread.enter_needs_info()

    thread.propose_fact("environment", "production", by=LEE.id)
    assert thread.status is ThreadStatus.NEEDS_INFO  # still incomplete

    fill(thread, {k: v for k, v in INCIDENT_REQUIRED.items() if k != "service"}, by=LEE.id)
    assert thread.status is ThreadStatus.AWAITING_CONFIRMATION
    action = next_action(thread)
    assert action.kind is ActionKind.REQUEST_CONFIRMATION

    thread.confirm_summary(MAYA.id, action.snapshot)
    assert thread.status is ThreadStatus.READY
    assert next_action(thread).kind is ActionKind.DRAFT_TICKET
    assert not thread.create_draft().incomplete


@pytest.mark.parametrize("who", [MAYA, ARJUN, ADA])
def test_draft_anyway_creates_a_flagged_incomplete_draft(thread: Thread, who) -> None:
    exhaust(thread)
    thread.enter_needs_info()

    draft = thread.draft_anyway(by=who.id)

    assert draft.incomplete
    assert draft.missing_fields == ["environment", "since_when", "user_impact", "owner"]
    assert "INCOMPLETE DRAFT" in draft.description
    assert "incomplete" in draft.labels
    assert thread.status is ThreadStatus.DRAFTED


def test_plain_participant_cannot_draft_anyway(thread: Thread) -> None:
    exhaust(thread)
    thread.enter_needs_info()
    with pytest.raises(PermissionDenied):
        thread.draft_anyway(by=SAM.id)


def test_draft_anyway_is_only_available_in_needs_info(thread: Thread) -> None:
    with pytest.raises(InvalidTransition):
        thread.draft_anyway(by=MAYA.id)


def test_incomplete_draft_still_needs_normal_approval_to_publish(thread: Thread) -> None:
    exhaust(thread)
    thread.enter_needs_info()
    draft = thread.draft_anyway(by=ARJUN.id)
    jira = InMemoryJira()

    with pytest.raises(InvalidTransition):
        thread.publish(draft.id, jira)
    with pytest.raises(PermissionDenied):
        thread.approve_draft(draft.id, by=ARJUN.id)  # assignee is not the approver

    thread.approve_draft(draft.id, by=MAYA.id)
    published = thread.publish(draft.id, jira)
    assert published.jira_key == "HAPI-1"
    assert jira.issues["HAPI-1"].incomplete


def test_rejecting_an_incomplete_draft_returns_to_needs_info(thread: Thread) -> None:
    exhaust(thread)
    thread.enter_needs_info()
    draft = thread.draft_anyway(by=MAYA.id)
    thread.reject_draft(draft.id, by=MAYA.id, reason="wait for details")
    assert thread.status is ThreadStatus.NEEDS_INFO
    assert thread.clarification_rounds == 3


def test_counter_does_not_reset_on_late_answers(thread: Thread) -> None:
    exhaust(thread)
    thread.enter_needs_info()
    thread.propose_fact("environment", "production", by=MAYA.id)
    assert thread.clarification_rounds == 3


def test_counter_resets_only_when_a_human_reopens(thread: Thread) -> None:
    exhaust(thread)
    thread.enter_needs_info()

    thread.reopen_clarification(by=ARJUN.id)

    assert thread.clarification_rounds == 0
    assert thread.status is ThreadStatus.CLARIFYING
    assert next_action(thread).kind is ActionKind.ASK_CLARIFICATION


def test_plain_participant_cannot_reopen(thread: Thread) -> None:
    exhaust(thread)
    thread.enter_needs_info()
    with pytest.raises(PermissionDenied):
        thread.reopen_clarification(by=SAM.id)


def test_reopen_is_only_for_needs_info(thread: Thread) -> None:
    with pytest.raises(InvalidTransition):
        thread.reopen_clarification(by=MAYA.id)
