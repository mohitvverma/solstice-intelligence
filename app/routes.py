import asyncio
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from langchain_core.messages import HumanMessage
from langgraph.types import Command
from loguru import logger

from app.models import HumanReply, StartWorkflowRequest
from app.prompts.agent_prompts import OPENING_PROMPT
from app.service import get_workflow, run_workflow

router = APIRouter(prefix="/workflows", tags=["workflows"])


@router.post("")
async def create_workflow(request: StartWorkflowRequest, http_request: Request) -> dict:
    runtime = http_request.app.state.workflow_runtime
    missing = await runtime.deps.store.missing_kinds()
    if missing:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Reference data not loaded: {', '.join(kind.value for kind in missing)}. "
                "Load it first with POST /ingestion/ingest"
            ),
        )
    await runtime.deps.store.get_raw_event(request.event_id)
    workflow_id = str(uuid4())
    task = asyncio.create_task(
        run_workflow(
            runtime,
            workflow_id,
            {
                "workflow_id": workflow_id,
                "event_id": request.event_id,
                "run_mode": request.run_mode,
                "messages": [
                    HumanMessage(
                        content=OPENING_PROMPT.format(
                            event_id=request.event_id, run_mode=request.run_mode
                        )
                    )
                ],
            },
        )
    )
    runtime.tasks.add(task)
    task.add_done_callback(runtime.tasks.discard)
    config = {"configurable": {"thread_id": workflow_id}}
    while not task.done() and not (await runtime.graph.aget_state(config)).values:
        await asyncio.sleep(0.02)
    logger.info(f"[{workflow_id}] workflow started | event={request.event_id}")
    return await get_workflow(runtime, workflow_id)


@router.post("/{workflow_id}/resume")
async def resume_workflow(
    workflow_id: str, http_request: Request, request: HumanReply | None = None
) -> dict:
    runtime = http_request.app.state.workflow_runtime
    if runtime.locks[workflow_id].locked():
        raise HTTPException(
            status_code=409, detail=f"Workflow {workflow_id} is already running"
        )
    view = await get_workflow(runtime, workflow_id)
    waiting = view["pending_review"] is not None
    if waiting and request is None:
        raise HTTPException(
            status_code=409,
            detail=f"Workflow {workflow_id} is waiting for a human reply",
        )
    if request is not None and not waiting:
        raise HTTPException(
            status_code=409,
            detail=f"Workflow {workflow_id} is not waiting for a human reply",
        )
    if view["status"] in ("completed", "rejected", "incomplete"):
        return view
    task = asyncio.create_task(
        run_workflow(
            runtime,
            workflow_id,
            Command(resume=request.model_dump(mode="json")) if request else None,
        )
    )
    runtime.tasks.add(task)
    task.add_done_callback(runtime.tasks.discard)
    while not task.done() and not runtime.locks[workflow_id].locked():
        await asyncio.sleep(0.01)
    return await get_workflow(runtime, workflow_id)
