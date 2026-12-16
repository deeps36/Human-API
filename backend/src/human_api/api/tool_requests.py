"""REST endpoints where humans approve or reject writes requested over MCP."""

from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel

from human_api.mcp.tools import HumanApiTools


class DecisionBody(BaseModel):
    reason: str = ""


def register(app: FastAPI, tools: HumanApiTools, me: Any) -> None:
    @app.get("/tool-requests")
    def list_requests(user: me, status: str | None = "pending") -> list[dict[str, Any]]:
        return tools.list_requests(status or None)

    @app.post("/tool-requests/{request_id}/approve")
    def approve(request_id: str, user: me) -> dict[str, Any]:
        return tools.approve(request_id, user)

    @app.post("/tool-requests/{request_id}/reject")
    def reject(request_id: str, body: DecisionBody, user: me) -> dict[str, Any]:
        return tools.reject(request_id, user, body.reason)
