import { Link } from 'react-router-dom'
import { PlayCircle } from 'lucide-react'
import { useWorkflowStore } from '../store/workflowStore'
import { PageHeader, StatusBadge } from '../components/StatusBadge'

export function DashboardPage() {
  const workflows = useWorkflowStore((s) => s.workflows)
  const counts = workflows.reduce<Record<string, number>>((acc, item) => ({ ...acc, [item.status]: (acc[item.status] ?? 0) + 1 }), {})
  const totalCost = workflows.reduce((sum, item) => sum + item.cost_usd, 0)

  return (
    <div className="space-y-4">
      <PageHeader title="Dashboard" subtitle="Every workflow in the SQLite checkpoint store.">
        <Link to="/workflows/new" className="btn-primary">
          <PlayCircle size={16} /> New workflow
        </Link>
      </PageHeader>
      <div className="grid grid-cols-5 gap-3">
        {[
          ['Workflows', workflows.length],
          ['Awaiting review', counts.awaiting_human_review ?? 0],
          ['Completed', counts.completed ?? 0],
          ['Rejected / failed', (counts.rejected ?? 0) + (counts.failed ?? 0)],
          ['Total cost', `$${totalCost.toFixed(3)}`],
        ].map(([label, value]) => (
          <div key={label} className="card">
            <div className="text-xs uppercase text-slate-500">{label}</div>
            <div className="mt-1 text-2xl font-semibold">{value}</div>
          </div>
        ))}
      </div>
      <div className="card">
        {workflows.length === 0 ? (
          <p className="text-sm text-slate-500">
            No workflows yet. Load the reference data, then start a workflow.
          </p>
        ) : (
          <table className="w-full border-collapse">
            <thead>
              <tr>
                <th className="table-head">Workflow</th>
                <th className="table-head">Event</th>
                <th className="table-head">Status</th>
                <th className="table-head">Last step</th>
                <th className="table-head">LLM calls</th>
                <th className="table-head">Cost</th>
              </tr>
            </thead>
            <tbody>
              {workflows.map((item) => (
                <tr key={item.workflow_id} className="hover:bg-slate-50">
                  <td className="table-cell">
                    <Link to={`/workflows/${item.workflow_id}`} className="font-mono text-xs text-indigo-700 hover:underline">
                      {item.workflow_id}
                    </Link>
                  </td>
                  <td className="table-cell">{item.event_id}</td>
                  <td className="table-cell">
                    <StatusBadge status={item.status} />
                  </td>
                  <td className="table-cell font-mono text-xs">{item.current_step ?? '—'}</td>
                  <td className="table-cell">{item.llm_calls}</td>
                  <td className="table-cell">${item.cost_usd.toFixed(4)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
