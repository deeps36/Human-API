"""Phase 6: MCP tool layer. Reads run, writes wait for a human, everything is audited."""

import asyncio
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mcp import Client

from human_api.core.errors import InvalidTransition, PermissionDenied
from human_api.mcp.server import build_server
from human_api.mcp.tools import HumanApiTools
from tests.test_api import login, make_client

READY = "payments-api failing in prod since 9am, all users can't pay. owner is payments team"


def drafted_thread(client: TestClient) -> tuple[str, str]:
    maya = login(client, "maya")
    tid = client.post("/threads", json={"text": READY}, headers=maya).json()["id"]
    body = client.post(f"/threads/{tid}/messages", json={"text": "confirm"}, headers=maya).json()
    assert body["status"] == "drafted"
    return tid, body["drafts"][-1]["id"]


def tools_of(client: TestClient) -> HumanApiTools:
    return client.app.state.mcp_tools


def test_search_finds_seeded_threads() -> None:
    with make_client(seed_threads=True) as client:
        found = tools_of(client).search_threads("maya", "checkout card payments 502", limit=3)
        assert found["results"], found
        assert all(r["thread_id"].startswith("seed-") for r in found["results"])


def test_publish_needs_the_reporter_to_approve() -> None:
    with make_client() as client:
        tools = tools_of(client)
        tid, draft_id = drafted_thread(client)
        # Arjun joins the thread and asks, as an agent, to publish.
        client.post(
            f"/threads/{tid}/assign", json={"assignee_id": "arjun"}, headers=login(client, "maya")
        )
        req = tools.publish_jira_ticket("arjun", tid, draft_id)
        assert req["status"] == "pending"
        assert (
            client.get(f"/threads/{tid}", headers=login(client, "maya")).json()["status"]
            == "drafted"
        )

        # Arjun cannot approve his own request: only the reporter or an admin publishes.
        r = client.post(f"/tool-requests/{req['id']}/approve", headers=login(client, "arjun"))
        assert r.status_code == 403
        assert tools.get_request_status("arjun", req["id"])["status"] == "pending"

        r = client.post(f"/tool-requests/{req['id']}/approve", headers=login(client, "maya"))
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "executed"
        assert r.json()["result"]["jira_key"] == "HAPI-1"
        # Decided requests cannot be decided twice.
        again = client.post(f"/tool-requests/{req['id']}/approve", headers=login(client, "maya"))
        assert again.status_code == 409


def test_writes_check_permissions_up_front_and_are_audited() -> None:
    with make_client() as client:
        tools = tools_of(client)
        tid, draft_id = drafted_thread(client)
        with pytest.raises(PermissionDenied):
            tools.add_thread_comment("sam", tid, "me too")  # not a participant
        with pytest.raises(InvalidTransition):
            tools.publish_jira_ticket("maya", tid, "D-wrong")
        assert tools.create_jira_draft("maya", tid)["status"] == "exists"
        actions = [
            (a["action"], a["details"].get("outcome"))
            for a in client.get("/audit", headers=login(client, "maya")).json()
        ]
        assert ("mcp.add_thread_comment", "refused") in actions
        assert ("mcp.publish_jira_ticket", "refused") in actions
        assert ("mcp.create_jira_draft", "exists") in actions


def test_comment_request_rejected_then_approved() -> None:
    with make_client() as client:
        tools = tools_of(client)
        maya = login(client, "maya")
        tid = client.post(
            "/threads", json={"text": "payments-api is failing"}, headers=maya
        ).json()["id"]
        first = tools.add_thread_comment("maya", tid, "it is in prod")
        r = client.post(
            f"/tool-requests/{first['id']}/reject", json={"reason": "dup"}, headers=maya
        )
        assert r.json()["status"] == "rejected"
        second = tools.add_thread_comment("maya", tid, "it is in prod")
        pending = client.get("/tool-requests", headers=maya).json()
        assert [p["id"] for p in pending] == [second["id"]]
        r = client.post(f"/tool-requests/{second['id']}/approve", headers=maya)
        assert r.json()["status"] == "executed"
        facts = {f["field"]: f for f in client.get(f"/threads/{tid}", headers=maya).json()["facts"]}
        assert facts["environment"]["normalized"] == "production"


def _structured(result: Any) -> dict[str, Any]:
    assert not result.is_error, result
    return result.structured_content


def test_an_mcp_client_can_search_and_publish_with_approval() -> None:
    with make_client(seed_threads=True) as client:
        tools = tools_of(client)
        tid, draft_id = drafted_thread(client)
        server = build_server(tools, "maya")

        async def agent() -> tuple[set[str], dict, dict, Any]:
            async with Client(server) as mcp:
                names = {t.name for t in (await mcp.list_tools()).tools}
                found = _structured(await mcp.call_tool("search_threads", {"query": "checkout"}))
                req = _structured(
                    await mcp.call_tool(
                        "publish_jira_ticket", {"thread_id": tid, "draft_id": draft_id}
                    )
                )
                bad = await mcp.call_tool("get_thread_summary", {"thread_id": "T-missing"})
                return names, found, req, bad

        names, found, req, bad = asyncio.run(agent())
        assert {
            "search_threads",
            "get_thread_summary",
            "create_jira_draft",
            "publish_jira_ticket",
            "add_thread_comment",
            "get_request_status",
        } <= names
        assert "approve" not in " ".join(names)
        assert found["results"]
        assert req["status"] == "pending"
        assert bad.is_error

        # The human approves in the web app; the agent then sees it executed.
        r = client.post(f"/tool-requests/{req['id']}/approve", headers=login(client, "maya"))
        assert r.json()["status"] == "executed"

        async def poll() -> dict:
            async with Client(server) as mcp:
                return _structured(
                    await mcp.call_tool("get_request_status", {"request_id": req["id"]})
                )

        status = asyncio.run(poll())
        assert status["status"] == "executed"
        assert status["result"]["jira_key"].startswith("HAPI-")
