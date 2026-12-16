"""One test per agreement rule in SPEC.md, "Agreement rules"."""

import pytest

from human_api.core.errors import InvalidTransition, PermissionDenied
from human_api.core.facts import ConflictStatus, FactStatus, ProposalResult, VersionReason
from human_api.core.thread import Thread
from tests.conftest import ADA, ARJUN, LEE, MAYA, SAM


def test_first_mention_is_only_proposed(thread: Thread) -> None:
    outcome = thread.propose_fact("environment", "production", by=LEE.id, source_message_id="m1")
    assert outcome.result is ProposalResult.NEW
    assert outcome.version.status is FactStatus.PROPOSED
    assert not thread.ledger.current("environment").agreed


def test_reporter_first_mention_is_also_only_proposed(thread: Thread) -> None:
    thread.propose_fact("environment", "production", by=MAYA.id)
    assert not thread.ledger.current("environment").agreed


def test_reporter_confirms_in_one_batch_summary(thread: Thread) -> None:
    thread.propose_fact("service", "payments-api", by=LEE.id)
    thread.propose_fact("environment", "prod", by=SAM.id)
    snapshot = thread.ledger.summary_snapshot()
    assert set(snapshot) == {"service", "environment"}

    outcome = thread.confirm_summary(MAYA.id, snapshot)

    assert {v.field for v in outcome.confirmed} == {"service", "environment"}
    assert all(v.reason is VersionReason.CONFIRMED for v in outcome.confirmed)
    assert thread.ledger.current("service").agreed
    assert thread.ledger.current("environment").agreed


def test_reporter_cannot_confirm_fields_one_by_one(thread: Thread) -> None:
    thread.propose_fact("service", "payments-api", by=LEE.id)
    with pytest.raises(PermissionDenied):
        thread.confirm_field("service", by=MAYA.id)


def test_assignee_can_confirm_a_single_field(thread: Thread) -> None:
    thread.propose_fact("service", "payments-api", by=LEE.id)
    version = thread.confirm_field("service", by=ARJUN.id)
    assert version.agreed and version.reason is VersionReason.CONFIRMED


def test_admin_can_confirm_a_single_field(thread: Thread) -> None:
    thread.propose_fact("service", "payments-api", by=LEE.id)
    assert thread.confirm_field("service", by=ADA.id).agreed


def test_plain_participant_cannot_confirm(thread: Thread) -> None:
    thread.propose_fact("service", "payments-api", by=LEE.id)
    with pytest.raises(PermissionDenied):
        thread.confirm_field("service", by=SAM.id)
    with pytest.raises(PermissionDenied):
        thread.confirm_summary(SAM.id, thread.ledger.summary_snapshot())


def test_second_distinct_participant_with_same_normalized_value_agrees(thread: Thread) -> None:
    thread.propose_fact("environment", "Prod", by=LEE.id, source_message_id="m1")
    outcome = thread.propose_fact("environment", "production.", by=SAM.id, source_message_id="m2")

    assert outcome.result is ProposalResult.CORROBORATED
    current = thread.ledger.current("environment")
    assert current.agreed
    assert current.supporters == {LEE.id, SAM.id}
    assert current.source_message_id == "m1"  # cites where it was first stated


def test_same_person_repeating_is_not_corroboration(thread: Thread) -> None:
    thread.propose_fact("environment", "production", by=LEE.id)
    outcome = thread.propose_fact("environment", "PROD", by=LEE.id)

    assert outcome.result is ProposalResult.REPEATED
    assert not thread.ledger.current("environment").agreed
    assert len(thread.ledger.history("environment")) == 1


def test_reporter_correcting_own_proposal_is_an_edit_not_a_conflict(thread: Thread) -> None:
    thread.propose_fact("environment", "staging", by=MAYA.id, source_message_id="m1")
    outcome = thread.propose_fact("environment", "production", by=MAYA.id, source_message_id="m2")

    assert outcome.result is ProposalResult.EDITED
    assert not thread.ledger.has_open_conflicts
    history = thread.ledger.history("environment")
    assert [v.normalized for v in history] == ["staging", "production"]
    assert history[-1].version == 2 and history[-1].reason is VersionReason.EDITED
    assert not history[-1].agreed


def test_different_value_from_another_participant_before_agreement_conflicts(
    thread: Thread,
) -> None:
    thread.propose_fact("environment", "production", by=MAYA.id, source_message_id="m1")
    outcome = thread.propose_fact("environment", "staging", by=LEE.id, source_message_id="m2")

    assert outcome.result is ProposalResult.CONFLICT
    conflict = outcome.conflict
    assert (conflict.existing_value, conflict.existing_source) == ("production", "m1")
    assert (conflict.proposed_value, conflict.proposed_source) == ("staging", "m2")
    # The existing value is not overwritten.
    assert thread.ledger.current("environment").normalized == "production"


