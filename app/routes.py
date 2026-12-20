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
    view = await get_workflow(runtime, workflow_id, include_history=False)
    if view["status"] == "running":
        raise HTTPException(
            status_code=409,
            detail=(
                "This workflow is already processing another reply or step, so your reply "
                "was not applied; wait for it to pause again and answer the question shown then"
                if request is not None
                else f"Workflow {workflow_id} is already running"
            ),
        )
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
    if request is not None and request.review_id != view["pending_review"]["review_id"]:
        raise HTTPException(
            status_code=409,
            detail=(
                "This reply answers a review that is no longer open; "
                "reload the workflow and answer the current question"
            ),
        )
    if view["status"] in ("completed", "withheld", "rejected", "incomplete"):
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
