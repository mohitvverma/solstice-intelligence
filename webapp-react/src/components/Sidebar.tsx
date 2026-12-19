import { Database, FileSearch, LayoutDashboard, PlayCircle } from 'lucide-react'
import { NavLink } from 'react-router-dom'
import { useWorkflowStore } from '../store/workflowStore'
import { StatusBadge } from './StatusBadge'

export function Sidebar() {
  const workflows = useWorkflowStore((s) => s.workflows)

  const links = [
    { to: '/', label: 'Dashboard', Icon: LayoutDashboard },
    { to: '/data', label: 'Reference data', Icon: Database },
    { to: '/workflows/new', label: 'New workflow', Icon: PlayCircle },
  ]

  return (
    <aside className="flex h-screen w-72 shrink-0 flex-col bg-slate-900 text-slate-100">
      <div className="border-b border-white/10 px-4 py-4">
        <div className="flex items-center gap-2 text-base font-semibold">
          <FileSearch size={18} className="text-indigo-300" />
          Solstice RIA + Scribe
        </div>
        <p className="mt-1 text-xs text-slate-400">Regulatory impact assessment console</p>
      </div>
      <nav className="space-y-1 px-2 py-3">
        {links.map(({ to, label, Icon }) => (
          <NavLink
            key={to}
            to={to}
            end
            className={({ isActive }) =>
              `flex items-center gap-2 rounded-md px-3 py-2 text-sm ${
                isActive ? 'bg-white/10 text-white' : 'text-slate-300 hover:bg-white/5'
              }`
            }
          >
            <Icon size={16} />
            {label}
          </NavLink>
        ))}
      </nav>
      <div className="px-4 pb-2 pt-3 text-xs uppercase tracking-wide text-slate-400">Recent workflows</div>
      <div className="flex-1 space-y-1 overflow-y-auto px-2 pb-4">
        {workflows.length === 0 && <p className="px-2 text-xs text-slate-500">No workflows yet.</p>}
        {workflows.map((item) => (
          <NavLink
            key={item.workflow_id}
            to={`/workflows/${item.workflow_id}`}
            className={({ isActive }) => `block rounded-md px-3 py-2 ${isActive ? 'bg-white/10' : 'hover:bg-white/5'}`}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-sm font-medium">{item.event_id}</span>
              <StatusBadge status={item.status} />
            </div>
            <div className="mt-1 flex justify-between text-[11px] text-slate-400">
              <span className="truncate">
                {item.workflow_id.slice(0, 8)} · {item.current_step ?? '—'}
              </span>
              <span>${item.cost_usd.toFixed(3)}</span>
            </div>
          </NavLink>
        ))}
      </div>
    </aside>
  )
}
