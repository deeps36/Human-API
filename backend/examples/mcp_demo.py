"""External MCP client demo: search threads, then publish a ticket with human approval.

1. Start the backend:   uvicorn --factory human_api.main:create_app --port 8000
2. Run this demo:       python examples/mcp_demo.py
   (add --auto-approve to approve as Maya over REST instead of clicking in the web app)

The demo talks to Human API only through MCP (stdio), except for two REST calls that
play the humans: Maya reporting the incident in chat, and (optionally) approving.
The MCP server process shares the backend's database, so set the same
HUMAN_API_DATABASE_URL for both.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from typing import Any

import httpx
from mcp import Client, StdioServerParameters

REPORT = "checkout-api failing in prod since 10am, all users can't pay. owner is checkout team"


def show(title: str, value: Any) -> None:
    print(f"\n== {title}\n{json.dumps(value, indent=2)[:1500]}")


def structured(result: Any) -> dict[str, Any]:
    if result.is_error:
        raise SystemExit(f"tool error: {result.content}")
    return result.structured_content


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--auto-approve", action="store_true")
    args = parser.parse_args()

    api = httpx.Client(base_url=args.api, timeout=30)

    def token(user: str) -> str:
        return api.post("/auth/login", json={"user_id": user}).json()["token"]

    maya = {"Authorization": f"Bearer {token('maya')}"}

    # The human side: Maya reports an incident and confirms the summary in chat.
    tid = api.post("/threads", json={"text": REPORT}, headers=maya).json()["id"]
    thread = api.post(f"/threads/{tid}/messages", json={"text": "confirm"}, headers=maya).json()
    draft_id = thread["drafts"][-1]["id"]
    print(f"Maya reported thread {tid}; draft {draft_id} is waiting for approval.")

    # The agent side: an MCP client acting with Maya's token.
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "human_api.mcp"],
        env={**os.environ, "HUMAN_API_MCP_TOKEN": token("maya")},
    )
    async with Client(server) as mcp:
        tools = [t.name for t in (await mcp.list_tools()).tools]
        show("tools", tools)
        found = structured(await mcp.call_tool("search_threads", {"query": "checkout 502 prod"}))
        show("search_threads('checkout 502 prod')", found)
        summary = structured(await mcp.call_tool("get_thread_summary", {"thread_id": tid}))
        show(f"get_thread_summary({tid})", summary)
        request = structured(
            await mcp.call_tool("publish_jira_ticket", {"thread_id": tid, "draft_id": draft_id})
        )
        show("publish_jira_ticket -> request", request)

        if args.auto_approve:
            r = api.post(f"/tool-requests/{request['id']}/approve", headers=maya)
            print(f"\nMaya approved over REST: HTTP {r.status_code}")
        else:
            print(f"\nApprove request {request['id']} in the web app (Agent requests page).")

        deadline = time.monotonic() + 300
        while True:
            status = structured(
                await mcp.call_tool("get_request_status", {"request_id": request["id"]})
            )
            if status["status"] != "pending" or time.monotonic() > deadline:
                break
            await asyncio.sleep(2)
        show("get_request_status", status)


if __name__ == "__main__":
    asyncio.run(main())
