export type WorkflowStatus =
  | 'running'
  | 'failed'
  | 'awaiting_human_review'
  | 'interrupted'
  | 'rejected'
  | 'completed'
  | 'withheld'
  | 'incomplete'

export interface Usage {
  input_tokens: number
  output_tokens: number
  cache_read_tokens: number
  cache_write_tokens: number
  cost_usd: number
  llm_calls: number
}

export interface TraceEntry {
  node: string
  kind: 'llm' | 'tool'
  status: 'succeeded' | 'rejected'
  started_at: string | null
  ended_at: string | null
  retry_count: number
  references: string[]
  tool_calls: string[]
  latency_ms: number | null
  usage: Usage
  message: string | null
}

export interface ValidationFlag {
  code: string
  severity: 'error' | 'warning' | 'info' | 'advisory'
  field: string
  message: string
  detected_by?: string
}

export interface Validation {
  status: 'passed' | 'review' | 'failed'
  flags: ValidationFlag[]
  advisories?: ValidationFlag[]
  review_required?: boolean
  event: Record<string, unknown> | null
}

export interface Candidate {
  product_id: string
  brand_name: string
  strength: string
  disposition: 'selected' | 'viable' | 'rejected'
  matched_attributes: string[]
  mismatched_attributes: string[]
  unstated_attributes?: string[]
  rationale: string
}

export interface RegistrationScope {
  registration_id: string
  product_id: string
  market: string
  authority: string
  registration_status: string
  in_event_scope: boolean
  scope_reason: string
}

export interface ProductResolution {
  status: 'matched' | 'ambiguous' | 'no_match' | 'not_applicable'
  selected_product_id: string | null
  confidence: number | null
  confirmed_by_reviewer: boolean
  rationale: string
  candidates: Candidate[]
  registrations: RegistrationScope[]
}

export interface EvidenceItem {
  evidence_id: string
  source_type: string
  title: string
  authority: string
  status: string
  source_reference: string | null
  excerpt: string
  relevance: string
  retrieval_score: number | null
}

export interface GuidelineRetrieval {
  queries: string[]
  eligible_ids: string[]
  candidate_ids: string[]
  excluded: { evidence_id: string; reason: string }[]
  items: EvidenceItem[]
}

export interface CtdMapping {
  section: string
  rationale: string
  confidence: number
  evidence_ids: string[]
}

export interface ImpactAssessment {
  impact_level: string
  impact_type: string
  domains: string[]
  affected_product_ids: string[]
  affected_registration_ids: string[]
  ctd_sections: CtdMapping[]
  rationale: string
  confidence: number
  recommended_actions: string[]
  unresolved: string[]
  related_events: string[]
  evidence_ids: string[]
  approval_required: boolean
}

export interface Citation {
  evidence_id: string
  quote: string
  start: number
  end: number
}

export interface BriefingClaim {
  text: string
  evidence_ids: string[]
  citation: Citation
}

export interface QaIssue {
  code: string
  message: string
  reference: string | null
  claim_text?: string
  supporting_quote?: string
}

export interface QaAttempt {
  attempt: number
  passed: boolean
  issues: QaIssue[]
}

export interface ScribeDraft {
  status: 'drafted' | 'withheld'
  banner: string | null
  summary: string
  summary_evidence_ids: string[]
  summary_citation: Citation | null
  statements: BriefingClaim[]
  required_actions: BriefingClaim[]
  unresolved_items: string[]
  evidence_ids: string[]
  qa: { passed: boolean; attempts: QaAttempt[] } | null
}

export interface Review {
  review_id?: string
  kind: 'product_resolution' | 'impact_approval'
  decision: 'confirm' | 'deny' | 'unclear'
  reviewer: string
  response: string
  product_id: string | null
  reason: string
  decided_at: string
}

export interface PendingReview {
  review_id: string
  kind: 'product_resolution' | 'impact_approval'
  event_id: string
  summary: string
  points_to_check?: string[]
  question: string
  candidates: {
    product_id: string
    brand_name: string
    active_ingredient: string
    strength: string
    dosage_form: string
  }[]
  clarification: string | null
}

export interface WorkflowState {
  run_mode: string
  validation: Validation | null
  product_resolution: ProductResolution | null
  guideline_retrieval: GuidelineRetrieval | null
  impact_assessment: ImpactAssessment | null
  scribe_draft: ScribeDraft | null
  reviews: Review[]
  qa_rejections: QaAttempt[]
}

export interface WorkflowView {
  workflow_id: string
  event_id: string
  status: WorkflowStatus
  current_step: string | null
  pending_review: PendingReview | null
  errors: { node: string; error: string }[]
  recovered_errors?: { node: string; error: string; at: string }[]
  checkpoint_id: string
  usage: Usage
  trace: TraceEntry[]
  state: WorkflowState
}

export interface WorkflowSummary {
  workflow_id: string
  event_id: string
  status: WorkflowStatus
  current_step: string | null
  awaiting_human_review: boolean
  cost_usd: number
  llm_calls: number
}

export interface Checkpoint {
  checkpoint_id: string
  created_at: string
  step: number | null
  source: string | null
  next_nodes: string[]
  completed_steps: string[]
  awaiting_human_review: boolean
  failed_steps: string[]
}

export interface WorkflowHistory {
  workflow_id: string
  checkpoint_count: number
  checkpoints: Checkpoint[]
}

export interface ReferenceSummary {
  record_counts: Record<string, number>
  events: {
    event_id: string
    title: string | null
    source: string | null
    status: string | null
    document_type: string | null
  }[]
}

export interface DataFile {
  path: string
  relative_path: string
  file_type: 'json' | 'csv' | 'txt'
}

export type Namespace =
  | 'products'
  | 'registrations'
  | 'taxonomy'
  | 'guidelines'
  | 'source_documents'
  | 'events'

export interface IngestionRequest {
  request_id: string
  pre_signed_url: string
  file_type: DataFile['file_type']
  namespace_name: Namespace
}

export interface IngestionResult {
  request_id: string | null
  file_path: string
  file_name: string | null
  file_type: string
  namespace_name: string
  chunk_count: number
  status: 'COMPLETED' | 'FAILED'
  error_detail: string | null
}

export interface ReviewReply {
  review_id: string
  reviewer: string
  response: string
}

export interface UiConfig {
  reviewer_max_length: number
  reviewer_pattern: string
  reviewer_rule: string
  reply_max_length: number
  namespaces: Namespace[]
  approval_gate_enabled: boolean
  approval_required_levels: string[]
  max_review_clarifications: number
}
