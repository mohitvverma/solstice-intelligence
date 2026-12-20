import json
from typing import Any, Literal

import botocore.exceptions
from langchain.agents.middleware.model_retry import ModelRetryMiddleware
from langchain.agents.middleware.tool_error import ToolErrorMiddleware
from langchain.agents.middleware.tool_retry import ToolRetryMiddleware
from langchain.agents.middleware.types import ModelRequest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import ToolException
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.errors import NodeTimeoutError
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.prebuilt.tool_node import ToolInvocationError
from langgraph.types import Command, RetryPolicy, TimeoutPolicy
from loguru import logger

from app.core.llm import get_chat_model, get_system_message
from app.core.settings import config_settings
from app.core.token_handler import UsageTotals
from app.models import WorkflowDependencies
from app.prompts.agent_prompts import ORCHESTRATOR_PROMPT
from app.state_schema import WorkflowState
from app.tools import ALL_TOOLS


async def guard(state: WorkflowState) -> Command[Literal["tools", "model"]]:
    last = state["messages"][-1]
    validation = state.get("validation")
    resolution = state.get("product_resolution")
    retrieval = state.get("guideline_retrieval")
    impact = state.get("impact_assessment")
    decided = {
        review["kind"]: review
        for review in state.get("reviews", [])
        if review["decision"] != "unclear"
    }
    recorded_evidence = sorted(
        item["evidence_id"] for item in (retrieval or {}).get("items", [])
    )
    unclear_counts = {
        kind: sum(
            review["kind"] == kind and review["decision"] == "unclear"
            for review in state.get("reviews", [])
        )
        for kind in ("product_resolution", "impact_approval")
    }
    clarifications_exhausted = [
        kind
        for kind, count in unclear_counts.items()
        if kind not in decided and count > config_settings.MAX_REVIEW_CLARIFICATIONS
    ]
    finished = validation is not None and (
        validation["status"] == "failed"
        or state["run_mode"] == "validate_only"
        or any(review["decision"] == "deny" for review in decided.values())
        or state.get("scribe_draft") is not None
        or bool(clarifications_exhausted)
    )
    blocked: dict[str, str] = {}
    for call in last.tool_calls:
        name, args = call["name"], call["args"]
        repeats = sum(
            prior["name"] == name and prior["args"] == args
            for message in state["messages"][:-1]
            if isinstance(message, AIMessage)
            for prior in message.tool_calls
        )
        if name not in {item.name for item in ALL_TOOLS}:
            blocked[call["id"]] = (
                f"there is no tool named {name}; the tools are {[item.name for item in ALL_TOOLS]}"
            )
        elif finished:
            blocked[call["id"]] = (
                "the workflow is finished; do not call any more tools"
                + (
                    f". The reviewer left {clarifications_exhausted} unsettled after "
                    f"{config_settings.MAX_REVIEW_CLARIFICATIONS} clarifications; report that the decision is still open"
                    if clarifications_exhausted
                    else ""
                )
            )
        elif len(last.tool_calls) > 1 and (
            "request_human_review" in [other["name"] for other in last.tool_calls]
            or [other["name"] for other in last.tool_calls].count(name) > 1
        ):
            blocked[call["id"]] = (
                "request_human_review pauses the workflow and must be called alone, and a tool "
                "can be called only once per turn"
            )
        elif repeats >= config_settings.TOOL_MAX_REPEATED_CALLS:
            blocked[call["id"]] = (
                f"{name} was already called {repeats} times with these exact arguments; "
                "change the arguments or use the results you have"
            )
        elif args.get("event_id") != state["event_id"]:
            blocked[call["id"]] = (
                f"event_id must be {state['event_id']}, the event under assessment"
            )
        elif name != "validate_event" and validation is None:
            blocked[call["id"]] = "call validate_event first"
        elif name == "validate_event" and validation is not None:
            blocked[call["id"]] = "the event is already validated"
        elif name == "resolve_product" and impact is not None:
            blocked[call["id"]] = (
                "the impact assessment is recorded; the product resolution can no longer change"
            )
        elif name == "resolve_product" and "product_resolution" in decided:
            if resolution["confirmed_by_reviewer"]:
                blocked[call["id"]] = (
                    "the reviewer's product choice is already recorded"
                )
            elif (
                args.get("reviewer_product_id")
                != decided["product_resolution"]["product_id"]
            ):
                blocked[call["id"]] = (
                    f"the reviewer chose {decided['product_resolution']['product_id']}; "
                    "pass it as reviewer_product_id"
                )
        elif name == "resolve_product" and args.get("reviewer_product_id") is not None:
            blocked[call["id"]] = (
                "no reviewer has chosen a product; reviewer_product_id must be null"
            )
        elif name == "resolve_product" and resolution is not None:
            blocked[call["id"]] = "the product resolution is already recorded" + (
                "; it is ambiguous, so call request_human_review"
                if resolution["status"] == "ambiguous"
                else ""
            )
        elif name == "retrieve_evidence" and retrieval is not None:
            blocked[call["id"]] = "the evidence is already recorded"
        elif name == "request_human_review" and not args.get("points_to_check"):
            blocked[call["id"]] = (
                "give points_to_check: two to five checks the reviewer should make, each tied to a recorded result"
            )
        elif (
            name == "request_human_review" and args.get("kind") == "product_resolution"
        ):
            viable = sorted(
                item["product_id"]
                for item in (resolution or {}).get("candidates", [])
                if item["disposition"] == "viable"
            )
            if resolution is None or resolution["status"] != "ambiguous":
                blocked[call["id"]] = (
                    "no ambiguous product resolution is waiting for a reviewer"
                )
            elif "product_resolution" in decided:
                blocked[call["id"]] = "the reviewer already decided the product"
            elif sorted(args.get("candidate_product_ids", [])) != viable:
                blocked[call["id"]] = (
                    f"candidate_product_ids must be the viable candidates {viable}"
                )
        elif name == "request_human_review":
            if impact is None or not impact["approval_required"]:
                blocked[call["id"]] = "no impact assessment is waiting for approval"
            elif "impact_approval" in decided:
                blocked[call["id"]] = (
                    "the reviewer already decided the impact assessment"
                )
        elif name == "assess_impact":
            expected = {
                "validation_status": validation["status"],
                "validation_advisories": sorted(
                    item["code"] for item in validation.get("advisories", [])
                ),
                "product_status": (resolution or {}).get("status"),
                "product_id": (resolution or {}).get("selected_product_id"),
                "product_confirmed_by_reviewer": (resolution or {}).get(
                    "confirmed_by_reviewer"
                ),
                "registration_ids": sorted(
                    item["registration_id"]
                    for item in (resolution or {}).get("registrations", [])
                    if item["in_event_scope"]
                ),
                "evidence_ids": recorded_evidence,
            }
            if impact is not None:
                blocked[call["id"]] = "the impact assessment is already recorded"
            elif resolution is None or retrieval is None:
                blocked[call["id"]] = (
                    "resolve_product and retrieve_evidence must both be recorded first"
                )
            elif resolution["status"] == "ambiguous":
                blocked[call["id"]] = (
                    "the product is ambiguous; a reviewer must settle it first"
                )
            elif {
                key: sorted(args.get(key) or [])
                if key.endswith("_ids") or key == "validation_advisories"
                else args.get(key)
                for key in expected
            } != expected:
                blocked[call["id"]] = f"pass the recorded values: {expected}"
        elif name == "write_briefing":
            expected = {
                "evidence_ids": recorded_evidence,
                "impact_level": (impact or {}).get("impact_level"),
                "impact_type": (impact or {}).get("impact_type"),
                "ctd_sections": sorted(
                    mapping["section"]
                    for mapping in (impact or {}).get("ctd_sections", [])
                ),
                "unresolved_items": (impact or {}).get("unresolved"),
            }
            if impact is None:
                blocked[call["id"]] = "assess_impact must be recorded first"
            elif impact["approval_required"] and "impact_approval" not in decided:
                blocked[call["id"]] = (
                    "the impact assessment needs a reviewer's approval first"
                )
            elif {
                key: sorted(args.get(key) or [])
                if key in ("evidence_ids", "ctd_sections")
                else args.get(key)
                for key in expected
            } != expected:
                blocked[call["id"]] = f"pass the recorded values: {expected}"
    if not blocked:
        return Command(goto="tools")
    logger.warning(f"[{state['workflow_id']}] guard refused tool calls | {blocked}")
    return Command(
        update={
            "messages": [
                AIMessage(
                    content=last.content,
                    tool_calls=[
                        call for call in last.tool_calls if call["id"] not in blocked
                    ],
                    id=last.id,
                    usage_metadata=last.usage_metadata,
                    response_metadata=last.response_metadata,
                ),
                *(
                    ToolMessage(
                        content=json.dumps(
                            {
                                "success": False,
                                "message": f"Refused by the workflow guard: {blocked[call['id']]}",
                                "data": None,
                                "metadata": {
                                    "tool": call["name"],
                                    "blocked_by": "guard",
                                    "workflow_finished": finished,
                                },
                            }
                        ),
                        tool_call_id=call["id"],
                        name=call["name"],
                        status="error",
                    )
                    for call in last.tool_calls
                    if call["id"] in blocked
                ),
            ]
        },
        goto="tools" if len(blocked) < len(last.tool_calls) else "model",
    )


