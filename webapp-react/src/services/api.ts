import type {
  DataFile,
  IngestionRequest,
  IngestionResult,
  ReferenceSummary,
  WorkflowHistory,
  WorkflowSummary,
  WorkflowView,
} from '../types/api.types'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...init,
    headers: { 'content-type': 'application/json', ...(init?.headers ?? {}) },
  })
  const body = await response.text()
  if (!response.ok) {
    let detail: unknown = body
    try {
      detail = (JSON.parse(body) as { detail?: unknown }).detail ?? body
    } catch {
      detail = body
    }
    throw new Error(
      `${response.status} ${response.statusText}: ${typeof detail === 'string' ? detail : JSON.stringify(detail)}`
    )
  }
  return JSON.parse(body) as T
}

export const api = {
  health: () => request<{ status: string }>('/health'),
  reference: () => request<ReferenceSummary>('/reference'),
  dataFiles: () => request<DataFile[]>('/ingestion/files'),
  ingest: (requests: IngestionRequest[]) =>
    request<IngestionResult[]>('/ingestion/ingest', {
      method: 'POST',
      body: JSON.stringify(requests),
    }),
  listWorkflows: () => request<WorkflowSummary[]>('/workflows'),
  getWorkflow: (workflowId: string) => request<WorkflowView>(`/workflows/${workflowId}`),
  history: (workflowId: string) => request<WorkflowHistory>(`/workflows/${workflowId}/history`),
  startWorkflow: (eventId: string, runMode: 'full' | 'validate_only') =>
    request<WorkflowView>('/workflows', {
      method: 'POST',
      body: JSON.stringify({ event_id: eventId, run_mode: runMode }),
    }),
  resume: (workflowId: string, reply?: { reviewer: string; response: string }) =>
    request<WorkflowView>(`/workflows/${workflowId}/resume`, {
      method: 'POST',
      body: reply ? JSON.stringify(reply) : undefined,
    }),
}
