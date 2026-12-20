import json
import time
from datetime import UTC, datetime
from typing import Any, Callable

from langchain_core.messages import HumanMessage, SystemMessage
from loguru import logger
from pydantic import BaseModel

from app.core.llm import get_chat_model
from app.core.settings import config_settings
from app.core.token_handler import UsageTotals
from app.prompts.agent_prompts import CORRECTION_PROMPT


def tool_error_content(
    tool: str,
    thread_id: str,
    started: float,
    message: str,
    usage: dict[str, Any] | None,
) -> str:
    return json.dumps(
        {
            "success": False,
            "message": message,
            "data": None,
            "metadata": {
                "tool": tool,
                "thread_id": thread_id,
                "execution_time_ms": int((time.monotonic() - started) * 1000),
                "ended_at": datetime.now(UTC).isoformat(),
                "workflow_finished": False,
                "usage": usage,
            },
        }
    )


async def generate_checked[AnswerT: BaseModel](
    model_key: str,
    system: SystemMessage,
    payload: dict[str, Any],
    schema: type[AnswerT],
    check: Callable[[AnswerT], list[str]] = lambda _: [],
) -> tuple[AnswerT, UsageTotals]:
    model = get_chat_model(model_key).with_structured_output(
        schema, method="json_schema", include_raw=True
    )
    usage = UsageTotals()
    request = payload
    for _ in range(config_settings.LLM_CORRECTION_ATTEMPTS + 1):
        result = await model.ainvoke(
            [system, HumanMessage(content=json.dumps(request, default=str))]
        )
        usage = usage.plus(
            UsageTotals.from_response(
                result["raw"].usage_metadata, getattr(config_settings, model_key)
            )
        )
        answer: AnswerT | None = result["parsed"]
        issues = (
            check(answer)
            if answer is not None
            else [f"the answer did not match the schema: {result.get('parsing_error')}"]
        )
        if not issues:
            return answer, usage
        logger.warning(f"{schema.__name__} rejected | issues={issues}")
        request = {
            **payload,
            "your_previous_answer": answer.model_dump(mode="json") if answer else None,
            "problems_with_previous_answer": issues,
            "instruction": CORRECTION_PROMPT,
        }
    raise ValueError(
        f"{schema.__name__} was still invalid after "
        f"{config_settings.LLM_CORRECTION_ATTEMPTS + 1} attempts: {issues}"
    )
