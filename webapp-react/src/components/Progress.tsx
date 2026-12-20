import { Bot, Check, Clock, Loader2, Minus, UserCheck, UserX, Wrench, X } from 'lucide-react'
import { useWorkflowStore } from '../store/workflowStore'
import type { TraceEntry, WorkflowView } from '../types/api.types'

type StageState = 'done' | 'active' | 'waiting' | 'failed' | 'rejected' | 'skipped' | 'pending'

const stageStyles: Record<StageState, { circle: string; icon: JSX.Element; label: string }> = {
  done: { circle: 'bg-emerald-500 text-white', icon: <Check size={14} strokeWidth={3} />, label: 'text-slate-900' },
  active: { circle: 'bg-blue-600 text-white ring-4 ring-blue-100', icon: <Loader2 size={14} className="animate-spin" />, label: 'text-blue-700' },
  waiting: { circle: 'bg-amber-500 text-white ring-4 ring-amber-100', icon: <UserCheck size={14} />, label: 'text-amber-800' },
  failed: { circle: 'bg-red-500 text-white', icon: <X size={14} strokeWidth={3} />, label: 'text-red-700' },
  rejected: { circle: 'bg-rose-600 text-white', icon: <UserX size={14} />, label: 'text-rose-700' },
  skipped: { circle: 'bg-slate-200 text-slate-500', icon: <Minus size={14} strokeWidth={3} />, label: 'text-slate-400' },
  pending: { circle: 'border-2 border-slate-300 bg-white text-slate-400', icon: <span className="h-1.5 w-1.5 rounded-full bg-slate-300" />, label: 'text-slate-500' },
}

type Stage = { label: string; detail: string; state: StageState }

function StageMarker({ stage, compact }: { stage: Stage; compact?: boolean }) {
  const style = stageStyles[stage.state]
  return compact ? (
    <div className="flex items-start gap-2 text-left">
      <span className={`relative z-10 mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full ${style.circle}`}>{style.icon}</span>
      <span className="min-w-0">
        <span className={`block whitespace-nowrap text-[13px] font-medium ${style.label}`}>{stage.label}</span>
        <span className="block text-[11px] leading-snug text-slate-500">{stage.detail}</span>
      </span>
    </div>
  ) : (
    <div className="flex flex-col items-center text-center">
      <span className={`relative z-10 flex h-8 w-8 items-center justify-center rounded-full ${style.circle}`}>{style.icon}</span>
      <span className={`mt-2 text-sm font-medium ${style.label}`}>{stage.label}</span>
      <span className="mt-0.5 text-xs leading-snug text-slate-500">{stage.detail}</span>
    </div>
  )
}

