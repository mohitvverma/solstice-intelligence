import asyncio
import csv
import io
import ipaddress
import json
import os
from pathlib import Path
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, HTTPException, Request
from loguru import logger
from pydantic import ValidationError

from app.core.db.models import ReferenceKind
from app.core.ingestion.models import IngestionRequestDto, IngestionResponseDto
from app.core.models import (
    CtdTaxonomy,
    Guideline,
    Product,
    Registration,
    SourceDocument,
)
from app.core.settings import config_settings
from app.core.vector_db.models import IndexDocument

router = APIRouter(prefix="/ingestion", tags=["ingestion"])


@router.get("/files", summary="List the files in the ingestion data directory")
async def list_ingestion_files() -> list[dict[str, str]]:
    data_dir = Path(config_settings.INGESTION_DATA_DIR).resolve()
    return [
        {
            "path": str(path),
            "relative_path": str(path.relative_to(data_dir)),
            "file_type": path.suffix.removeprefix("."),
        }
        for path in sorted(data_dir.rglob("*"))
        if path.is_file() and path.suffix in (".json", ".csv", ".txt")
    ]


@router.post(
    "/ingest",
    response_model=IngestionResponseDto | list[IngestionResponseDto],
    summary="Load one reference file, or a list of them, into the store",
    responses={
        200: {
            "description": "One result per file. A file that could not be loaded has status FAILED and an error_detail; the others are still stored."
        },
        422: {
            "description": "The request itself is invalid: a missing or unknown field, an empty list, too many files, or the same file listed twice."
        },
    },
)
async def ingest_doc(
    request: IngestionRequestDto | list[IngestionRequestDto], http_request: Request
) -> IngestionResponseDto | list[IngestionResponseDto]:
    settings = config_settings
    store = http_request.app.state.reference_store
    requests = request if isinstance(request, list) else [request]
    if not requests:
        raise HTTPException(
            status_code=422, detail="At least one ingestion request is required"
        )
    if len(requests) > settings.INGESTION_MAX_FILES:
        raise HTTPException(
            status_code=422,
            detail=(
                f"At most {settings.INGESTION_MAX_FILES} files can be ingested in one call, "
                f"got {len(requests)}"
            ),
        )
    targets = [(item.namespace_name, item.pre_signed_url) for item in requests]
    repeated = sorted({url for kind, url in targets if targets.count((kind, url)) > 1})
    if repeated:
        raise HTTPException(
            status_code=422,
            detail=f"The same file is listed more than once: {', '.join(repeated)}",
        )

    logger.info(f"Ingestion request received | files={len(requests)}")
    record_models = {
        ReferenceKind.PRODUCTS: (Product, "product_id"),
        ReferenceKind.REGISTRATIONS: (Registration, "registration_id"),
        ReferenceKind.GUIDELINES: (Guideline, "guideline_id"),
        ReferenceKind.SOURCE_DOCUMENTS: (SourceDocument, "source_reference"),
    }
    allowed_hosts = {
        host.rstrip(".").lower() for host in settings.INGESTION_ALLOWED_HOSTS
    }
    data_dir = os.path.realpath(settings.INGESTION_DATA_DIR)
    results: list[IngestionResponseDto] = []

    for item in requests:
        kind = item.namespace_name
        location = urlparse(item.pre_signed_url)
        shown_location = (
            f"{location.scheme}://{location.hostname}{location.path}"
            if location.scheme in {"http", "https"}
            else item.pre_signed_url
        )
        response = IngestionResponseDto(
            request_id=item.request_id,
            file_path=shown_location,
            file_name=item.file_name
            or os.path.basename(location.path or item.pre_signed_url)
            or None,
            file_type=item.file_type,
            namespace_name=kind.value,
            chunk_count=0,
            status="FAILED",
        )
        try:
            parsed = urlparse(item.pre_signed_url)
            if parsed.scheme in {"http", "https"}:
                host = (parsed.hostname or "").rstrip(".").lower()
                if host not in allowed_hosts:
                    raise PermissionError(
                        "the URL host is not in INGESTION_ALLOWED_HOSTS; remote ingestion is refused"
                    )
                port = parsed.port or (443 if parsed.scheme == "https" else 80)
                for resolved in await asyncio.get_running_loop().getaddrinfo(
                    host, port
                ):
                    if not ipaddress.ip_address(resolved[4][0]).is_global:
                        raise PermissionError(
                            "the URL host resolves to a non-public address; remote ingestion is refused"
                        )
                async with httpx.AsyncClient(
                    follow_redirects=False, timeout=30
                ) as client:
                    remote = await client.get(item.pre_signed_url)
                remote.raise_for_status()
                text = remote.text
                derived_name = os.path.basename(parsed.path) or "document"
            else:
                real_path = os.path.realpath(item.pre_signed_url)
                if os.path.commonpath([real_path, data_dir]) != data_dir or (
                    not os.path.isfile(real_path)
                ):
                    raise FileNotFoundError(
                        "the file is not an existing file inside the ingestion data directory"
                    )
                text = await asyncio.to_thread(
                    Path(real_path).read_text, encoding="utf-8"
                )
                derived_name = os.path.basename(real_path)
            resolved_name = item.file_name or derived_name

            if item.file_type == "csv":
                loaded = list(csv.DictReader(io.StringIO(text, newline="")))
            elif item.file_type == "json":
                content = json.loads(text)
                loaded = content if isinstance(content, list) else [content]
            else:
                header, _, body = text.partition("\n")
                if "|" not in header:
                    raise ValueError(
                        "the first line of a txt file must be '<label> | <source_reference>'"
                    )
                loaded = [
                    {
                        "source_reference": header.rsplit("|", 1)[1].strip(),
                        "text": body.strip(),
                    }
                ]

            if kind is ReferenceKind.EVENTS:
                invalid = [
                    index
                    for index, record in enumerate(loaded)
                    if not isinstance(record, dict)
                    or not isinstance(record.get("event_id"), str)
                    or not record["event_id"].strip()
                ]
                if invalid:
                    raise ValueError(
                        f"records {invalid} must be objects with a non-empty string event_id"
                    )
                records = [(record["event_id"], record) for record in loaded]
            elif kind is ReferenceKind.TAXONOMY:
                if len(loaded) != 1:
                    raise ValueError("a taxonomy file must contain exactly one object")
                records = [
                    (
                        "ctd",
                        CtdTaxonomy.model_validate(loaded[0]).model_dump(mode="json"),
                    )
                ]
            else:
                model, id_field = record_models[kind]
                records = [
                    (getattr(entry, id_field), entry.model_dump(mode="json"))
                    for entry in (model.model_validate(record) for record in loaded)
                ]

            identifiers = [record_id for record_id, _ in records]
            if len(set(identifiers)) != len(identifiers):
                raise ValueError(f"{resolved_name} contains duplicate record IDs")
            if kind is ReferenceKind.REGISTRATIONS:
                unknown = sorted(
                    {record["product_id"] for _, record in records}
                    - {product.product_id for product in await store.products()}
                )
                if unknown:
                    raise ValueError(
                        f"registrations reference unknown product_id values: {', '.join(unknown)}; "
                        "ingest the products first"
                    )

            if kind is ReferenceKind.GUIDELINES:
                report = await store.search.ingest_documents(
                    [
                        IndexDocument(record_id, record["title"], record["text"])
                        for record_id, record in records
                    ]
                )
                logger.info(f"Search index updated for {resolved_name} | {report}")
            if kind is ReferenceKind.TAXONOMY:
                report = await store.search.ingest_documents(
                    [
                        IndexDocument(
                            f"CTD:{section['section']}",
                            f"{section['section']} {section['title']}",
                            f"Module {section['module']}. {section['title']}. Topics: {', '.join(section['topics'])}.",
                        )
                        for section in records[0][1]["sections"]
                    ]
                )
                logger.info(f"Search index updated for {resolved_name} | {report}")
            if kind is ReferenceKind.EVENTS:
                report = await store.search.ingest_documents(
                    [
                        IndexDocument(
                            record_id,
                            str(record.get("title") or record_id),
                            f"{record.get('summary') or ''} {record.get('full_text') or ''}".strip()
                            or record_id,
                        )
                        for record_id, record in records
                    ]
                )
                logger.info(f"Search index updated for {resolved_name} | {report}")
            if kind is ReferenceKind.PRODUCTS:
                report = await store.search.ingest_documents(
                    [
                        IndexDocument(
                            record_id,
                            f"{record['brand_name']} {record['strength']} {record['dosage_form']}",
                            f"Brand name: {record['brand_name']}. Active ingredient: {record['active_ingredient']}. "
                            f"Strength: {record['strength']}. Dosage form: {record['dosage_form']}. "
                            f"Therapeutic area: {record['therapeutic_area']}. Marketing authorisation holder: {record['mah']}.",
                        )
                        for record_id, record in records
                    ]
                )
                logger.info(f"Search index updated for {resolved_name} | {report}")
            await store.upsert_many({kind: records})
            results.append(
                response.model_copy(
                    update={
                        "file_name": resolved_name,
                        "chunk_count": len(records),
                        "status": "COMPLETED",
                    }
                )
            )
        except ValidationError as exc:
            problems = [
                f"{'.'.join(str(part) for part in error['loc']) or 'record'}: {error['msg']}"
                for error in exc.errors(include_input=False, include_url=False)
            ]
            detail = (
                f"the file does not match the {kind.value} schema ({exc.error_count()} problem(s)): "
                + "; ".join(problems[:6])
                + ("; …" if len(problems) > 6 else "")
            )
            logger.error(
                f"Ingestion rejected | request_id={item.request_id} file={shown_location}: {detail}"
            )
            results.append(response.model_copy(update={"error_detail": detail}))
        except (ValueError, PermissionError, FileNotFoundError) as exc:
            logger.error(
                f"Ingestion rejected | request_id={item.request_id} file={shown_location}: {exc}"
            )
            results.append(response.model_copy(update={"error_detail": str(exc)}))
        except Exception as exc:
            logger.error(
                f"Ingestion failed | request_id={item.request_id} file={shown_location}: {type(exc).__name__}"
            )
            results.append(
                response.model_copy(
                    update={"error_detail": "Ingestion failed; see the server log"}
                )
            )

    failed = [result for result in results if result.status == "FAILED"]
    logger.info(
        f"Ingestion finished | completed={len(results) - len(failed)} failed={len(failed)}"
    )
    return results if isinstance(request, list) else results[0]
