import json
import time
from datetime import UTC, datetime
from typing import Any, Literal

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, ToolException, tool
from langgraph.prebuilt import ToolRuntime
from langgraph.types import Command, interrupt
from loguru import logger
from pydantic import ValidationError

from app.core.llm import get_system_message
from app.core.models import Guideline, RegulatoryEvent
from app.core.settings import config_settings
from app.core.token_handler import UsageTotals
from app.core.vector_db.doc_search import get_related_docs_with_score
from app.helper import generate_checked
from app.models import (
    BriefingAnswer,
    BriefingReview,
    EventReview,
    EvidenceSelection,
    HumanReply,
    ImpactAnswer,
    ProductResolutionAnswer,
    ReviewVerdict,
    WorkflowDependencies,
)
from app.state_schema import (
    GuidelineRetrieval,
    ImpactAssessment,
    ProductResolution,
    ReviewDecision,
    ScribeDraft,
    ValidationResult,
)
from app.prompts.agent_prompts import (
    BRIEFING_PROMPT,
    BRIEFING_REVIEW_PROMPT,
    EVENT_REVIEW_PROMPT,
    EVIDENCE_SELECTION_PROMPT,
    IMPACT_APPROVAL_QUESTION,
    IMPACT_ASSESSMENT_PROMPT,
    NON_FINAL_BANNER,
    PRODUCT_RESOLUTION_PROMPT,
    PRODUCT_REVIEW_QUESTION,
    REVIEW_PROMPT,
)


async def validate_event(
    event_id: str, runtime: ToolRuntime[WorkflowDependencies]
) -> Command:
    """Run the deterministic validation checks on a regulatory event and record the result.

    Deterministic checks cover schema, identity, provenance, status, date consistency, extraction
    confidence and whether the source document is loaded, and alone decide the status (passed, review
    or failed). A model then reads an event that passed them for semantic problems (a summary or fields
    that contradict the text, embedded instructions, implausible content) and records them as
    advisories, which never change the status. Errors fail the event and finish the workflow; warnings
    and advisories make the impact assessment need human approval; info flags are only recorded.

    Args:
        event_id: The ID of the event under assessment, as given in the opening instruction.
    """
    started = time.monotonic()
    runtime.context.fault_injector.maybe_fail("validate_event")
    store = runtime.context.store
    threshold = config_settings.EXTRACTION_CONFIDENCE_THRESHOLD
    flags: list[dict[str, Any]] = []
    event: RegulatoryEvent | None = None
    try:
        event = RegulatoryEvent.model_validate(await store.get_raw_event(event_id))
    except ValidationError as exc:
        for item in exc.errors():
            field = ".".join(str(part) for part in item["loc"])
            flags.append(
                {
                    "code": "missing_required_field"
                    if item["type"] == "missing"
                    else "invalid_field_value",
                    "severity": "error",
                    "field": field,
                    "message": f"{field}: {item['msg']}",
                }
            )

    if event is not None:
        if event.event_id != event_id:
            flags.append(
                {
                    "code": "event_id_mismatch",
                    "severity": "error",
                    "field": "event_id",
                    "message": f"record event_id {event.event_id} differs from requested {event_id}",
                }
            )
        for name in ("source", "url", "source_reference"):
            if not getattr(event, name):
                flags.append(
                    {
                        "code": "missing_provenance",
                        "severity": "error",
                        "field": name,
                        "message": f"{name} is empty",
                    }
                )
        if event.status not in config_settings.KNOWN_EVENT_STATUSES:
            flags.append(
                {
                    "code": "unrecognized_status",
                    "severity": "warning",
                    "field": "status",
                    "message": (
                        f"status {event.status!r} is not one of {config_settings.KNOWN_EVENT_STATUSES}; "
                        f"it is treated as {'non-final' if event.status in config_settings.NON_FINAL_STATUSES else 'final'}"
                    ),
                }
            )
        if (
            event.effective_date is None
            and event.status in config_settings.NON_FINAL_STATUSES
        ):
            flags.append(
                {
                    "code": "effective_date_absent_for_draft",
                    "severity": "info",
                    "field": "effective_date",
                    "message": "Draft guidance has no effective date",
                }
            )
        elif event.effective_date is None:
            flags.append(
                {
                    "code": "effective_date_missing",
                    "severity": "warning",
                    "field": "effective_date",
                    "message": "Final event has no effective date",
                }
            )
        elif event.effective_date < event.publication_date:
            flags.append(
                {
                    "code": "effective_date_before_publication",
                    "severity": "error",
                    "field": "effective_date",
                    "message": (
                        f"effective_date {event.effective_date} is earlier than "
                        f"publication_date {event.publication_date}"
                    ),
                }
            )
        if not 0.0 <= event.extraction_confidence <= 1.0:
            flags.append(
                {
                    "code": "confidence_out_of_range",
                    "severity": "error",
                    "field": "extraction_confidence",
                    "message": "extraction_confidence must be between 0 and 1",
                }
            )
        elif event.extraction_confidence < threshold:
            flags.append(
                {
                    "code": "low_extraction_confidence",
                    "severity": "warning",
                    "field": "extraction_confidence",
                    "message": (
                        f"extraction_confidence {event.extraction_confidence} is below "
                        f"the threshold {threshold}"
                    ),
                }
            )
        if event.source_reference not in await store.source_documents():
            flags.append(
                {
                    "code": "source_document_not_found",
                    "severity": "info",
                    "field": "source_reference",
                    "message": f"No source document is loaded for {event.source_reference}",
                }
            )

    usage = UsageTotals()
    advisories: list[dict[str, Any]] = []
    if event is not None and not any(flag["severity"] == "error" for flag in flags):
        try:
            review, usage = await generate_checked(
                "REVIEW_MODEL_NAME",
                get_system_message(EVENT_REVIEW_PROMPT),
                {
                    "fields": event.model_dump(
                        mode="json",
                        exclude={
                            "summary",
                            "full_text",
                            "url",
                            "extraction_confidence",
                        },
                    ),
                    "summary": event.summary,
                    "full_text": event.full_text,
                },
                EventReview,
            )
        except ValueError as exc:
            raise ToolException(
                json.dumps(
                    {
                        "success": False,
                        "message": f"The semantic review of the event could not be completed: {exc}",
                        "data": None,
                        "metadata": {
                            "tool": "validate_event",
                            "thread_id": runtime.execution_info.thread_id,
                            "execution_time_ms": int(
                                (time.monotonic() - started) * 1000
                            ),
                            "workflow_finished": False,
                            "usage": None,
                        },
                    }
                )
            ) from exc
        advisories = [
            {
                "code": finding.code,
                "severity": "advisory",
                "field": finding.field,
                "message": finding.message,
                "detected_by": "model",
            }
            for finding in review.findings
        ]

    severities = {flag["severity"] for flag in flags}
    status = (
        "failed"
        if "error" in severities
        else "review"
        if "warning" in severities
        else "passed"
    )
    review_required = status == "review" or bool(advisories)
    validation: ValidationResult = {
        "status": status,
        "flags": flags,
        "advisories": advisories,
        "review_required": status != "failed" and review_required,
        "event": event.model_dump(mode="json")
        if event and status != "failed"
        else None,
    }
    logger.info(
        f"[{runtime.execution_info.thread_id}] validate_event | event={event_id} status={status} "
        f"flags={[flag['code'] for flag in flags]} advisories={[item['code'] for item in advisories]}"
    )
    return Command(
        update={
            "validation": validation,
            "messages": [
                ToolMessage(
                    content=json.dumps(
                        {
                            "success": status != "failed",
                            "message": "The event failed validation. The workflow is finished."
                            if status == "failed"
                            else (
                                f"The event passed the deterministic checks{' with warnings' if status == 'review' else ''}"
                                f"{'; the semantic review raised advisories ' + ', '.join(item['code'] for item in advisories) if advisories else ''}. "
                                + (
                                    "Its impact assessment will need human approval. When you call assess_impact, "
                                    "pass validation_status and the advisory codes exactly as recorded here."
                                    if review_required
                                    else "When you call assess_impact, pass validation_status passed and no advisory codes."
                                )
                            ),
                            "data": validation,
                            "metadata": {
                                "tool": "validate_event",
                                "thread_id": runtime.execution_info.thread_id,
                                "execution_time_ms": int(
                                    (time.monotonic() - started) * 1000
                                ),
                                "workflow_finished": status == "failed",
                                "usage": usage.model_dump(),
                            },
                        },
                        default=str,
                    ),
                    tool_call_id=runtime.tool_call_id,
                    name="validate_event",
                    status="success" if status != "failed" else "error",
                )
            ],
        }
    )


