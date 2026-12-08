import { apiGet, apiPost } from './client'
import type { AssistantModelsResponse, AssistantQueryRequest, AssistantQueryResponse, AssistantStatus } from '../../types'

export const assistantApi = {
  status: (): Promise<AssistantStatus> => apiGet<AssistantStatus>('/api/v1/assistant/status'),
  models: (): Promise<AssistantModelsResponse> => apiGet<AssistantModelsResponse>('/api/v1/assistant/models'),
  query: (projectId: string, payload: AssistantQueryRequest): Promise<AssistantQueryResponse> =>
    apiPost<AssistantQueryResponse>(`/api/v1/projects/${projectId}/assistant/query`, payload),
}
