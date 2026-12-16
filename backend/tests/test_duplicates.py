import pytest

from human_api.retrieval.duplicates import (
    DuplicateDetector,
    Thresholds,
    combine,
    field_overlap,
    keyword_overlap,
)
from human_api.retrieval.embed import HashingEmbedder, cosine
from human_api.retrieval.index import HybridIndex, IndexedThread
from human_api.retrieval.text import identity_tokens, stem, tokens
from tests.test_api import login, make_client


def doc(thread_id: str, text: str, **facts: str) -> IndexedThread:
    return IndexedThread(thread_id, text[:40], "published", "production_incident", text, facts)


# ----- text and embeddings ------------------------------------------------------


def test_tokens_drop_stopwords_and_stem() -> None:
    assert tokens("The payments are failing in prod") == ["payment", "fail", "prod"]
    assert stem("checkouts") == "checkout"
    assert identity_tokens("payments-api service") == {"payment"}


def test_hashing_embedder_is_normalized_and_deterministic() -> None:
    e = HashingEmbedder()
    a, b = e.embed(["payments failing", "payments failing"])
    assert a == b
    assert cosine(a, b) == pytest.approx(1.0)


def test_similar_texts_score_higher_than_unrelated() -> None:
    e = HashingEmbedder()
    base, near, far = e.embed(
        [
            "payments-api returning 502 in production",
            "payment api 502 errors on prod",
            "add dark mode to the admin dashboard",
        ]
    )
    assert cosine(base, near) > cosine(base, far)


# ----- index --------------------------------------------------------------------


def test_hybrid_search_ranks_the_relevant_thread_first() -> None:
    index = HybridIndex(HashingEmbedder())
    index.upsert(doc("a", "payments-api returning 502 errors, card checkout fails"))
    index.upsert(doc("b", "search results are empty for some queries"))
    index.upsert(doc("c", "add dark mode to dashboard"))
    hits = index.search("checkout failing with 502 from payments", k=3)
    assert hits[0].doc.thread_id == "a"
    assert hits[0].bm25 > 0


def test_search_respects_exclusions_and_statuses() -> None:
    index = HybridIndex(HashingEmbedder())
    index.upsert(doc("a", "payments failing"))
    assert index.search("payments failing", exclude={"a"}) == []
    assert index.search("payments failing", statuses={"resolved"}) == []


# ----- scoring ------------------------------------------------------------------


def test_field_overlap() -> None:
    a = {"service": "payments-api", "environment": "production"}
    assert field_overlap(a, {"service": "payments", "environment": "production"}) == 1.0
    assert field_overlap(a, {"service": "payments-api", "environment": "staging"}) == 0.5
    assert field_overlap(a, {"service_or_feature": "search-api"}) == 0.0
    assert field_overlap({}, a) is None


def test_keyword_overlap() -> None:
    assert keyword_overlap("payments failing", "the payments api is failing") == 1.0
    assert keyword_overlap("payments failing", "dark mode") == 0.0


def test_combine_renormalizes_without_fields_and_penalizes_type_mismatch() -> None:
    assert combine(0.6, 0.6, None, None) == pytest.approx(0.6)
    assert combine(0.6, 0.6, 1.0, True) == pytest.approx(0.72)
    assert combine(0.6, 0.6, 1.0, False) == pytest.approx(0.72 * 0.7)


def test_detector_bands_strong_and_possible() -> None:
    index = HybridIndex(HashingEmbedder())
    index.upsert(
        doc(
            "seed",
            "payments-api returning 502 in production, checkout fails",
            service="payments-api",
            environment="production",
        )
    )
    detector = DuplicateDetector(index, Thresholds(strong=0.5, possible=0.2))
    query = doc(
        "new",
        "payments-api 502 on production, checkout fails",
        service="payments-api",
        environment="production",
    )
    found = detector.find(query)
    assert found[0].thread_id == "seed"
    assert found[0].strength == "strong"
    assert detector.find(doc("x", "add dark mode to the dashboard")) == []


# ----- end to end ---------------------------------------------------------------


REPORT = "payments-api returning 502 errors in production, card checkouts failing for customers"


def test_duplicate_is_suggested_confirmed_and_summarized() -> None:
    client = make_client(seed_threads=True)
    sam = login(client, "sam")

    thread = client.post("/threads", json={"text": REPORT}, headers=sam).json()
    suggestion = next(m for m in thread["messages"] if m["kind"] == "duplicate_suggestion")
    best = suggestion["data"]["candidates"][0]
    assert best["thread_id"] == "seed-01"
    assert set(best["signals"]) == {"semantic", "keyword", "fields"}

    r = client.post(
        f"/threads/{thread['id']}/duplicate/confirm",
        json={"canonical_thread_id": "seed-01"},
        headers=sam,
    )
    body = r.json()
    assert body["status"] == "duplicate"
    assert body["canonical_thread_id"] == "seed-01"
    summary = body["messages"][-1]
    assert summary["kind"] == "duplicate_summary"
    assert "Ticket: HAPI-1" in summary["body"]
    assert summary["data"]["citations"][0]["message_id"] == "seed-01-m1"

    # The duplicate is closed for new facts; the canonical thread gained a participant.
    r = client.post(
        f"/threads/{thread['id']}/messages", json={"text": "also on staging"}, headers=sam
    )
    assert r.status_code == 409
    canonical = client.get("/threads/seed-01", headers=sam).json()
    assert "sam" in {p["id"] for p in canonical["participants"]}
    assert canonical["messages"][-1]["data"]["duplicate_thread_id"] == thread["id"]

    # No new ticket was created.
    assert len(client.get("/jira/issues", headers=sam).json()) == 14


def test_dismissed_candidates_are_not_suggested_again() -> None:
    client = make_client(seed_threads=True)
    sam = login(client, "sam")
    tid = client.post("/threads", json={"text": REPORT}, headers=sam).json()["id"]
    client.post(f"/threads/{tid}/duplicate/dismiss", headers=sam)
    body = client.post(
        f"/threads/{tid}/messages", json={"text": "payments-api 502 again"}, headers=sam
    ).json()
    suggestions = [m for m in body["messages"] if m["kind"] == "duplicate_suggestion"]
    suggested = [c["thread_id"] for m in suggestions for c in m["data"]["candidates"]]
    assert len(suggested) == len(set(suggested))


def test_only_reporter_or_admin_confirms_a_duplicate() -> None:
    client = make_client(seed_threads=True)
    sam, lee = login(client, "sam"), login(client, "lee")
    tid = client.post("/threads", json={"text": REPORT}, headers=sam).json()["id"]
    client.post(f"/threads/{tid}/messages", json={"text": "same here"}, headers=lee)
    r = client.post(
        f"/threads/{tid}/duplicate/confirm", json={"canonical_thread_id": "seed-01"}, headers=lee
    )
    assert r.status_code == 403


def test_late_joiner_summary_cites_stored_messages() -> None:
    client = make_client(seed_threads=True)
    maya = login(client, "maya")
    summary = client.get("/threads/seed-02/summary", headers=maya).json()
    assert summary["citations"]
    ids = {m["id"] for m in client.get("/threads/seed-02", headers=maya).json()["messages"]}
    assert {c["message_id"] for c in summary["citations"]} <= ids
