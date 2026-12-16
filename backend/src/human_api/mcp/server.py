"""MCP server exposing Human API as typed tools.

The server acts for one user, identified by a Human API JWT (the same token the web
app issues), so every tool call carries that user's permissions and is audit logged
under their id.

Run over stdio:  HUMAN_API_MCP_TOKEN=<jwt> python -m human_api.mcp
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from human_api.core.errors import DomainError
from human_api.mcp.tools import HumanApiTools

INSTRUCTIONS = (
    "Human API turns chat bug reports into Jira tickets. Read tools run immediately. "
    "Write tools (add_thread_comment, create_jira_draft, publish_jira_ticket) only create "
    "a request that a human must approve in the Human API web app; poll it with "
    "get_request_status. You cannot approve requests yourself."
)

_READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True)
_WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False)


def _call(fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        return fn()
    except DomainError as exc:
        raise ToolError(f"{type(exc).__name__}: {exc}") from exc


def build_server(tools: HumanApiTools, user_id: str) -> MCPServer:
    server = MCPServer("human-api", instructions=INSTRUCTIONS, version="0.6.0")

    @server.tool(annotations=_READ)
    def search_threads(
        query: Annotated[str, Field(description="Free text, e.g. 'checkout 502 in prod'")],
        limit: Annotated[int, Field(ge=1, le=20)] = 5,
    ) -> dict[str, Any]:
        """Search report threads by meaning and keywords (hybrid retrieval)."""
        return _call(lambda: tools.search_threads(user_id, query, limit))

    @server.tool(annotations=_READ)
    def get_thread_summary(thread_id: str) -> dict[str, Any]:
        """Status, readiness, missing fields, current draft and a cited fact summary."""
        return _call(lambda: tools.get_thread_summary(user_id, thread_id))

    @server.tool(annotations=_READ)
    def get_request_status(request_id: str) -> dict[str, Any]:
        """Status of a write request you made: pending, executed or rejected."""
        return _call(lambda: tools.get_request_status(user_id, request_id))

    @server.tool(annotations=_WRITE)
    def add_thread_comment(
        thread_id: str, text: Annotated[str, Field(min_length=1, max_length=4000)]
    ) -> dict[str, Any]:
        """Request to post a comment in a thread. Needs human approval."""
        return _call(lambda: tools.add_thread_comment(user_id, thread_id, text))

    @server.tool(annotations=_WRITE)
    def create_jira_draft(thread_id: str) -> dict[str, Any]:
        """Request an (incomplete) draft for a needs_info thread. Needs human approval."""
        return _call(lambda: tools.create_jira_draft(user_id, thread_id))

    @server.tool(annotations=_WRITE)
    def publish_jira_ticket(thread_id: str, draft_id: str) -> dict[str, Any]:
        """Request to publish a draft to Jira. The reporter or an admin must approve."""
        return _call(lambda: tools.publish_jira_ticket(user_id, thread_id, draft_id))

    return server


def main() -> None:  # pragma: no cover - process entry point
    from human_api.api.auth import read_token
    from human_api.config import Settings
    from human_api.main import create_app

    token = os.environ.get("HUMAN_API_MCP_TOKEN")
    if not token:
        raise SystemExit("set HUMAN_API_MCP_TOKEN to a token from POST /auth/login")
    settings = Settings()
    user_id = read_token(token, settings.jwt_secret)
    app = create_app(settings)
    tools: HumanApiTools = app.state.mcp_tools
    build_server(tools, user_id).run("stdio")
