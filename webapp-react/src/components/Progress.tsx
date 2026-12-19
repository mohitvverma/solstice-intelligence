import { Bot, CheckCircle2, Circle, Clock, Loader2, MinusCircle, UserCheck, Wrench, XCircle } from 'lucide-react'
import type { TraceEntry, WorkflowView } from '../types/api.types'

type StageState = 'done' | 'active' | 'waiting' | 'failed' | 'skipped' | 'pending'

const stageIcon: Record<StageState, JSX.Element> = {
  done: <CheckCircle2 size={20} className="text-emerald-600" />,
  active: <Loader2 size={20} className="animate-spin text-blue-600" />,
  waiting: <UserCheck size={20} className="text-amber-600" />,
  failed: <XCircle size={20} className="text-red-600" />,
  skipped: <MinusCircle size={20} className="text-slate-400" />,
  pending: <Circle size={20} className="text-slate-300" />,
}

export function ProgressTimeline({ view }: { view: WorkflowView }) {
  const { state, status, trace, pending_review: pending } = view
  const last = trace[trace.length - 1]
  const running = status === 'running'
  const activeTools = new Set(running && last?.kind === 'llm' ? last.tool_calls : [])
  const erroredTools = new Set(view.errors.length > 0 && last?.kind === 'llm' ? last.tool_calls : [])
  const finishedRun = ['completed', 'rejected', 'incomplete'].includes(status)
  const validateOnly = state.run_mode === 'validate_only'
  const resolution = state.product_resolution
  const impact = state.impact_assessment
  const approvalReviews = state.reviews.filter((review) => review.kind === 'impact_approval' && review.decision !== 'unclear')

  const stageFor = (tool: string, done: boolean, extra?: StageState): StageState => {
    if (erroredTools.has(tool)) return 'failed'
    if (activeTools.has(tool)) return 'active'
    if (extra) return extra
    if (done) return 'done'
    if (finishedRun || validateOnly) return 'skipped'
    return 'pending'
  }

  const stages: { label: string; detail: string; state: StageState }[] = [
    {
      label: 'Validate event',
      detail: state.validation ? `validation ${state.validation.status}, ${state.validation.flags.length} flag(s)` : 'deterministic checks + semantic review',
      state: stageFor('validate_event', !!state.validation, state.validation?.status === 'failed' ? 'failed' : undefined),
    },
    {
      label: 'Resolve product',
      detail: resolution
        ? `${resolution.status}${resolution.selected_product_id ? ` · ${resolution.selected_product_id}` : ''}${resolution.confirmed_by_reviewer ? ' (reviewer)' : ''}`
        : 'catalogue search + model judgement',
      state: stageFor(
        'resolve_product',
        !!resolution && resolution.status !== 'ambiguous',
        pending?.kind === 'product_resolution' ? 'waiting' : resolution?.status === 'ambiguous' && finishedRun ? 'failed' : undefined
      ),
    },
    {
      label: 'Retrieve evidence',
      detail: state.guideline_retrieval ? `${state.guideline_retrieval.items.length} evidence items` : 'hybrid search over eligible guidelines',
      state: stageFor('retrieve_evidence', !!state.guideline_retrieval),
    },
    {
      label: 'Assess impact',
      detail: impact ? `${impact.impact_level} · ${impact.impact_type} · CTD ${impact.ctd_sections.map((m) => m.section).join(', ') || 'none'}` : 'level, type, CTD mapping',
      state: stageFor('assess_impact', !!impact),
    },
    {
      label: 'Human approval',
      detail: approvalReviews.length
        ? `${approvalReviews[approvalReviews.length - 1].decision} by ${approvalReviews[approvalReviews.length - 1].reviewer}`
        : impact && !impact.approval_required
          ? 'not required'
          : 'required for medium or high impact',
      state:
        pending?.kind === 'impact_approval'
          ? 'waiting'
          : approvalReviews.length
            ? approvalReviews[approvalReviews.length - 1].decision === 'deny'
              ? 'failed'
              : 'done'
            : impact && !impact.approval_required
              ? 'skipped'
              : finishedRun || validateOnly
                ? 'skipped'
                : 'pending',
    },
    {
      label: 'Scribe briefing + QA',
      detail: state.scribe_draft
        ? `${state.scribe_draft.status}${state.scribe_draft.qa ? ` after ${state.scribe_draft.qa.attempts.length} QA attempt(s)` : ''}`
        : 'grounded draft, verbatim citations, QA review',
      state: stageFor('write_briefing', state.scribe_draft?.status === 'drafted', state.scribe_draft?.status === 'withheld' ? 'failed' : undefined),
    },
  ]

  return (
    <div className="card">
      <div className="card-title">Progress</div>
      <ol className="grid grid-cols-6 gap-2">
        {stages.map((stage, index) => (
          <li
            key={stage.label}
            className={`rounded-md border p-3 ${
              stage.state === 'active'
                ? 'border-blue-300 bg-blue-50'
                : stage.state === 'waiting'
                  ? 'border-amber-300 bg-amber-50'
                  : stage.state === 'failed'
                    ? 'border-red-200 bg-red-50'
                    : 'bg-white'
            }`}
          >
            <div className="flex items-center gap-2">
              {stageIcon[stage.state]}
              <span className="text-xs text-slate-400">{index + 1}</span>
            </div>
            <div className="mt-2 text-sm font-medium">{stage.label}</div>
            <div className="mt-1 text-xs text-slate-500">{stage.detail}</div>
          </li>
        ))}
      </ol>
    </div>
  )
}

