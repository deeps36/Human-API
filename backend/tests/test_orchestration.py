"""Phase 5: the LangGraph intake graph and the durable approval graph."""

from pathlib import Path

import pytest

from human_api.config import Settings
from human_api.core.errors import InvalidTransition, PermissionDenied
from human_api.extraction.extractor import HeuristicExtractor
from human_api.main import create_app
from human_api.orchestration.graph import ApprovalWorkflow, GraphIntake
from human_api.services.intake import IntakeService
from tests.conftest import ARJUN, LEE, MAYA
from tests.test_api import login


def graph(rules) -> GraphIntake:
    return GraphIntake(IntakeService(rules, HeuristicExtractor()))


def test_trace_shows_the_deterministic_path(rules) -> None:
    g = graph(rules)
    thread, _ = g.start_thread("t1", MAYA, "payments-api is failing", "m1", participants=[LEE])
    assert g.last_trace == [
        "confirm_check",
        "extract",
        "conflict_check",
        "score_readiness",
        "clarify",
        "score_readiness",
    ]
    g.handle_message(thread, MAYA.id, "m2", "in prod since 9am")
    g.handle_message(thread, LEE.id, "m3", "I see it on staging")
    # A conflict blocks drafting: the graph stops after scoring, no clarify or draft node.
    assert g.last_trace[-1] == "score_readiness"
    assert "draft_ticket" not in g.last_trace


def test_confirmation_skips_extraction(rules) -> None:
    g = graph(rules)
    thread, _ = g.start_thread(
        "t1",
        MAYA,
        "payments-api failing in prod since 9am, all users can't pay. owner is payments team",
        "m1",
        participants=[ARJUN],
    )
    assert thread.pending_summary
    g.handle_message(thread, MAYA.id, "m2", "confirm")
    assert "extract" not in g.last_trace
    assert "draft_ticket" in g.last_trace
    assert thread.current_draft is not None


class Recorder:
    def __init__(self, fail_for: str | None = None) -> None:
        self.calls: list[tuple[str, str, dict[str, str]]] = []
        self.fail_for = fail_for

    def __call__(self, thread_id: str, draft_id: str, decision: dict[str, str]) -> None:
        if decision["by"] == self.fail_for:
            raise PermissionDenied("only the reporter or an admin approves")
        self.calls.append((thread_id, draft_id, decision))


def test_approval_waits_and_resumes_across_restart(tmp_path: Path) -> None:
    path = str(tmp_path / "cp.sqlite")
    first = ApprovalWorkflow(path, Recorder())
    first.start("T-1", "d1")
    assert first.waiting("T-1", "d1")
    first.close()

    # A new process: new connection, new graph, same checkpoint file.
    recorder = Recorder()
    second = ApprovalWorkflow(path, recorder)
    assert second.waiting("T-1", "d1")
    second.start("T-1", "d1")  # idempotent: does not restart the run
    assert second.decide("T-1", "d1", {"action": "approve", "by": "maya"}) == "approve"
    assert recorder.calls == [("T-1", "d1", {"action": "approve", "by": "maya"})]
    assert not second.waiting("T-1", "d1")
    with pytest.raises(InvalidTransition):
        second.decide("T-1", "d1", {"action": "approve", "by": "maya"})
    second.close()


def test_refused_decision_returns_to_waiting() -> None:
    recorder = Recorder(fail_for="arjun")
    wf = ApprovalWorkflow(":memory:", recorder)
    wf.start("T-1", "d1")
    with pytest.raises(PermissionDenied):
        wf.decide("T-1", "d1", {"action": "approve", "by": "arjun"})
    assert wf.waiting("T-1", "d1")
    assert wf.decide("T-1", "d1", {"action": "reject", "by": "maya", "reason": "no"}) == "reject"
    wf.close()


def test_pending_approval_survives_an_app_restart(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'app.db').as_posix()}",
        llm_provider="heuristic",
        seed_demo_threads=False,
        orchestrator="langgraph",
        checkpoint_path=str(tmp_path / "cp.sqlite"),
    )
    text = "payments-api failing in prod since 9am, all users can't pay. owner is payments team"
    with TestClient(create_app(settings, extractor=HeuristicExtractor())) as client:
        maya = login(client, "maya")
        tid = client.post("/threads", json={"text": text}, headers=maya).json()["id"]
        body = client.post(f"/threads/{tid}/messages", json={"text": "confirm"}, headers=maya)
        draft_id = body.json()["drafts"][-1]["id"]
        assert client.app.state.threads.approvals.waiting(tid, draft_id)
        client.app.state.engine.dispose()

    with TestClient(create_app(settings, extractor=HeuristicExtractor())) as client:
        maya = login(client, "maya")
        assert client.app.state.threads.approvals.waiting(tid, draft_id)
        r = client.post(f"/threads/{tid}/drafts/{draft_id}/approve", headers=maya)
        assert r.status_code == 200
        assert r.json()["status"] == "published"
        client.app.state.engine.dispose()
