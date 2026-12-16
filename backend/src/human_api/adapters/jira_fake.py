"""In-memory Jira for demos and tests. The real Jira REST adapter uses the same interface."""

from __future__ import annotations

from dataclasses import replace

from human_api.core.drafting import TicketDraft


class InMemoryJira:
    def __init__(self, project_key: str = "HAPI") -> None:
        self.project_key = project_key
        self.issues: dict[str, TicketDraft] = {}

    def create_issue(self, draft: TicketDraft) -> str:
        key = f"{self.project_key}-{len(self.issues) + 1}"
        self.issues[key] = replace(draft, labels=list(draft.labels))
        return key
