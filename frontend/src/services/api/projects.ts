import { apiDelete, apiGet, apiPatch, apiPost } from './client'
import type { ProjectCreate, ProjectListResponse, ProjectRead, ProjectUpdate } from '../../types'

export const projectsApi = {
  list: (options?: { name?: string; limit?: number; status?: 'active' | 'archived' | 'all' }): Promise<ProjectListResponse> => {
    const search = new URLSearchParams()
    if (options?.name) search.set('name', options.name)
    if (options?.limit) search.set('limit', String(options.limit))
    if (options?.status) search.set('status', options.status)
    const query = search.toString()
    return apiGet<ProjectListResponse>(`/api/v1/projects${query ? `?${query}` : ''}`)
  },
  create: (payload: ProjectCreate): Promise<ProjectRead> => apiPost<ProjectRead>('/api/v1/projects', payload),
  get: (id: string): Promise<ProjectRead> => apiGet<ProjectRead>(`/api/v1/projects/${id}`),
  update: (id: string, payload: ProjectUpdate): Promise<ProjectRead> =>
    apiPatch<ProjectRead>(`/api/v1/projects/${id}`, payload),
  delete: (id: string): Promise<{ deleted: boolean }> =>
    apiDelete<{ deleted: boolean }>(`/api/v1/projects/${id}`),
}
