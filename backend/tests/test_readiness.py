import pytest
from pydantic import ValidationError

from human_api.core.readiness import FieldState, ReadinessRules, load_rules
from human_api.core.thread import Thread
from human_api.core.types import IssueType
from tests.conftest import INCIDENT_REQUIRED, LEE, MAYA, fill


def test_default_rules_cover_every_issue_type(rules: ReadinessRules) -> None:
    assert set(rules.issue_types) == set(IssueType)


@pytest.mark.parametrize("issue_type", list(IssueType))
def test_required_fields_alone_clear_the_threshold(
    rules: ReadinessRules, issue_type: IssueType
) -> None:
    fields = rules.issue_types[issue_type].fields.values()
    required = sum(f.weight for f in fields if f.required)
    assert required / sum(f.weight for f in fields) >= rules.threshold


def test_empty_thread_scores_zero_and_names_every_required_field(thread: Thread) -> None:
    report = thread.readiness()
    assert report.score == 0
    assert report.missing_required == list(INCIDENT_REQUIRED)
    assert not report.complete


def test_all_required_present_is_complete_but_not_ready_until_agreed(thread: Thread) -> None:
    fill(thread, INCIDENT_REQUIRED)
    report = thread.readiness()
    assert report.complete
    assert report.score == pytest.approx(0.9)
    assert report.meets_threshold
    assert report.unconfirmed_required == list(INCIDENT_REQUIRED)
    assert not report.ready_to_draft

    thread.confirm_summary(MAYA.id, thread.ledger.summary_snapshot())
    assert thread.readiness().ready_to_draft


def test_optional_fields_raise_the_score(thread: Thread) -> None:
    fill(thread, {**INCIDENT_REQUIRED, "error_message": "502 from gateway"})
    assert thread.readiness().score == pytest.approx(0.95)


def test_invalid_value_scores_zero_and_is_named_invalid_not_missing(thread: Thread) -> None:
    fill(thread, {**INCIDENT_REQUIRED, "environment": "the cloud"})
    report = thread.readiness()
    assert "environment" not in report.missing_required
    assert "environment" in report.invalid
    assert "not one of" in report.invalid["environment"]
    assert report.blocking_fields == ["environment"]
    assert not report.complete
    assert report.score == pytest.approx(0.7)


def test_min_length_rule(make_thread) -> None:
    thread = make_thread(IssueType.BUG_REPORT)
    thread.propose_fact("steps_to_reproduce", "click", by=LEE.id)
    report = thread.readiness()
    assert report.invalid["steps_to_reproduce"].startswith("invalid: too short")


def test_explanation_lists_every_field_with_its_contribution(thread: Thread) -> None:
    thread.propose_fact("service", "payments-api", by=MAYA.id)
    lines = thread.readiness().explain()
    assert lines[0].startswith("score 0.20")
    assert "service [required]: +2/2 present (proposed, not yet agreed)" in lines
    assert "owner [required]: +0/1.5 missing" in lines


def test_fields_outside_the_rules_are_ignored(thread: Thread) -> None:
    thread.propose_fact("favourite_colour", "blue", by=MAYA.id)
    assert thread.readiness().score == 0


def test_field_states(thread: Thread) -> None:
    fill(thread, {"service": "payments-api", "environment": "mars"})
    states = {f.name: f.state for f in thread.readiness().fields}
    assert states["service"] is FieldState.PRESENT
    assert states["environment"] is FieldState.INVALID
    assert states["owner"] is FieldState.MISSING


def test_rules_reject_non_positive_weights(tmp_path) -> None:
    bad = tmp_path / "rules.yaml"
    bad.write_text(
        "threshold: 0.8\nissue_types:\n"
        + "".join(f"  {t.value}:\n    fields:\n      a: {{weight: 0}}\n" for t in IssueType)
    )
    with pytest.raises(ValidationError):
        load_rules(bad)


def test_rules_must_cover_every_issue_type(tmp_path) -> None:
    partial = tmp_path / "rules.yaml"
    partial.write_text(
        "threshold: 0.8\nissue_types:\n  bug_report:\n    fields:\n      a: {weight: 1}\n"
    )
    with pytest.raises(ValidationError):
        load_rules(partial)


def test_changing_issue_type_rescores_against_new_rules(thread: Thread) -> None:
    fill(thread, INCIDENT_REQUIRED)
    assert thread.readiness().complete
    thread.set_issue_type(IssueType.BUG_REPORT, by=MAYA.id)
    report = thread.readiness()
    assert report.issue_type is IssueType.BUG_REPORT
    assert "steps_to_reproduce" in report.missing_required
