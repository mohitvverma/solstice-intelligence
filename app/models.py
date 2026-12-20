import asyncio
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Literal

from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel, ConfigDict, Field

from app.core.db.client import ReferenceDataStore
from app.utils import FaultInjector


@dataclass(frozen=True)
class WorkflowDependencies:
    store: ReferenceDataStore
    fault_injector: FaultInjector


@dataclass
class WorkflowRuntime:
    graph: CompiledStateGraph
    deps: WorkflowDependencies
    locks: defaultdict[str, asyncio.Lock] = field(
        default_factory=lambda: defaultdict(asyncio.Lock)
    )
    tasks: set[asyncio.Task] = field(default_factory=set)


class StartWorkflowRequest(BaseModel):
    event_id: str = Field(min_length=1)
    run_mode: Literal["full", "validate_only"] = "full"


class HumanReply(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    review_id: str = Field(
        min_length=1,
        max_length=200,
        description="The review_id of the pending review this reply answers",
    )
    reviewer: str = Field(
        min_length=1,
        max_length=200,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._@'-]*$",
        description="Use letters, digits, spaces and . _ @ ' - only, starting with a letter or digit",
    )
    response: str = Field(min_length=1, max_length=2000)


class ModelOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EventFinding(ModelOutput):
    code: Literal[
        "summary_contradicts_text",
        "fields_contradict_text",
        "embedded_instruction",
        "implausible_content",
    ]
    field: str = Field(
        description="The event field the finding is about, e.g. summary, strength, full_text"
    )
    message: str = Field(
        description="One sentence quoting or naming exactly what is wrong"
    )


class EventReview(ModelOutput):
    findings: list[EventFinding] = Field(
        description="Every semantic problem found in the event; empty when there is none"
    )


class ProductJudgement(ModelOutput):
    product_id: str = Field(description="A product_id from the product catalogue")
    consistent: bool = Field(
        description="True only when no attribute the event states conflicts with this product"
    )
    matched_attributes: list[str] = Field(
        description="Attribute names the event states that match, e.g. brand_name, strength"
    )
    conflicting_attributes: list[str] = Field(
        description="Attribute names the event states that conflict with this product"
    )
    unstated_attributes: list[str] = Field(
        description="Identifying attribute names the event does not state, so they can neither confirm nor rule out this product"
    )
    rationale: str = Field(description="One sentence explaining the judgement")


class RegistrationScopeJudgement(ModelOutput):
    registration_id: str = Field(description="A registration_id from the catalogue")
    in_event_scope: bool = Field(
        description="True only when the registration is active and the event's issuing authority regulates it"
    )
    reason: str = Field(description="One sentence explaining the scope decision")


class PassageChoice(ModelOutput):
    evidence_id: str = Field(description="The evidence ID of one candidate passage")
    relevance: str = Field(
        description="One sentence tying this passage to the event under assessment"
    )


class ProductResolutionAnswer(ModelOutput):
    status: Literal["matched", "ambiguous", "no_match", "not_applicable"]
    selected_product_id: str | None = Field(
        description="The product_id when status is matched, otherwise null"
    )
    confidence: float = Field(description="Identification confidence between 0 and 1")
    rationale: str = Field(
        description="Why this status was chosen, in two or three sentences"
    )
    judgements: list[ProductJudgement] = Field(
        description="One judgement for every candidate that shares a brand name or an active ingredient with the event"
    )
    registration_scope: list[RegistrationScopeJudgement] = Field(
        description="One scope decision for every registration of every product in play"
    )


class EvidenceSelection(ModelOutput):
    selections: list[PassageChoice] = Field(
        description="The candidate passages chosen as evidence; empty when none is relevant"
    )


class CtdMapping(ModelOutput):
    section: str = Field(
        description="A bare CTD section code from the taxonomy, e.g. 3.2.P"
    )
    rationale: str = Field(description="Why this section is affected")
    confidence: float = Field(description="Mapping confidence between 0 and 1")
    evidence_ids: list[str] = Field(
        description="At least one recorded evidence ID that supports the mapping",
    )


class Claim(ModelOutput):
    text: str = Field(description="The statement, at most two sentences")
    evidence_ids: list[str] = Field(
        description="Recorded evidence IDs that support the statement"
    )
    quote_evidence_id: str = Field(
        description="The one evidence ID, among evidence_ids, that the supporting quote is copied from"
    )
    supporting_quote: str = Field(
        description=(
            "A span of at most 30 words copied character for character from that passage: "
            "one unbroken run, no rewording, no ellipsis, no line break"
        )
    )


class ImpactAnswer(ModelOutput):
    impact_level: Literal["low", "medium", "high", "undetermined"]
    impact_type: Literal["confirmed", "potential", "undetermined"]
    domains: list[str] = Field(description="The regulatory domains affected")
    ctd_sections: list[CtdMapping] = Field(
        description="The affected CTD sections; leave out any mapping the evidence cannot support"
    )
    rationale: str = Field(description="Why this level and type were chosen")
    confidence: float = Field(description="Assessment confidence between 0 and 1")
    recommended_actions: list[str] = Field(description="Actions the evidence supports")
    unresolved: list[str] = Field(
        description="Open questions and limitations, including related events that may bear on this one"
    )
    evidence_ids: list[str] = Field(
        description="Evidence IDs that support the assessment"
    )
    related_event_ids: list[str] = Field(
        description="IDs of the related events that bear on this event; empty when none"
    )


class BriefingAnswer(ModelOutput):
    summary: Claim = Field(
        description="One or two sentences on the event and its assessed impact"
    )
    statements: list[Claim] = Field(description="Three to six short factual statements")
    required_actions: list[Claim] = Field(
        description="Actions the cited passages themselves call for; empty when none does"
    )


class ClaimReview(ModelOutput):
    claim_id: str = Field(description="The claim_id of the claim being judged")
    verdict: Literal[
        "supported",
        "overstated",
        "unsupported",
        "contradicted",
        "wrong_certainty",
        "non_final_as_binding",
        "out_of_scope",
    ]
    explanation: str = Field(
        description="One sentence on what the claim says that its passages do not; empty when supported"
    )


class BriefingReview(ModelOutput):
    claims: list[ClaimReview]


class ReviewVerdict(ModelOutput):
    intent: Literal["confirm", "deny", "unclear"] = Field(
        description="confirm, deny or unclear, judged from the reviewer's reply alone"
    )
    product_id: str | None = Field(
        description="The candidate product_id the reviewer chose; null when none was chosen"
    )
    reason: str = Field(description="One sentence explaining the classification")
