import { apiGet, apiPost, apiUrl } from './client'
import type {
  ExportContentResponse,
  ExportCreateResponse,
  ExportKind,
  ExportListResponse,
  MapResultExportRequest,
  ExportRead,
  VectorSelectionBBox,
} from '../../types'

export const exportsApi = {
  exportGeojson: (
    projectId: string,
    payload:
      | {
          dataset_id?: string
          analysis_run_id?: string
          area_id?: string
          export_kind?: ExportKind
          name?: string
          bbox?: VectorSelectionBBox
          limit?: number
          intended_use?: 'review' | 'operational'
        }
      | string,
  ): Promise<ExportCreateResponse> => {
    const body = typeof payload === 'string' ? { dataset_id: payload, export_kind: 'dataset' } : payload
    return apiPost<ExportCreateResponse>(`/api/v1/exports/geojson?project_id=${encodeURIComponent(projectId)}`, body)
  },
  exportProjectMetadata: (projectId: string, name?: string): Promise<ExportCreateResponse> =>
    apiPost<ExportCreateResponse>(`/api/v1/exports/metadata?project_id=${encodeURIComponent(projectId)}`, { project_id: projectId, name }),
  exportProjectReport: (projectId: string, name?: string): Promise<ExportCreateResponse> =>
    apiPost<ExportCreateResponse>(`/api/v1/exports/report?project_id=${encodeURIComponent(projectId)}`, { project_id: projectId, name }),
  exportMapResult: (payload: MapResultExportRequest): Promise<ExportCreateResponse> =>
    apiPost<ExportCreateResponse>(`/api/v1/exports/map-result?project_id=${encodeURIComponent(payload.project_id)}`, payload),
  listProjectExports: (projectId: string): Promise<ExportListResponse> =>
    apiGet<ExportListResponse>(`/api/v1/exports/projects/${projectId}/exports?project_id=${encodeURIComponent(projectId)}`),
  getExport: (projectId: string, exportId: string): Promise<ExportRead> =>
    apiGet<ExportRead>(`/api/v1/exports/${exportId}?project_id=${encodeURIComponent(projectId)}`),
  getContent: (projectId: string, exportId: string): Promise<ExportContentResponse> =>
    apiGet<ExportContentResponse>(`/api/v1/exports/${exportId}/content?project_id=${encodeURIComponent(projectId)}`),
  downloadUrl: (projectId: string, exportId: string): string =>
    apiUrl(`/api/v1/exports/${exportId}/download?project_id=${encodeURIComponent(projectId)}`),
}
