"""PostgreSQL implementation of the thread index: pgvector cosine distance plus
full-text search (tsvector), fused by reciprocal rank, same interface as HybridIndex.

Selected with HUMAN_API_RETRIEVAL_BACKEND=pgvector on a PostgreSQL database that has
the `vector` extension (the docker-compose image does).
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence

from sqlalchemy import Engine, text

from human_api.retrieval.embed import Embedder
from human_api.retrieval.index import IndexedThread, SearchHit
from human_api.retrieval.text import tokens

_SAFE = re.compile(r"^[a-z0-9]+$")


def _vector_literal(vector: Sequence[float]) -> str:
    return "[" + ",".join(f"{v:.6f}" for v in vector) + "]"


class PgVectorIndex:
    RRF_K = 60

    def __init__(self, engine: Engine, embedder: Embedder) -> None:
        self.engine = engine
        self.embedder = embedder
        self.create()

    def create(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            conn.execute(
                text(
                    f"""
                    CREATE TABLE IF NOT EXISTS thread_embeddings (
                        thread_id   TEXT PRIMARY KEY,
                        title       TEXT NOT NULL,
                        status      TEXT NOT NULL,
                        issue_type  TEXT NOT NULL,
                        body        TEXT NOT NULL,
                        facts       JSONB NOT NULL DEFAULT '{{}}',
                        model       TEXT NOT NULL,
                        embedding   vector({self.embedder.dim}) NOT NULL,
                        tsv         tsvector GENERATED ALWAYS AS
                                    (to_tsvector('english', body)) STORED
                    )
                    """
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS thread_embeddings_tsv "
                    "ON thread_embeddings USING GIN (tsv)"
                )
            )

    def upsert(self, doc: IndexedThread) -> None:
        vector = self.embedder.embed([doc.text])[0]
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO thread_embeddings
                        (thread_id, title, status, issue_type, body, facts, model, embedding)
                    VALUES (:id, :title, :status, :type, :body, CAST(:facts AS JSONB), :model,
                            CAST(:embedding AS vector))
                    ON CONFLICT (thread_id) DO UPDATE SET
                        title = EXCLUDED.title, status = EXCLUDED.status,
                        issue_type = EXCLUDED.issue_type, body = EXCLUDED.body,
                        facts = EXCLUDED.facts, model = EXCLUDED.model,
                        embedding = EXCLUDED.embedding
                    """
                ),
                {
                    "id": doc.thread_id,
                    "title": doc.title,
                    "status": doc.status,
                    "type": doc.issue_type,
                    "body": doc.text,
                    "facts": json.dumps(dict(doc.facts)),
                    "model": self.embedder.name,
                    "embedding": _vector_literal(vector),
                },
            )

    def remove(self, thread_id: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text("DELETE FROM thread_embeddings WHERE thread_id = :id"), {"id": thread_id}
            )

    def __len__(self) -> int:
        with self.engine.connect() as conn:
            return conn.execute(text("SELECT count(*) FROM thread_embeddings")).scalar_one()

    def search(
        self,
        query: str,
        *,
        k: int = 5,
        exclude: set[str] | None = None,
        statuses: set[str] | None = None,
    ) -> list[SearchHit]:
        terms = [t for t in dict.fromkeys(tokens(query)) if _SAFE.match(t)]
        if not terms:
            return []
        tsquery = " | ".join(terms)
        vector = _vector_literal(self.embedder.embed([query])[0])
        filters = "thread_id <> ALL(:exclude)"
        params: dict[str, object] = {
            "q": vector,
            "tsq": tsquery,
            "exclude": list(exclude or []),
            "k": k,
        }
        if statuses is not None:
            filters += " AND status = ANY(:statuses)"
            params["statuses"] = list(statuses)
        sql = f"""
            WITH sem AS (
                SELECT thread_id, 1 - (embedding <=> CAST(:q AS vector)) AS semantic,
                       row_number() OVER (ORDER BY embedding <=> CAST(:q AS vector)) AS r
                FROM thread_embeddings WHERE {filters}
                ORDER BY embedding <=> CAST(:q AS vector) LIMIT 50
            ),
            kw AS (
                SELECT thread_id, ts_rank(tsv, to_tsquery('english', :tsq)) AS score,
                       row_number() OVER (
                           ORDER BY ts_rank(tsv, to_tsquery('english', :tsq)) DESC) AS r
                FROM thread_embeddings
                WHERE {filters} AND tsv @@ to_tsquery('english', :tsq)
                LIMIT 50
            )
            SELECT t.thread_id, t.title, t.status, t.issue_type, t.body, t.facts,
                   sem.semantic, COALESCE(kw.score, 0) AS bm25,
                   1.0 / ({self.RRF_K} + sem.r)
                   + COALESCE(1.0 / ({self.RRF_K} + kw.r), 0) AS rank_score
            FROM sem JOIN thread_embeddings t USING (thread_id)
            LEFT JOIN kw USING (thread_id)
            ORDER BY rank_score DESC LIMIT :k
        """
        with self.engine.connect() as conn:
            rows = conn.execute(text(sql), params).mappings().all()
        return [
            SearchHit(
                doc=IndexedThread(
                    r["thread_id"],
                    r["title"],
                    r["status"],
                    r["issue_type"],
                    r["body"],
                    dict(r["facts"]),
                ),
                semantic=max(0.0, float(r["semantic"])),
                bm25=float(r["bm25"]),
                rank_score=float(r["rank_score"]),
            )
            for r in rows
        ]
