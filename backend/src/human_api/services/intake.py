"""Message intake: extraction -> fact proposals -> deterministic next steps -> bot replies.

This is the orchestration loop. Each step is a plain method so that Phase 5 can expose
the same steps as LangGraph nodes.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from human_api.core.drafting import TicketDraft
from human_api.core.facts import Conflict, ProposalOutcome
from human_api.core.readiness import ReadinessRules
from human_api.core.thread import Thread
from human_api.core.types import IssueType, User
from human_api.core.workflow import Action, ActionKind, next_action
from human_api.extraction.extractor import ExtractionContext, ExtractionOutcome, Extractor
from human_api.extraction.questions import build_clarification, build_confirmation_summary

DEFAULT_ISSUE_TYPE = IssueType.BUG_REPORT
_CONFIRM = re.compile(
    r"^\s*(confirm(ed)?|yes,?\s*confirm(ed)?|lgtm|looks good|all correct|correct)\b", re.I
)


def is_confirmation(text: str) -> bool:
    return bool(_CONFIRM.match(text))


@dataclass
class BotMessage:
    kind: str
    body: str
    data: dict[str, Any] = field(default_factory=dict)


def draft_message(draft: TicketDraft) -> BotMessage:
    """The bot message announcing a draft, for normal drafting and for 'draft anyway'."""
    data: dict[str, Any] = {"draft_id": draft.id}
    if draft.incomplete:
        missing = ", ".join(f.replace("_", " ") for f in draft.missing_fields) or "none listed"
        body = (
            f"Incomplete draft ticket created with 'draft anyway': {draft.summary} "
            f"({draft.priority}). It is flagged incomplete; missing: {missing}. "
            "It still needs normal approval before publishing."
        )
        data.update(incomplete=True, missing=list(draft.missing_fields))
    else:
        body = f"Draft ticket ready for approval: {draft.summary} ({draft.priority})."
    return BotMessage("draft", body, data)


@dataclass
class IntakeResult:
    extraction: ExtractionOutcome | None
    proposals: list[ProposalOutcome]
    bot_messages: list[BotMessage]
    action: Action


class IntakeService:
    def __init__(self, rules: ReadinessRules, extractor: Extractor) -> None:
        self.rules = rules
        self.extractor = extractor

    # ----- entry points ----------------------------------------------------

    def start_thread(
        self,
        thread_id: str,
        reporter: User,
        text: str,
        message_id: str,
        participants: Iterable[User] = (),
    ) -> tuple[Thread, IntakeResult]:
        outcome = self.extractor.extract(
            ExtractionContext(message=text, rules=self.rules, author=reporter.name)
        )
        issue_type = outcome.issue_type or DEFAULT_ISSUE_TYPE
        thread = Thread(thread_id, issue_type, reporter, self.rules, participants=participants)
        if outcome.issue_type is None:
            # The type was not stated; fields for the default type are re-extracted.
            outcome = self.extractor.extract(self._context(thread, reporter.id, text))
        return thread, self._apply(thread, reporter.id, message_id, outcome)

    def handle_message(
        self, thread: Thread, author_id: str, message_id: str, text: str
    ) -> IntakeResult:
        actor = thread.actor(author_id)
        if thread.pending_summary and is_confirmation(text) and actor.is_authority:
            outcome = thread.confirm_summary(author_id, thread.pending_summary)
            bot = []
            if outcome.skipped:
                skipped = ", ".join(f"{k} ({v})" for k, v in outcome.skipped.items())
                bot.append(BotMessage("info", f"Not confirmed: {skipped}.", {"skipped": skipped}))
            bot += self.advance(thread)
            return IntakeResult(None, [], bot, next_action(thread))

        outcome = self.extractor.extract(self._context(thread, author_id, text))
        return self._apply(thread, author_id, message_id, outcome)

    # ----- steps -----------------------------------------------------------

    def _context(self, thread: Thread, author_id: str, text: str) -> ExtractionContext:
        report = thread.readiness()
        return ExtractionContext(
            message=text,
            rules=self.rules,
            issue_type=thread.issue_type,
            author=thread.users[author_id].name,
            known_facts={k: v.value for k, v in thread.facts().items()},
            missing_fields=report.blocking_fields,
        )

    def _apply(
        self, thread: Thread, author_id: str, message_id: str, outcome: ExtractionOutcome
    ) -> IntakeResult:
        proposals = [
            thread.propose_fact(f.name, f.value, by=author_id, source_message_id=message_id)
            for f in outcome.fields
        ]
        if not proposals:
            thread.note_reply(author_id, message_id)
        new_conflicts = [p.conflict for p in proposals if p.conflict is not None]
        bot = self.advance(thread, new_conflicts=new_conflicts)
        return IntakeResult(outcome, proposals, bot, next_action(thread))

    def advance(self, thread: Thread, new_conflicts: Iterable[Conflict] = ()) -> list[BotMessage]:
        """Perform system steps until the thread waits on a human."""
        bot: list[BotMessage] = []
        for conflict in new_conflicts:
            bot.append(self._conflict_message(conflict))
        for _ in range(4):
            action = next_action(thread)
            message = self._perform(thread, action)
            if message is None:
                break
            bot.append(message)
        return bot

    def _perform(self, thread: Thread, action: Action) -> BotMessage | None:
        kind = action.kind
        if kind is ActionKind.ASK_CLARIFICATION:
            report = thread.readiness()
            round_number = thread.record_clarification_asked(action.fields)
            body = build_clarification(
                action.fields,
                self.rules,
                thread.issue_type,
                round_number=round_number,
                max_rounds=thread.max_clarification_rounds,
                invalid=report.invalid,
            )
            return BotMessage(
                "clarification", body, {"fields": list(action.fields), "round": round_number}
            )
        if kind is ActionKind.ENTER_NEEDS_INFO:
            notice = thread.enter_needs_info()
            return BotMessage(
                "needs_info",
                notice.message,
                {"missing": list(notice.missing_fields), "notify": list(notice.notify)},
            )
        if kind is ActionKind.REQUEST_CONFIRMATION:
            snapshot = dict(action.snapshot)
            if not snapshot or snapshot == thread.pending_summary:
                return None
            thread.pending_summary = snapshot
            facts = thread.facts()
            body = build_confirmation_summary({name: facts[name].value for name in snapshot})
            return BotMessage(
                "confirmation_request", body, {"snapshot": snapshot, "notify": [thread.reporter_id]}
            )
        if kind is ActionKind.DRAFT_TICKET:
            return draft_message(thread.create_draft())
        return None

    @staticmethod
    def _conflict_message(conflict: Conflict) -> BotMessage:
        body = (
            f"Conflict on {conflict.field.replace('_', ' ')}: "
            f"{conflict.existing_value!r} versus {conflict.proposed_value!r}. "
            "The reporter, assignee or an admin needs to pick one."
        )
        return BotMessage("conflict", body, {"conflict_id": conflict.id, "field": conflict.field})
