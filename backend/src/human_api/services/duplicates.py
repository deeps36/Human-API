"""Duplicate detection wired into the thread lifecycle, plus cited summaries."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from human_api.core.readiness import ReadinessRules
from human_api.core.thread import Thread
from human_api.core.types import PRE_DRAFT_STATUSES
from human_api.db import repository as repo
from human_api.db.models import MessageRow
from human_api.retrieval.duplicates import DuplicateCandidate, DuplicateDetector
from human_api.retrieval.index import IndexedThread, ThreadIndex
from human_api.services.intake import BotMessage


def thread_document(thread: Thread, messages: list[MessageRow]) -> IndexedThread:
    """What a thread 'says': title, what people wrote, and its current facts."""
    user_text = [m.body for m in messages if not m.is_system]
    facts = {name: v.normalized for name, v in thread.facts().items()}
    text = "\n".join([thread.title, *user_text, *facts.values()])
    return IndexedThread(
        thread_id=thread.id,
        title=thread.title,
        status=thread.status.value,
        issue_type=thread.issue_type.value,
        text=text,
        facts=facts,
    )


def cited_summary(thread: Thread, messages: list[MessageRow]) -> dict[str, Any]:
    """An extractive summary: every line is a stored fact with the message it came from."""
    by_id = {m.id: m for m in messages}
    lines = [f"Existing thread {thread.id}: {thread.title} (status: {thread.status.value})"]
    draft = thread.current_draft
    if draft and draft.jira_key:
        lines.append(f"Ticket: {draft.jira_key} ({draft.priority})")
    citations: list[dict[str, str]] = []
    for name, fact in thread.facts().items():
        note = "" if fact.agreed else " (not yet agreed)"
        source = by_id.get(fact.source_message_id or "")
        # Citations travel as structured data, not as markers in the text.
        lines.append(f"- {name.replace('_', ' ').capitalize()}: {fact.value}{note}")
        if source and all(c["message_id"] != source.id for c in citations):
            citations.append({"message_id": source.id, "text": source.body})
    return {"thread_id": thread.id, "text": "\n".join(lines), "citations": citations}


class DuplicateService:
    def __init__(self, index: ThreadIndex, detector: DuplicateDetector) -> None:
        self.index = index
        self.detector = detector

    def rebuild(self, session_factory: sessionmaker[Session], rules: ReadinessRules) -> int:
        with session_factory() as session:
            for row in repo.list_thread_rows(session):
                thread = repo.load_thread(session, row.id, rules)
                self.index.upsert(thread_document(thread, repo.list_messages(session, row.id)))
        return len(self.index)  # type: ignore[arg-type]

    def candidates(self, session: Session, thread: Thread) -> list[DuplicateCandidate]:
        doc = thread_document(thread, repo.list_messages(session, thread.id))
        return self.detector.find(doc, exclude=set(thread.duplicates_seen))

    def after_change(self, session: Session, thread: Thread, bot: list[BotMessage]) -> None:
        """Suggest duplicates while the report is still being clarified, then re-index."""
        messages = repo.list_messages(session, thread.id)
        doc = thread_document(thread, messages)
        if thread.status in PRE_DRAFT_STATUSES and thread.canonical_thread_id is None:
            found = self.detector.find(doc, exclude=set(thread.duplicates_seen))
            if found:
                thread.note_duplicates_suggested(
                    [c.thread_id for c in found], {c.thread_id: round(c.score, 3) for c in found}
                )
                bot.insert(0, self.suggestion_message(found))
        self.index.upsert(doc)

    @staticmethod
    def suggestion_message(found: list[DuplicateCandidate]) -> BotMessage:
        best = found[0]
        if best.strength == "strong":
            lead = f"This looks like the same issue as {best.thread_id}: {best.title}."
        else:
            lead = f"This may be the same issue as {best.thread_id}: {best.title}."
        body = (
            f"{lead} Reporter, confirm if it is the same, and you'll join that thread "
            "with a summary. Otherwise dismiss and we carry on here."
        )
        return BotMessage(
            "duplicate_suggestion", body, {"candidates": [c.as_dict() for c in found]}
        )
