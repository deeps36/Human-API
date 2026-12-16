"""Duplicate detection: semantic, keyword and structured field signals combined.

score = 0.5 * semantic + 0.2 * keyword + 0.3 * fields   (fields: same service,
same environment, when both threads state them). Without comparable fields, the
weights renormalize over semantic and keyword. Different issue types are penalized.

Above `strong` the suggestion is firm; between `possible` and `strong` it is offered;
below it the report is treated as new. The reporter always confirms before redirect.
Thresholds are tuned on the golden set (evals/tune_duplicates.py).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from human_api.retrieval.index import IndexedThread, ThreadIndex
from human_api.retrieval.text import identity_tokens, tokens

CANDIDATE_STATUSES = {
    "clarifying",
    "awaiting_confirmation",
    "needs_info",
    "ready",
    "drafted",
    "approved",
    "published",
    "resolved",
}
SERVICE_FIELDS = ("service", "service_or_feature")
WEIGHTS = {"semantic": 0.5, "keyword": 0.2, "fields": 0.3}
TYPE_MISMATCH_PENALTY = 0.7


@dataclass(frozen=True)
class Thresholds:
    strong: float = 0.55
    possible: float = 0.45


@dataclass(frozen=True)
class DuplicateCandidate:
    thread_id: str
    title: str
    status: str
    score: float
    strength: str  # "strong" | "possible"
    semantic: float
    keyword: float
    fields: float | None

    def as_dict(self) -> dict[str, object]:
        return {
            "thread_id": self.thread_id,
            "title": self.title,
            "status": self.status,
            "score": round(self.score, 3),
            "strength": self.strength,
            "signals": {
                "semantic": round(self.semantic, 3),
                "keyword": round(self.keyword, 3),
                "fields": None if self.fields is None else round(self.fields, 3),
            },
        }


def _service(facts: Mapping[str, str]) -> str | None:
    for name in SERVICE_FIELDS:
        if facts.get(name):
            return facts[name]
    return None


def field_overlap(a: Mapping[str, str], b: Mapping[str, str]) -> float | None:
    """Mean agreement over fields both threads state; None if none are comparable."""
    checks: list[float] = []
    sa, sb = _service(a), _service(b)
    if sa and sb:
        ta, tb = identity_tokens(sa), identity_tokens(sb)
        if ta and tb:
            checks.append(len(ta & tb) / min(len(ta), len(tb)))
    if a.get("environment") and b.get("environment"):
        checks.append(1.0 if a["environment"] == b["environment"] else 0.0)
    return sum(checks) / len(checks) if checks else None


def keyword_overlap(query: str, doc_text: str) -> float:
    q = set(tokens(query))
    if not q:
        return 0.0
    return len(q & set(tokens(doc_text))) / len(q)


def combine(semantic: float, keyword: float, fields: float | None, same_type: bool | None) -> float:
    if fields is None:
        total = WEIGHTS["semantic"] + WEIGHTS["keyword"]
        score = (WEIGHTS["semantic"] * semantic + WEIGHTS["keyword"] * keyword) / total
    else:
        score = (
            WEIGHTS["semantic"] * semantic
            + WEIGHTS["keyword"] * keyword
            + WEIGHTS["fields"] * fields
        )
    if same_type is False:
        score *= TYPE_MISMATCH_PENALTY
    return score


class DuplicateDetector:
    def __init__(
        self, index: ThreadIndex, thresholds: Thresholds | None = None, top_k: int = 5
    ) -> None:
        self.index = index
        self.thresholds = thresholds or Thresholds()
        self.top_k = top_k

    def find(
        self,
        query: IndexedThread,
        *,
        exclude: set[str] | None = None,
        limit: int = 2,
    ) -> list[DuplicateCandidate]:
        hits = self.index.search(
            query.text,
            k=self.top_k,
            exclude={query.thread_id, *(exclude or set())},
            statuses=CANDIDATE_STATUSES,
        )
        candidates = []
        for hit in hits:
            doc = hit.doc
            fields = field_overlap(query.facts, doc.facts)
            keyword = keyword_overlap(query.text, doc.text)
            same_type = None
            if query.issue_type and doc.issue_type:
                same_type = query.issue_type == doc.issue_type
            score = combine(hit.semantic, keyword, fields, same_type)
            if score < self.thresholds.possible:
                continue
            strength = "strong" if score >= self.thresholds.strong else "possible"
            candidates.append(
                DuplicateCandidate(
                    doc.thread_id,
                    doc.title,
                    doc.status,
                    score,
                    strength,
                    hit.semantic,
                    keyword,
                    fields,
                )
            )
        candidates.sort(key=lambda c: c.score, reverse=True)
        return candidates[:limit]
