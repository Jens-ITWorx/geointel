import { apiGet, apiPost } from './client'
import type { JobListResponse, JobRead } from '../../types'

export const jobsApi = {
  create: (projectId: string, payload: {
    job_type: string
    project_id: string
    dataset_id?: string | null
    input_dataset_id?: string | null
    output_dataset_id?: string | null
    parameters_json?: Record<string, unknown>
  }): Promise<JobRead> =>
    apiPost<JobRead>(`/api/v1/projects/${projectId}/jobs`, payload),
  list: (projectId: string, options?: { dataset_id?: string; limit?: number; offset?: number }): Promise<JobListResponse> => {
    const query = new URLSearchParams()
    if (options?.dataset_id) {
      query.set('dataset_id', options.dataset_id)
    }
    if (options?.limit) {
      query.set('limit', String(options.limit))
    }
    if (options?.offset) {
      query.set('offset', String(options.offset))
    }
    const queryPart = query.toString() ? `?${query}` : ''
    return apiGet<JobListResponse>(`/api/v1/projects/${projectId}/jobs${queryPart}`)
  },
  get: (projectId: string, jobId: string): Promise<JobRead> => apiGet<JobRead>(`/api/v1/projects/${projectId}/jobs/${jobId}`),
  status: (projectId: string, jobId: string): Promise<{ status: string; error_message?: string | null; started_at?: string | null; finished_at?: string | null; result_json?: Record<string, unknown> | null }> =>
    apiGet(`/api/v1/projects/${projectId}/jobs/${jobId}/status`),
}
