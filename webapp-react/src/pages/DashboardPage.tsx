import { Link, useNavigate } from 'react-router-dom'
import { CheckCircle2, CircleDollarSign, FileWarning, Layers, PlayCircle, UserCheck, XCircle } from 'lucide-react'
import { useWorkflowStore } from '../store/workflowStore'
import { PageHeader, StatCard, StatusBadge } from '../components/StatusBadge'
import { stepLabel } from '../components/Progress'

export function DashboardPage() {
  const navigate = useNavigate()
  const workflows = useWorkflowStore((s) => s.workflows)
  const loaded = useWorkflowStore((s) => s.loaded)
  const backendDown = useWorkflowStore((s) => s.backendDown)
  const counts = workflows.reduce<Record<string, number>>((acc, item) => ({ ...acc, [item.status]: (acc[item.status] ?? 0) + 1 }), {})
  const totalCost = workflows.reduce((sum, item) => sum + item.cost_usd, 0)

  return (
    <div className="space-y-5">
      <PageHeader title="Dashboard" subtitle="Every regulatory-impact workflow in the SQLite checkpoint store, newest first.">
        <Link to="/workflows/new" className="btn-primary">
          <PlayCircle size={16} /> New workflow
        </Link>
      </PageHeader>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <StatCard label="Workflows" value={workflows.length} icon={<Layers size={18} />} tone="brand" />
        <StatCard label="Awaiting review" value={counts.awaiting_human_review ?? 0} icon={<UserCheck size={18} />} tone="amber" />
        <StatCard label="Completed" value={counts.completed ?? 0} icon={<CheckCircle2 size={18} />} tone="green" />
        <StatCard label="Briefing withheld" value={counts.withheld ?? 0} icon={<FileWarning size={18} />} tone="orange" />
        <StatCard
          label="Rejected / failed"
          value={(counts.rejected ?? 0) + (counts.failed ?? 0)}
          icon={<XCircle size={18} />}
          tone="red"
        />
        <StatCard label="Total cost" value={`$${totalCost.toFixed(3)}`} icon={<CircleDollarSign size={18} />} />
      </div>
      <div className="card overflow-hidden p-0">
        {!loaded ? (
          <p className="p-6 text-sm text-slate-500">
            {backendDown ? 'Cannot load workflows: the backend is unreachable.' : 'Loading workflows…'}
          </p>
        ) : workflows.length === 0 ? (
          <div className="p-10 text-center">
            <Layers size={28} className="mx-auto text-slate-300" />
            <p className="mt-2 text-sm font-medium text-slate-700">No workflows yet</p>
            <p className="mt-1 text-sm text-slate-500">Load the reference data, then start a workflow.</p>
            <div className="mt-4 flex justify-center gap-2">
              <Link to="/data" className="btn-secondary">
                Load reference data
              </Link>
              <Link to="/workflows/new" className="btn-primary">
                New workflow
              </Link>
            </div>
          </div>
        ) : (
          <table className="w-full border-collapse">
            <thead>
              <tr>
                <th className="table-head pl-5">Event</th>
                <th className="table-head">Status</th>
                <th className="table-head">Last step</th>
                <th className="table-head">Workflow</th>
                <th className="table-head text-right">LLM calls</th>
                <th className="table-head pr-5 text-right">Cost</th>
              </tr>
            </thead>
            <tbody>
              {workflows.map((item) => (
                <tr
                  key={item.workflow_id}
                  onClick={() => navigate(`/workflows/${item.workflow_id}`)}
                  className="cursor-pointer transition-colors hover:bg-brand-50/40"
                >
                  <td className="table-cell pl-5 font-medium text-slate-900">{item.event_id}</td>
                  <td className="table-cell">
                    <StatusBadge status={item.status} />
                  </td>
                  <td className="table-cell text-sm text-slate-600">{item.current_step ? stepLabel(item.current_step) : '—'}</td>
                  <td className="table-cell">
                    <Link
                      to={`/workflows/${item.workflow_id}`}
                      onClick={(event) => event.stopPropagation()}
                      className="font-mono text-xs text-brand-700 hover:underline"
                    >
                      {item.workflow_id}
                    </Link>
                  </td>
                  <td className="table-cell text-right">{item.llm_calls}</td>
                  <td className="table-cell pr-5 text-right">${item.cost_usd.toFixed(4)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
