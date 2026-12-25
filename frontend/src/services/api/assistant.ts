import { apiGet, apiPost, ApiHttpError } from './client'
import type { AssistantModelsResponse, AssistantQueryRequest, AssistantQueryResponse, AssistantStatus } from '../../types'

export const assistantApi = {
  status: (): Promise<AssistantStatus> => apiGet<AssistantStatus>('/api/v1/assistant/status'),
  models: (): Promise<AssistantModelsResponse> => apiGet<AssistantModelsResponse>('/api/v1/assistant/models'),
  query: async (projectId: string, payload: AssistantQueryRequest): Promise<AssistantQueryResponse> => {
    const handle = Array.from(crypto.getRandomValues(new Uint8Array(24)), n => n.toString(16).padStart(2, '0')).join('')
    const path = `/api/v1/projects/${projectId}/assistant/query`
    let first = true
    let failures = 0
    while (true) {
      const body = first ? { ...payload, reply_handle: handle } : { question: 'resume', reply_handle: handle, resume: true }
      first = false
      try {
        return await apiPost<AssistantQueryResponse>(path, body)
      } catch (error) {
        if (!(error instanceof ApiHttpError)) throw error
        if (error.code === 'REPLY_PENDING') failures = 0
        else if (!['NETWORK_UNREACHABLE', 'REQUEST_ERROR'].includes(error.code) || ++failures > 8) throw error
        await new Promise(resolve => window.setTimeout(resolve, 3000))
      }
    }
  },
}
