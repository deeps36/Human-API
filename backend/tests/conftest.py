from collections.abc import Callable

import pytest

from human_api.core.readiness import ReadinessRules, load_rules
from human_api.core.thread import Thread
from human_api.core.types import GlobalRole, IssueType, User

MAYA = User("maya", "Maya (manager, reporter)")
ARJUN = User("arjun", "Arjun (engineer, assignee)")
LEE = User("lee", "Lee (QA)")
SAM = User("sam", "Sam (support)")
ADA = User("ada", "Ada (admin)", role=GlobalRole.ADMIN)

INCIDENT_REQUIRED = {
    "service": "payments-api",
    "environment": "production",
    "since_when": "since 09:00 today",
    "user_impact": "card checkout fails for all users",
    "owner": "payments team",
}


@pytest.fixture(scope="session")
def rules() -> ReadinessRules:
    return load_rules()


@pytest.fixture
def make_thread(rules: ReadinessRules) -> Callable[..., Thread]:
    def factory(
        issue_type: IssueType = IssueType.PRODUCTION_INCIDENT, *, assign: bool = True
    ) -> Thread:
        thread = Thread("t1", issue_type, MAYA, rules, participants=[ARJUN, LEE, SAM, ADA])
        if assign:
            thread.assign(ARJUN.id, by=MAYA.id)
        return thread

    return factory


@pytest.fixture
def thread(make_thread: Callable[..., Thread]) -> Thread:
    return make_thread()


def fill(thread: Thread, values: dict[str, str], by: str = MAYA.id) -> None:
    for i, (field, value) in enumerate(values.items()):
        thread.propose_fact(field, value, by=by, source_message_id=f"m{i + 1}")