async def resolve_product(
    event_id: str,
    reviewer_product_id: str | None,
    runtime: ToolRuntime[WorkflowDependencies],
) -> Command:
    """Resolve which catalogue product the event is about and which of its registrations it can affect.

    Searches the product catalogue with the product details the event states, gets every registration
    of the candidates, and has a model judge each candidate and each registration's scope. The answer
    is checked against the catalogue: one consistent product for a match, a scope decision for every
    registration of every consistent product, and only active registrations under the event's issuing
    authority in scope. A match below the confidence threshold is recorded as ambiguous; an ambiguous
    result needs request_human_review. After a reviewer chooses a product, call this tool again with
    reviewer_product_id set to that product.

    Args:
        event_id: The ID of the event under assessment.
        reviewer_product_id: The product_id a human reviewer chose through request_human_review; null otherwise.
    """
    started = time.monotonic()
    runtime.context.fault_injector.maybe_fail("resolve_product")
    store = runtime.context.store
    event = RegulatoryEvent.model_validate(await store.get_raw_event(event_id))
    products = {product.product_id: product for product in await store.products()}
    registrations = await store.registrations()
    if reviewer_product_id is not None and reviewer_product_id not in products:
        raise ToolException(
            json.dumps(
                {
                    "success": False,
                    "message": f"{reviewer_product_id} is not a catalogue product",
                    "data": None,
                    "metadata": {
                        "tool": "resolve_product",
                        "thread_id": runtime.execution_info.thread_id,
                        "execution_time_ms": int((time.monotonic() - started) * 1000),
                        "usage": None,
                    },
                }
            )
        )
    hits = await get_related_docs_with_score(
        store.search,
        " ".join(
            [
                *event.products_mentioned,
                *event.active_ingredients,
                event.strength or "",
                event.dosage_form or "",
            ]
        ).strip()
        or event.title,
        set(products),
        config_settings.RETRIEVAL_CANDIDATES,
        config_settings.HYBRID_ALPHA,
    )
    candidate_ids = list(
        dict.fromkeys(
            [hit.doc_id for hit in hits]
            + ([reviewer_product_id] if reviewer_product_id else [])
        )
    )
    candidate_registrations = {
        item.registration_id: item
        for item in registrations
        if item.product_id in candidate_ids
    }
    try:
        answer, usage = await generate_checked(
            "CHAT_MODEL_NAME",
            get_system_message(PRODUCT_RESOLUTION_PROMPT),
            {
                "event": {
                    "event_id": event.event_id,
                    "title": event.title,
                    "issuing_authority": event.source,
                    "products_mentioned": event.products_mentioned,
                    "active_ingredients": event.active_ingredients,
                    "strength": event.strength,
                    "dosage_form": event.dosage_form,
                    "therapeutic_area": event.therapeutic_area,
                    "summary": event.summary,
                },
                "candidates": [
                    {
                        **products[product_id].model_dump(mode="json"),
                        "registrations": [
                            item.model_dump(mode="json")
                            for item in candidate_registrations.values()
                            if item.product_id == product_id
                        ],
                    }
                    for product_id in candidate_ids
                ],
                "reviewer_selected_product_id": reviewer_product_id,
            },
            ProductResolutionAnswer,
            lambda answer: [
                message
                for judged in [[item.product_id for item in answer.judgements]]
                for viable in [
                    {item.product_id for item in answer.judgements if item.consistent}
                ]
                for in_play in [
                    {reviewer_product_id} if reviewer_product_id else viable
                ]
                for scope in [
                    {item.registration_id: item for item in answer.registration_scope}
                ]
                for failed, message in (
                    (
                        not 0.0 <= answer.confidence <= 1.0,
                        "confidence must be between 0 and 1",
                    ),
                    (
                        bool(set(judged) - set(candidate_ids)),
                        f"judgements name products that are not candidates: {sorted(set(judged) - set(candidate_ids))}",
                    ),
                    (
                        len(set(judged)) != len(judged),
                        "the same product is judged more than once",
                    ),
                    (
                        reviewer_product_id is not None
                        and (
                            answer.status != "matched"
                            or answer.selected_product_id != reviewer_product_id
                        ),
                        f"the reviewer chose {reviewer_product_id}: status must be matched with that selected_product_id",
                    ),
                    (
                        reviewer_product_id is None
                        and answer.status == "matched"
                        and viable != {answer.selected_product_id},
                        "a matched resolution must select the single consistent product",
                    ),
                    (
                        reviewer_product_id is None
                        and any(
                            item.consistent
                            and item.product_id in products
                            and any(
                                stated is not None
                                and stated.casefold() != catalogued.casefold()
                                for stated, catalogued in (
                                    (
                                        event.strength,
                                        products[item.product_id].strength,
                                    ),
                                    (
                                        event.dosage_form,
                                        products[item.product_id].dosage_form,
                                    ),
                                )
                            )
                            for item in answer.judgements
                        ),
                        "a product whose catalogue strength or dosage form differs from the one "
                        "the event states cannot be consistent",
                    ),
                    (
                        reviewer_product_id is None
                        and bool(
                            {
                                product_id
                                for product_id in candidate_ids
                                if products[product_id].brand_name.casefold()
                                in {name.casefold() for name in event.products_mentioned}
                                and (
                                    not event.active_ingredients
                                    or products[product_id].active_ingredient.casefold()
                                    in {
                                        name.casefold()
                                        for name in event.active_ingredients
                                    }
                                )
                                and event.strength
                                in (None, products[product_id].strength)
                                and event.dosage_form
                                in (None, products[product_id].dosage_form)
                            }
                            - viable
                        ),
                        "every candidate whose catalogue brand, active ingredient, strength and "
                        "dosage form equal everything the event states must be judged consistent",
                    ),
                    (
                        answer.status != "matched"
                        and answer.selected_product_id is not None,
                        f"a {answer.status} resolution must not select a product",
                    ),
                    (
                        answer.status == "ambiguous" and not viable,
                        "an ambiguous resolution needs at least one consistent product",
                    ),
                    (
                        answer.status in ("no_match", "not_applicable")
                        and bool(viable),
                        f"a {answer.status} resolution cannot also have consistent products",
                    ),
                    (
                        bool(set(scope) - set(candidate_registrations)),
                        f"registration_scope names registrations that are not candidate registrations: "
                        f"{sorted(set(scope) - set(candidate_registrations))}",
                    ),
                    (
                        bool(
                            {
                                registration_id
                                for registration_id, item in candidate_registrations.items()
                                if item.product_id in in_play
                            }
                            ^ set(scope)
                        ),
                        "registration_scope must cover exactly the registrations of "
                        f"{sorted(in_play)}: "
                        f"{sorted(registration_id for registration_id, item in candidate_registrations.items() if item.product_id in in_play)}",
                    ),
                    (
                        any(
                            item.in_event_scope
                            and registration_id in candidate_registrations
                            and (
                                candidate_registrations[registration_id].authority
                                != event.source
                                or candidate_registrations[
                                    registration_id
                                ].registration_status
                                != "active"
                            )
                            for registration_id, item in scope.items()
                        ),
                        f"only active registrations regulated by {event.source} can be in scope",
                    ),
                )
                if failed
            ],
        )
    except ValueError as exc:
        raise ToolException(
            json.dumps(
                {
                    "success": False,
                    "message": f"The product resolution could not be completed: {exc}",
                    "data": None,
                    "metadata": {
                        "tool": "resolve_product",
                        "thread_id": runtime.execution_info.thread_id,
                        "execution_time_ms": int((time.monotonic() - started) * 1000),
                        "usage": None,
                    },
                }
            )
        ) from exc

    minimum = config_settings.PRODUCT_MATCH_MIN_CONFIDENCE
    low_confidence = (
        answer.status == "matched"
        and reviewer_product_id is None
        and answer.confidence < minimum
    )
    status = "ambiguous" if low_confidence else answer.status
    selected = answer.selected_product_id if status == "matched" else None
    in_play = (
        {reviewer_product_id}
        if reviewer_product_id
        else {item.product_id for item in answer.judgements if item.consistent}
    )
    scope = {item.registration_id: item for item in answer.registration_scope}
    resolution: ProductResolution = {
        "status": status,
        "selected_product_id": selected,
        "confidence": answer.confidence if status in ("matched", "ambiguous") else None,
        "confirmed_by_reviewer": reviewer_product_id is not None,
        "rationale": (
            f"{answer.rationale} Identification confidence {answer.confidence:.2f} is below the "
            f"{minimum:.2f} needed to accept the match without review."
            if low_confidence
            else answer.rationale
        ),
        "candidates": [
            {
                "product_id": item.product_id,
                "brand_name": products[item.product_id].brand_name,
                "strength": products[item.product_id].strength,
                "disposition": "selected"
                if item.product_id == selected
                else "viable"
                if item.consistent and reviewer_product_id is None
                else "rejected",
                "matched_attributes": item.matched_attributes,
                "mismatched_attributes": item.conflicting_attributes,
                "unstated_attributes": item.unstated_attributes,
                "rationale": item.rationale,
            }
            for item in answer.judgements
        ],
        "registrations": [
            {
                "registration_id": registration_id,
                "product_id": item.product_id,
                "market": item.market,
                "authority": item.authority,
                "registration_status": item.registration_status,
                "in_event_scope": scope[registration_id].in_event_scope,
                "scope_reason": scope[registration_id].reason,
            }
            for registration_id, item in candidate_registrations.items()
            if item.product_id in in_play
        ],
    }
    logger.info(
        f"[{runtime.execution_info.thread_id}] resolve_product | status={status} selected={selected} "
        f"reviewer_product_id={reviewer_product_id}"
    )
    return Command(
        update={
            "product_resolution": resolution,
            "messages": [
                ToolMessage(
                    content=json.dumps(
                        {
                            "success": True,
                            "message": "The product is ambiguous. Call request_human_review with the viable candidates."
                            if status == "ambiguous"
                            else "Product resolution recorded. Call assess_impact once the evidence is recorded as well.",
                            "data": {
                                "status": status,
                                "selected_product_id": selected,
                                "viable_candidate_ids": sorted(
                                    item["product_id"]
                                    for item in resolution["candidates"]
                                    if item["disposition"] == "viable"
                                ),
                                "registration_ids_in_scope": sorted(
                                    item["registration_id"]
                                    for item in resolution["registrations"]
                                    if item["in_event_scope"]
                                ),
                                "rationale": resolution["rationale"],
                            },
                            "metadata": {
                                "tool": "resolve_product",
                                "thread_id": runtime.execution_info.thread_id,
                                "execution_time_ms": int(
                                    (time.monotonic() - started) * 1000
                                ),
                                "workflow_finished": False,
                                "usage": usage.model_dump(),
                            },
                        }
                    ),
                    tool_call_id=runtime.tool_call_id,
                    name="resolve_product",
                )
            ],
        }
    )


