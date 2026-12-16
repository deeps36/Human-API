from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


def utcnow() -> datetime:
    return datetime.now(UTC)


class IssueType(StrEnum):
    PRODUCTION_INCIDENT = "production_incident"
    BUG_REPORT = "bug_report"
    FEATURE_REQUEST = "feature_request"


class GlobalRole(StrEnum):
    MEMBER = "member"
    ADMIN = "admin"


class ThreadStatus(StrEnum):
    CLARIFYING = "clarifying"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    NEEDS_INFO = "needs_info"
    READY = "ready"
    DRAFTED = "drafted"
    APPROVED = "approved"
    PUBLISHED = "published"
    # Used from Phase 4 (duplicate detection) onwards.
    DUPLICATE = "duplicate"
    RESOLVED = "resolved"


PRE_DRAFT_STATUSES = frozenset(
    {
        ThreadStatus.CLARIFYING,
        ThreadStatus.AWAITING_CONFIRMATION,
        ThreadStatus.NEEDS_INFO,
        ThreadStatus.READY,
    }
)


@dataclass(frozen=True)
class User:
    id: str
    name: str
    email: str = ""
    role: GlobalRole = GlobalRole.MEMBER


@dataclass(frozen=True)
class Actor:
    """A user as seen by one thread: their authority depends on the thread."""

    user_id: str
    is_reporter: bool = False
    is_assignee: bool = False
    is_admin: bool = False

    @property
    def is_authority(self) -> bool:
        """Reporter, assignee or admin: may resolve conflicts and steer the thread."""
        return self.is_reporter or self.is_assignee or self.is_admin


@dataclass(frozen=True)
class AuditEvent:
    at: datetime
    actor: str
    action: str
    target: str
    details: dict[str, Any] = field(default_factory=dict)
