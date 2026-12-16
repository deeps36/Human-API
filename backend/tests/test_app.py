from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

from human_api.db.models import Base
from tests.test_api import make_client


def test_health() -> None:
    response = make_client().get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_schema_creates_all_tables() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    assert {
        "users",
        "threads",
        "thread_participants",
        "messages",
        "issue_fields",
        "conflicts",
        "ticket_drafts",
        "audit_log",
    } <= set(inspect(engine).get_table_names())


def test_client_type() -> None:
    assert isinstance(make_client(), TestClient)
