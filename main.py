from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from langchain_core.messages import ToolMessage
from loguru import logger

from app.core.db.client import open_reference_store
from app.core.db.models import ReferenceKind
from app.core.ingestion.routes import router as ingestion_router
from app.core.settings import config_settings
from app.models import HumanReply
from app.routes import router as workflows_router
from app.service import get_workflow, open_workflow_runtime


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with open_reference_store(config_settings.REFERENCE_DB_PATH) as store:
        app.state.reference_store = store
        async with open_workflow_runtime(store) as runtime:
            app.state.workflow_runtime = runtime
            logger.info("Workflow runtime attached to app.state")
            yield
    logger.info("Lifespan shutdown complete")


app = FastAPI(
    title="Solstice RIA + Scribe Assessment API", version="0.1.0", lifespan=lifespan
)

app.include_router(ingestion_router)
app.include_router(workflows_router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/reference")
async def reference_summary(request: Request) -> dict[str, Any]:
    store = request.app.state.reference_store
    return {
        "record_counts": await store.record_counts(),
        "events": [
            {
                "event_id": event_id,
                "title": event.get("title"),
                "source": event.get("source"),
                "status": event.get("status"),
                "document_type": event.get("document_type"),
            }
            for event_id, event in sorted((await store.raw_events()).items())
        ],
    }


@app.get("/ui-config")
async def ui_config() -> dict[str, Any]:
    return {
        "reviewer_max_length": next(
            item.max_length
            for item in HumanReply.model_fields["reviewer"].metadata
            if getattr(item, "max_length", None) is not None
        ),
        "reviewer_pattern": next(
            item.pattern
            for item in HumanReply.model_fields["reviewer"].metadata
            if getattr(item, "pattern", None) is not None
        ),
        "reviewer_rule": HumanReply.model_fields["reviewer"].description,
        "reply_max_length": next(
            item.max_length
            for item in HumanReply.model_fields["response"].metadata
            if getattr(item, "max_length", None) is not None
        ),
        "namespaces": [kind.value for kind in ReferenceKind],
        "approval_gate_enabled": config_settings.APPROVAL_GATE_ENABLED,
        "approval_required_levels": config_settings.APPROVAL_REQUIRED_LEVELS,
        "max_review_clarifications": config_settings.MAX_REVIEW_CLARIFICATIONS,
    }


@app.get("/workflows")
async def list_workflows(request: Request) -> list[dict[str, Any]]:
    runtime = request.app.state.workflow_runtime
    workflow_ids: dict[str, None] = {}
    async for checkpoint in runtime.graph.checkpointer.alist(None, filter={"step": -1}):
        workflow_ids.setdefault(checkpoint.config["configurable"]["thread_id"], None)
    summaries = []
    for workflow_id in workflow_ids:
        view = await get_workflow(runtime, workflow_id, include_history=False)
        summaries.append(
            {
                "workflow_id": view["workflow_id"],
                "event_id": view["event_id"],
                "status": view["status"],
                "current_step": view["current_step"],
                "awaiting_human_review": view["pending_review"] is not None,
                "cost_usd": view["usage"]["cost_usd"],
                "llm_calls": view["usage"]["llm_calls"],
            }
        )
    return summaries


@app.get("/workflows/{workflow_id}")
async def workflow_status(workflow_id: str, request: Request) -> dict[str, Any]:
    return await get_workflow(request.app.state.workflow_runtime, workflow_id)


@app.get("/workflows/{workflow_id}/history")
async def workflow_history(workflow_id: str, request: Request) -> dict[str, Any]:
    runtime = request.app.state.workflow_runtime
    checkpoints = [
        {
            "checkpoint_id": snapshot.config["configurable"]["checkpoint_id"],
            "created_at": snapshot.created_at,
            "step": (snapshot.metadata or {}).get("step"),
            "source": (snapshot.metadata or {}).get("source"),
            "next_nodes": list(snapshot.next),
            "completed_steps": [
                message.name
                for message in snapshot.values.get("messages", [])
                if isinstance(message, ToolMessage) and message.status != "error"
            ],
            "awaiting_human_review": any(task.interrupts for task in snapshot.tasks),
            "failed_steps": [task.name for task in snapshot.tasks if task.error],
        }
        async for snapshot in runtime.graph.aget_state_history(
            {"configurable": {"thread_id": workflow_id}}
        )
    ]
    if not checkpoints:
        raise HTTPException(
            status_code=404, detail=f"Workflow not found: {workflow_id}"
        )
    checkpoints.reverse()
    return {
        "workflow_id": workflow_id,
        "checkpoint_count": len(checkpoints),
        "checkpoints": checkpoints,
    }


@app.get("/workflows/{workflow_id}/artifacts")
async def workflow_artifacts(workflow_id: str, request: Request) -> dict[str, Any]:
    state = (await get_workflow(request.app.state.workflow_runtime, workflow_id))[
        "state"
    ]
    return {
        "workflow_id": workflow_id,
        "artifacts": [
            {
                "state_field": field,
                "payload": state[field],
            }
            for field in (
                "validation",
                "product_resolution",
                "guideline_retrieval",
                "impact_assessment",
                "scribe_draft",
            )
            if state.get(field) is not None
        ]
        + [
            {
                "state_field": field,
                "payload": state[field],
            }
            for field in ("reviews", "qa_rejections")
        ],
    }
