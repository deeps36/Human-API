"""Versioned issue facts, agreement and conflict detection.

Agreement rules (SPEC.md, "Agreement rules"):
- A first mention is only proposed, never agreed on its own.
- A value becomes agreed when the reporter confirms it in a batch summary, when the
  assignee or an admin confirms it, or when a second distinct participant
  independently states the same normalized value.
- The sole proposer correcting their own unagreed value is an edit (new version).
- A different value from anyone else, before or after agreement, is a conflict.
  Conflicts block drafting and are resolved by the reporter, assignee or admin.

Versions are never mutated or deleted: every change appends a new version.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from human_api.core.errors import InvalidTransition, PermissionDenied
from human_api.core.normalize import normalize
from human_api.core.types import Actor, utcnow


class FactStatus(StrEnum):
    PROPOSED = "proposed"
    AGREED = "agreed"


class VersionReason(StrEnum):
    PROPOSED = "proposed"
    EDITED = "edited"
    CORROBORATED = "corroborated"
    CONFIRMED = "confirmed"
    RESOLVED = "resolved"


class ConflictStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"


class ProposalResult(StrEnum):
    NEW = "new"
    EDITED = "edited"
    CORROBORATED = "corroborated"
    REPEATED = "repeated"
    ALREADY_AGREED = "already_agreed"
    CONFLICT = "conflict"
    CONFLICT_EXISTS = "conflict_exists"


@dataclass(frozen=True)
class FieldVersion:
    field: str
    version: int
    value: str
    normalized: str
    status: FactStatus
    reason: VersionReason
    set_by: str
    source_message_id: str | None
    supporters: frozenset[str]
    created_at: datetime

    @property
    def agreed(self) -> bool:
        return self.status is FactStatus.AGREED


@dataclass
class Conflict:
    id: str
    field: str
    existing_version: int
    existing_value: str
    existing_source: str | None
    proposed_value: str
    proposed_normalized: str
    proposed_by: str
    proposed_source: str | None
    created_at: datetime
    status: ConflictStatus = ConflictStatus.OPEN
    resolved_by: str | None = None
    resolution: str | None = None
    resolved_at: datetime | None = None

    @property
    def is_open(self) -> bool:
        return self.status is ConflictStatus.OPEN


@dataclass(frozen=True)
class ProposalOutcome:
    result: ProposalResult
    version: FieldVersion | None = None
    conflict: Conflict | None = None


@dataclass(frozen=True)
class ConfirmationOutcome:
    confirmed: tuple[FieldVersion, ...]
    skipped: Mapping[str, str]


class FactLedger:
    def __init__(self, clock: Callable[[], datetime] = utcnow) -> None:
        self._history: dict[str, list[FieldVersion]] = {}
        self._conflicts: list[Conflict] = []
        self._clock = clock

    @classmethod
    def restore(
        cls,
        history: Mapping[str, list[FieldVersion]],
        conflicts: list[Conflict],
        clock: Callable[[], datetime] = utcnow,
    ) -> FactLedger:
        ledger = cls(clock)
        ledger._history = {name: sorted(v, key=lambda x: x.version) for name, v in history.items()}
        ledger._conflicts = sorted(conflicts, key=lambda c: int(c.id.lstrip("c")))
        return ledger

    # ----- reads -----------------------------------------------------------

    def current(self, field: str) -> FieldVersion | None:
        history = self._history.get(field)
        return history[-1] if history else None

    def history(self, field: str) -> list[FieldVersion]:
        return list(self._history.get(field, []))

    def current_values(self) -> dict[str, FieldVersion]:
        return {name: versions[-1] for name, versions in self._history.items()}

    def conflicts(self) -> list[Conflict]:
        return list(self._conflicts)

    def open_conflicts(self, field: str | None = None) -> list[Conflict]:
        return [c for c in self._conflicts if c.is_open and (field is None or c.field == field)]

    @property
    def has_open_conflicts(self) -> bool:
        return any(c.is_open for c in self._conflicts)

    def get_conflict(self, conflict_id: str) -> Conflict:
        for conflict in self._conflicts:
            if conflict.id == conflict_id:
                return conflict
        raise KeyError(conflict_id)

    def summary_snapshot(self) -> dict[str, int]:
        """Proposed fields a reporter can confirm in one batch: field -> version shown."""
        return {
            name: version.version
            for name, version in self.current_values().items()
            if not version.agreed and not self.open_conflicts(name)
        }

    # ----- writes ----------------------------------------------------------

    def propose(
        self, field: str, value: str, actor: Actor, source_message_id: str | None = None
    ) -> ProposalOutcome:
        normalized = normalize(field, value)
        if not normalized:
            raise ValueError(f"empty value for field {field!r}")
        uid = actor.user_id
        current = self.current(field)

        if current is None:
            version = self._append(
                field,
                value,
                normalized,
                FactStatus.PROPOSED,
                VersionReason.PROPOSED,
                uid,
                source_message_id,
                frozenset({uid}),
            )
            return ProposalOutcome(ProposalResult.NEW, version=version)

        if normalized == current.normalized:
            if current.agreed:
                return ProposalOutcome(ProposalResult.ALREADY_AGREED, version=current)
            if uid in current.supporters:
                # The same person repeating themselves is not corroboration.
                return ProposalOutcome(ProposalResult.REPEATED, version=current)
            version = self._append(
                field,
                current.value,
                normalized,
                FactStatus.AGREED,
                VersionReason.CORROBORATED,
                uid,
                current.source_message_id,
                current.supporters | {uid},
            )
            return ProposalOutcome(ProposalResult.CORROBORATED, version=version)

        if not current.agreed and current.supporters == {uid}:
            version = self._append(
                field,
                value,
                normalized,
                FactStatus.PROPOSED,
                VersionReason.EDITED,
                uid,
                source_message_id,
                frozenset({uid}),
            )
            return ProposalOutcome(ProposalResult.EDITED, version=version)

        for existing in self.open_conflicts(field):
            if existing.proposed_normalized == normalized:
                return ProposalOutcome(ProposalResult.CONFLICT_EXISTS, conflict=existing)

        conflict = Conflict(
            id=f"c{len(self._conflicts) + 1}",
            field=field,
            existing_version=current.version,
            existing_value=current.value,
            existing_source=current.source_message_id,
            proposed_value=value,
            proposed_normalized=normalized,
            proposed_by=uid,
            proposed_source=source_message_id,
            created_at=self._clock(),
        )
        self._conflicts.append(conflict)
        return ProposalOutcome(ProposalResult.CONFLICT, conflict=conflict)

    def confirm_summary(self, actor: Actor, snapshot: Mapping[str, int]) -> ConfirmationOutcome:
        """Confirm, in one batch, the proposed fields a summary showed (field -> version)."""
        if not actor.is_authority:
            raise PermissionDenied("only the reporter, assignee or an admin can confirm facts")
        if not snapshot:
            raise ValueError("the summary has no fields to confirm")
        confirmed: list[FieldVersion] = []
        skipped: dict[str, str] = {}
        for name, shown_version in snapshot.items():
            current = self.current(name)
            if current is None:
                skipped[name] = "unknown field"
            elif current.version != shown_version:
                skipped[name] = "changed since the summary was shown"
            elif self.open_conflicts(name):
                skipped[name] = "has an open conflict"
            elif current.agreed:
                skipped[name] = "already agreed"
            else:
                confirmed.append(self._confirm(current, actor.user_id))
        return ConfirmationOutcome(tuple(confirmed), skipped)

    def confirm_field(self, field: str, actor: Actor) -> FieldVersion:
        """Single-field confirmation, for the assignee or an admin."""
        if not (actor.is_assignee or actor.is_admin):
            raise PermissionDenied(
                "only the assignee or an admin confirms single fields; "
                "the reporter confirms through the batch summary"
            )
        current = self.current(field)
        if current is None:
            raise KeyError(field)
        if self.open_conflicts(field):
            raise InvalidTransition(f"{field!r} has an open conflict; resolve it instead")
        if current.agreed:
            return current
        return self._confirm(current, actor.user_id)

    def resolve_conflict(
        self, conflict_id: str, value: str, actor: Actor, source_message_id: str | None = None
    ) -> FieldVersion:
        """Pick or correct the value. Resolves every open conflict on that field."""
        if not actor.is_authority:
            raise PermissionDenied("only the reporter, assignee or an admin can resolve conflicts")
        conflict = self.get_conflict(conflict_id)
        if not conflict.is_open:
            raise InvalidTransition(f"conflict {conflict_id} is already resolved")
        normalized = normalize(conflict.field, value)
        if not normalized:
            raise ValueError("resolution value is empty")
        if source_message_id is None:
            source_message_id = self._resolution_source(conflict, normalized)
        version = self._append(
            conflict.field,
            value,
            normalized,
            FactStatus.AGREED,
            VersionReason.RESOLVED,
            actor.user_id,
            source_message_id,
            frozenset({actor.user_id}),
        )
        now = self._clock()
        for open_conflict in self.open_conflicts(conflict.field):
            open_conflict.status = ConflictStatus.RESOLVED
            open_conflict.resolved_by = actor.user_id
            open_conflict.resolution = value
            open_conflict.resolved_at = now
        return version

    # ----- internals -------------------------------------------------------

    def _resolution_source(self, conflict: Conflict, normalized: str) -> str | None:
        """The message a resolved value is cited to, so drafts never lose the citation.

        Picking a value someone stated cites the message that stated it. A corrected value
        nobody stated cites the message that raised the conflict; the resolver's choice
        itself is recorded in the audit log.
        """
        current = self.current(conflict.field)
        if current is not None and current.normalized == normalized and current.source_message_id:
            return current.source_message_id
        existing = normalize(conflict.field, conflict.existing_value)
        if existing == normalized and conflict.existing_source:
            return conflict.existing_source
        for other in self.open_conflicts(conflict.field):
            if other.proposed_normalized == normalized and other.proposed_source:
                return other.proposed_source
        return conflict.proposed_source or conflict.existing_source

    def _confirm(self, current: FieldVersion, user_id: str) -> FieldVersion:
        return self._append(
            current.field,
            current.value,
            current.normalized,
            FactStatus.AGREED,
            VersionReason.CONFIRMED,
            user_id,
            current.source_message_id,
            current.supporters | {user_id},
        )

    def _append(
        self,
        field: str,
        value: str,
        normalized: str,
        status: FactStatus,
        reason: VersionReason,
        set_by: str,
        source_message_id: str | None,
        supporters: frozenset[str],
    ) -> FieldVersion:
        history = self._history.setdefault(field, [])
        version = FieldVersion(
            field=field,
            version=len(history) + 1,
            value=value.strip(),
            normalized=normalized,
            status=status,
            reason=reason,
            set_by=set_by,
            source_message_id=source_message_id,
            supporters=supporters,
            created_at=self._clock(),
        )
        history.append(version)
        return version
