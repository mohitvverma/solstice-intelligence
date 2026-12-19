from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from langchain_core.messages import HumanMessage

from app.models import HumanReply, StartWorkflowRequest
from app.prompts.agent_prompts import OPENING_PROMPT
from app.service import run_workflow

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
    return await run_workflow(
        runtime,
        workflow_id,
        initial_state={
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


@router.post("/{workflow_id}/resume")
async def resume_workflow(
    workflow_id: str, http_request: Request, request: HumanReply | None = None
) -> dict:
    return await run_workflow(
        http_request.app.state.workflow_runtime, workflow_id, request
    )
