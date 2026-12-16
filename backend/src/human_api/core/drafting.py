"""Builds a ticket draft from the thread's facts, with citations to source messages."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from human_api.core.facts import FieldVersion
from human_api.core.readiness import ReadinessReport
from human_api.core.types import IssueType

_SUMMARY_FIELDS: dict[IssueType, tuple[str, str | None]] = {
    IssueType.PRODUCTION_INCIDENT: ("service", "user_impact"),
    IssueType.BUG_REPORT: ("service_or_feature", "actual"),
    IssueType.FEATURE_REQUEST: ("problem_statement", None),
}

_MAX_SUMMARY = 100


class DraftStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    PUBLISHED = "published"
    REJECTED = "rejected"


@dataclass
class TicketDraft:
    id: str
    thread_id: str
    issue_type: IssueType
    summary: str
    description: str
    reporter_id: str
    assignee_id: str | None
    priority: str
    priority_reason: str
    labels: list[str]
    citations: dict[str, str | None]
    incomplete: bool = False
    missing_fields: list[str] = field(default_factory=list)
    status: DraftStatus = DraftStatus.DRAFT
    jira_key: str | None = None
    rejection_reason: str | None = None


def suggest_priority(issue_type: IssueType, facts: Mapping[str, FieldVersion]) -> tuple[str, str]:
    env_fact = facts.get("environment")
    env = env_fact.normalized if env_fact else None
    if issue_type is IssueType.PRODUCTION_INCIDENT:
        if env == "production":
            return "P1", "production incident with user impact"
        return "P2", f"incident outside production ({env or 'environment unknown'})"
    if issue_type is IssueType.BUG_REPORT:
        if env == "production":
            return "P2", "bug reproducible in production"
        return "P3", f"bug outside production ({env or 'environment unknown'})"
    return "P4", "feature request; prioritise in planning"


def build_draft(
    *,
    draft_id: str,
    thread_id: str,
    issue_type: IssueType,
    facts: Mapping[str, FieldVersion],
    report: ReadinessReport,
    reporter_id: str,
    assignee_id: str | None,
    incomplete: bool = False,
    title: str = "",
) -> TicketDraft:
    priority, reason = suggest_priority(issue_type, facts)
    missing = report.blocking_fields if incomplete else []

    lines: list[str] = []
    if incomplete:
        lines += [
            "INCOMPLETE DRAFT: created with 'draft anyway'.",
            f"Missing or invalid: {', '.join(missing)}",
            "",
        ]
    citations: dict[str, str | None] = {}
    for score in report.fields:
        fact = facts.get(score.name)
        if fact is None:
            continue
        citations[score.name] = fact.source_message_id
        note = "" if fact.agreed else " (unconfirmed)"
        source = f" [source: {fact.source_message_id}]" if fact.source_message_id else ""
        lines.append(f"- {_label(score.name)}: {fact.value}{note}{source}")
    lines += ["", f"Suggested priority: {priority} ({reason})"]

    labels = [issue_type.value]
    env_fact = facts.get("environment")
    if env_fact:
        labels.append(env_fact.normalized)
    if incomplete:
        labels.append("incomplete")

    return TicketDraft(
        id=draft_id,
        thread_id=thread_id,
        issue_type=issue_type,
        summary=_summary(issue_type, facts, title),
        description="\n".join(lines),
        reporter_id=reporter_id,
        assignee_id=assignee_id,
        priority=priority,
        priority_reason=reason,
        labels=labels,
        citations=citations,
        incomplete=incomplete,
        missing_fields=list(missing),
    )


def _summary(issue_type: IssueType, facts: Mapping[str, FieldVersion], title: str = "") -> str:
    """Summary from the issue type's key facts; the thread title when any of them is missing."""
    names = [n for n in _SUMMARY_FIELDS[issue_type] if n is not None]
    values = [facts[n].value for n in names if n in facts]
    if len(values) == len(names):
        text = ": ".join(values)
    elif title.strip():
        text = title.strip()
    elif values:
        text = values[0]
    else:
        text = f"{_label(issue_type.value)} (details incomplete)"
    return text if len(text) <= _MAX_SUMMARY else text[: _MAX_SUMMARY - 1] + "…"


def _label(name: str) -> str:
    return name.replace("_", " ").capitalize()
