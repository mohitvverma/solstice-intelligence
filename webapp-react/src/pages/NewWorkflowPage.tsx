import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Loader2, Play } from 'lucide-react'
import { api } from '../services/api'
import { useWorkflowStore } from '../store/workflowStore'
import type { ReferenceSummary } from '../types/api.types'
import { PageHeader } from '../components/StatusBadge'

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
      .catch((reason) => setError(String(reason)))
  }, [])

  const start = async () => {
    setStarting(true)
    setError(null)
    try {
      const view = await api.startWorkflow(eventId, runMode)
      await refreshList()
      navigate(`/workflows/${view.workflow_id}`)
    } catch (reason) {
      setError(String(reason))
      setStarting(false)
    }
  }

  const ready = summary !== null && summary.missing_kinds.length === 0 && eventId !== ''
  const selected = summary?.events.find((event) => event.event_id === eventId)

  return (
    <div className="space-y-4">
      <PageHeader title="New workflow" subtitle="Run a regulatory event through validation, product resolution, evidence, impact, review and the Scribe briefing." />
      <div className="card max-w-3xl space-y-4">
        {summary && summary.missing_kinds.length > 0 && (
          <p className="text-sm text-amber-700">
            Reference data is missing ({summary.missing_kinds.join(', ')}).{' '}
            <Link to="/data" className="underline">
              Load it first
            </Link>
            .
          </p>
        )}
        <label className="block text-sm">
          <span className="mb-1 block font-medium text-slate-700">Regulatory event</span>
          <select className="input" value={eventId} onChange={(event) => setEventId(event.target.value)}>
            {summary?.events.map((event) => (
              <option key={event.event_id} value={event.event_id}>
                {event.event_id} · {event.source} · {event.status} · {event.title}
              </option>
            ))}
          </select>
        </label>
        {selected && (
          <p className="text-xs text-slate-500">
            {selected.document_type} issued by {selected.source}, status {selected.status}.
          </p>
        )}
        <fieldset className="text-sm">
          <legend className="mb-1 font-medium text-slate-700">Run mode</legend>
          <div className="flex gap-4">
            {(['full', 'validate_only'] as const).map((mode) => (
              <label key={mode} className="flex items-center gap-2">
                <input type="radio" checked={runMode === mode} onChange={() => setRunMode(mode)} />
                {mode === 'full' ? 'Full assessment' : 'Validate only'}
              </label>
            ))}
          </div>
        </fieldset>
        <button className="btn-primary" disabled={!ready || starting} onClick={start}>
          {starting ? <Loader2 size={16} className="animate-spin" /> : <Play size={16} />}
          Start workflow
        </button>
        {error && <p className="text-sm text-red-600">{error}</p>}
      </div>
    </div>
  )
}
