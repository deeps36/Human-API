"""The chat loop end to end with the offline extractor."""

import pytest

from human_api.core.types import IssueType, ThreadStatus
from human_api.core.workflow import ActionKind
from human_api.extraction.extractor import HeuristicExtractor
from human_api.services.intake import IntakeService, is_confirmation
from tests.conftest import ARJUN, LEE, MAYA, SAM


@pytest.fixture(params=["loop", "graph"])
def kind(request) -> str:
    return request.param


ORCHESTRATOR = {"value": "loop"}


@pytest.fixture(autouse=True)
def _orchestrator(kind: str) -> None:
    ORCHESTRATOR["value"] = kind


def service(rules):
    """Every test here runs twice: plain loop and LangGraph graph must agree."""
    loop = IntakeService(rules, HeuristicExtractor())
    if ORCHESTRATOR["value"] == "graph":
        from human_api.orchestration.graph import GraphIntake

        return GraphIntake(loop)
    return loop


def test_vague_message_starts_a_thread_and_asks_for_missing_fields(rules) -> None:
    thread, result = service(rules).start_thread(
        "t1", MAYA, "payment issue is failing", "m1", participants=[ARJUN, LEE]
    )
    assert thread.issue_type is IssueType.PRODUCTION_INCIDENT
    assert thread.facts()["service"].value == "payment"
    assert [m.kind for m in result.bot_messages] == ["clarification"]
    assert "environment" in result.bot_messages[0].data["fields"]
    assert thread.clarification_rounds == 1
    assert result.action.kind is ActionKind.WAIT_FOR_ANSWER


def test_unstated_type_falls_back_to_bug_report(rules) -> None:
    thread, _ = service(rules).start_thread("t1", MAYA, "hello, quick question", "m1")
    assert thread.issue_type is IssueType.BUG_REPORT


def test_full_chat_flow_to_draft(rules) -> None:
    svc = service(rules)
    thread, _ = svc.start_thread(
        "t1", MAYA, "payments-api is failing", "m1", participants=[ARJUN, LEE, SAM]
    )
    thread.assign(ARJUN.id, by=MAYA.id)

    result = svc.handle_message(
        thread, MAYA.id, "m2", "in prod since 9am, all users can't pay. owner is payments team"
    )
    assert thread.readiness().complete
    assert [m.kind for m in result.bot_messages] == ["confirmation_request"]
    assert thread.status is ThreadStatus.AWAITING_CONFIRMATION

    result = svc.handle_message(thread, MAYA.id, "m3", "confirm")
    assert [m.kind for m in result.bot_messages] == ["draft"]
    assert thread.status is ThreadStatus.DRAFTED
    draft = thread.current_draft
    assert draft.citations["environment"] == "m2"
    assert draft.citations["service"] == "m1"


def test_conflicting_message_is_announced_and_blocks_progress(rules) -> None:
    svc = service(rules)
    thread, _ = svc.start_thread(
        "t1", MAYA, "payments-api failing in prod", "m1", participants=[LEE]
    )
    result = svc.handle_message(thread, LEE.id, "m2", "it's on staging, not prod")
    kinds = [m.kind for m in result.bot_messages]
    assert kinds[0] == "conflict"
    assert result.action.kind is ActionKind.RESOLVE_CONFLICTS


def test_confirmation_from_a_plain_participant_is_treated_as_a_message(rules) -> None:
    svc = service(rules)
    thread, _ = svc.start_thread(
        "t1",
        MAYA,
        "payments-api is failing in prod since 9am, all users can't pay, payments team owns it",
        "m1",
        participants=[SAM],
    )
    assert thread.pending_summary
    svc.handle_message(thread, SAM.id, "m2", "confirm")
    assert thread.status is ThreadStatus.AWAITING_CONFIRMATION


def test_three_unanswered_rounds_lead_to_needs_info(rules) -> None:
    svc = service(rules)
    thread, _ = svc.start_thread("t1", MAYA, "payment issue is failing", "m1")
    svc.handle_message(thread, MAYA.id, "m2", "not sure")
    svc.handle_message(thread, MAYA.id, "m3", "still checking")
    result = svc.handle_message(thread, MAYA.id, "m4", "no idea yet")
    assert [m.kind for m in result.bot_messages] == ["needs_info"]
    assert thread.status is ThreadStatus.NEEDS_INFO
    assert result.bot_messages[0].data["notify"] == [MAYA.id]


def test_is_confirmation() -> None:
    assert is_confirmation("Confirm")
    assert is_confirmation("yes, confirmed")
    assert is_confirmation("LGTM thanks")
    assert not is_confirmation("I can't confirm that")
