"""Run the golden dataset through the real application and score it.

Each case is replayed through ThreadService (the same path the API uses) in an
in-memory app seeded with the invented past threads, so duplicate detection has its
candidates. Each case's own thread is removed from the retrieval index afterwards, so
cases never match each other.

Metrics (fractions unless named *_ms or *_usd):
  field_precision / field_recall / field_f1  extracted facts vs expected (fuzzy)
  missing_field_accuracy                     per required field: missing or not, correct
  issue_type_accuracy
  duplicate_precision / duplicate_recall     top seed candidate above `possible`, test split
  conflict_precision / conflict_recall       conflicting fields per case
  ticket_field_accuracy                      expected values present in the drafted ticket
  latency_p50_ms / latency_p95_ms            per case, whole pipeline
  cost_per_case_usd                          LLM spend (0 for the heuristic extractor)
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from human_api.config import Settings
from human_api.evals.scoring import f1, percentile, ratio, text_contains, values_match
from human_api.extraction.extractor import ExtractionContext, ExtractionOutcome, Extractor
from human_api.retrieval.duplicates import Thresholds

BACKEND = Path(__file__).resolve().parents[3]
DATASET = BACKEND / "evals" / "data" / "golden_v1.json"
FLOORS = BACKEND / "evals" / "floors.json"
RESULTS = BACKEND / "evals" / "results"


class MeteredExtractor:
    """Wraps an extractor to total LLM cost per case."""

    def __init__(self, inner: Extractor) -> None:
        self.inner = inner
        self.cost = 0.0

    @property
    def name(self) -> str:
        return getattr(self.inner, "name", type(self.inner).__name__)

    def extract(self, context: ExtractionContext) -> ExtractionOutcome:
        outcome = self.inner.extract(context)
        self.cost += outcome.cost_usd or 0.0
        return outcome


@dataclass
class CaseResult:
    case_id: str
    category: str
    split: str
    issue_type_ok: bool
    expected_fields: dict[str, str]
    got_fields: dict[str, str]
    field_hits: int
    missing_expected: list[str]
    missing_got: list[str]
    missing_correct: int
    missing_total: int
    duplicate_expected: str | None
    duplicate_top: str | None
    duplicate_score: float
    conflicts_expected: list[str]
    conflicts_got: list[str]
    clarification_rounds: int
    drafted: bool
    ticket_hits: int
    latency_ms: float
    cost_usd: float
    notes: list[str] = field(default_factory=list)


def split_of(case: dict[str, Any], index_in_category: int) -> str:
    """Stratified, deterministic: alternate cases within each category."""
    return "tuning" if index_in_category % 2 == 0 else "test"


def load_dataset(path: Path = DATASET) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def git_commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=BACKEND,
            capture_output=True,
            text=True,
            timeout=5,
        )
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def run_cases(dataset: dict[str, Any], extractor: Extractor) -> list[CaseResult]:
    from human_api.main import create_app

    metered = MeteredExtractor(extractor)
    settings = Settings(
        database_url="sqlite://",
        seed_demo_threads=True,
        orchestrator="langgraph",
        checkpoint_path=":memory:",
    )
    app = create_app(settings, extractor=metered)
    threads = app.state.threads
    session_factory = app.state.session_factory
    index = threads.duplicates.index
    # Raw candidate scores: thresholds are applied (and tuned) afterwards.
    raw = threads.duplicates.detector.__class__(index, Thresholds(strong=1.0, possible=0.0))

    per_category: dict[str, int] = defaultdict(int)
    results = []
    for case in dataset["cases"]:
        split = split_of(case, per_category[case["category"]])
        per_category[case["category"]] += 1
        metered.cost = 0.0
        started = time.perf_counter()
        messages = case["messages"]
        reporter = messages[0]["author"]
        detail = threads.create_thread(reporter, messages[0]["text"])
        tid = detail["id"]
        for m in messages[1:]:
            threads.post_message(tid, m["author"], m["text"])
        thread = threads.load(tid)

        from human_api.db import repository as repo
        from human_api.services.duplicates import thread_document

        with session_factory() as session:
            doc = thread_document(thread, repo.list_messages(session, tid))
        found = raw.find(doc, limit=1)
        found = [c for c in found if c.thread_id.startswith("seed-")]
        top = found[0] if found else None

        facts = thread.facts()
        got = {name: v.value for name, v in facts.items()}
        expected = case["expected_fields"]
        hits = sum(values_match(f, v, got.get(f)) for f, v in expected.items())

        readiness = thread.readiness()
        required = [f.name for f in readiness.fields if f.required]
        missing_got = list(readiness.missing_required)
        missing_exp = case["expected_missing"]
        missing_correct = sum((f in missing_got) == (f in missing_exp) for f in required)

        conflicts_got = sorted({c.field for c in thread.ledger.conflicts() if c.field})
        conflicts_exp = sorted({c["field"] for c in case["conflicts"]})

        drafted, ticket_hits = False, 0
        if thread.status.value == "awaiting_confirmation" and not conflicts_got:
            threads.post_message(tid, reporter, "confirm")
            thread = threads.load(tid)
        draft = thread.current_draft
        if draft is not None:
            drafted = True
            text = f"{draft.summary}\n{draft.description}"
            ticket_hits = sum(text_contains(f, v, text) for f, v in expected.items())
        latency = (time.perf_counter() - started) * 1000

        results.append(
            CaseResult(
                case_id=case["id"],
                category=case["category"],
                split=split,
                issue_type_ok=thread.issue_type.value == case["issue_type"],
                expected_fields=expected,
                got_fields=got,
                field_hits=hits,
                missing_expected=missing_exp,
                missing_got=missing_got,
                missing_correct=missing_correct,
                missing_total=len(required),
                duplicate_expected=case.get("duplicate_of"),
                duplicate_top=top.thread_id if top else None,
                duplicate_score=round(top.score, 4) if top else 0.0,
                conflicts_expected=conflicts_exp,
                conflicts_got=conflicts_got,
                clarification_rounds=thread.clarification_rounds,
                drafted=drafted,
                ticket_hits=ticket_hits,
                latency_ms=round(latency, 2),
                cost_usd=metered.cost,
            )
        )
        index.remove(tid)  # cases must not match each other
    if threads.approvals is not None:
        threads.approvals.close()
    app.state.engine.dispose()
    return results


# ----- scoring ---------------------------------------------------------------------


def duplicate_counts(results: list[CaseResult], possible: float) -> tuple[int, int, int]:
    tp = fp = fn = 0
    for r in results:
        predicted = r.duplicate_top if r.duplicate_score >= possible else None
        if predicted is not None and predicted == r.duplicate_expected:
            tp += 1
        else:
            if predicted is not None:
                fp += 1
            if r.duplicate_expected is not None:
                fn += 1
    return tp, fp, fn


def tune_possible(results: list[CaseResult]) -> float:
    """Pick the `possible` threshold with the best F1 on the tuning split (ties: higher)."""
    tuning = [r for r in results if r.split == "tuning"]
    best, best_f1 = 0.40, -1.0
    for step in range(20, 81):
        t = step / 100
        tp, fp, fn = duplicate_counts(tuning, t)
        score = f1(ratio(tp, tp + fp, 0.0), ratio(tp, tp + fn, 0.0))
        if score >= best_f1:
            best, best_f1 = t, score
    return best


def score(results: list[CaseResult], possible: float) -> dict[str, float]:
    predicted = sum(len(r.got_fields) for r in results)
    expected = sum(len(r.expected_fields) for r in results)
    hits = sum(r.field_hits for r in results)
    precision, recall = ratio(hits, predicted), ratio(hits, expected)

    test = [r for r in results if r.split == "test"]
    tp, fp, fn = duplicate_counts(test, possible)

    c_tp = sum(len(set(r.conflicts_got) & set(r.conflicts_expected)) for r in results)
    c_got = sum(len(r.conflicts_got) for r in results)
    c_exp = sum(len(r.conflicts_expected) for r in results)

    drafted = [r for r in results if r.drafted]
    latencies = [r.latency_ms for r in results]
    return {
        "field_precision": round(precision, 4),
        "field_recall": round(recall, 4),
        "field_f1": round(f1(precision, recall), 4),
        "missing_field_accuracy": round(
            ratio(sum(r.missing_correct for r in results), sum(r.missing_total for r in results)),
            4,
        ),
        "issue_type_accuracy": round(ratio(sum(r.issue_type_ok for r in results), len(results)), 4),
        "duplicate_precision": round(ratio(tp, tp + fp), 4),
        "duplicate_recall": round(ratio(tp, tp + fn), 4),
        "conflict_precision": round(ratio(c_tp, c_got), 4),
        "conflict_recall": round(ratio(c_tp, c_exp), 4),
        "ticket_field_accuracy": round(
            ratio(
                sum(r.ticket_hits for r in drafted),
                sum(len(r.expected_fields) for r in drafted),
            ),
            4,
        ),
        "latency_p50_ms": round(percentile(latencies, 0.5), 2),
        "latency_p95_ms": round(percentile(latencies, 0.95), 2),
        "cost_per_case_usd": round(ratio(sum(r.cost_usd for r in results), len(results), 0.0), 6),
    }


def check_floors(metrics: dict[str, float], floors: dict[str, float]) -> list[str]:
    failures = []
    for name, floor in floors.items():
        value = metrics.get(name)
        if value is None:
            failures.append(f"{name}: missing")
        elif name.endswith(("_ms", "_usd")):
            if value > floor:
                failures.append(f"{name}: {value} > ceiling {floor}")
        elif value < floor:
            failures.append(f"{name}: {value} < floor {floor}")
    return failures


def evaluate(
    extractor: Extractor, extractor_name: str, settings: Settings | None = None
) -> dict[str, Any]:
    dataset = load_dataset()
    results = run_cases(dataset, extractor)
    configured = (settings or Settings()).duplicate_possible
    tuned = tune_possible(results)
    metrics = score(results, configured)
    floors = json.loads(FLOORS.read_text(encoding="utf-8")) if FLOORS.exists() else {}
    failures = check_floors(metrics, floors)
    by_category: dict[str, dict[str, float]] = {}
    for cat in sorted({r.category for r in results}):
        subset = [r for r in results if r.category == cat]
        m = score(subset, configured)
        by_category[cat] = {"cases": len(subset), "field_f1": m["field_f1"]}
    tp, fp, fn = duplicate_counts([r for r in results if r.split == "test"], tuned)
    return {
        "id": "E-" + hashlib.sha1(str(time.time_ns()).encode()).hexdigest()[:8],
        "created_at": datetime.now(UTC).isoformat(),
        "dataset_version": dataset["version"],
        "extractor": extractor_name,
        "git_commit": git_commit(),
        "passed": not failures,
        "metrics": metrics,
        "floors": floors,
        "details": {
            "cases": len(results),
            "failures": failures,
            "duplicate_threshold": {
                "configured_possible": configured,
                "tuned_possible": tuned,
                "test_precision_at_tuned": round(ratio(tp, tp + fp), 4),
                "test_recall_at_tuned": round(ratio(tp, tp + fn), 4),
                "note": "tuned on the tuning split, reported on the held-out test split",
            },
            "mean_clarification_rounds": round(
                ratio(sum(r.clarification_rounds for r in results), len(results), 0.0), 3
            ),
            "drafted_cases": sum(r.drafted for r in results),
            "by_category": by_category,
        },
        "cases": [r.__dict__ for r in results],
    }


def save_to_db(report: dict[str, Any], database_url: str) -> None:
    from human_api.db.session import create_schema, make_engine, make_session_factory
    from human_api.evals.store import store_report

    engine = make_engine(database_url)
    create_schema(engine)
    with make_session_factory(engine).begin() as session:
        store_report(session, report)
    engine.dispose()
