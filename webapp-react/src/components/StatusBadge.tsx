import type React from 'react'
import type { WorkflowStatus } from '../types/api.types'

const styles: Record<WorkflowStatus, { chip: string; dot: string }> = {
  running: { chip: 'bg-blue-50 text-blue-700 ring-blue-600/20', dot: 'bg-blue-500 animate-pulse' },
  failed: { chip: 'bg-red-50 text-red-700 ring-red-600/20', dot: 'bg-red-500' },
  awaiting_human_review: { chip: 'bg-amber-50 text-amber-800 ring-amber-600/25', dot: 'bg-amber-500 animate-pulse' },
  interrupted: { chip: 'bg-orange-50 text-orange-700 ring-orange-600/20', dot: 'bg-orange-500' },
  rejected: { chip: 'bg-rose-50 text-rose-700 ring-rose-600/20', dot: 'bg-rose-500' },
  completed: { chip: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20', dot: 'bg-emerald-500' },
  withheld: { chip: 'bg-orange-50 text-orange-800 ring-orange-600/25', dot: 'bg-orange-500' },
  incomplete: { chip: 'bg-slate-100 text-slate-700 ring-slate-500/20', dot: 'bg-slate-400' },
}

const explanations: Record<WorkflowStatus, string> = {
  running: 'The workflow is running now',
  failed: 'A step failed; completed results are kept and the run can be resumed',
  awaiting_human_review: 'Paused until a reviewer answers',
  interrupted: 'Stopped between steps; it can be resumed',
  rejected: 'Validation failed or a reviewer rejected it',
  completed: 'Finished with a QA-passed briefing',
  withheld: 'Finished, but the briefing was withheld (impact undetermined or QA could not verify it)',
  incomplete: 'Stopped without an outcome, for example after too many unclear review replies',
}

const labels: Record<WorkflowStatus, string> = {
  running: 'Running',
  failed: 'Failed',
  awaiting_human_review: 'Awaiting review',
  interrupted: 'Interrupted',
  rejected: 'Rejected',
  completed: 'Completed',
  withheld: 'Briefing withheld',
  incomplete: 'Incomplete',
}

export function StatusBadge({ status }: { status: WorkflowStatus }) {
  const style = styles[status] ?? styles.incomplete
  return (
    <span
      title={explanations[status] ?? status}
      className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${style.chip}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${style.dot}`} />
      {labels[status] ?? status}
    </span>
  )
}

export function Pill({ text, tone = 'slate' }: { text: string; tone?: 'slate' | 'green' | 'amber' | 'red' | 'indigo' }) {
  const tones = {
    slate: 'bg-slate-100 text-slate-700 ring-slate-500/15',
    green: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20',
    amber: 'bg-amber-50 text-amber-800 ring-amber-600/25',
    red: 'bg-red-50 text-red-700 ring-red-600/20',
    indigo: 'bg-brand-50 text-brand-700 ring-brand-600/20',
  }
  return <span className={`inline-flex items-center whitespace-nowrap rounded-md px-1.5 py-0.5 text-xs font-medium ring-1 ring-inset ${tones[tone]}`}>{text}</span>
}

export function PageHeader({ title, subtitle, children }: { title: string; subtitle?: string; children?: React.ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{title}</h1>
        {subtitle && <p className="mt-1 max-w-3xl text-sm text-slate-500">{subtitle}</p>}
      </div>
      {children}
    </div>
  )
}

export function StatCard({
  label,
  value,
  icon,
  tone = 'slate',
}: {
  label: string
  value: React.ReactNode
  icon: React.ReactNode
  tone?: 'slate' | 'brand' | 'amber' | 'green' | 'orange' | 'red'
}) {
  const tones = {
    slate: 'bg-slate-100 text-slate-600',
    brand: 'bg-brand-50 text-brand-600',
    amber: 'bg-amber-50 text-amber-600',
    green: 'bg-emerald-50 text-emerald-600',
    orange: 'bg-orange-50 text-orange-600',
    red: 'bg-rose-50 text-rose-600',
  }
  return (
    <div className="card flex items-center gap-3 p-4">
      <div className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-lg ${tones[tone]}`}>{icon}</div>
      <div className="min-w-0">
        <div className="text-[11px] font-semibold uppercase leading-tight tracking-wider text-slate-500">{label}</div>
        <div className="text-xl font-semibold text-slate-900">{value}</div>
      </div>
    </div>
  )
}
