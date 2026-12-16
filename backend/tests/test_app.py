from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

from human_api.db.models import Base
from human_api.main import app


def test_health() -> None:
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_schema_creates_all_tables() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    assert set(inspect(engine).get_table_names()) == {
        "users",
        "threads",
        "messages",
        "issue_fields",
        "conflicts",
        "ticket_drafts",
        "audit_log",
    }