async def retrieve_evidence(
    event_id: str, queries: list[str], runtime: ToolRuntime[WorkflowDependencies]
) -> Command:
    """Retrieve and record the evidence for the impact assessment and the briefing.

    Runs each query as a hybrid keyword and vector search over the guidelines that are eligible for
    the event (same authority or internal policy, final unless the event is a draft, effective by the
    event's publication date, not superseded), adds the original source document when one is loaded,
    and has a model choose the relevant passages. The excerpts are recorded verbatim from the corpus,
    the event record (EVT:) is always added, and the final evidence list is returned; cite only these
    evidence IDs from then on.

    Args:
        event_id: The ID of the event under assessment.
        queries: One to three search queries, each naming the regulatory domain, the CTD area and the kind of change.
    """
    started = time.monotonic()
    runtime.context.fault_injector.maybe_fail("retrieve_evidence")
    store = runtime.context.store
    if not 1 <= len(queries) <= 3 or not all(query.strip() for query in queries):
        raise ToolException(
            json.dumps(
                {
                    "success": False,
                    "message": "give one to three non-empty search queries",
                    "data": None,
                    "metadata": {
                        "tool": "retrieve_evidence",
                        "thread_id": runtime.execution_info.thread_id,
                        "execution_time_ms": int((time.monotonic() - started) * 1000),
                        "usage": None,
                    },
                }
            )
        )
    event = RegulatoryEvent.model_validate(await store.get_raw_event(event_id))
    excluded: list[dict[str, str]] = []
    eligible: list[Guideline] = []
    for guideline in await store.guidelines():
        if guideline.authority not in (
            event.source,
            config_settings.INTERNAL_AUTHORITY,
        ):
            excluded.append(
                {
                    "evidence_id": guideline.guideline_id,
                    "reason": f"authority {guideline.authority} differs from the event source {event.source}",
                }
            )
        elif (
            guideline.status in config_settings.NON_FINAL_STATUSES
            or guideline.status not in config_settings.KNOWN_EVENT_STATUSES
        ) and event.status not in config_settings.NON_FINAL_STATUSES:
            excluded.append(
                {
                    "evidence_id": guideline.guideline_id,
                    "reason": f"guideline status is {guideline.status}; only final guidelines apply to a final event",
                }
            )
        elif guideline.effective_date > event.publication_date:
            excluded.append(
                {
                    "evidence_id": guideline.guideline_id,
                    "reason": f"guideline effective {guideline.effective_date} is after the event publication date {event.publication_date}",
                }
            )
        else:
            eligible.append(guideline)
    superseded_by = {
        old_id: guideline.guideline_id
        for guideline in eligible
        for old_id in guideline.supersedes
    }
    excluded += [
        {
            "evidence_id": guideline.guideline_id,
            "reason": f"superseded by {superseded_by[guideline.guideline_id]}",
        }
        for guideline in eligible
        if guideline.guideline_id in superseded_by
    ]
    guidelines = {
        guideline.guideline_id: guideline
        for guideline in eligible
        if guideline.guideline_id not in superseded_by
    }
    scores: dict[str, float] = {}
    for query in queries:
        for hit in (
            await get_related_docs_with_score(
                store.search,
                query,
                set(guidelines),
                config_settings.RETRIEVAL_CANDIDATES,
                config_settings.HYBRID_ALPHA,
            )
            if guidelines
            else []
        ):
            scores[hit.doc_id] = max(scores.get(hit.doc_id, 0.0), hit.score)
    document = (await store.source_documents()).get(event.source_reference)
    candidates = {
        guideline_id: {
            "evidence_id": guideline_id,
            "source_type": "guideline",
            "title": guidelines[guideline_id].title,
            "authority": guidelines[guideline_id].authority,
            "domain": guidelines[guideline_id].domain,
            "status": guidelines[guideline_id].status,
            "source_reference": None,
            "text": guidelines[guideline_id].text,
            "retrieval_score": round(score, 4),
        }
        for guideline_id, score in sorted(scores.items(), key=lambda item: -item[1])
    }
    if document is not None:
        candidates[f"SRC:{document.source_reference}"] = {
            "evidence_id": f"SRC:{document.source_reference}",
            "source_type": "source_document",
            "title": f"Source document {document.source_reference}",
            "authority": event.source,
            "domain": None,
            "status": event.status,
            "source_reference": document.source_reference,
            "text": document.text,
            "retrieval_score": None,
        }
    usage = UsageTotals()
    selection = EvidenceSelection(selections=[])
    if candidates:
        try:
            selection, usage = await generate_checked(
                "CHAT_MODEL_NAME",
                get_system_message(EVIDENCE_SELECTION_PROMPT),
                {
                    "event": {
                        "event_id": event.event_id,
                        "title": event.title,
                        "issuing_authority": event.source,
                        "status": event.status,
                        "regulatory_domains": event.regulatory_domains,
                        "summary": event.summary,
                        "full_text": event.full_text,
                    },
                    "queries": queries,
                    "max_guideline_passages": config_settings.RETRIEVAL_MAX_PASSAGES,
                    "candidate_passages": list(candidates.values()),
                },
                EvidenceSelection,
                lambda answer: [
                    message
                    for chosen in [[item.evidence_id for item in answer.selections]]
                    for failed, message in (
                        (
                            bool(set(chosen) - set(candidates)),
                            f"these IDs are not candidate passages: {sorted(set(chosen) - set(candidates))}",
                        ),
                        (
                            len(set(chosen)) != len(chosen),
                            "the same passage is chosen more than once",
                        ),
                        (
                            sum(
                                evidence_id in guidelines for evidence_id in set(chosen)
                            )
                            > config_settings.RETRIEVAL_MAX_PASSAGES,
                            f"choose at most {config_settings.RETRIEVAL_MAX_PASSAGES} guideline passages",
                        ),
                    )
                    if failed
                ],
            )
        except ValueError as exc:
            raise ToolException(
                json.dumps(
                    {
                        "success": False,
                        "message": f"The evidence selection could not be completed: {exc}",
                        "data": None,
                        "metadata": {
                            "tool": "retrieve_evidence",
                            "thread_id": runtime.execution_info.thread_id,
                            "execution_time_ms": int(
                                (time.monotonic() - started) * 1000
                            ),
                            "usage": None,
                        },
                    }
                )
            ) from exc

    chosen = [choice.evidence_id for choice in selection.selections]
    items = [
        {
            "evidence_id": choice.evidence_id,
            "source_type": candidates[choice.evidence_id]["source_type"],
            "title": candidates[choice.evidence_id]["title"],
            "authority": candidates[choice.evidence_id]["authority"],
            "status": candidates[choice.evidence_id]["status"],
            "source_reference": candidates[choice.evidence_id]["source_reference"],
            "excerpt": candidates[choice.evidence_id]["text"],
            "relevance": choice.relevance,
            "retrieval_score": candidates[choice.evidence_id]["retrieval_score"],
        }
        for choice in selection.selections
    ] + [
        {
            "evidence_id": f"EVT:{event.event_id}",
            "source_type": "event_record",
            "title": f"Event record {event.event_id}",
            "authority": event.source,
            "status": event.status,
            "source_reference": None,
            "excerpt": event.evidence_text,
            "relevance": "The validated event record under assessment",
            "retrieval_score": None,
        }
    ]
    retrieval: GuidelineRetrieval = {
        "queries": queries,
        "eligible_ids": sorted(guidelines),
        "candidate_ids": list(candidates),
        "excluded": excluded
        + [
            {
                "evidence_id": guideline_id,
                "reason": "eligible and retrieved but not chosen as relevant"
                if guideline_id in candidates
                else "eligible but not returned by any query",
            }
            for guideline_id in sorted(guidelines)
            if guideline_id not in chosen
        ],
        "items": items,
    }
    logger.info(
        f"[{runtime.execution_info.thread_id}] retrieve_evidence | queries={queries} "
        f"candidates={list(candidates)} evidence={[item['evidence_id'] for item in items]}"
    )
    return Command(
        update={
            "guideline_retrieval": retrieval,
            "messages": [
                ToolMessage(
                    content=json.dumps(
                        {
                            "success": True,
                            "message": "Evidence recorded. Cite only these evidence IDs from now on. Call assess_impact once the product resolution is settled.",
                            "data": [
                                {
                                    "evidence_id": item["evidence_id"],
                                    "title": item["title"],
                                    "relevance": item["relevance"],
                                }
                                for item in items
                            ],
                            "metadata": {
                                "tool": "retrieve_evidence",
                                "thread_id": runtime.execution_info.thread_id,
                                "execution_time_ms": int(
                                    (time.monotonic() - started) * 1000
                                ),
                                "workflow_finished": False,
                                "usage": usage.model_dump(),
                            },
                        }
                    ),
                    tool_call_id=runtime.tool_call_id,
                    name="retrieve_evidence",
                )
            ],
        }
    )


