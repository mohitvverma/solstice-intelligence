import json
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from fastapi import HTTPException
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command
from loguru import logger

from app.core.db.client import ReferenceDataStore
from app.core.settings import config_settings
from app.core.token_handler import UsageTotals
from app.graphs import create_graph
from app.models import HumanReply, WorkflowDependencies, WorkflowRuntime
from app.utils import FaultInjector


async def run_workflow(
    runtime: WorkflowRuntime,
    workflow_id: str,
    reply: HumanReply | None = None,
    initial_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    async with runtime.locks[workflow_id]:
        if initial_state is not None:
            graph_input: Any = initial_state
            logger.info(
                f"[{workflow_id}] workflow starting | event={initial_state['event_id']}"
            )
        else:
            view = await get_workflow(runtime, workflow_id, inside_run=True)
            waiting = view["pending_review"] is not None
            if waiting and reply is None:
                raise HTTPException(
                    status_code=409,
                    detail=f"Workflow {workflow_id} is waiting for a human reply",
                )
            if reply is not None and not waiting:
                raise HTTPException(
                    status_code=409,
                    detail=f"Workflow {workflow_id} is not waiting for a human reply",
                )
            if view["status"] in ("completed", "rejected", "incomplete"):
                logger.info(
                    f"[{workflow_id}] run ignored | workflow already {view['status']}"
                )
                return view
            graph_input = (
                Command(resume=reply.model_dump(mode="json")) if reply else None
            )
            logger.info(
                f"[{workflow_id}] workflow resuming from its last checkpoint | "
                f"status={view['status']} reply={reply is not None}"
            )
        try:
            await runtime.graph.ainvoke(
                graph_input,
                {
                    "configurable": {"thread_id": workflow_id},
                    "recursion_limit": config_settings.GRAPH_RECURSION_LIMIT,
                },
                context=runtime.deps,
            )
        except Exception as exc:
            logger.error(
                f"[{workflow_id}] workflow stopped with an error; the checkpointer recorded it | "
                f"{type(exc).__name__}: {exc}"
            )
    view = await get_workflow(runtime, workflow_id)
    logger.info(f"[{workflow_id}] workflow settled | status={view['status']}")
    return view


async def get_workflow(
    runtime: WorkflowRuntime, workflow_id: str, inside_run: bool = False
) -> dict[str, Any]:
    snapshot = await runtime.graph.aget_state(
        {"configurable": {"thread_id": workflow_id}}
    )
    if not snapshot.values:
        raise HTTPException(
            status_code=404, detail=f"Workflow not found: {workflow_id}"
        )

    values = snapshot.values
    messages = values.get("messages", [])
    trace = [
        {
            "node": "model",
            "kind": "llm",
            "status": "succeeded",
            "tool_calls": [call["name"] for call in message.tool_calls],
            "latency_ms": (message.response_metadata.get("metrics") or {}).get(
                "latencyMs"
            ),
            "usage": UsageTotals.from_response(
                message.usage_metadata, config_settings.CHAT_MODEL_NAME
            ).model_dump(),
            "message": None,
        }
        if isinstance(message, AIMessage)
        else {
            "node": message.name,
            "kind": "tool",
            "status": "succeeded" if message.status != "error" else "rejected",
            "tool_calls": [],
            "latency_ms": envelope["metadata"].get("execution_time_ms"),
            "usage": envelope["metadata"].get("usage") or UsageTotals().model_dump(),
            "message": envelope["message"],
        }
        for message in messages
        if isinstance(message, (AIMessage, ToolMessage))
        for envelope in [
            json.loads(message.content) if isinstance(message, ToolMessage) else {}
        ]
    ]
    usage = UsageTotals()
    for entry in trace:
        usage = usage.plus(UsageTotals.model_validate(entry["usage"]))
    failed_tasks = [
        task for task in snapshot.tasks if task.error and task.result is None
    ]
    review_requests = [
        pending.value for task in snapshot.tasks for pending in task.interrupts
    ]
    validation = values.get("validation") or {}
    reviews = values.get("reviews", [])
    if runtime.locks[workflow_id].locked() and not inside_run:
        status = "running"
    elif failed_tasks:
        status = "failed"
    elif review_requests:
        status = "awaiting_human_review"
    elif snapshot.next:
        status = "interrupted"
    elif validation.get("status") == "failed" or any(
        review["decision"] == "deny" for review in reviews
    ):
        status = "rejected"
    elif values.get("scribe_draft") is not None or (
        validation and values["run_mode"] == "validate_only"
    ):
        status = "completed"
    else:
        status = "incomplete"
    return {
        "workflow_id": workflow_id,
        "event_id": values["event_id"],
        "status": status,
        "current_step": trace[-1]["node"] if trace else None,
        "pending_review": review_requests[0]
        if review_requests and not failed_tasks
        else None,
        "errors": [
            {
                "node": task.name,
                "error_type": type(task.error).__name__,
                "message": str(task.error)[:300],
                "retryable": isinstance(task.error, (ConnectionError, TimeoutError)),
            }
            for task in failed_tasks
        ],
        "checkpoint_id": snapshot.config["configurable"]["checkpoint_id"],
        "usage": usage.model_dump(),
        "trace": trace,
        "state": {
            key: values.get(key)
            for key in (
                "run_mode",
                "validation",
                "product_resolution",
                "guideline_retrieval",
                "impact_assessment",
                "scribe_draft",
            )
        }
        | {"reviews": reviews, "qa_rejections": values.get("qa_rejections", [])},
    }


@asynccontextmanager
async def open_workflow_runtime(
    store: ReferenceDataStore, fault_injector: FaultInjector | None = None
) -> AsyncIterator[WorkflowRuntime]:
    config_settings.CHECKPOINT_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(
        str(config_settings.CHECKPOINT_DB_PATH)
    ) as checkpointer:
        await checkpointer.setup()
        logger.info(
            f"SQLite checkpointer initialized at {config_settings.CHECKPOINT_DB_PATH}"
        )
        yield WorkflowRuntime(
            graph=create_graph(checkpointer),
            deps=WorkflowDependencies(
                store=store,
                fault_injector=fault_injector
                or FaultInjector(
                    config_settings.FAULT_INJECTION_NODE,
                    config_settings.FAULT_INJECTION_FAILURES,
                ),
            ),
        )
