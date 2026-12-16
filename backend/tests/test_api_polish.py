"""API rough edges found in the frontend review: timestamps, lists, citations, messages."""

from datetime import datetime

from human_api.core.thread import Thread
from human_api.core.types import ThreadStatus
from human_api.services.duplicates import cited_summary
from tests.conftest import ARJUN, INCIDENT_REQUIRED, LEE, MAYA, fill
from tests.test_api import login, make_client
from tests.test_clarification import exhaust
from tests.test_duplicates import REPORT


def has_offset(value: str) -> bool:
    return datetime.fromisoformat(value).utcoffset() is not None


# ----- 1. timestamps ------------------------------------------------------------


def test_every_timestamp_carries_a_utc_offset() -> None:
    client = make_client()
    maya = login(client, "maya")
    tid = client.post("/threads", json={"text": "payments-api failing"}, headers=maya).json()["id"]
    body = client.get(f"/threads/{tid}", headers=maya).json()

    stamps = [m["created_at"] for m in body["messages"]]
    stamps += [a["at"] for a in body["audit"]]
    stamps += [f["created_at"] for f in body["facts"]]
    stamps += [body["created_at"], body["updated_at"]]
    stamps += [a["at"] for a in client.get("/audit", headers=maya).json()]
    assert stamps and all(s.endswith("+00:00") and has_offset(s) for s in stamps)


# ----- 2. thread list -----------------------------------------------------------


def test_thread_list_has_timestamps_and_is_most_recent_first() -> None:
    client = make_client()
    maya = login(client, "maya")
    first = client.post("/threads", json={"text": "payments-api failing"}, headers=maya).json()
    second = client.post("/threads", json={"text": "search is slow"}, headers=maya).json()
    listed = client.get("/threads", headers=maya).json()
    assert [t["id"] for t in listed] == [second["id"], first["id"]]
    assert all(has_offset(t["created_at"]) and has_offset(t["updated_at"]) for t in listed)

    client.post(f"/threads/{first['id']}/messages", json={"text": "in prod"}, headers=maya)
    listed = client.get("/threads", headers=maya).json()
    assert [t["id"] for t in listed] == [first["id"], second["id"]]
    assert listed[0]["updated_at"] > listed[0]["created_at"]


# ----- 3. resolved facts keep a citation ---------------------------------------


def _conflicted(thread: Thread) -> str:
    fill(thread, INCIDENT_REQUIRED)  # environment comes from m2
    return thread.propose_fact(
        "environment", "staging", by=LEE.id, source_message_id="m9"
    ).conflict.id


def test_resolving_with_the_proposed_value_cites_the_conflicting_message(thread: Thread) -> None:
    version = thread.resolve_conflict(_conflicted(thread), "staging", by=ARJUN.id)
    assert version.source_message_id == "m9"


def test_resolving_with_the_existing_value_cites_its_source(thread: Thread) -> None:
    version = thread.resolve_conflict(_conflicted(thread), "prod", by=ARJUN.id)
    assert version.source_message_id == "m2"


def test_a_corrected_value_cites_the_message_that_raised_the_conflict(thread: Thread) -> None:
    version = thread.resolve_conflict(_conflicted(thread), "uat", by=ARJUN.id)
    assert version.source_message_id == "m9"


def test_draft_citations_are_never_null_after_a_resolution(thread: Thread) -> None:
    thread.resolve_conflict(_conflicted(thread), "production", by=ARJUN.id)
    thread.confirm_summary(MAYA.id, thread.ledger.summary_snapshot())
    draft = thread.create_draft()
    assert draft.citations["environment"] == "m2"
    assert None not in draft.citations.values()


# ----- 4 and 5. draft anyway ----------------------------------------------------


