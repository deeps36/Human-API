"""Hybrid thread index: BM25 keyword ranking plus embedding similarity, fused by rank.

The in-memory index is rebuilt from the database at startup and kept current after
every change. `PgVectorIndex` (retrieval/pg.py) offers the same interface on PostgreSQL.
"""

from __future__ import annotations

import math
import threading
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from human_api.retrieval.embed import Embedder, cosine
from human_api.retrieval.text import tokens


@dataclass
class IndexedThread:
    thread_id: str
    title: str
    status: str
    issue_type: str
    text: str
    facts: Mapping[str, str] = field(default_factory=dict)
    vector: list[float] = field(default_factory=list)
    terms: Counter[str] = field(default_factory=Counter)


@dataclass(frozen=True)
class SearchHit:
    doc: IndexedThread
    semantic: float
    bm25: float
    rank_score: float


class ThreadIndex(Protocol):
    def upsert(self, doc: IndexedThread) -> None: ...

    def remove(self, thread_id: str) -> None: ...

    def search(
        self,
        query: str,
        *,
        k: int = 5,
        exclude: set[str] | None = None,
        statuses: set[str] | None = None,
    ) -> list[SearchHit]: ...


class HybridIndex:
    K1 = 1.5
    B = 0.75
    RRF_K = 60

    def __init__(self, embedder: Embedder) -> None:
        self.embedder = embedder
        self._docs: dict[str, IndexedThread] = {}
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self._docs)

    def get(self, thread_id: str) -> IndexedThread | None:
        return self._docs.get(thread_id)

    def upsert(self, doc: IndexedThread) -> None:
        doc.terms = Counter(tokens(doc.text))
        doc.vector = self.embedder.embed([doc.text])[0]
        with self._lock:
            self._docs[doc.thread_id] = doc

    def remove(self, thread_id: str) -> None:
        with self._lock:
            self._docs.pop(thread_id, None)

    def _bm25(self, query_terms: list[str], docs: list[IndexedThread]) -> dict[str, float]:
        n = len(docs)
        avg_len = sum(sum(d.terms.values()) for d in docs) / n if n else 0
        df = Counter(t for d in docs for t in set(d.terms))
        scores: dict[str, float] = {}
        for d in docs:
            length = sum(d.terms.values())
            score = 0.0
            for term in set(query_terms):
                tf = d.terms.get(term, 0)
                if not tf:
                    continue
                idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
                norm = tf + self.K1 * (1 - self.B + self.B * length / (avg_len or 1))
                score += idf * tf * (self.K1 + 1) / norm
            scores[d.thread_id] = score
        return scores

    def search(
        self,
        query: str,
        *,
        k: int = 5,
        exclude: set[str] | None = None,
        statuses: set[str] | None = None,
    ) -> list[SearchHit]:
        exclude = exclude or set()
        with self._lock:
            docs = [
                d
                for d in self._docs.values()
                if d.thread_id not in exclude and (statuses is None or d.status in statuses)
            ]
        if not docs or not query.strip():
            return []
        qvec = self.embedder.embed([query])[0]
        semantic = {d.thread_id: cosine(qvec, d.vector) for d in docs}
        bm25 = self._bm25(tokens(query), docs)

        def ranks(scores: dict[str, float]) -> dict[str, int]:
            ordered = sorted(scores, key=lambda t: scores[t], reverse=True)
            return {t: i + 1 for i, t in enumerate(ordered)}

        sem_rank, kw_rank = ranks(semantic), ranks(bm25)
        hits = [
            SearchHit(
                doc=d,
                semantic=semantic[d.thread_id],
                bm25=bm25[d.thread_id],
                rank_score=1 / (self.RRF_K + sem_rank[d.thread_id])
                + (1 / (self.RRF_K + kw_rank[d.thread_id]) if bm25[d.thread_id] > 0 else 0),
            )
            for d in docs
        ]
        hits.sort(key=lambda h: h.rank_score, reverse=True)
        return hits[:k]
