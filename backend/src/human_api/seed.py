"""Invented demo users. No real people or employer data."""

from sqlalchemy.orm import Session

from human_api.core.types import GlobalRole, User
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


def seed_users(session: Session) -> None:
    upsert_users(session, DEMO_USERS)
