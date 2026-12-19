import operator
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class WorkflowState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    workflow_id: str
    event_id: str
    run_mode: str
    validation: dict[str, Any] | None
    product_resolution: dict[str, Any] | None
    guideline_retrieval: dict[str, Any] | None
    impact_assessment: dict[str, Any] | None
    reviews: Annotated[list[dict[str, Any]], operator.add]
    qa_rejections: Annotated[list[dict[str, Any]], operator.add]
    scribe_draft: dict[str, Any] | None
