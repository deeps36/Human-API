"""Runs only against a real PostgreSQL with pgvector:
HUMAN_API_TEST_PG_URL=postgresql+psycopg://human_api:<password>@localhost:5432/human_api_test

Use a separate test database, never the app's own: this test drops thread_embeddings
and inserts dummy threads, which would wipe the app's index and surface fake duplicates.
"""

import os

import pytest

PG_URL = os.environ.get("HUMAN_API_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG_URL, reason="set HUMAN_API_TEST_PG_URL to run")


def test_pgvector_index_matches_in_memory_behaviour() -> None:
    from sqlalchemy import create_engine, text

    from human_api.retrieval.embed import HashingEmbedder
    from human_api.retrieval.index import IndexedThread
    from human_api.retrieval.pg import PgVectorIndex

    engine = create_engine(PG_URL)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS thread_embeddings"))
    index = PgVectorIndex(engine, HashingEmbedder())
    for tid, body in [
        ("a", "payments-api returning 502 errors, card checkout fails"),
        ("b", "search results are empty for some queries"),
        ("c", "add dark mode to dashboard"),
    ]:
        index.upsert(IndexedThread(tid, body[:30], "published", "production_incident", body))

    hits = index.search("checkout failing with 502 from payments", k=3)
    assert hits[0].doc.thread_id == "a"
    assert hits[0].bm25 > 0
    assert index.search("payments", exclude={"a"}, k=3)[0].doc.thread_id != "a"
    assert index.search("payments", statuses={"resolved"}) == []
    assert len(index) == 3