async def assess_impact(
    event_id: str,
    validation_status: Literal["passed", "review"],
    validation_advisories: list[str],
    product_status: Literal["matched", "no_match", "not_applicable"],
    product_id: str | None,
    product_confirmed_by_reviewer: bool,
    registration_ids: list[str],
    evidence_ids: list[str],
    runtime: ToolRuntime[WorkflowDependencies],
) -> Command:
    """Assess and record the regulatory impact of the event on the product's dossiers.

    Gives a model the event, the validation outcome, the product resolution, the recorded evidence,
    the full CTD taxonomy and related events found by hybrid search, and checks its structured
    assessment: CTD codes from the taxonomy, only recorded evidence cited, non-final guidance never
    confirmed, no product match means undetermined, and no medium or high impact without a
    registration in scope. An impact at a level that requires approval, a validation status of review,
    or any validation advisory needs request_human_review before the briefing. An undetermined impact
    withholds the briefing and finishes the workflow.

    Args:
        event_id: The ID of the event under assessment.
        validation_status: The status validate_event recorded from its deterministic checks, passed or review.
        validation_advisories: The codes of the advisories validate_event recorded from its semantic review; empty when there are none.
        product_status: The recorded product resolution status, matched (including a reviewer-confirmed match), no_match or not_applicable.
        product_id: The recorded selected product_id when product_status is matched, otherwise null.
        product_confirmed_by_reviewer: True when the recorded product resolution was confirmed by a human reviewer.
        registration_ids: The registration IDs the recorded product resolution put in the event's scope.
        evidence_ids: Every evidence ID recorded by retrieve_evidence.
    """
    started = time.monotonic()
    runtime.context.fault_injector.maybe_fail("assess_impact")
    store = runtime.context.store
    event = RegulatoryEvent.model_validate(await store.get_raw_event(event_id))
    documents = await store.source_documents()
    texts = {
        **{
            guideline.guideline_id: guideline.text
            for guideline in await store.guidelines()
        },
        **{
            f"SRC:{reference}": document.text
            for reference, document in documents.items()
        },
        f"EVT:{event.event_id}": event.evidence_text,
    }
    if set(evidence_ids) - set(texts) or (product_status == "matched") != (
        product_id is not None
    ):
        raise ToolException(
            json.dumps(
                {
                    "success": False,
                    "message": "evidence_ids must be recorded evidence IDs and product_id must be set "
                    "exactly when product_status is matched",
                    "data": None,
                    "metadata": {
                        "tool": "assess_impact",
                        "thread_id": runtime.execution_info.thread_id,
                        "execution_time_ms": int((time.monotonic() - started) * 1000),
                        "usage": None,
                    },
                }
            )
        )
    taxonomy = (await store.taxonomy()).sections
    events = await store.raw_events()
    events.pop(event_id, None)
    related = (
        await get_related_docs_with_score(
            store.search,
            f"{event.title} {event.summary}",
            set(events),
            config_settings.RETRIEVAL_CANDIDATES,
            config_settings.HYBRID_ALPHA,
        )
        if events
        else []
    )
    try:
        answer, usage = await generate_checked(
            "CHAT_MODEL_NAME",
            get_system_message(IMPACT_ASSESSMENT_PROMPT),
            {
                "event": {
                    "event_id": event.event_id,
                    "title": event.title,
                    "issuing_authority": event.source,
                    "status": event.status,
                    "document_type": event.document_type,
                    "publication_date": event.publication_date.isoformat(),
                    "effective_date": event.effective_date.isoformat()
                    if event.effective_date
                    else None,
                    "regulatory_domains": event.regulatory_domains,
                    "summary": event.summary,
                    "full_text": event.full_text,
                },
                "validation": {
                    "status_from_deterministic_checks": validation_status,
                    "semantic_advisory_codes": validation_advisories,
                },
                "product_resolution": {
                    "status": product_status,
                    "product_id": product_id,
                    "confirmed_by_reviewer": product_confirmed_by_reviewer,
                    "registrations_in_scope": registration_ids,
                },
                "recorded_evidence": {
                    evidence_id: texts[evidence_id] for evidence_id in evidence_ids
                },
                "ctd_taxonomy": [
                    section.model_dump(mode="json") for section in taxonomy
                ],
                "related_events": [
                    {
                        "event_id": hit.doc_id,
                        "title": events[hit.doc_id].get("title"),
                        "source": events[hit.doc_id].get("source"),
                        "status": events[hit.doc_id].get("status"),
                        "products_mentioned": events[hit.doc_id].get(
                            "products_mentioned"
                        ),
                        "summary": events[hit.doc_id].get("summary"),
                    }
                    for hit in related
                ],
            },
            ImpactAnswer,
            lambda answer: [
                message
                for mapped in [[mapping.section for mapping in answer.ctd_sections]]
                for cited in [
                    set(answer.evidence_ids)
                    | {
                        ref
                        for mapping in answer.ctd_sections
                        for ref in mapping.evidence_ids
                    }
                ]
                for failed, message in (
                    (
                        bool(set(mapped) - {section.section for section in taxonomy}),
                        f"these CTD sections are not in the taxonomy: "
                        f"{sorted(set(mapped) - {section.section for section in taxonomy})}",
                    ),
                    (
                        len(set(mapped)) != len(mapped),
                        "the same CTD section is mapped more than once",
                    ),
                    (
                        not 0.0 <= answer.confidence <= 1.0
                        or any(
                            not 0.0 <= mapping.confidence <= 1.0
                            for mapping in answer.ctd_sections
                        ),
                        "every confidence must be between 0 and 1",
                    ),
                    (
                        any(
                            not mapping.evidence_ids for mapping in answer.ctd_sections
                        ),
                        "every CTD mapping must cite at least one recorded evidence ID",
                    ),
                    (
                        bool(cited - set(evidence_ids)),
                        f"cite only recorded evidence {sorted(evidence_ids)}; not recorded: {sorted(cited - set(evidence_ids))}",
                    ),
                    (
                        bool(
                            set(answer.related_event_ids)
                            - {hit.doc_id for hit in related}
                        ),
                        "related_event_ids must come from the related events given",
                    ),
                    (
                        event.status in config_settings.NON_FINAL_STATUSES
                        and answer.impact_type == "confirmed",
                        "non-final draft guidance cannot produce a confirmed impact",
                    ),
                    (
                        product_status == "no_match"
                        and answer.impact_level != "undetermined",
                        "impact must be undetermined when no product could be resolved",
                    ),
                    (
                        product_status == "matched"
                        and not registration_ids
                        and answer.impact_level in ("medium", "high"),
                        "impact cannot be medium or high when the matched product has no registration in scope",
                    ),
                )
                if failed
            ],
        )
    except ValueError as exc:
        raise ToolException(
            json.dumps(
                {
                    "success": False,
                    "message": f"The impact assessment could not be completed: {exc}",
                    "data": None,
                    "metadata": {
                        "tool": "assess_impact",
                        "thread_id": runtime.execution_info.thread_id,
                        "execution_time_ms": int((time.monotonic() - started) * 1000),
                        "usage": None,
                    },
                }
            )
        ) from exc

    withheld = answer.impact_level == "undetermined"
    impact: ImpactAssessment = {
        "impact_level": answer.impact_level,
        "impact_type": answer.impact_type,
        "domains": list(dict.fromkeys(answer.domains)),
        "affected_product_ids": [product_id] if product_id else [],
        "affected_registration_ids": sorted(set(registration_ids)),
        "ctd_sections": [
            {
                "section": mapping.section,
                "rationale": mapping.rationale,
                "confidence": mapping.confidence,
                "evidence_ids": list(dict.fromkeys(mapping.evidence_ids)),
            }
            for mapping in answer.ctd_sections
        ],
        "rationale": answer.rationale,
        "confidence": answer.confidence,
        "recommended_actions": answer.recommended_actions,
        "unresolved": answer.unresolved,
        "related_events": list(dict.fromkeys(answer.related_event_ids)),
        "evidence_ids": list(
            dict.fromkeys(
                answer.evidence_ids
                + [
                    ref
                    for mapping in answer.ctd_sections
                    for ref in mapping.evidence_ids
                ]
            )
        ),
        "approval_required": config_settings.APPROVAL_GATE_ENABLED
        and not withheld
        and (
            answer.impact_level in config_settings.APPROVAL_REQUIRED_LEVELS
            or validation_status == "review"
            or bool(validation_advisories)
        ),
    }
    logger.info(
        f"[{runtime.execution_info.thread_id}] assess_impact | level={answer.impact_level} "
        f"type={answer.impact_type} ctd={[mapping['section'] for mapping in impact['ctd_sections']]} "
        f"approval_required={impact['approval_required']}"
    )
    return Command(
        update={
            "impact_assessment": impact,
            "scribe_draft": {
                "status": "withheld",
                "banner": NON_FINAL_BANNER
                if event.status in config_settings.NON_FINAL_STATUSES
                else None,
                "summary": "Draft withheld: the impact assessment is undetermined, so no grounded briefing can be written.",
                "summary_evidence_ids": [],
                "summary_citation": None,
                "statements": [],
                "required_actions": [],
                "unresolved_items": answer.unresolved,
                "evidence_ids": [],
                "qa": None,
            }
            if withheld
            else None,
            "messages": [
                ToolMessage(
                    content=json.dumps(
                        {
                            "success": True,
                            "message": "The impact is undetermined, so the briefing is withheld. The workflow is finished."
                            if withheld
                            else "Impact assessment recorded. It needs human approval: call request_human_review before write_briefing."
                            if impact["approval_required"]
                            else "Impact assessment recorded. Call write_briefing.",
                            "data": impact,
                            "metadata": {
                                "tool": "assess_impact",
                                "thread_id": runtime.execution_info.thread_id,
                                "execution_time_ms": int(
                                    (time.monotonic() - started) * 1000
                                ),
                                "workflow_finished": withheld,
                                "usage": usage.model_dump(),
                            },
                        }
                    ),
                    tool_call_id=runtime.tool_call_id,
                    name="assess_impact",
                )
            ],
        }
    )


