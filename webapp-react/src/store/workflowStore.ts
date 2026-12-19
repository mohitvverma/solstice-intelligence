import { create } from 'zustand'
import { api } from '../services/api'
import type { WorkflowSummary } from '../types/api.types'

interface WorkflowStore {
  workflows: WorkflowSummary[]
  error: string | null
  refreshList: () => Promise<void>
  setError: (error: string | null) => void
}

export const useWorkflowStore = create<WorkflowStore>((set) => ({
  workflows: [],
  error: null,
  setError: (error) => set({ error }),
  refreshList: async () => {
    try {
      set({ workflows: await api.listWorkflows() })
    } catch (error) {
      set({ error: String(error) })
    }
  },
}))
