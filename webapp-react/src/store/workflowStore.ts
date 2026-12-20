import { create } from 'zustand'
import { ApiError, api } from '../services/api'
import type { UiConfig, WorkflowSummary } from '../types/api.types'

interface WorkflowStore {
  workflows: WorkflowSummary[]
  loaded: boolean
  backendDown: boolean
  error: string | null
  uiConfig: UiConfig | null
  refreshList: () => Promise<void>
  loadUiConfig: () => Promise<void>
  setError: (error: string | null) => void
}

export const useWorkflowStore = create<WorkflowStore>((set, get) => ({
  workflows: [],
  loaded: false,
  backendDown: false,
  error: null,
  uiConfig: null,
  setError: (error) => set({ error }),
  refreshList: async () => {
    try {
      const workflows = await api.listWorkflows()
      set({ workflows, loaded: true, backendDown: false, error: null })
      if (get().uiConfig === null) await get().loadUiConfig()
    } catch (error) {
      const unreachable = error instanceof ApiError && error.unreachable
      set({ backendDown: unreachable, error: unreachable ? null : String((error as Error).message) })
    }
  },
  loadUiConfig: async () => {
    try {
      set({ uiConfig: await api.uiConfig() })
    } catch {
      set({ uiConfig: null })
    }
  },
}))
