import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { FileCheck2, Loader2, Play, ShieldCheck } from 'lucide-react'
import { api } from '../services/api'
import { useWorkflowStore } from '../store/workflowStore'
import type { ReferenceSummary } from '../types/api.types'
import { PageHeader, Pill } from '../components/StatusBadge'

const runModes = [
  {
    value: 'full' as const,
    title: 'Full assessment',
    description: 'Validation, product resolution, evidence, impact, human review and the Scribe briefing.',
    Icon: FileCheck2,
  },
  {
    value: 'validate_only' as const,
    title: 'Validate only',
    description: 'Run the deterministic checks and the semantic review, then stop.',
    Icon: ShieldCheck,
  },
]

export function NewWorkflowPage() {
  const navigate = useNavigate()
  const refreshList = useWorkflowStore((s) => s.refreshList)
  const [summary, setSummary] = useState<ReferenceSummary | null>(null)
  const [eventId, setEventId] = useState('')
  const [runMode, setRunMode] = useState<'full' | 'validate_only'>('full')
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api
      .reference()
      .then((reference) => {
        setSummary(reference)
        setEventId(reference.events[0]?.event_id ?? '')
      })
      .catch((reason) => setError((reason as Error).message))
  }, [])

  const start = async () => {
    setStarting(true)
    setError(null)
    try {
      const view = await api.startWorkflow(eventId, runMode)
      await refreshList()
      navigate(`/workflows/${view.workflow_id}`)
    } catch (reason) {
      setError((reason as Error).message)
      setStarting(false)
    }
  }

  const ready = summary !== null && eventId !== ''

  return (
    <div className="max-w-5xl space-y-5">
      <PageHeader
        title="New workflow"
        subtitle="Run a regulatory event through validation, product resolution, evidence, impact assessment, human review and the Scribe briefing."
      />
      <div className="card">
        <div className="card-title">1 · Regulatory event</div>
        {summary === null ? (
          <Loader2 size={18} className="animate-spin text-slate-400" />
        ) : summary.events.length === 0 ? (
          <p className="text-sm text-slate-500">
            No regulatory events are loaded yet.{' '}
            <Link to="/data" className="font-medium text-brand-700 underline">
              Load data
            </Link>
          </p>
        ) : (
          <div role="radiogroup" aria-label="Regulatory event" className="grid gap-3 md:grid-cols-2">
            {summary.events.map((event) => {
              const selected = event.event_id === eventId
              return (
                <button
                  key={event.event_id}
                  role="radio"
                  aria-checked={selected}
                  onClick={() => setEventId(event.event_id)}
                  className={`rounded-xl border p-4 text-left transition ${
                    selected ? 'border-brand-500 bg-brand-50/60 ring-2 ring-brand-100' : 'border-slate-200 hover:border-slate-300 hover:bg-slate-50'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-sm font-semibold text-slate-900">{event.event_id}</span>
                    <div className="flex gap-1.5">
                      <Pill text={event.source ?? '—'} tone="indigo" />
                      <Pill text={event.status ?? 'unknown'} tone={event.status === 'final' ? 'green' : 'amber'} />
                    </div>
                  </div>
                  <p className="mt-2 text-sm text-slate-800">{event.title}</p>
                  <p className="mt-1 text-xs text-slate-500">{event.document_type?.replace(/_/g, ' ')}</p>
                </button>
              )
            })}
          </div>
        )}
      </div>
      <div className="card">
        <div className="card-title">2 · Run mode</div>
        <div role="radiogroup" aria-label="Run mode" className="grid gap-3 md:grid-cols-2">
          {runModes.map(({ value, title, description, Icon }) => {
            const selected = runMode === value
            return (
              <button
                key={value}
                role="radio"
                aria-checked={selected}
                onClick={() => setRunMode(value)}
                className={`flex gap-3 rounded-xl border p-4 text-left transition ${
                  selected ? 'border-brand-500 bg-brand-50/60 ring-2 ring-brand-100' : 'border-slate-200 hover:border-slate-300 hover:bg-slate-50'
                }`}
              >
                <Icon size={20} className={selected ? 'text-brand-600' : 'text-slate-400'} />
                <span>
                  <span className="block text-sm font-medium text-slate-900">{title}</span>
                  <span className="mt-0.5 block text-xs text-slate-500">{description}</span>
                </span>
              </button>
            )
          })}
        </div>
      </div>
      <div className="flex items-center gap-3">
        <button className="btn-primary px-5" disabled={!ready || starting} onClick={start}>
          {starting ? <Loader2 size={16} className="animate-spin" /> : <Play size={16} />}
          Start workflow
        </button>
        {eventId && <span className="text-sm text-slate-500">Starts {eventId} as {runMode === 'full' ? 'a full assessment' : 'validation only'}.</span>}
      </div>
      {error && <p className="text-sm text-red-600">{error}</p>}
    </div>
  )
}
