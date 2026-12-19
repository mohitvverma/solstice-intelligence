import asyncio
import json
import math
import re
from typing import Collection, Sequence

import aiosqlite
from loguru import logger

from app.core.llm import get_embeddings_model
from app.core.settings import config_settings
from app.core.vector_db.models import IndexDocument, IndexReport, SearchHit
from app.core.vector_db.sqlite_utils.utils import (
    normalize_by_max,
    text_hash,
)


class SqliteHybridIndex:
    def __init__(self, conn: aiosqlite.Connection, lock: asyncio.Lock):
        self._conn = conn
        self._lock = lock

    async def initialize(self) -> None:
        await self._conn.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(doc_id UNINDEXED, title, body)"
        )
        await self._conn.execute(
            "CREATE TABLE IF NOT EXISTS search_vectors ("
            "doc_id TEXT PRIMARY KEY, model_id TEXT NOT NULL, text_hash TEXT NOT NULL, embedding TEXT NOT NULL)"
        )
        await self._conn.commit()

    async def ingest_documents(
        self,
        documents: Sequence[IndexDocument],
    ) -> IndexReport:
        model_id = config_settings.EMBEDDING_MODEL_NAME
        cursor = await self._conn.execute(
            "SELECT doc_id, model_id, text_hash FROM search_vectors"
        )
        existing = {
            doc_id: (stored_model, stored_hash)
            for doc_id, stored_model, stored_hash in await cursor.fetchall()
        }
        stale = [
            document
            for document in documents
            if existing.get(document.doc_id)
            != (model_id, text_hash(document.embedding_text))
        ]
        vectors = (
            await get_embeddings_model().aembed_documents(
                [d.embedding_text for d in stale]
            )
            if stale
            else []
        )

        async with self._lock:
            try:
                for document in documents:
                    await self._conn.execute(
                        "DELETE FROM search_fts WHERE doc_id = ?", (document.doc_id,)
                    )
                    await self._conn.execute(
                        "INSERT INTO search_fts (doc_id, title, body) VALUES (?, ?, ?)",
                        (document.doc_id, document.title, document.text),
                    )
                for document, vector in zip(stale, vectors):
                    await self._conn.execute(
                        "INSERT INTO search_vectors (doc_id, model_id, text_hash, embedding) VALUES (?, ?, ?, ?) "
                        "ON CONFLICT(doc_id) DO UPDATE SET model_id = excluded.model_id, "
                        "text_hash = excluded.text_hash, embedding = excluded.embedding",
                        (
                            document.doc_id,
                            model_id,
                            text_hash(document.embedding_text),
                            json.dumps(vector),
                        ),
                    )
                await self._conn.commit()
            except Exception:
                await self._conn.rollback()
                raise

        report = IndexReport(
            lexical_indexed=len(documents),
            vector_indexed=len(stale),
            vector_unchanged=len(documents) - len(stale),
            vector_model=model_id,
        )
        logger.info(f"Search index updated | {report.model_dump()}")
        return report

    @staticmethod
    def combine_hits(
        vector_hits: Sequence[SearchHit],
        lexical_hits: Sequence[SearchHit],
        alpha: float,
        top_k: int,
    ) -> list[SearchHit]:
        vector_scores = normalize_by_max({hit.doc_id: hit.score for hit in vector_hits})
        lexical_scores = normalize_by_max(
            {hit.doc_id: hit.score for hit in lexical_hits}
        )
        raw_vector = {hit.doc_id: hit.score for hit in vector_hits}
        raw_lexical = {hit.doc_id: hit.score for hit in lexical_hits}
        merged = [
            SearchHit(
                doc_id=doc_id,
                score=alpha * vector_scores.get(doc_id, 0.0)
                + (1 - alpha) * lexical_scores.get(doc_id, 0.0),
                vector_score=raw_vector.get(doc_id),
                lexical_score=raw_lexical.get(doc_id),
            )
            for doc_id in dict.fromkeys([*vector_scores, *lexical_scores])
        ]
        merged.sort(key=lambda hit: (-hit.score, hit.doc_id))
        return merged[:top_k]

    async def hybrid_search(
        self,
        query: str,
        query_embedding: Sequence[float],
        candidate_ids: Collection[str],
        alpha: float,
        top_k: int,
    ) -> list[SearchHit]:
        tokens = list(
            dict.fromkeys(token.lower() for token in re.findall(r"[A-Za-z0-9]+", query))
        )[:64]
        lexical_hits: list[SearchHit] = []
        if tokens:
            cursor = await self._conn.execute(
                "SELECT doc_id, -bm25(search_fts) AS score FROM search_fts "
                "WHERE search_fts MATCH ? ORDER BY score DESC",
                (" OR ".join(f'"{token}"' for token in tokens),),
            )
            lexical_hits = [
                SearchHit(doc_id=doc_id, score=score, lexical_score=score)
                for doc_id, score in await cursor.fetchall()
                if doc_id in candidate_ids
            ]
        cursor = await self._conn.execute(
            "SELECT doc_id, embedding FROM search_vectors"
        )
        vector_hits = []
        for doc_id, stored in await cursor.fetchall():
            if doc_id not in candidate_ids:
                continue
            vector = json.loads(stored)
            if len(vector) != len(query_embedding):
                raise ValueError(
                    f"Embedding dimensions differ: {len(vector)} vs {len(query_embedding)}"
                )
            norm = math.sqrt(sum(a * a for a in vector)) * math.sqrt(
                sum(b * b for b in query_embedding)
            )
            similarity = (
                sum(a * b for a, b in zip(vector, query_embedding)) / norm
                if norm
                else 0.0
            )
            vector_hits.append(
                SearchHit(doc_id=doc_id, score=similarity, vector_score=similarity)
            )
        return self.combine_hits(vector_hits, lexical_hits, alpha, top_k)