async def request_human_review(
    kind: Literal["product_resolution", "impact_approval"],
    event_id: str,
    summary: str,
    candidate_product_ids: list[str],
    clarification: str | None,
    runtime: ToolRuntime[WorkflowDependencies],
    points_to_check: list[str] | None = None,
) -> Command:
    """Pause the workflow and ask a human reviewer to decide.

    product_resolution asks the reviewer to choose one of the viable candidate products of an ambiguous
    product resolution. impact_approval asks the reviewer to approve or reject the recorded impact
    assessment. The reviewer answers in free text; a model classifies the answer as confirm, deny or
    unclear, and the decision is recorded. After an unclear answer, call this tool again with a
    clarification. A denial finishes the workflow.

    Args:
        kind: product_resolution or impact_approval.
        event_id: The ID of the event under assessment.
        summary: The judgement calls in this case a reviewer could disagree with and why each was made; never a restatement of the recorded results, which the reviewer already sees.
        points_to_check: Two to five specific things the reviewer should verify before deciding, each naming the recorded result it concerns, such as a CTD mapping and its evidence, a registration scope decision, a conflicting product attribute, an unresolved item or a related event.
        candidate_product_ids: For product_resolution, the viable candidate product IDs from resolve_product; empty for impact_approval.
        clarification: After an unclear reply, one sentence telling the reviewer what their last reply left open and what to answer; otherwise null.
    """
    started = time.monotonic()
    runtime.context.fault_injector.maybe_fail("request_human_review")
    products = {
        product.product_id: product
        for product in await runtime.context.store.products()
    }
    issues = [
        message
        for failed, message in (
            (
                kind == "product_resolution" and not candidate_product_ids,
                "a product_resolution review needs the viable candidate product IDs",
            ),
            (
                kind == "impact_approval" and bool(candidate_product_ids),
                "an impact_approval review takes no candidate products",
            ),
            (
                bool(set(candidate_product_ids) - set(products)),
                f"these candidates are not catalogue products: {sorted(set(candidate_product_ids) - set(products))}",
            ),
            (
                points_to_check is not None
                and (
                    not 2 <= len(points_to_check) <= 5
                    or any(not point.strip() for point in points_to_check)
                ),
                "give two to five non-empty points_to_check, each tied to a recorded result",
            ),
        )
        if failed
    ]
    if issues:
        raise ToolException(
            json.dumps(
                {
                    "success": False,
                    "message": "; ".join(issues),
                    "data": None,
                    "metadata": {
                        "tool": "request_human_review",
                        "thread_id": runtime.execution_info.thread_id,
                        "execution_time_ms": int((time.monotonic() - started) * 1000),
                        "usage": None,
                    },
                }
            )
        )

    request = {
        "review_id": runtime.tool_call_id,
        "kind": kind,
        "event_id": event_id,
        "summary": summary,
        "points_to_check": points_to_check or [],
        "question": PRODUCT_REVIEW_QUESTION
        if kind == "product_resolution"
        else IMPACT_APPROVAL_QUESTION,
        "candidates": [
            {
                "product_id": product_id,
                "brand_name": products[product_id].brand_name,
                "active_ingredient": products[product_id].active_ingredient,
                "strength": products[product_id].strength,
                "dosage_form": products[product_id].dosage_form,
            }
            for product_id in candidate_product_ids
        ],
        "clarification": clarification,
    }
    reply = HumanReply.model_validate(interrupt(request))
    while reply.review_id != request["review_id"]:
        logger.warning(
            f"[{runtime.execution_info.thread_id}] request_human_review | reply for review "
            f"{reply.review_id} ignored; the open review is {request['review_id']}"
        )
        reply = HumanReply.model_validate(interrupt(request))
    try:
        verdict, usage = await generate_checked(
            "REVIEW_MODEL_NAME",
            get_system_message(REVIEW_PROMPT),
            {
                "review_request": {
                    key: value for key, value in request.items() if key != "review_id"
                },
                "reviewer_reply": reply.response,
            },
            ReviewVerdict,
        )
    except ValueError as exc:
        raise ToolException(
            json.dumps(
                {
                    "success": False,
                    "message": f"The reviewer's reply could not be classified: {exc}. Ask the reviewer again.",
                    "data": None,
                    "metadata": {
                        "tool": "request_human_review",
                        "thread_id": runtime.execution_info.thread_id,
                        "execution_time_ms": int((time.monotonic() - started) * 1000),
                        "usage": None,
                    },
                }
            )
        ) from exc
    resolved = verdict.intent == "deny" or (
        verdict.intent == "confirm"
        and (kind == "impact_approval" or verdict.product_id in candidate_product_ids)
    )
    decision = verdict.intent if resolved else "unclear"
    review: ReviewDecision = {
        "review_id": request["review_id"],
        "kind": kind,
        "decision": decision,
        "reviewer": reply.reviewer,
        "response": reply.response,
        "product_id": verdict.product_id
        if decision == "confirm" and kind == "product_resolution"
        else None,
        "reason": verdict.reason,
        "decided_at": datetime.now(UTC).isoformat(),
    }
    logger.info(
        f"[{runtime.execution_info.thread_id}] request_human_review | kind={kind} "
        f"decision={decision} product_id={review['product_id']}"
    )
    return Command(
        update={
            "reviews": [review],
            "messages": [
                ToolMessage(
                    content=json.dumps(
                        {
                            "success": True,
                            "message": {
                                "unclear": "The reply did not settle the question. Call request_human_review again with a clarification.",
                                "deny": "The reviewer rejected the workflow. It is finished.",
                                "confirm": f"The reviewer chose {review['product_id']}. Call resolve_product again with "
                                f"reviewer_product_id {review['product_id']}."
                                if kind == "product_resolution"
                                else "The reviewer approved the impact assessment. Call write_briefing.",
                            }[decision],
                            "data": review,
                            "metadata": {
                                "tool": "request_human_review",
                                "thread_id": runtime.execution_info.thread_id,
                                "execution_time_ms": int(
                                    (time.monotonic() - started) * 1000
                                ),
                                "workflow_finished": decision == "deny",
                                "usage": usage.model_dump(),
                            },
                        }
                    ),
                    tool_call_id=runtime.tool_call_id,
                    name="request_human_review",
                )
            ],
        }
    )


