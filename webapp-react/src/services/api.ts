import type {
  DataFile,
  IngestionRequest,
  IngestionResult,
  ReferenceSummary,
  ReviewReply,
  UiConfig,
  WorkflowHistory,
  WorkflowSummary,
  WorkflowView,
} from '../types/api.types'

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly unreachable: boolean
  ) {
    super(message)
  }
}

const describeDetail = (detail: unknown): string => {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail
      .map((item: { loc?: unknown[]; msg?: string }) => {
        const field = (item.loc ?? []).filter((part) => part !== 'body').join('.')
        return field ? `${field}: ${item.msg}` : String(item.msg)
      })
      .join('; ')
  }
  return JSON.stringify(detail)
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      ...init,
      headers: { 'content-type': 'application/json', ...(init?.headers ?? {}) },
    })
  } catch {
    throw new ApiError('The backend is unreachable. Check that the API server is running.', 0, true)
  }
  const body = await response.text()
  if (!response.ok) {
    let detail: unknown = body
    try {
      detail = (JSON.parse(body) as { detail?: unknown }).detail ?? body
    } catch {
      detail = body
    }
    if (response.status === 503 && detail === 'backend_unreachable') {
      throw new ApiError('The backend is unreachable. Check that the API server is running.', 503, true)
    }
    throw new ApiError(`${describeDetail(detail) || response.statusText} (HTTP ${response.status})`, response.status, false)
  }
  return JSON.parse(body) as T
}

export const api = {
  health: () => request<{ status: string }>('/health'),
  uiConfig: () => request<UiConfig>('/ui-config'),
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
  resume: (workflowId: string, reply?: ReviewReply) =>
    request<WorkflowView>(`/workflows/${workflowId}/resume`, {
      method: 'POST',
      body: reply ? JSON.stringify(reply) : undefined,
    }),
}