const describe = (entry: TraceEntry) =>
  entry.kind === 'llm'
    ? entry.tool_calls.length > 0
      ? `Orchestrator decided to call ${entry.tool_calls.join(' + ')}`
      : 'Orchestrator finished: no further tool call'
    : entry.message ?? ''

export function ActivityFeed({ view }: { view: WorkflowView }) {
  const last = view.trace[view.trace.length - 1]
  return (
    <div className="card">
      <div className="card-title">Live activity</div>
      <ol className="space-y-2">
        {view.status === 'running' && (
          <li className="flex items-center gap-2 text-sm text-blue-700">
            <Loader2 size={15} className="animate-spin" />
            {last?.kind === 'llm' && last.tool_calls.length > 0
              ? `Running ${last.tool_calls.join(' + ')}…`
              : 'Orchestrator is deciding the next step…'}
          </li>
        )}
        {view.status === 'awaiting_human_review' && (
          <li className="flex items-center gap-2 text-sm text-amber-700">
            <Clock size={15} /> Paused for a human reviewer. The pause is stored in the checkpoint.
          </li>
        )}
        {[...view.trace].reverse().map((entry, index) => (
          <li key={view.trace.length - index} className="flex items-start gap-2 text-sm">
            <span className="mt-0.5">
              {entry.kind === 'llm' ? (
                <Bot size={15} className="text-indigo-500" />
              ) : entry.status === 'succeeded' ? (
                <Wrench size={15} className="text-emerald-600" />
              ) : (
                <Wrench size={15} className="text-red-500" />
              )}
            </span>
            <div className="flex-1">
              <span className="font-mono text-xs text-slate-500">
                #{view.trace.length - index} {entry.node}
              </span>{' '}
              <span className={entry.status === 'rejected' ? 'text-red-700' : 'text-slate-800'}>{describe(entry)}</span>
            </div>
            <span className="whitespace-nowrap text-xs text-slate-400">
              {entry.latency_ms !== null ? `${(entry.latency_ms / 1000).toFixed(1)}s` : ''}
              {entry.usage.cost_usd > 0 ? ` · $${entry.usage.cost_usd.toFixed(4)}` : ''}
            </span>
          </li>
        ))}
      </ol>
    </div>
  )
}
