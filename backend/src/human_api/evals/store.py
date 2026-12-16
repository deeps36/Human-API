"""Eval runs in the database, for GET /evals/runs and the dashboard."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from human_api.db.models import EvalCaseRow, EvalRunRow
from human_api.evals.runner import RESULTS


def _iso(value: datetime) -> str:
    return (value if value.tzinfo else value.replace(tzinfo=UTC)).isoformat()


def run_view(row: EvalRunRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "created_at": _iso(row.created_at),
        "dataset_version": row.dataset_version,
        "extractor": row.extractor,
        "git_commit": row.git_commit,
        "passed": row.passed,
        "metrics": row.metrics,
        "floors": row.floors,
        "details": row.details,
    }


def store_report(session: Session, report: dict[str, Any]) -> None:
    session.add(
        EvalRunRow(
            id=report["id"],
            created_at=datetime.fromisoformat(report["created_at"]),
            dataset_version=report["dataset_version"],
            extractor=report["extractor"],
            git_commit=report["git_commit"],
            passed=report["passed"],
            metrics=report["metrics"],
            floors=report["floors"],
            details=report["details"],
        )
    )
    for c in report.get("cases", []):
        session.add(
            EvalCaseRow(
                run_id=report["id"],
                case_id=c["case_id"],
                category=c["category"],
                split=c["split"],
                result=c,
            )
        )


def list_runs(session_factory: sessionmaker[Session], limit: int = 20) -> list[dict[str, Any]]:
    with session_factory() as session:
        stmt = select(EvalRunRow).order_by(EvalRunRow.created_at.desc()).limit(limit)
        return [run_view(r) for r in session.scalars(stmt)]


def import_committed_results(session_factory: sessionmaker[Session]) -> bool:
    """On a fresh database, show the committed measured run on the dashboard."""
    path = RESULTS / "latest.json"
    if not path.exists():
        return False
    with session_factory.begin() as session:
        if session.scalar(select(func.count()).select_from(EvalRunRow)):
            return False
        store_report(session, json.loads(path.read_text(encoding="utf-8")))
    return True