def test_different_value_after_agreement_conflicts_even_from_reporter(thread: Thread) -> None:
    thread.propose_fact("since_when", "since this morning", by=LEE.id)
    thread.propose_fact("since_when", "since this morning", by=SAM.id)
    assert thread.ledger.current("since_when").agreed

    outcome = thread.propose_fact("since_when", "since yesterday", by=MAYA.id)

    assert outcome.result is ProposalResult.CONFLICT
    assert thread.ledger.current("since_when").normalized == "since this morning"


def test_repeating_a_value_already_in_an_open_conflict_does_not_duplicate_it(
    thread: Thread,
) -> None:
    thread.propose_fact("environment", "production", by=MAYA.id)
    thread.propose_fact("environment", "staging", by=LEE.id)
    outcome = thread.propose_fact("environment", "stg", by=SAM.id)

    assert outcome.result is ProposalResult.CONFLICT_EXISTS
    assert len(thread.ledger.open_conflicts()) == 1


def test_conflicted_field_is_skipped_by_batch_confirmation(thread: Thread) -> None:
    thread.propose_fact("environment", "production", by=LEE.id)
    snapshot = {"environment": 1}
    thread.propose_fact("environment", "staging", by=SAM.id)

    outcome = thread.confirm_summary(MAYA.id, snapshot)

    assert outcome.confirmed == ()
    assert outcome.skipped == {"environment": "has an open conflict"}


def test_conflicted_field_cannot_be_confirmed_individually(thread: Thread) -> None:
    thread.propose_fact("environment", "production", by=LEE.id)
    thread.propose_fact("environment", "staging", by=SAM.id)
    with pytest.raises(InvalidTransition):
        thread.confirm_field("environment", by=ARJUN.id)


def test_stale_summary_does_not_confirm_a_changed_value(thread: Thread) -> None:
    thread.propose_fact("environment", "staging", by=LEE.id)
    snapshot = thread.ledger.summary_snapshot()
    thread.propose_fact("environment", "production", by=LEE.id)  # edit: version 2

    outcome = thread.confirm_summary(MAYA.id, snapshot)

    assert outcome.skipped == {"environment": "changed since the summary was shown"}
    assert not thread.ledger.current("environment").agreed


@pytest.mark.parametrize("resolver", [MAYA, ARJUN, ADA])
def test_reporter_assignee_or_admin_resolves_conflicts(thread: Thread, resolver) -> None:
    thread.propose_fact("environment", "production", by=MAYA.id, source_message_id="m1")
    conflict = thread.propose_fact("environment", "staging", by=LEE.id).conflict

    version = thread.resolve_conflict(conflict.id, "production", by=resolver.id)

    assert version.agreed and version.reason is VersionReason.RESOLVED
    assert conflict.status is ConflictStatus.RESOLVED
    assert conflict.resolved_by == resolver.id
    assert [v.normalized for v in thread.ledger.history("environment")] == [
        "production",
        "production",
    ]


def test_plain_participant_cannot_resolve_conflicts(thread: Thread) -> None:
    thread.propose_fact("environment", "production", by=MAYA.id)
    conflict = thread.propose_fact("environment", "staging", by=LEE.id).conflict
    with pytest.raises(PermissionDenied):
        thread.resolve_conflict(conflict.id, "staging", by=SAM.id)


def test_resolution_closes_every_open_conflict_on_the_field(thread: Thread) -> None:
    thread.propose_fact("environment", "production", by=MAYA.id)
    first = thread.propose_fact("environment", "staging", by=LEE.id).conflict
    second = thread.propose_fact("environment", "uat", by=SAM.id).conflict

    thread.resolve_conflict(first.id, "uat", by=ARJUN.id)

    assert not thread.ledger.has_open_conflicts
    assert second.resolution == "uat"


def test_resolving_twice_is_rejected(thread: Thread) -> None:
    thread.propose_fact("environment", "production", by=MAYA.id)
    conflict = thread.propose_fact("environment", "staging", by=LEE.id).conflict
    thread.resolve_conflict(conflict.id, "production", by=MAYA.id)
    with pytest.raises(InvalidTransition):
        thread.resolve_conflict(conflict.id, "staging", by=MAYA.id)


def test_empty_values_are_rejected(thread: Thread) -> None:
    with pytest.raises(ValueError):
        thread.propose_fact("service", "  ...  ", by=LEE.id)


def test_every_fact_change_is_audit_logged(thread: Thread) -> None:
    thread.propose_fact("environment", "production", by=MAYA.id, source_message_id="m1")
    thread.propose_fact("environment", "staging", by=LEE.id, source_message_id="m2")
    proposed = [e for e in thread.audit if e.action == "fact.proposed"]
    assert [e.details["result"] for e in proposed] == ["new", "conflict"]
    assert proposed[1].details["source_message"] == "m2"
