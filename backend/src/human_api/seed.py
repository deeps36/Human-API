"""Invented demo data: users and past threads. No real people or employer data."""

from __future__ import annotations

import json
from importlib import resources
from typing import Any

from sqlalchemy.orm import Session

from human_api.core.readiness import ReadinessRules
from human_api.core.thread import Thread, TicketGateway
from human_api.core.types import GlobalRole, IssueType, ThreadStatus, User
from human_api.db import repository as repo
from human_api.db.models import ThreadRow
from human_api.db.repository import upsert_users

DEMO_USERS = [
    User("maya", "Maya (manager)", "maya@example.test"),
    User("arjun", "Arjun (engineer)", "arjun@example.test"),
    User("lee", "Lee (QA)", "lee@example.test"),
    User("sam", "Sam (support)", "sam@example.test"),
    User("priya", "Priya (engineer)", "priya@example.test"),
    User("tom", "Tom (product)", "tom@example.test"),
    User("ada", "Ada (admin)", "ada@example.test", GlobalRole.ADMIN),
]
_SEED_REPORTERS = ["maya", "sam", "lee", "tom", "priya"]


def seed_users(session: Session) -> None:
    upsert_users(session, DEMO_USERS)


def load_seed_threads() -> list[dict[str, Any]]:
    text = resources.files("human_api.data").joinpath("seed_threads.json").read_text("utf-8")
    return json.loads(text)


def build_seed_thread(
    seed: dict[str, Any],
    rules: ReadinessRules,
    gateway: TicketGateway | None,
    reporter: User,
    users: dict[str, User],
) -> tuple[Thread, str]:
    """A past thread: facts stated in its first message, agreed, and published if open."""
    message_id = f"{seed['id']}-m1"
    thread = Thread(
        seed["id"],
        IssueType(seed["issue_type"]),
        reporter,
        rules,
        participants=[users["arjun"]],
    )
    thread.title = seed["title"]
    for name, value in seed["facts"].items():
        if name in rules.issue_types[thread.issue_type].fields:
            thread.propose_fact(name, value, by=reporter.id, source_message_id=message_id)
    snapshot = thread.ledger.summary_snapshot()
    if snapshot:
        thread.confirm_summary(reporter.id, snapshot)
    if gateway is not None and thread.status is ThreadStatus.READY:
        thread.assign("arjun", by=reporter.id)
        draft = thread.create_draft()
        thread.approve_draft(draft.id, reporter.id)
        thread.publish(draft.id, gateway)
        if seed.get("status") == "resolved":
            thread.mark_resolved(by=reporter.id)
    return thread, message_id


def seed_demo_threads(session: Session, rules: ReadinessRules, gateway: TicketGateway) -> int:
    users = {u.id: u for u in DEMO_USERS}
    created = 0
    for i, seed in enumerate(load_seed_threads()):
        if session.get(ThreadRow, seed["id"]) is not None:
            continue
        reporter = users[_SEED_REPORTERS[i % len(_SEED_REPORTERS)]]
        thread, message_id = build_seed_thread(seed, rules, gateway, reporter, users)
        repo.save_thread(session, thread)
        repo.add_message(
            session,
            message_id=message_id,
            thread_id=thread.id,
            author_id=reporter.id,
            body=seed["text"],
        )
        created += 1
    return created
