import json
from types import SimpleNamespace

import pytest

from human_api.core.readiness import ReadinessRules
from human_api.core.types import IssueType
from human_api.extraction.extractor import (
    ExtractionContext,
    FallbackExtractor,
    HeuristicExtractor,
    LLMExtractor,
    classify,
    estimate_cost,
)
from human_api.extraction.providers import ClaudeProvider, ProviderError, ScriptedProvider
from human_api.extraction.questions import build_clarification
from human_api.extraction.schema import json_schema
from human_api.extraction.validate import validate_output

MESSAGE = "Payments-api is failing in prod since 9am, all card checkouts fail."


def payload(issue_type: str = "production_incident", **fields: tuple[str, str]) -> str:
    return json.dumps(
        {
            "issue_type": issue_type,
            "fields": [
                {"name": name, "value": value, "evidence": evidence}
                for name, (value, evidence) in fields.items()
            ],
        }
    )


GOOD = payload(
    service=("payments-api", "Payments-api"),
    environment=("production", "in prod"),
    since_when=("since 9am", "since 9am"),
)


def ctx(rules: ReadinessRules, message: str = MESSAGE, issue_type=None) -> ExtractionContext:
    return ExtractionContext(message=message, rules=rules, issue_type=issue_type)


# ----- validation -------------------------------------------------------------


def test_valid_output_is_accepted(rules) -> None:
    report = validate_output(GOOD, message=MESSAGE, rules=rules, thread_issue_type=None)
    assert report.ok
    assert report.issue_type is IssueType.PRODUCTION_INCIDENT
    assert [f.name for f in report.accepted] == ["service", "environment", "since_when"]


def test_non_json_is_a_schema_error(rules) -> None:
    report = validate_output("not json", message=MESSAGE, rules=rules, thread_issue_type=None)
    assert report.errors and not report.accepted


def test_extra_keys_are_a_schema_error(rules) -> None:
    raw = json.dumps({"issue_type": "bug_report", "fields": [], "confidence": 0.9})
    assert validate_output(raw, message=MESSAGE, rules=rules, thread_issue_type=None).errors


def test_evidence_must_be_a_verbatim_quote(rules) -> None:
    raw = payload(environment=("staging", "in staging"))
    report = validate_output(raw, message=MESSAGE, rules=rules, thread_issue_type=None)
    assert report.accepted == []
    assert report.rejected[0][1] == "evidence is not a verbatim quote from the message"


def test_evidence_match_ignores_case_and_whitespace(rules) -> None:
    raw = payload(environment=("production", "IN   PROD"))
    assert validate_output(raw, message=MESSAGE, rules=rules, thread_issue_type=None).ok


def test_fields_must_belong_to_the_thread_issue_type(rules) -> None:
    raw = payload(steps_to_reproduce=("open checkout", "Payments-api"))
    report = validate_output(
        raw, message=MESSAGE, rules=rules, thread_issue_type=IssueType.FEATURE_REQUEST
    )
    assert "not a field for feature_request" in report.rejected[0][1]


def test_duplicate_fields_keep_the_first(rules) -> None:
    raw = json.dumps(
        {
            "issue_type": "production_incident",
            "fields": [
                {"name": "service", "value": "payments-api", "evidence": "Payments-api"},
                {"name": "service", "value": "checkout", "evidence": "card checkouts"},
            ],
        }
    )
    report = validate_output(raw, message=MESSAGE, rules=rules, thread_issue_type=None)
    assert [f.value for f in report.accepted] == ["payments-api"]
    assert report.rejected[0][1] == "duplicate field"


def test_schema_is_strict(rules) -> None:
    schema = json_schema(rules)
    assert schema["additionalProperties"] is False
    assert schema["properties"]["fields"]["items"]["additionalProperties"] is False
    assert "unknown" in schema["properties"]["issue_type"]["enum"]


# ----- LLM extractor with retries ------------------------------------------------


def test_llm_extractor_accepts_valid_first_answer(rules) -> None:
    provider = ScriptedProvider([GOOD])
    outcome = LLMExtractor(provider).extract(ctx(rules))
    assert outcome.attempts == 1
    assert outcome.as_dict() == {
        "service": "payments-api",
        "environment": "production",
        "since_when": "since 9am",
    }
    assert "<message>" in provider.calls[0]["prompt"]


def test_invalid_output_is_rejected_and_retried_with_feedback(rules) -> None:
    provider = ScriptedProvider(["{broken", GOOD])
    outcome = LLMExtractor(provider).extract(ctx(rules))
    assert outcome.attempts == 2
    assert len(outcome.fields) == 3
    assert "previous answer was rejected" in provider.calls[1]["prompt"]
    assert outcome.input_tokens == 200


def test_unverifiable_field_triggers_a_retry(rules) -> None:
    bad = payload(environment=("staging", "on staging"))
    provider = ScriptedProvider([bad, GOOD])
    outcome = LLMExtractor(provider).extract(ctx(rules))
    assert outcome.attempts == 2
    assert "evidence is not a verbatim quote" in provider.calls[1]["prompt"]


