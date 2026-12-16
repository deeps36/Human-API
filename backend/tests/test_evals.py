"""Phase 7: scoring helpers, threshold tuning, the floor gate and the runs endpoint."""

from human_api.evals.runner import CaseResult, check_floors, duplicate_counts, tune_possible
from human_api.evals.scoring import percentile, text_contains, values_match
from tests.test_api import login, make_client


def test_fuzzy_matching_keeps_reporter_wording() -> None:
    assert values_match("environment", "production", "prod")
    assert values_match("service", "payments", "payments-api")
    assert values_match("user_impact", "nobody can place orders", "Nobody can place orders.")
    assert values_match("since_when", "since 10am", "10am")
    assert not values_match("environment", "production", "staging")
    assert not values_match("service", "checkout", None)
    assert text_contains("owner", "checkout team", "Owner: Checkout team\nPriority P1")


def test_percentile() -> None:
    assert percentile([], 0.5) == 0.0
    assert percentile([1, 2, 3, 4], 0.5) == 2.5
    assert percentile([10, 20], 1.0) == 20


def _case(split: str, expected: str | None, top: str | None, score: float) -> CaseResult:
    return CaseResult(
        case_id="c", category="duplicate", split=split, issue_type_ok=True,
        expected_fields={}, got_fields={}, field_hits=0, missing_expected=[], missing_got=[],
        missing_correct=0, missing_total=0, duplicate_expected=expected, duplicate_top=top,
        duplicate_score=score, conflicts_expected=[], conflicts_got=[],
        clarification_rounds=0, drafted=False, ticket_hits=0, latency_ms=1.0, cost_usd=0.0,
    )  # fmt: skip


def test_duplicate_counts_and_tuning_use_only_the_tuning_split() -> None:
    results = [
        _case("tuning", "seed-01", "seed-01", 0.62),
        _case("tuning", None, "seed-02", 0.48),  # a near-duplicate that is not one
        _case("tuning", "seed-03", "seed-03", 0.52),
        _case("test", None, "seed-09", 0.99),  # must not influence tuning
    ]
    assert duplicate_counts(results[:3], 0.40) == (2, 1, 0)
    assert duplicate_counts(results[:3], 0.50) == (2, 0, 0)
    tuned = tune_possible(results)
    assert 0.48 < tuned <= 0.52


def test_floor_gate() -> None:
    floors = {"field_f1": 0.5, "latency_p95_ms": 100, "cost_per_case_usd": 0.01}
    assert (
        check_floors({"field_f1": 0.6, "latency_p95_ms": 50, "cost_per_case_usd": 0}, floors) == []
    )
    failures = check_floors({"field_f1": 0.4, "latency_p95_ms": 150}, floors)
    assert len(failures) == 3


def test_runs_endpoint_shows_the_committed_run() -> None:
    with make_client() as client:
        runs = client.get("/evals/runs", headers=login(client, "maya")).json()
        assert runs, "evals/results/latest.json is imported on a fresh database"
        run = runs[0]
        assert {"id", "created_at", "dataset_version", "extractor", "passed", "metrics"} <= set(run)
        assert run["dataset_version"] == "v1"
        assert "field_f1" in run["metrics"]
