import operator
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class ValidationFlag(TypedDict):
    code: str
    severity: Literal["error", "warning", "info"]
    field: str
    message: str


class ValidationAdvisory(TypedDict):
    code: str
    severity: Literal["advisory"]
    field: str
    message: str
    detected_by: Literal["model"]


class ValidationResult(TypedDict):
    status: Literal["passed", "review", "failed"]
    flags: list[ValidationFlag]
    advisories: list[ValidationAdvisory]
    review_required: bool
    event: dict[str, Any] | None


class ProductCandidate(TypedDict):
    product_id: str
    brand_name: str
    strength: str
    disposition: Literal["selected", "viable", "rejected"]
    matched_attributes: list[str]
    mismatched_attributes: list[str]
    unstated_attributes: list[str]
    rationale: str


class RegistrationScope(TypedDict):
    registration_id: str
    product_id: str
    market: str
    authority: str
    registration_status: str
    in_event_scope: bool
    scope_reason: str


class ProductResolution(TypedDict):
    status: Literal["matched", "ambiguous", "no_match", "not_applicable"]
    selected_product_id: str | None
    confidence: float | None
    confirmed_by_reviewer: bool
    rationale: str
    candidates: list[ProductCandidate]
    registrations: list[RegistrationScope]


class EvidenceExclusion(TypedDict):
    evidence_id: str
    reason: str


class EvidenceItem(TypedDict):
    evidence_id: str
    source_type: Literal["guideline", "source_document", "event_record"]
    title: str
    authority: str
    status: str
    source_reference: str | None
    excerpt: str
    relevance: str
    retrieval_score: float | None


class GuidelineRetrieval(TypedDict):
    queries: list[str]
    eligible_ids: list[str]
    candidate_ids: list[str]
    excluded: list[EvidenceExclusion]
    items: list[EvidenceItem]
    guideline_passages: int
    below_minimum: bool


class CtdSectionMapping(TypedDict):
    section: str
    rationale: str
    confidence: float
    evidence_ids: list[str]


class ImpactAssessment(TypedDict):
    impact_level: Literal["low", "medium", "high", "undetermined"]
    impact_type: Literal["confirmed", "potential", "undetermined"]
    domains: list[str]
    affected_product_ids: list[str]
    affected_registration_ids: list[str]
    ctd_sections: list[CtdSectionMapping]
    rationale: str
    confidence: float
    recommended_actions: list[str]
    unresolved: list[str]
    related_events: list[str]
    evidence_ids: list[str]
    approval_required: bool


class ReviewDecision(TypedDict):
    review_id: str
    kind: Literal["product_resolution", "impact_approval"]
    decision: Literal["confirm", "deny", "unclear"]
    reviewer: str
    response: str
    product_id: str | None
    reason: str
    decided_at: str


class QaIssue(TypedDict):
    code: str
    message: str
    reference: str
    claim_text: str
    supporting_quote: str


class QaAttempt(TypedDict):
    attempt: int
    passed: bool
    issues: list[QaIssue]


class QaOutcome(TypedDict):
    passed: bool
    attempts: list[QaAttempt]


class CitationSpan(TypedDict):
    evidence_id: str
    quote: str
    start: int
    end: int


class CitedClaim(TypedDict):
    text: str
    evidence_ids: list[str]
    citation: CitationSpan


class ScribeDraft(TypedDict):
    status: Literal["drafted", "withheld"]
    banner: str | None
    summary: str
    summary_evidence_ids: list[str]
    summary_citation: CitationSpan | None
    statements: list[CitedClaim]
    required_actions: list[CitedClaim]
    unresolved_items: list[str]
    evidence_ids: list[str]
    qa: QaOutcome | None


class WorkflowState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    workflow_id: str
    event_id: str
    run_mode: Literal["full", "validate_only"]
    validation: ValidationResult | None
    product_resolution: ProductResolution | None
    guideline_retrieval: GuidelineRetrieval | None
    impact_assessment: ImpactAssessment | None
    reviews: Annotated[list[ReviewDecision], operator.add]
    qa_rejections: Annotated[list[QaAttempt], operator.add]
    scribe_draft: ScribeDraft | None
