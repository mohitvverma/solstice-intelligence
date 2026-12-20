import { Database, LayoutDashboard, PlayCircle, ShieldCheck } from 'lucide-react'
import { NavLink } from 'react-router-dom'
import { useWorkflowStore } from '../store/workflowStore'
import { stepLabel } from './Progress'
import { StatusBadge } from './StatusBadge'

export function Sidebar() {
  const workflows = useWorkflowStore((s) => s.workflows)
  const backendDown = useWorkflowStore((s) => s.backendDown)

  const links = [
    { to: '/', label: 'Dashboard', Icon: LayoutDashboard },
    { to: '/data', label: 'Reference data', Icon: Database },
    { to: '/workflows/new', label: 'New workflow', Icon: PlayCircle },
  ]

  return (
    <aside className="flex h-screen w-72 shrink-0 flex-col bg-ink-950 text-slate-200">
      <div className="flex items-center gap-3 px-5 pb-5 pt-6">
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-gradient-to-br from-brand-400 to-brand-700 shadow-lg shadow-brand-900/40">
          <ShieldCheck size={18} className="text-white" />
        </div>
        <div>
          <div className="text-[15px] font-semibold leading-tight text-white">Solstice RIA</div>
          <div className="text-xs text-slate-400">Regulatory impact + Scribe</div>
        </div>
      </div>
      <nav className="space-y-0.5 px-3">
        {links.map(({ to, label, Icon }) => (
          <NavLink
            key={to}
            to={to}
            end
            className={({ isActive }) =>
              `flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                isActive ? 'bg-white/10 text-white' : 'text-slate-400 hover:bg-white/5 hover:text-slate-100'
              }`
            }
          >
            <Icon size={16} />
            {label}
          </NavLink>
        ))}
      </nav>
      <div className="mx-5 mt-6 border-t border-white/10" />
      <div className="flex items-center justify-between px-5 pb-2 pt-4">
        <span className="text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-500">Recent workflows</span>
        <span className="rounded-full bg-white/10 px-1.5 text-[11px] text-slate-300">{workflows.length}</span>
      </div>
      <div className="flex-1 space-y-1 overflow-y-auto px-3 pb-4">
        {workflows.length === 0 && <p className="px-2 text-xs text-slate-500">No workflows yet.</p>}
        {workflows.map((item) => (
          <NavLink
            key={item.workflow_id}
            to={`/workflows/${item.workflow_id}`}
            className={({ isActive }) =>
              `block rounded-lg px-3 py-2 transition-colors ${isActive ? 'bg-white/10 ring-1 ring-inset ring-white/10' : 'hover:bg-white/5'}`
            }
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-sm font-medium text-slate-100">{item.event_id}</span>
              <StatusBadge status={item.status} />
            </div>
            <div className="mt-1 truncate text-[11px] text-slate-500">
              {item.current_step ? stepLabel(item.current_step) : 'Starting'} · <span className="font-mono">{item.workflow_id.slice(0, 8)}</span>
            </div>
          </NavLink>
        ))}
      </div>
      <div className="flex items-center gap-2 border-t border-white/10 px-5 py-3 text-xs text-slate-400">
        <span className={`h-2 w-2 rounded-full ${backendDown ? 'bg-red-500' : 'bg-emerald-500'}`} />
        {backendDown ? 'Backend unreachable' : 'Backend connected'}
      </div>
    </aside>
  )
}
