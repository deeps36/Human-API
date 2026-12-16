"""REST API end to end on in-memory SQLite with the offline extractor."""

import pytest
from fastapi.testclient import TestClient

from human_api.config import Settings
from human_api.extraction.extractor import HeuristicExtractor
from human_api.main import create_app


def make_client(*, seed_threads: bool = False, orchestrator: str = "langgraph") -> TestClient:
    settings = Settings(
        database_url="sqlite://",
        llm_provider="heuristic",
        seed_demo_threads=seed_threads,
        orchestrator=orchestrator,
        checkpoint_path=":memory:",
    )
    return TestClient(create_app(settings, extractor=HeuristicExtractor()))


def login(client: TestClient, user_id: str) -> dict[str, str]:
    token = client.post("/auth/login", json={"user_id": user_id}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_requires_auth() -> None:
    client = make_client()
    assert client.get("/threads").status_code == 401
    assert client.get("/threads", headers={"Authorization": "Bearer junk"}).status_code == 401
    assert client.post("/auth/login", json={"user_id": "nobody"}).status_code == 401


def test_users_are_seeded() -> None:
    ids = {u["id"] for u in make_client().get("/users").json()}
    assert {"maya", "arjun", "lee", "sam", "ada"} <= ids


@pytest.mark.parametrize("orchestrator", ["langgraph", "loop"])
def test_full_demo_flow_over_http(orchestrator: str) -> None:
    client = make_client(orchestrator=orchestrator)
    maya, arjun, lee = login(client, "maya"), login(client, "arjun"), login(client, "lee")

    created = client.post("/threads", json={"text": "payments-api is failing"}, headers=maya)
    assert created.status_code == 201
    thread = created.json()
    tid = thread["id"]
    assert thread["issue_type"] == "production_incident"
    assert thread["messages"][-1]["kind"] == "clarification"
    assert thread["permissions"]["can_approve"] is True

    r = client.post(f"/threads/{tid}/assign", json={"assignee_id": "arjun"}, headers=maya)
    assert r.json()["assignee_id"] == "arjun"

    r = client.post(f"/threads/{tid}/messages", json={"text": "in prod since 9am"}, headers=maya)
    assert r.status_code == 200

    # Lee joins by posting and contradicts the environment: a conflict.
    r = client.post(f"/threads/{tid}/messages", json={"text": "I see it on staging"}, headers=lee)
    body = r.json()
    open_conflicts = [c for c in body["conflicts"] if c["status"] == "open"]
    assert len(open_conflicts) == 1
    assert body["next_action"]["kind"] == "resolve_conflicts"
    cid = open_conflicts[0]["id"]

    # Lee cannot resolve; Arjun (assignee) can.
    r = client.post(
        f"/threads/{tid}/conflicts/{cid}/resolve", json={"value": "staging"}, headers=lee
    )
    assert r.status_code == 403
    r = client.post(
        f"/threads/{tid}/conflicts/{cid}/resolve", json={"value": "production"}, headers=arjun
    )
    assert r.status_code == 200

    text = "all users can't pay. owner is payments team"
    r = client.post(f"/threads/{tid}/messages", json={"text": text}, headers=maya)
    body = r.json()
    assert body["status"] == "awaiting_confirmation"
    assert body["messages"][-1]["kind"] == "confirmation_request"

    r = client.post(f"/threads/{tid}/messages", json={"text": "confirm"}, headers=maya)
    body = r.json()
    assert body["status"] == "drafted"
    draft = body["drafts"][-1]
    assert draft["priority"] == "P1"

    # Only the reporter (or an admin) approves.
    r = client.post(f"/threads/{tid}/drafts/{draft['id']}/approve", headers=arjun)
    assert r.status_code == 403
    r = client.patch(
        f"/threads/{tid}/drafts/{draft['id']}", json={"summary": "Checkout down"}, headers=maya
    )
    assert r.json()["drafts"][-1]["summary"] == "Checkout down"
    r = client.post(f"/threads/{tid}/drafts/{draft['id']}/approve", headers=maya)
    body = r.json()
    assert body["status"] == "published"
    assert body["drafts"][-1]["jira_key"] == "HAPI-1"

    issues = client.get("/jira/issues", headers=maya).json()
    assert issues[0]["summary"] == "Checkout down"
    assert [t["id"] for t in client.get("/threads", headers=maya).json()] == [tid]
    actions = [a["action"] for a in client.get("/audit", headers=maya).json()]
    assert "ticket.published" in actions and "conflict.resolved" in actions


def test_state_survives_reload_from_database() -> None:
    client = make_client()
    maya = login(client, "maya")
    tid = client.post(
        "/threads", json={"text": "payments-api failing in prod"}, headers=maya
    ).json()["id"]
    first = client.get(f"/threads/{tid}", headers=maya).json()
    client.app.state.threads.load(tid)  # a fresh load from the tables
    second = client.get(f"/threads/{tid}", headers=maya).json()
    assert first["facts"] == second["facts"]
    assert first["clarification_rounds"] == second["clarification_rounds"] == 1
    assert len(second["audit"]) == len(first["audit"])


def test_error_mapping() -> None:
    client = make_client()
    maya, sam = login(client, "maya"), login(client, "sam")
    tid = client.post("/threads", json={"text": "payments-api failing"}, headers=maya).json()["id"]
    assert client.get("/threads/T-missing", headers=maya).status_code == 404
    # Sam is not a participant yet.
    assert client.post(f"/threads/{tid}/reopen", headers=sam).status_code == 403
    # Reopen is only valid in needs_info.
    assert client.post(f"/threads/{tid}/reopen", headers=maya).status_code == 409


def test_websocket_receives_updates() -> None:
    # The context manager runs app startup, which binds the broadcaster to the loop.
    with make_client() as client:
        maya = login(client, "maya")
        token = maya["Authorization"].split()[1]
        with client.websocket_connect(f"/ws?token={token}") as ws:
            client.post("/threads", json={"text": "payments-api failing"}, headers=maya)
            assert ws.receive_json()["type"] == "thread.created"


def test_websocket_rejects_a_bad_token() -> None:
    from starlette.websockets import WebSocketDisconnect

    with (
        make_client() as client,
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect("/ws?token=junk") as ws,
    ):
        ws.receive_json()
