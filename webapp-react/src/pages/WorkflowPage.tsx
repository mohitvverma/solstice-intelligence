import { useCallback, useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { AlertTriangle, Loader2, RotateCcw } from 'lucide-react'
import { api } from '../services/api'
import { useWorkflowStore } from '../store/workflowStore'
import type { WorkflowView } from '../types/api.types'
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

export function WorkflowPage() {
  const { workflowId = '' } = useParams()
  const refreshList = useWorkflowStore((s) => s.refreshList)
  const [view, setView] = useState<WorkflowView | null>(null)
  const [tab, setTab] = useState<(typeof tabs)[number]>('Briefing')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      setView(await api.getWorkflow(workflowId))
      setError(null)
    } catch (reason) {
      setError(String(reason))
    }
  }, [workflowId])

  useEffect(() => {
    setView(null)
    load()
  }, [load])

  const running = view?.status === 'running'
  useEffect(() => {
    if (!running) return
    const timer = window.setInterval(load, 1000)
    return () => window.clearInterval(timer)
  }, [running, load])

  useEffect(() => {
    if (view && !running) refreshList()
  }, [view?.status, running, refreshList])

  const resume = async (reply?: { reviewer: string; response: string }) => {
    setBusy(true)
    setError(null)
    try {
      setView(await api.resume(workflowId, reply))
    } catch (reason) {
      setError(String(reason))
    } finally {
      setBusy(false)
    }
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

  return (
    <div className="space-y-4">
      <div className="card">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-xl font-semibold">{view.event_id}</h1>
              <StatusBadge status={view.status} />
            </div>
            <p className="mt-1 font-mono text-xs text-slate-500">
              {view.workflow_id} · run mode {state.run_mode} · {view.trace.length} steps
            </p>
          </div>
          <div className="grid grid-cols-4 gap-6 text-right text-xs text-slate-500">
            {[
              ['LLM calls', view.usage.llm_calls],
              ['input tokens', view.usage.input_tokens.toLocaleString()],
              ['cache reads', view.usage.cache_read_tokens.toLocaleString()],
              ['cost', `$${view.usage.cost_usd.toFixed(4)}`],
            ].map(([label, value]) => (
              <div key={label}>
                <div className="text-lg font-semibold text-slate-900">{value}</div>
                {label}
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
            <AlertTriangle size={16} /> The workflow stopped on an error. Completed results are kept in the checkpoint.
          </div>
          {view.errors.map((item, index) => (
            <p key={index} className="font-mono text-xs text-red-700">
              {item.node}: {item.error}
            </p>
          ))}
        </div>
      )}

      {resumable && (
        <button className="btn-primary" disabled={busy} onClick={() => resume()}>
          {busy ? <Loader2 size={16} className="animate-spin" /> : <RotateCcw size={16} />}
          Resume from the last checkpoint
        </button>
      )}

      {view.pending_review && <ReviewForm review={view.pending_review} busy={busy} onSubmit={(reply) => resume(reply)} />}

      <div className="grid grid-cols-3 gap-4">
        <div className="card col-span-2">
          <div className="mb-4 flex flex-wrap gap-1 border-b">
            {tabs.map((name) => (
              <button
                key={name}
                onClick={() => setTab(name)}
                className={`-mb-px border-b-2 px-3 py-1.5 text-sm ${
                  tab === name ? 'border-indigo-600 font-medium text-indigo-700' : 'border-transparent text-slate-500 hover:text-slate-800'
                }`}
              >
                {name}
              </button>
            ))}
          </div>
          {tab === 'Briefing' && <BriefingView draft={state.scribe_draft} retrieval={state.guideline_retrieval} />}
          {tab === 'Validation' && <ValidationView validation={state.validation} />}
          {tab === 'Product' && <ProductView resolution={state.product_resolution} />}
          {tab === 'Evidence' && <EvidenceView retrieval={state.guideline_retrieval} />}
          {tab === 'Impact' && <ImpactView impact={state.impact_assessment} />}
          {tab === 'Reviews & QA' && <ReviewsView reviews={state.reviews} rejections={state.qa_rejections} />}
          {tab === 'Trace' && <TraceView trace={view.trace} />}
          {tab === 'Checkpoints' && <HistoryView workflowId={view.workflow_id} refreshKey={view.checkpoint_id} />}
        </div>
        <ActivityFeed view={view} />
      </div>
    </div>
  )
}
