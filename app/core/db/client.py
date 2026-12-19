import asyncio
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, AsyncIterator, Mapping, Sequence

import aiosqlite
from fastapi import HTTPException
from loguru import logger
from pydantic import BaseModel, ValidationError

from app.core.db.models import (
    ReferenceKind,
    UpsertCounts,
)
from app.core.models import (
    CtdTaxonomy,
    Guideline,
    Product,
    Registration,
    SourceDocument,
)
from app.core.vector_db.sqlite_utils.client import SqliteHybridIndex


class ReferenceDataStore:
    def __init__(self, conn: aiosqlite.Connection):
        self._conn = conn
        self._lock = asyncio.Lock()
        self.search = SqliteHybridIndex(conn, self._lock)

    async def initialize(self) -> None:
        await self._conn.execute(
            "CREATE TABLE IF NOT EXISTS reference_records ("
            "kind TEXT NOT NULL, record_id TEXT NOT NULL, payload TEXT NOT NULL, "
            "updated_at TEXT NOT NULL, PRIMARY KEY (kind, record_id))"
        )
        await self._conn.commit()
        await self.search.initialize()

    async def upsert_many(
        self, batches: Mapping[ReferenceKind, Sequence[tuple[str, dict[str, Any]]]]
    ) -> dict[ReferenceKind, UpsertCounts]:
        results: dict[ReferenceKind, UpsertCounts] = {}
        now = datetime.now(UTC).isoformat()
        async with self._lock:
            try:
                for kind, records in batches.items():
                    created = updated = 0
                    for record_id, payload in records:
                        cursor = await self._conn.execute(
                            "SELECT 1 FROM reference_records WHERE kind = ? AND record_id = ?",
                            (kind.value, record_id),
                        )
                        exists = await cursor.fetchone() is not None
                        await self._conn.execute(
                            "INSERT INTO reference_records (kind, record_id, payload, updated_at) "
                            "VALUES (?, ?, ?, ?) ON CONFLICT(kind, record_id) DO UPDATE SET "
                            "payload = excluded.payload, updated_at = excluded.updated_at",
                            (
                                kind.value,
                                record_id,
                                json.dumps(payload, sort_keys=True),
                                now,
                            ),
                        )
                        updated += exists
                        created += not exists
                    results[kind] = UpsertCounts(created=created, updated=updated)
                await self._conn.commit()
            except Exception:
                await self._conn.rollback()
                raise
        logger.info(
            "Reference data upsert | "
            + " ".join(
                f"{kind.value}=+{c.created}/~{c.updated}" for kind, c in results.items()
            )
        )
        return results

    async def missing_kinds(self) -> list[ReferenceKind]:
        cursor = await self._conn.execute("SELECT DISTINCT kind FROM reference_records")
        present = {kind for (kind,) in await cursor.fetchall()}
        return [
            kind
            for kind in (
                ReferenceKind.PRODUCTS,
                ReferenceKind.REGISTRATIONS,
                ReferenceKind.GUIDELINES,
                ReferenceKind.TAXONOMY,
            )
            if kind.value not in present
        ]

    async def _records[RecordT: BaseModel](
        self, kind: ReferenceKind, model: type[RecordT]
    ) -> tuple[RecordT, ...]:
        cursor = await self._conn.execute(
            "SELECT record_id, payload FROM reference_records WHERE kind = ? ORDER BY record_id",
            (kind.value,),
        )
        records = []
        for record_id, payload in await cursor.fetchall():
            try:
                records.append(model.model_validate(json.loads(payload)))
            except ValidationError as exc:
                raise RuntimeError(
                    f"{kind.value}/{record_id}: {exc.error_count()} invalid field(s)\n{exc}"
                ) from exc
        return tuple(records)

    async def get_raw_event(self, event_id: str) -> dict[str, Any]:
        cursor = await self._conn.execute(
            "SELECT payload FROM reference_records WHERE kind = ? AND record_id = ?",
            (ReferenceKind.EVENTS.value, event_id),
        )
        row = await cursor.fetchone()
        if row is None:
            raise HTTPException(
                status_code=404, detail=f"Regulatory event not found: {event_id}"
            )
        return json.loads(row[0])

    async def raw_events(self) -> dict[str, dict[str, Any]]:
        cursor = await self._conn.execute(
            "SELECT record_id, payload FROM reference_records WHERE kind = ?",
            (ReferenceKind.EVENTS.value,),
        )
        return {
            record_id: json.loads(payload)
            for record_id, payload in await cursor.fetchall()
        }

    async def products(self) -> tuple[Product, ...]:
        return await self._records(ReferenceKind.PRODUCTS, Product)

    async def registrations(self) -> tuple[Registration, ...]:
        return await self._records(ReferenceKind.REGISTRATIONS, Registration)

    async def guidelines(self) -> tuple[Guideline, ...]:
        return await self._records(ReferenceKind.GUIDELINES, Guideline)

    async def taxonomy(self) -> CtdTaxonomy:
        taxonomies = await self._records(ReferenceKind.TAXONOMY, CtdTaxonomy)
        if not taxonomies:
            raise RuntimeError("CTD taxonomy has not been loaded")
        return taxonomies[0]

    async def source_documents(self) -> dict[str, SourceDocument]:
        documents = await self._records(ReferenceKind.SOURCE_DOCUMENTS, SourceDocument)
        return {document.source_reference: document for document in documents}


@asynccontextmanager
async def open_reference_store(db_path: Path) -> AsyncIterator[ReferenceDataStore]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(str(db_path)) as conn:
        store = ReferenceDataStore(conn)
        await store.initialize()
        logger.info(f"Reference data store initialized at {db_path}")
        yield store
