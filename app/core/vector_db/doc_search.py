from typing import Collection

from app.core.llm import get_embeddings_model
from app.core.vector_db.models import SearchHit
from app.core.vector_db.sqlite_utils.client import SqliteHybridIndex


async def get_related_docs_with_score(
    index: SqliteHybridIndex,
    query: str,
    candidate_ids: Collection[str],
    top_k: int,
    alpha: float,
) -> list[SearchHit]:
    query_embedding = await get_embeddings_model().aembed_query(query)
    return await index.hybrid_search(
        query, query_embedding, candidate_ids, alpha, top_k
    )
