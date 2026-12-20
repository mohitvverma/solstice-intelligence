import itertools
import json
from datetime import datetime, timedelta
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
from app.models import WorkflowDependencies, WorkflowRuntime
from app.utils import FaultInjector


async def run_workflow(
    runtime: WorkflowRuntime, workflow_id: str, graph_input: Any
) -> None:
    async with runtime.locks[workflow_id]:
        logger.info(
            f"[{workflow_id}] run started | "
            f"{'new workflow' if isinstance(graph_input, dict) else 'resuming from the last checkpoint'}"
        )
        config = {"configurable": {"thread_id": workflow_id}}
        if isinstance(graph_input, Command) and not any(
            task.interrupts for task in (await runtime.graph.aget_state(config)).tasks
        ):
            logger.warning(
                f"[{workflow_id}] reply dropped: no review is open any more (another reply settled it)"
            )
            return
        try:
            await runtime.graph.ainvoke(
                graph_input,
                {**config, "recursion_limit": config_settings.GRAPH_RECURSION_LIMIT},
                context=runtime.deps,
            )
        except Exception as exc:
            logger.error(
                f"[{workflow_id}] workflow stopped with an error; the checkpointer recorded it | "
                f"{type(exc).__name__}: {exc}"
            )
    logger.info(f"[{workflow_id}] run settled")


async def get_workflow(
    runtime: WorkflowRuntime, workflow_id: str, include_history: bool = True
) -> dict[str, Any]:
    lock = runtime.locks.get(workflow_id)
    running = lock is not None and lock.locked()
    snapshot = await runtime.graph.aget_state(
        {"configurable": {"thread_id": workflow_id}}
    )
    if not snapshot.values:
        raise HTTPException(
            status_code=404, detail=f"Workflow not found: {workflow_id}"
        )

    values = snapshot.values
    messages = values.get("messages", [])
    timings: dict[str, tuple[str, str]] = {}
    failed_attempts: dict[str, int] = {}
    recovered_errors: list[dict[str, Any]] = []
    started_at = None
    history = (
        [
            checkpoint
            async for checkpoint in runtime.graph.aget_state_history(
                {"configurable": {"thread_id": workflow_id}}
            )
        ]
        if include_history
        else []
    )
    for checkpoint in reversed(history):
        checkpoint_messages = checkpoint.values.get("messages", [])
        for message in checkpoint_messages:
            timings.setdefault(
                message.id, (started_at or checkpoint.created_at, checkpoint.created_at)
            )
        for task in checkpoint.tasks:
            if (
                task.error
                and checkpoint.config["configurable"]["checkpoint_id"]
                != snapshot.config["configurable"]["checkpoint_id"]
            ):
                recovered_errors.append(
                    {
                        "node": task.name,
                        "error": str(task.error)[:500],
                        "at": checkpoint.created_at,
                    }
                )
            if task.error and task.name == "tools":
                answered = {
                    message.tool_call_id
                    for message in checkpoint_messages
                    if isinstance(message, ToolMessage)
                }
                for call in next(
                    message
                    for message in reversed(checkpoint_messages)
                    if isinstance(message, AIMessage)
                ).tool_calls:
                    if call["id"] not in answered:
                        failed_attempts[call["id"]] = failed_attempts.get(
                            call["id"], 0
                        ) + int(
                            str(task.error)
                            .rpartition("[attempts=")[2]
                            .partition("]")[0]
                            if "[attempts=" in str(task.error)
                            else 1
                        )
            if task.error and task.name == "model":
                key = f"model@{len(checkpoint_messages)}"
                failed_attempts[key] = failed_attempts.get(key, 0) + 1
        started_at = checkpoint.created_at
    trace = [
        {
            "node": "model",
            "kind": "llm",
            "status": "succeeded",
            "started_at": timings.get(message.id, (None, None))[0],
            "ended_at": timings.get(message.id, (None, None))[1],
            "retry_count": failed_attempts.get(f"model@{index}", 0),
            "tool_calls": requested,
            "references": requested,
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
            "started_at": (
                datetime.fromisoformat(envelope["metadata"]["ended_at"])
                - timedelta(milliseconds=envelope["metadata"]["execution_time_ms"])
            ).isoformat()
            if envelope["metadata"].get("ended_at")
            else timings.get(message.id, (None, None))[0],
            "ended_at": envelope["metadata"].get("ended_at")
            or timings.get(message.id, (None, None))[1],
            "retry_count": failed_attempts.get(message.tool_call_id, 0)
            + envelope["metadata"].get("retries", 0),
            "tool_calls": [],
            "references": [
                item["evidence_id"]
                for item in envelope["data"]
                if isinstance(item, dict) and "evidence_id" in item
            ]
            if isinstance(envelope["data"], list)
            else [
                *(envelope["data"] or {}).get("evidence_ids", []),
                *(
                    [envelope["data"]["selected_product_id"]]
                    if (envelope["data"] or {}).get("selected_product_id")
                    else []
                ),
                *(envelope["data"] or {}).get("registration_ids_in_scope", []),
            ],
            "latency_ms": envelope["metadata"].get("execution_time_ms"),
            "usage": envelope["metadata"].get("usage") or UsageTotals().model_dump(),
            "message": envelope["message"],
        }
        for index, message in enumerate(messages)
        if isinstance(message, (AIMessage, ToolMessage))
        for envelope in [
            json.loads(message.content) if isinstance(message, ToolMessage) else {}
        ]
        for requested in [
            [call["name"] for call in message.tool_calls]
            + [
                following.name
                for following in itertools.takewhile(
                    lambda item: not isinstance(item, AIMessage),
                    messages[index + 1 :],
                )
                if isinstance(following, ToolMessage)
                and following.tool_call_id
                not in {call["id"] for call in message.tool_calls}
                and json.loads(following.content)["metadata"].get("blocked_by")
                == "guard"
            ]
            if isinstance(message, AIMessage)
            else []
        ]
    ]
    usage = UsageTotals()
    for entry in trace:
        usage = usage.plus(UsageTotals.model_validate(entry["usage"]))
    failed_tasks = [
        task for task in snapshot.tasks if task.error and task.result is None
    ]
    review_requests = [
        {
            **pending.value,
            "review_id": pending.value.get("review_id")
            or next(
                (
                    call["id"]
                    for message in reversed(messages)
                    if isinstance(message, AIMessage)
                    for call in message.tool_calls
                    if call["name"] == "request_human_review"
                ),
                None,
            ),
        }
        for task in snapshot.tasks
        for pending in task.interrupts
    ]
    validation = values.get("validation") or {}
    reviews = values.get("reviews", [])
    draft = values.get("scribe_draft")
    if running:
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
    elif draft is not None and draft["status"] == "withheld":
        status = "withheld"
    elif draft is not None or (validation and values["run_mode"] == "validate_only"):
        status = "completed"
    else:
        status = "incomplete"
    return {
        "workflow_id": workflow_id,
        "event_id": values["event_id"],
        "status": status,
        "current_step": ", ".join(trace[-1]["tool_calls"])
        if running and trace and trace[-1]["kind"] == "llm" and trace[-1]["tool_calls"]
        else next(
            (entry["node"] for entry in reversed(trace) if entry["kind"] == "tool"),
            "orchestrator" if trace else None,
        ),
        "pending_review": review_requests[0]
        if review_requests and not failed_tasks and not running
        else None,
        "errors": [
            {"node": task.name, "error": str(task.error)[:500]} for task in failed_tasks
        ],
        "recovered_errors": recovered_errors,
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