export function ProgressTimeline({ view }: { view: WorkflowView }) {
  const uiConfig = useWorkflowStore((s) => s.uiConfig)
  const { state, status, trace, pending_review: pending } = view
  const last = trace[trace.length - 1]
  const running = status === 'running'
  const activeTools = new Set(running && last?.kind === 'llm' ? last.tool_calls : [])
  const erroredTools = new Set(view.errors.length > 0 && last?.kind === 'llm' ? last.tool_calls : [])
  const finishedRun = ['completed', 'withheld', 'rejected', 'incomplete'].includes(status)
  const validateOnly = state.run_mode === 'validate_only'
  const validation = state.validation
  const resolution = state.product_resolution
  const impact = state.impact_assessment
  const decided = (kind: string) => state.reviews.filter((review) => review.kind === kind && review.decision !== 'unclear').slice(-1)[0]
  const productDecision = decided('product_resolution')
  const approvalDecision = decided('impact_approval')
  const advisoryCount = validation?.advisories?.length ?? 0
  const notReached = validateOnly ? 'not part of a validate-only run' : 'not reached'
  const gateRule =
    uiConfig === null
      ? 'when the assessment needs approval'
      : uiConfig.approval_gate_enabled
        ? `needed for ${uiConfig.approval_required_levels.join(' or ')} impact, rule warnings or advisories`
        : 'approval gate disabled'

  const stageFor = (tool: string, done: boolean, extra?: StageState): StageState => {
    if (erroredTools.has(tool)) return 'failed'
    if (activeTools.has(tool)) return 'active'
    if (extra) return extra
    if (done) return 'done'
    if (finishedRun || validateOnly) return 'skipped'
    return 'pending'
  }
  const withDetail = (stage: Stage): Stage => (stage.state === 'skipped' && !stage.detail ? { ...stage, detail: notReached } : stage)

  const viableCount = (resolution?.candidates ?? []).filter((candidate) => candidate.disposition === 'viable').length
  const productReview: Stage =
    productDecision?.decision === 'deny'
      ? { label: 'Product review', detail: `event rejected by ${productDecision.reviewer}`, state: 'rejected' }
      : pending?.kind === 'product_resolution'
        ? { label: 'Product review', detail: `choose 1 of ${pending.candidates.length} candidates`, state: 'waiting' }
        : activeTools.has('request_human_review') && !impact && resolution?.status === 'ambiguous'
          ? { label: 'Product review', detail: 'reading the reviewer reply', state: 'active' }
          : resolution?.confirmed_by_reviewer
            ? { label: 'Product review', detail: `${resolution.selected_product_id} chosen by ${productDecision?.reviewer ?? 'reviewer'}`, state: 'done' }
            : resolution && resolution.status !== 'ambiguous'
              ? {
                  label: 'Product review',
                  detail: resolution.status === 'matched' ? 'not needed: matched automatically' : `not needed: product ${resolution.status.replace(/_/g, ' ')}`,
                  state: 'skipped',
                }
              : resolution?.status === 'ambiguous' && finishedRun
                ? { label: 'Product review', detail: 'ambiguous product not resolved', state: 'failed' }
                : finishedRun || validateOnly
                  ? { label: 'Product review', detail: '', state: 'skipped' }
                  : {
                      label: 'Product review',
                      detail: resolution?.status === 'ambiguous' ? `${viableCount} candidates fit` : 'only if the product is ambiguous',
                      state: 'pending',
                    }

  const groups = ([
    [
      {
        label: 'Validate event',
        detail: validation
          ? `rules ${validation.status}, ${validation.flags.length} flag(s)${advisoryCount ? ` · ${advisoryCount} advisory` : ''}`
          : 'rule checks + semantic review',
        state: stageFor('validate_event', !!validation, validation?.status === 'failed' ? 'failed' : undefined),
      },
    ],
    [
      {
        label: 'Resolve product',
        detail: resolution
          ? resolution.status === 'ambiguous'
            ? `ambiguous · ${viableCount} candidates`
            : `${resolution.status}${resolution.selected_product_id ? ` · ${resolution.selected_product_id}` : ''}`
          : stageFor('resolve_product', false) === 'skipped'
            ? ''
            : 'catalogue search + model judgement',
        state: stageFor('resolve_product', !!resolution),
      },
      {
        label: 'Retrieve evidence',
        detail: state.guideline_retrieval
          ? `${state.guideline_retrieval.items.length} evidence items`
          : stageFor('retrieve_evidence', false) === 'skipped'
            ? ''
            : 'hybrid search over eligible guidelines',
        state: stageFor('retrieve_evidence', !!state.guideline_retrieval),
      },
    ],
    [productReview],
    [
      {
        label: 'Assess impact',
        detail: impact
          ? `${impact.impact_level} · ${impact.impact_type} · CTD ${impact.ctd_sections.map((mapping) => mapping.section).join(', ') || 'none'}`
          : stageFor('assess_impact', false) === 'skipped'
            ? ''
            : 'level, type, CTD mapping',
        state: stageFor('assess_impact', !!impact),
      },
    ],
    [
      {
        label: 'Impact approval',
        detail: approvalDecision
          ? `${approvalDecision.decision === 'confirm' ? 'approved' : 'rejected'} by ${approvalDecision.reviewer}`
          : impact && !impact.approval_required
            ? 'not required for this assessment'
            : finishedRun || validateOnly
              ? ''
              : gateRule,
        state: activeTools.has('request_human_review') && impact?.approval_required
          ? 'active'
          : pending?.kind === 'impact_approval'
            ? 'waiting'
            : approvalDecision
              ? approvalDecision.decision === 'deny'
                ? 'rejected'
                : 'done'
              : (impact && !impact.approval_required) || finishedRun || validateOnly
                ? 'skipped'
                : 'pending',
      },
    ],
    [
      {
        label: 'Scribe briefing + QA',
        detail: state.scribe_draft
          ? `${state.scribe_draft.status}${state.scribe_draft.qa ? ` after ${state.scribe_draft.qa.attempts.length} QA attempt(s)` : ''}`
          : stageFor('write_briefing', false) === 'skipped'
            ? ''
            : 'grounded draft, verbatim citations, QA review',
        state: stageFor('write_briefing', state.scribe_draft?.status === 'drafted', state.scribe_draft?.status === 'withheld' ? 'failed' : undefined),
      },
    ],
  ] as Stage[][]).map((group) => group.map(withDetail))

  return (
    <div className="card">
      <div className="card-title">Progress</div>
      <ol className="grid grid-cols-6 items-start">
        {groups.map((group, index) => {
          const reached = group.some((stage) => stage.state !== 'pending' && stage.state !== 'skipped')
          return (
            <li key={group[0].label} className="relative px-2">
              {index > 0 && (
                <span className={`absolute right-1/2 top-4 h-0.5 w-full -translate-y-1/2 ${reached ? 'bg-emerald-300' : 'bg-slate-200'}`} />
              )}
              {group.length === 1 ? (
                <StageMarker stage={group[0]} />
              ) : (
                <div className="relative z-10 rounded-xl border border-dashed border-slate-300 bg-white px-2.5 pb-2.5 pt-1.5">
                  <div className="mb-1.5 text-center text-[10px] font-semibold uppercase tracking-wider text-slate-400">run in parallel</div>
                  <div className="space-y-2">
                    {group.map((stage) => (
                      <StageMarker key={stage.label} stage={stage} compact />
                    ))}
                  </div>
                </div>
              )}
            </li>
          )
        })}
      </ol>
    </div>
  )
}

