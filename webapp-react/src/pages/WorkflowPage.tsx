import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { AlertTriangle, History, Loader2, RotateCcw, SearchX } from 'lucide-react'
import { ApiError, api } from '../services/api'
import { useWorkflowStore } from '../store/workflowStore'
import type { ReviewReply, WorkflowStatus, WorkflowView } from '../types/api.types'
import { ReviewForm } from '../components/ReviewForm'
import { ActivityFeed, ProgressTimeline } from '../components/Progress'
import {
  BriefingView,
  EvidenceView,
  HistoryView,
  ImpactView,
  ProductView,
  ReviewsView,
  TraceView,
  ValidationView,
} from '../components/ResultViews'
import { StatusBadge } from '../components/StatusBadge'

const tabs = ['Briefing', 'Validation', 'Product', 'Evidence', 'Impact', 'Reviews & QA', 'Trace', 'Checkpoints'] as const

const pollIntervals: Partial<Record<WorkflowStatus, number>> = {
  running: 1000,
  awaiting_human_review: 4000,
  failed: 5000,
  interrupted: 5000,
}

export function WorkflowPage() {
  const { workflowId = '' } = useParams()
  const refreshList = useWorkflowStore((s) => s.refreshList)
  const [view, setView] = useState<WorkflowView | null>(null)
  const [notFound, setNotFound] = useState(false)
  const [tab, setTab] = useState<(typeof tabs)[number]>('Briefing')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      setView(await api.getWorkflow(workflowId))
      setNotFound(false)
      setError(null)
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 404) setNotFound(true)
      else setError((reason as Error).message)
    }
  }, [workflowId])

  useEffect(() => {
    setView(null)
    setNotFound(false)
    setActionError(null)
    load()
  }, [load])

  const status = view?.status
  useEffect(() => {
    const interval = status ? pollIntervals[status] : undefined
    if (!interval) return
    const timer = window.setInterval(load, interval)
    return () => window.clearInterval(timer)
  }, [status, load])

  useEffect(() => {
    if (status) refreshList()
  }, [status, refreshList])

  const resume = async (reply?: ReviewReply) => {
    setBusy(true)
    setActionError(null)
    try {
      setView(await api.resume(workflowId, reply))
    } catch (reason) {
      setActionError((reason as Error).message)
      await load()
    } finally {
      setBusy(false)
    }
  }

  if (notFound) {
    return (
      <div className="card mx-auto mt-10 max-w-lg text-center">
        <SearchX size={28} className="mx-auto text-slate-400" />
        <h1 className="mt-2 text-lg font-semibold">Workflow not found</h1>
        <p className="mt-1 text-sm text-slate-600">
          No workflow with id <span className="font-mono">{workflowId}</span> exists in the checkpoint store.
        </p>
        <Link to="/" className="btn-secondary mt-4">
          Back to the dashboard
        </Link>
      </div>
    )
  }

  if (!view) {
    return error ? (
      <p className="text-sm text-red-600">{error}</p>
    ) : (
      <div className="flex items-center gap-2 text-sm text-slate-500">
        <Loader2 size={16} className="animate-spin" /> Loading workflow…
      </div>
    )
  }

  const state = view.state
  const resumable = view.status === 'failed' || view.status === 'interrupted'
  const showReview = view.pending_review !== null && view.status === 'awaiting_human_review'

  return (
    <div className="space-y-4">
      <div className="card">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="min-w-0">
            <Link to="/" className="text-xs font-medium text-slate-500 hover:text-brand-700">
              ← Dashboard
            </Link>
            <div className="mt-1 flex items-center gap-3">
              <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{view.event_id}</h1>
              <StatusBadge status={view.status} />
            </div>
            <p className="mt-1 truncate font-mono text-xs text-slate-500">
              {view.workflow_id} · {state.run_mode === 'full' ? 'full assessment' : 'validate only'} · {view.trace.length} steps
            </p>
          </div>
          <div className="grid grid-cols-4 divide-x divide-slate-200 rounded-xl border border-slate-200 bg-slate-50/60">
            {[
              ['LLM calls', view.usage.llm_calls],
              ['Input tokens', view.usage.input_tokens.toLocaleString()],
              ['Cache reads', view.usage.cache_read_tokens.toLocaleString()],
              ['Cost', `$${view.usage.cost_usd.toFixed(4)}`],
            ].map(([label, value]) => (
              <div key={label} className="px-4 py-2 text-right">
                <div className="text-base font-semibold text-slate-900">{value}</div>
                <div className="text-[11px] uppercase tracking-wider text-slate-500">{label}</div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}

      <ProgressTimeline view={view} />

      {view.errors.length > 0 && (
        <div className="card border-red-200 bg-red-50">
          <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-red-800">
            <AlertTriangle size={16} /> The workflow stopped on an error. Completed results are kept in the checkpoint;
            resuming re-runs only the failed step.
          </div>
          {view.errors.map((item, index) => (
            <p key={index} className="font-mono text-xs text-red-700">
              {item.node}: {item.error}
            </p>
          ))}
        </div>
      )}

      {(view.recovered_errors ?? []).length > 0 && view.errors.length === 0 && (
        <div className="card border-slate-200 bg-slate-50">
          <div className="mb-1 flex items-center gap-2 text-sm font-semibold text-slate-700">
            <History size={16} /> Recovered from {view.recovered_errors!.length} earlier failure(s)
          </div>
          {view.recovered_errors!.map((item, index) => (
            <p key={index} className="font-mono text-xs text-slate-600">
              {new Date(item.at).toLocaleString()} · {item.node}: {item.error}
            </p>
          ))}
        </div>
      )}

      {resumable && (
        <div className="space-y-2">
          <button className="btn-primary" disabled={busy} onClick={() => resume()}>
            {busy ? <Loader2 size={16} className="animate-spin" /> : <RotateCcw size={16} />}
            Resume from the last checkpoint
          </button>
          {actionError && <p className="text-sm text-red-700">{actionError}</p>}
        </div>
      )}

      {showReview && (
        <ReviewForm
          key={view.pending_review!.review_id}
          review={view.pending_review!}
          state={state}
          busy={busy}
          error={actionError}
          onSubmit={(reply) => resume(reply)}
        />
      )}

      {actionError && !showReview && !resumable && (
        <div className="card border-red-200 bg-red-50 text-sm text-red-700">{actionError}</div>
      )}

      <div className="grid grid-cols-3 items-start gap-4">
        <div className="card col-span-2 min-w-0">
          <div role="tablist" className="mb-5 flex flex-wrap gap-1 rounded-lg bg-slate-100 p-1">
            {tabs.map((name) => (
              <button
                key={name}
                role="tab"
                aria-selected={tab === name}
                onClick={() => setTab(name)}
                className={`rounded-md px-3 py-1.5 text-sm font-medium transition ${
                  tab === name ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-800'
                }`}
              >
                {name}
              </button>
            ))}
          </div>
          {tab === 'Briefing' && (
            <BriefingView draft={state.scribe_draft} retrieval={state.guideline_retrieval} runMode={state.run_mode} />
          )}
          {tab === 'Validation' && <ValidationView validation={state.validation} />}
          {tab === 'Product' && <ProductView resolution={state.product_resolution} />}
          {tab === 'Evidence' && <EvidenceView retrieval={state.guideline_retrieval} />}
          {tab === 'Impact' && <ImpactView impact={state.impact_assessment} reviews={state.reviews} />}
          {tab === 'Reviews & QA' && <ReviewsView reviews={state.reviews} rejections={state.qa_rejections} />}
          {tab === 'Trace' && <TraceView trace={view.trace} recovered={view.recovered_errors ?? []} />}
          {tab === 'Checkpoints' && <HistoryView workflowId={view.workflow_id} refreshKey={view.checkpoint_id} />}
        </div>
        <div className="sticky top-0 max-h-[calc(100vh-3rem)] overflow-y-auto">
          <ActivityFeed view={view} />
        </div>
      </div>
    </div>
  )
}