async def write_briefing(
    event_id: str,
    evidence_ids: list[str],
    impact_level: Literal["low", "medium", "high"],
    impact_type: Literal["confirmed", "potential", "undetermined"],
    ctd_sections: list[str],
    unresolved_items: list[str],
    runtime: ToolRuntime[WorkflowDependencies],
) -> Command:
    """Write the Scribe briefing, review its quality and record the outcome.

    A model drafts the briefing from the recorded evidence; code checks that every claim cites recorded
    evidence and that each supporting quote occurs word for word in the stored passage, and asks for a
    correction otherwise. A reviewer model then judges every claim against its passages. A draft that
    fails review is rewritten with the issues, up to the configured number of regenerations; a draft
    that passes is recorded with its citation spans, otherwise the briefing is withheld.

    Args:
        event_id: The ID of the event under assessment.
        evidence_ids: Every evidence ID recorded by retrieve_evidence.
        impact_level: The recorded impact level.
        impact_type: The recorded impact type.
        ctd_sections: The recorded CTD section codes.
        unresolved_items: The recorded unresolved items of the impact assessment.
    """
    started = time.monotonic()
    runtime.context.fault_injector.maybe_fail("write_briefing")
    store = runtime.context.store
    event = RegulatoryEvent.model_validate(await store.get_raw_event(event_id))
    documents = await store.source_documents()
    texts = {
        **{
            guideline.guideline_id: guideline.text
            for guideline in await store.guidelines()
        },
        **{
            f"SRC:{reference}": document.text
            for reference, document in documents.items()
        },
        f"EVT:{event.event_id}": event.evidence_text,
    }
    taxonomy = {section.section for section in (await store.taxonomy()).sections}
    if set(evidence_ids) - set(texts) or set(ctd_sections) - taxonomy:
        raise ToolException(
            json.dumps(
                {
                    "success": False,
                    "message": "evidence_ids must be recorded evidence IDs and ctd_sections must be taxonomy codes",
                    "data": None,
                    "metadata": {
                        "tool": "write_briefing",
                        "thread_id": runtime.execution_info.thread_id,
                        "execution_time_ms": int((time.monotonic() - started) * 1000),
                        "usage": None,
                    },
                }
            )
        )
    evidence = {evidence_id: texts[evidence_id] for evidence_id in evidence_ids}
    impact = {
        "impact_level": impact_level,
        "impact_type": impact_type,
        "ctd_sections": ctd_sections,
    }
    usage = UsageTotals()
    attempts: list[dict[str, Any]] = []
    draft: BriefingAnswer | None = None
    try:
        for attempt in range(1, config_settings.MAX_QA_REGENERATIONS + 2):
            draft, draft_usage = await generate_checked(
                "CHAT_MODEL_NAME",
                get_system_message(BRIEFING_PROMPT),
                {
                    "event_status": event.status,
                    "impact_assessment": impact,
                    "evidence": evidence,
                    "qa_issues_from_previous_draft": attempts[-1]["issues"]
                    if attempts
                    else None,
                },
                BriefingAnswer,
                lambda answer: (
                    [
                        message
                        for claim_id, claim in [
                            ("SUM", answer.summary),
                            *(
                                (f"S{index}", item)
                                for index, item in enumerate(answer.statements, 1)
                            ),
                            *(
                                (f"A{index}", item)
                                for index, item in enumerate(answer.required_actions, 1)
                            ),
                        ]
                        for failed, message in (
                            (
                                not claim.evidence_ids,
                                f"{claim_id} cites no evidence",
                            ),
                            (
                                bool(set(claim.evidence_ids) - set(evidence)),
                                f"{claim_id} cites evidence that is not recorded: {sorted(set(claim.evidence_ids) - set(evidence))}",
                            ),
                            (
                                claim.quote_evidence_id not in claim.evidence_ids
                                or claim.supporting_quote
                                not in evidence.get(claim.quote_evidence_id, "")
                                or not claim.supporting_quote,
                                f"{claim_id}: the supporting quote {claim.supporting_quote!r} does not occur verbatim in "
                                f"{claim.quote_evidence_id}, or that ID is not among the claim's evidence_ids",
                            ),
                            (
                                not 3 <= len(claim.supporting_quote.split()) <= 30,
                                f"{claim_id}: the supporting quote has {len(claim.supporting_quote.split())} words; it must be "
                                + "one unbroken run of 3 to 30 words that contains the facts the claim states",
                            ),
                        )
                        if failed
                    ]
                    + (
                        ["write at least one statement"]
                        if not answer.statements
                        else []
                    )
                ),
            )
            claims = [
                ("SUM", draft.summary),
                *(
                    (f"S{index}", item)
                    for index, item in enumerate(draft.statements, 1)
                ),
                *(
                    (f"A{index}", item)
                    for index, item in enumerate(draft.required_actions, 1)
                ),
            ]
            claim_ids = sorted(claim_id for claim_id, _ in claims)
            review, review_usage = await generate_checked(
                "CHAT_MODEL_NAME",
                get_system_message(BRIEFING_REVIEW_PROMPT),
                {
                    "event_status": event.status,
                    "impact_assessment": impact,
                    "claims": [
                        {
                            "claim_id": claim_id,
                            "text": claim.text,
                            "evidence_ids": claim.evidence_ids,
                            "supporting_quote": claim.supporting_quote,
                        }
                        for claim_id, claim in claims
                    ],
                    "cited_passages": {
                        evidence_id: evidence[evidence_id]
                        for _, claim in claims
                        for evidence_id in claim.evidence_ids
                    },
                },
                BriefingReview,
                lambda answer: (
                    []
                    if sorted(item.claim_id for item in answer.claims) == claim_ids
                    else [f"review every claim exactly once: {claim_ids}"]
                ),
            )
            usage = usage.plus(draft_usage).plus(review_usage)
            attempts.append(
                {
                    "attempt": attempt,
                    "passed": all(
                        item.verdict == "supported" for item in review.claims
                    ),
                    "issues": [
                        {
                            "code": f"claim_{item.verdict}",
                            "message": f"{item.claim_id}: {item.explanation}",
                            "reference": item.claim_id,
                            "claim_text": dict(claims)[item.claim_id].text,
                            "supporting_quote": dict(claims)[
                                item.claim_id
                            ].supporting_quote,
                        }
                        for item in review.claims
                        if item.verdict != "supported"
                    ],
                }
            )
            if attempts[-1]["passed"]:
                break
    except ValueError as exc:
        raise ToolException(
            json.dumps(
                {
                    "success": False,
                    "message": f"The briefing could not be written: {exc}",
                    "data": None,
                    "metadata": {
                        "tool": "write_briefing",
                        "thread_id": runtime.execution_info.thread_id,
                        "execution_time_ms": int((time.monotonic() - started) * 1000),
                        "usage": usage.model_dump(),
                    },
                }
            )
        ) from exc

    passed = attempts[-1]["passed"]
    banner = (
        NON_FINAL_BANNER if event.status in config_settings.NON_FINAL_STATUSES else None
    )
    verified = {
        claim_id: {
            "text": claim.text,
            "evidence_ids": list(dict.fromkeys(claim.evidence_ids)),
            "citation": {
                "evidence_id": claim.quote_evidence_id,
                "quote": claim.supporting_quote,
                "start": evidence[claim.quote_evidence_id].find(claim.supporting_quote),
                "end": evidence[claim.quote_evidence_id].find(claim.supporting_quote)
                + len(claim.supporting_quote),
            },
        }
        for claim_id, claim in [
            ("SUM", draft.summary),
            *((f"S{index}", item) for index, item in enumerate(draft.statements, 1)),
            *(
                (f"A{index}", item)
                for index, item in enumerate(draft.required_actions, 1)
            ),
        ]
    }
    scribe_draft: ScribeDraft = (
        {
            "status": "drafted",
            "banner": banner,
            "summary": verified["SUM"]["text"],
            "summary_evidence_ids": verified["SUM"]["evidence_ids"],
            "summary_citation": verified["SUM"]["citation"],
            "statements": [
                verified[f"S{index}"] for index in range(1, len(draft.statements) + 1)
            ],
            "required_actions": [
                verified[f"A{index}"]
                for index in range(1, len(draft.required_actions) + 1)
            ],
            "unresolved_items": unresolved_items,
            "evidence_ids": list(
                dict.fromkeys(
                    ref for claim in verified.values() for ref in claim["evidence_ids"]
                )
            ),
            "qa": {"passed": True, "attempts": attempts},
        }
        if passed
        else {
            "status": "withheld",
            "banner": banner,
            "summary": "Draft withheld: QA could not verify every statement against the evidence.",
            "summary_evidence_ids": [],
            "summary_citation": None,
            "statements": [],
            "required_actions": [],
            "unresolved_items": unresolved_items,
            "evidence_ids": [],
            "qa": {"passed": False, "attempts": attempts},
        }
    )
    logger.info(
        f"[{runtime.execution_info.thread_id}] write_briefing | status={scribe_draft['status']} "
        f"attempts={len(attempts)}"
    )
    return Command(
        update={
            "scribe_draft": scribe_draft,
            "qa_rejections": [attempt for attempt in attempts if not attempt["passed"]],
            "messages": [
                ToolMessage(
                    content=json.dumps(
                        {
                            "success": passed,
                            "message": "The briefing passed quality review. The workflow is finished."
                            if passed
                            else "Quality review rejected every allowed draft, so the briefing is withheld. "
                            "The workflow is finished.",
                            "data": {
                                "status": scribe_draft["status"],
                                "qa_attempts": len(attempts),
                                "evidence_ids": scribe_draft["evidence_ids"],
                            },
                            "metadata": {
                                "tool": "write_briefing",
                                "thread_id": runtime.execution_info.thread_id,
                                "execution_time_ms": int(
                                    (time.monotonic() - started) * 1000
                                ),
                                "workflow_finished": True,
                                "usage": usage.model_dump(),
                            },
                        }
                    ),
                    tool_call_id=runtime.tool_call_id,
                    name="write_briefing",
                    status="success" if passed else "error",
                )
            ],
        }
    )


tool_validate_event: BaseTool = tool(validate_event, parse_docstring=True)
tool_resolve_product: BaseTool = tool(resolve_product, parse_docstring=True)
tool_retrieve_evidence: BaseTool = tool(retrieve_evidence, parse_docstring=True)
tool_assess_impact: BaseTool = tool(assess_impact, parse_docstring=True)
tool_request_human_review: BaseTool = tool(request_human_review, parse_docstring=True)
tool_write_briefing: BaseTool = tool(write_briefing, parse_docstring=True)

ALL_TOOLS = [
    tool_validate_event,
    tool_resolve_product,
    tool_retrieve_evidence,
    tool_assess_impact,
    tool_request_human_review,
    tool_write_briefing,
]