def test_retries_are_bounded_and_keep_only_verified_fields(rules) -> None:
    partly_bad = payload(
        service=("payments-api", "Payments-api"), environment=("staging", "on staging")
    )
    provider = ScriptedProvider([partly_bad] * 5)
    outcome = LLMExtractor(provider, max_attempts=3).extract(ctx(rules))
    assert outcome.attempts == 3
    assert len(provider.calls) == 3
    assert outcome.as_dict() == {"service": "payments-api"}
    assert outcome.rejected[0][0].name == "environment"


def test_provider_failure_falls_back_to_heuristic(rules) -> None:
    provider = ScriptedProvider([ProviderError("Claude declined the request")])
    extractor = FallbackExtractor(LLMExtractor(provider), HeuristicExtractor())
    outcome = extractor.extract(ctx(rules))
    assert outcome.extractor == "heuristic"
    assert outcome.fallback_reason == "Claude declined the request"
    assert outcome.as_dict()["environment"] == "prod"


def test_cost_estimate() -> None:
    assert estimate_cost("claude-opus-5-5", 1_000_000, 100_000) == pytest.approx(6.0)
    assert estimate_cost("heuristic", 10, 10) == 0


# ----- Claude provider (fake client, no network) ----------------------------------


class FakeClaudeClient:
    def __init__(self, response) -> None:
        self.kwargs = None
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))
        self._response = response

    def _create(self, **kwargs):
        self.kwargs = kwargs
        return self._response


def claude_response(text: str | None, stop_reason: str = "end_turn"):
    content = [SimpleNamespace(type="thinking", thinking="")]
    if text is not None:
        content.append(SimpleNamespace(type="text", text=text))
    return SimpleNamespace(
        content=content,
        stop_reason=stop_reason,
        stop_details=SimpleNamespace(category="cyber") if stop_reason == "refusal" else None,
        usage=SimpleNamespace(input_tokens=321, output_tokens=45),
        model="claude-opus-5-5",
    )


def test_claude_provider_sends_structured_output_request(rules) -> None:
    client = FakeClaudeClient(claude_response(GOOD))
    provider = ClaudeProvider(client=client)
    outcome = LLMExtractor(provider).extract(ctx(rules))

    sent = client.kwargs
    assert sent["model"] == "claude-opus-5-5"
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert sent["output_config"]["format"]["schema"] == json_schema(rules)
    assert sent["fallbacks"] == "default"
    assert "temperature" not in sent and "thinking" not in sent
    assert outcome.input_tokens == 321 and len(outcome.fields) == 3


def test_claude_refusal_raises_provider_error() -> None:
    provider = ClaudeProvider(client=FakeClaudeClient(claude_response(None, "refusal")))
    with pytest.raises(ProviderError, match="declined"):
        provider.complete_json(system="s", prompt="p", schema={})


def test_claude_truncation_raises_provider_error() -> None:
    provider = ClaudeProvider(client=FakeClaudeClient(claude_response("{", "max_tokens")))
    with pytest.raises(ProviderError, match="max_tokens"):
        provider.complete_json(system="s", prompt="p", schema={})


# ----- heuristic baseline ---------------------------------------------------------


def test_heuristic_extracts_the_payment_example(rules) -> None:
    outcome = HeuristicExtractor().extract(ctx(rules))
    fields = outcome.as_dict()
    assert outcome.issue_type is IssueType.PRODUCTION_INCIDENT
    assert fields["service"].lower() == "payments-api"
    assert fields["environment"] == "prod"
    assert fields["since_when"] == "since 9am"
    assert "card checkouts fail" in fields["user_impact"]


def test_heuristic_owner_and_bug_fields(rules) -> None:
    message = (
        "Bug in search-api on staging. Steps: open search, type 'shoes', press enter. "
        "Expected results to load but it shows a blank page. Assign to priya."
    )
    outcome = HeuristicExtractor().extract(ctx(rules, message))
    fields = outcome.as_dict()
    assert outcome.issue_type is IssueType.BUG_REPORT
    assert fields["service_or_feature"] == "search-api"
    assert fields["environment"] == "staging"
    assert fields["steps_to_reproduce"].startswith("open search")
    assert fields["actual"] == "shows a blank page"


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("checkout is down for everyone", IssueType.PRODUCTION_INCIDENT),
        ("could we add dark mode to the dashboard?", IssueType.FEATURE_REQUEST),
        ("the export button crashes when the list is empty", IssueType.BUG_REPORT),
        ("hello team", None),
    ],
)
def test_classify(message: str, expected) -> None:
    assert classify(message) is expected


# ----- clarifying questions --------------------------------------------------------


def test_clarification_groups_missing_fields_in_one_message(rules) -> None:
    body = build_clarification(
        ["environment", "owner"],
        rules,
        IssueType.PRODUCTION_INCIDENT,
        round_number=1,
        max_rounds=3,
        invalid={"environment": "invalid: 'mars' is not one of production, staging"},
    )
    assert body.splitlines()[0].endswith("(round 1 of 3):")
    assert "1. Which environment is it happening in (production, staging, uat" in body
    assert "(the current answer is 'mars' is not one of" in body
    assert "2. Who should own this" in body
