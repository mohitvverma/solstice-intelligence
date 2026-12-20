import { useEffect } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { WifiOff, X } from 'lucide-react'
import { useWorkflowStore } from './store/workflowStore'
import { Sidebar } from './components/Sidebar'
import { DashboardPage } from './pages/DashboardPage'
import { NewWorkflowPage } from './pages/NewWorkflowPage'
import { ReferencePage } from './pages/ReferencePage'
import { WorkflowPage } from './pages/WorkflowPage'

function App() {
  const error = useWorkflowStore((s) => s.error)
  const backendDown = useWorkflowStore((s) => s.backendDown)
  const setError = useWorkflowStore((s) => s.setError)
  const refreshList = useWorkflowStore((s) => s.refreshList)
  const hasRunning = useWorkflowStore((s) => s.workflows.some((item) => item.status === 'running'))

  useEffect(() => {
    refreshList()
    const timer = window.setInterval(refreshList, hasRunning || backendDown ? 3000 : 10000)
    return () => window.clearInterval(timer)
  }, [refreshList, hasRunning, backendDown])

  return (
    <BrowserRouter>
      <div className="flex h-screen">
        <Sidebar />
        <main className="flex-1 overflow-y-auto p-6">
          {backendDown && (
            <div className="mb-4 flex items-center gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">
              <WifiOff size={16} />
              The backend is unreachable. Showing the last known data; retrying every few seconds.
            </div>
          )}
          {error && (
            <div className="mb-4 flex items-start justify-between rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
              <span>{error}</span>
              <button aria-label="Dismiss error" onClick={() => setError(null)}>
                <X size={14} />
              </button>
            </div>
          )}
          <Routes>
            <Route path="/" element={<DashboardPage />} />
            <Route path="/data" element={<ReferencePage />} />
            <Route path="/workflows/new" element={<NewWorkflowPage />} />
            <Route path="/workflows/:workflowId" element={<WorkflowPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
      </div>
    </BrowserRouter>
  )
}

export default App