const stepLabels: Record<string, string> = {
  orchestrator: 'Orchestrator',
  validate_event: 'Validate event',
  resolve_product: 'Resolve product',
  retrieve_evidence: 'Retrieve evidence',
  assess_impact: 'Assess impact',
  request_human_review: 'Human review',
  write_briefing: 'Scribe briefing',
}

export const stepLabel = (node: string) =>
  node
    .split(', ')
    .map((name) => stepLabels[name] ?? name.replace(/_/g, ' '))
    .join(' and ')

const describe = (entry: TraceEntry) =>
  entry.kind === 'llm'
    ? entry.tool_calls.length > 0
      ? `Next: ${entry.tool_calls.map(stepLabel).join(' and ')}`
      : 'Finished the workflow'
    : entry.status === 'rejected'
      ? 'Call refused by the workflow guard and corrected (details in the Trace tab)'
      : (entry.message ?? '').split(/(?<=\.)\s/)[0]

export function ActivityFeed({ view }: { view: WorkflowView }) {
  const last = view.trace[view.trace.length - 1]
  return (
    <div className="card min-w-0">
      <div className="mb-3 flex items-baseline justify-between">
        <div className="card-title mb-0">Live activity</div>
        <span className="text-[11px] text-slate-400">newest first</span>
      </div>
      <ol className="relative space-y-3 before:absolute before:bottom-2 before:left-[9px] before:top-2 before:w-px before:bg-slate-200">
        {view.status === 'running' && (
          <li className="relative flex items-center gap-3 text-sm text-blue-700">
            <span className="z-10 flex h-5 w-5 items-center justify-center rounded-full bg-blue-50 ring-1 ring-blue-200">
              <Loader2 size={12} className="animate-spin" />
            </span>
            {last?.kind === 'llm' && last.tool_calls.length > 0
              ? `${last.tool_calls.map(stepLabel).join(' and ')} in progress…`
              : 'Deciding the next step…'}
          </li>
        )}
        {view.status === 'awaiting_human_review' && (
          <li className="relative flex items-center gap-3 text-sm text-amber-700">
            <span className="z-10 flex h-5 w-5 items-center justify-center rounded-full bg-amber-50 ring-1 ring-amber-200">
              <Clock size={12} />
            </span>
            Paused for a human reviewer. The pause is stored in the checkpoint.
          </li>
        )}
        {[...view.trace].reverse().map((entry, index) => (
          <li key={view.trace.length - index} className="relative flex items-start gap-3 text-sm">
            <span
              className={`z-10 mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full ring-1 ${
                entry.kind === 'llm'
                  ? 'bg-brand-50 text-brand-600 ring-brand-200'
                  : entry.status === 'succeeded'
                    ? 'bg-emerald-50 text-emerald-600 ring-emerald-200'
                    : 'bg-red-50 text-red-600 ring-red-200'
              }`}
            >
              {entry.kind === 'llm' ? <Bot size={11} /> : <Wrench size={11} />}
            </span>
            <div className="min-w-0 flex-1">
              <span className="text-xs font-semibold text-slate-800">{entry.kind === 'llm' ? 'Orchestrator' : stepLabel(entry.node)}</span>
              <p className={`text-[13px] leading-snug ${entry.status === 'rejected' ? 'text-red-700' : 'text-slate-600'}`}>{describe(entry)}</p>
            </div>
          </li>
        ))}
      </ol>
    </div>
  )
}
