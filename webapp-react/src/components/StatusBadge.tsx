import type React from 'react'
import type { WorkflowStatus } from '../types/api.types'

const styles: Record<WorkflowStatus, string> = {
  running: 'bg-blue-100 text-blue-700',
  failed: 'bg-red-100 text-red-700',
  awaiting_human_review: 'bg-amber-100 text-amber-800',
  interrupted: 'bg-orange-100 text-orange-700',
  rejected: 'bg-rose-100 text-rose-700',
  completed: 'bg-emerald-100 text-emerald-700',
  incomplete: 'bg-slate-200 text-slate-700',
}

export function StatusBadge({ status }: { status: WorkflowStatus }) {
  return (
    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${styles[status]}`}>
      {status.replace(/_/g, ' ')}
    </span>
  )
}

export function Pill({ text, tone = 'slate' }: { text: string; tone?: 'slate' | 'green' | 'amber' | 'red' | 'indigo' }) {
  const tones = {
    slate: 'bg-slate-100 text-slate-700',
    green: 'bg-emerald-100 text-emerald-700',
    amber: 'bg-amber-100 text-amber-800',
    red: 'bg-red-100 text-red-700',
    indigo: 'bg-indigo-100 text-indigo-700',
  }
  return <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${tones[tone]}`}>{text}</span>
}

export function PageHeader({ title, subtitle, children }: { title: string; subtitle?: string; children?: React.ReactNode }) {
  return (
    <div className="mb-2 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">{title}</h1>
        {subtitle && <p className="mt-0.5 text-sm text-slate-500">{subtitle}</p>}
      </div>
      {children}
    </div>
  )
}