def test_draft_anyway_posts_a_draft_message_naming_the_missing_fields() -> None:
    client = make_client()
    maya = login(client, "maya")
    tid = client.post("/threads", json={"text": "payments-api failing"}, headers=maya).json()["id"]
    body = None
    for _ in range(3):
        body = client.post(f"/threads/{tid}/messages", json={"text": "no idea"}, headers=maya)
        body = body.json()
    assert body["status"] == "needs_info"

    body = client.post(f"/threads/{tid}/draft-anyway", headers=maya).json()
    message = body["messages"][-1]
    assert message["kind"] == "draft"
    assert message["data"]["incomplete"] is True
    assert message["data"]["draft_id"] == body["drafts"][-1]["id"]
    assert "incomplete" in message["body"]
    missing = body["drafts"][-1]["missing_fields"]
    assert missing and message["data"]["missing"] == missing
    assert all(name.replace("_", " ") in message["body"] for name in missing)
    # The summary falls back to the thread title, not "(x missing)" placeholders.
    assert body["drafts"][-1]["summary"] == "payments-api failing"


def test_incomplete_summary_falls_back_to_title_then_generic_text(thread: Thread) -> None:
    exhaust(thread)  # only the service is known
    thread.enter_needs_info()
    thread.title = "Checkout broken for some cards"
    assert thread.draft_anyway(by=MAYA.id).summary == "Checkout broken for some cards"


def test_incomplete_summary_without_a_title(make_thread) -> None:
    thread = make_thread()
    exhaust(thread)
    thread.enter_needs_info()
    summary = thread.draft_anyway(by=MAYA.id).summary
    assert "missing)" not in summary
    assert summary == "payments-api"

    empty = make_thread()
    empty.record_clarification_asked(["service"])
    for _ in range(2):
        empty.note_reply(MAYA.id)
        empty.record_clarification_asked(["service"])
    empty.note_reply(MAYA.id)
    empty.enter_needs_info()
    assert empty.status is ThreadStatus.NEEDS_INFO
    assert empty.draft_anyway(by=MAYA.id).summary == "Production incident (details incomplete)"


# ----- 6 and 7. duplicates and conflicts ----------------------------------------


def test_duplicate_summary_text_has_no_citation_markers(thread: Thread) -> None:
    fill(thread, INCIDENT_REQUIRED)
    summary = cited_summary(thread, [])
    assert "[" not in summary["text"]

    client = make_client(seed_threads=True)
    sam = login(client, "sam")
    tid = client.post("/threads", json={"text": REPORT}, headers=sam).json()["id"]
    body = client.post(
        f"/threads/{tid}/duplicate/confirm", json={"canonical_thread_id": "seed-01"}, headers=sam
    ).json()
    message = body["messages"][-1]
    assert message["kind"] == "duplicate_summary"
    assert "[seed-" not in message["body"]
    assert message["data"]["citations"][0]["message_id"] == "seed-01-m1"


def test_dismissed_suggestions_are_marked() -> None:
    client = make_client(seed_threads=True)
    sam = login(client, "sam")
    tid = client.post("/threads", json={"text": REPORT}, headers=sam).json()["id"]
    body = client.post(f"/threads/{tid}/duplicate/dismiss", headers=sam).json()
    suggestions = [m for m in body["messages"] if m["kind"] == "duplicate_suggestion"]
    assert suggestions
    assert all(m["data"]["dismissed"] is True for m in suggestions)
    assert all(m["data"]["candidates"] for m in suggestions)


def test_conflict_view_names_who_set_the_existing_value() -> None:
    client = make_client()
    maya, arjun, lee = login(client, "maya"), login(client, "arjun"), login(client, "lee")
    tid = client.post("/threads", json={"text": "payments-api failing"}, headers=maya).json()["id"]
    client.post(f"/threads/{tid}/assign", json={"assignee_id": "arjun"}, headers=maya)
    client.post(f"/threads/{tid}/messages", json={"text": "in prod"}, headers=maya)
    client.post(f"/threads/{tid}/facts/environment/confirm", headers=arjun)
    body = client.post(f"/threads/{tid}/messages", json={"text": "on staging"}, headers=lee).json()
    conflict = body["conflicts"][0]
    # Arjun's confirmation appended a version, but Maya stated the value.
    assert conflict["existing_by"] == "maya"
    assert conflict["proposed_by"] == "lee"