def create_graph(checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    transient = (
        ConnectionError,
        TimeoutError,
        botocore.exceptions.ConnectionError,
        botocore.exceptions.ReadTimeoutError,
    )
    model_retry = ModelRetryMiddleware(
        max_retries=config_settings.MODEL_RETRY_MAX_RETRIES,
        retry_on=transient,
        on_failure="error",
        initial_delay=config_settings.RETRY_INITIAL_DELAY_SECONDS,
    )
    tool_retry = ToolRetryMiddleware(
        max_retries=config_settings.TOOL_RETRY_MAX_RETRIES,
        retry_on=transient,
        on_failure="error",
        initial_delay=config_settings.RETRY_INITIAL_DELAY_SECONDS,
    )
    tool_errors = ToolErrorMiddleware(
        on_error=lambda exc, request: (
            json.dumps(
                {
                    "success": False,
                    "message": f"Tool execution failed ({type(exc).__name__}): {exc}",
                    "data": None,
                    "metadata": {"tool": request.tool_call["name"]},
                }
            )
            if isinstance(exc, ToolInvocationError)
            else str(exc)
            if isinstance(exc, ToolException)
            else None
        )
    )

    async def ainvoke_model(state: WorkflowState) -> dict[str, Any]:
        response = await model_retry.awrap_model_call(
            ModelRequest(
                model=get_chat_model("CHAT_MODEL_NAME"),
                messages=state["messages"],
                system_message=get_system_message(ORCHESTRATOR_PROMPT),
                tools=ALL_TOOLS,
            ),
            lambda request: request.model.bind_tools(request.tools).ainvoke(
                [request.system_message, *request.messages]
            ),
        )
        usage = UsageTotals.from_response(
            response.usage_metadata, config_settings.CHAT_MODEL_NAME
        )
        logger.info(
            f"[{state['workflow_id']}] model | tool_calls={[call['name'] for call in response.tool_calls]} "
            f"in={usage.input_tokens} out={usage.output_tokens} cache_read={usage.cache_read_tokens} "
            f"cost_usd={usage.cost_usd:.6f}"
        )
        return {"messages": [response]}

    async def acall_tool(request: Any, execute: Any) -> Any:
        failed = 0

        async def attempt(call: Any) -> Any:
            nonlocal failed
            try:
                return await execute(call)
            except transient:
                failed += 1
                raise

        try:
            result = await tool_errors.awrap_tool_call(
                request, lambda call: tool_retry.awrap_tool_call(call, attempt)
            )
        except transient as exc:
            raise ConnectionError(f"{exc} [attempts={failed}]") from exc
        if failed and isinstance(result, Command):
            message = result.update["messages"][0]
            envelope = json.loads(message.content)
            envelope["metadata"]["retries"] = failed
            message.content = json.dumps(envelope)
        return result

    agent = StateGraph(WorkflowState, context_schema=WorkflowDependencies)
    agent.set_node_defaults(
        timeout=TimeoutPolicy(run_timeout=config_settings.NODE_TIMEOUT_SECONDS),
        retry_policy=RetryPolicy(
            retry_on=NodeTimeoutError,
            max_attempts=config_settings.NODE_TIMEOUT_RETRY_ATTEMPTS,
            initial_interval=config_settings.RETRY_INITIAL_DELAY_SECONDS,
        ),
    )
    agent.add_node("model", ainvoke_model)
    agent.add_node("guard", guard)
    agent.add_node(
        "tools",
        ToolNode(
            ALL_TOOLS,
            handle_tool_errors=False,
            awrap_tool_call=acall_tool,
        ),
    )
    agent.add_edge(START, "model")
    agent.add_conditional_edges("model", tools_condition, {"tools": "guard", END: END})
    agent.add_edge("tools", "model")
    compiled = agent.compile(checkpointer=checkpointer)
    logger.info(f"Workflow graph compiled | tools={[item.name for item in ALL_TOOLS]}")
    return compiled
