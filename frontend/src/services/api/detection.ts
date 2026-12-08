import { apiGet, apiPost } from './client'
import type {
  DetectionListResponse,
  DetectionModelsResponse,
  DetectionQaRequest,
  DetectionQaResult,
  DetectionRunListResponse,
  DetectionRunRead,
  DetectionRunRequest,
  JobRead,
  ModelAssetListResponse,
  YoloPreflightResponse,
} from '../../types'

function queryString(params: Record<string, string | number | boolean | null | undefined>): string {
  const searchParams = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value !== null && value !== undefined && value !== '') {
      searchParams.set(key, String(value))
    }
  })
  const query = searchParams.toString()
  return query ? `?${query}` : ''
}

export const detectionApi = {
  listModels: (): Promise<DetectionModelsResponse> => apiGet<DetectionModelsResponse>('/api/v1/detection/models'),
  listModelAssets: (): Promise<ModelAssetListResponse> => apiGet<ModelAssetListResponse>('/api/v1/detection/model-assets'),
  getYoloPreflight: (params: { tile_manifest_path?: string | null; check_model_load?: boolean | null; model_asset_id?: string | null } = {}): Promise<YoloPreflightResponse> =>
    apiGet<YoloPreflightResponse>(`/api/v1/detection/yolo/preflight${queryString(params)}`),
  runAsync: (payload: DetectionRunRequest): Promise<JobRead> =>
    apiPost<JobRead>(`/api/v1/detection/run-async?project_id=${encodeURIComponent(payload.project_id)}`, payload),
  listRuns: (params: { project_id?: string | null; dataset_id?: string | null } = {}): Promise<DetectionRunListResponse> =>
    apiGet<DetectionRunListResponse>(`/api/v1/detection/runs${queryString(params)}`),
  getRun: (analysisRunId: string, projectId?: string | null): Promise<DetectionRunRead> =>
    apiGet<DetectionRunRead>(`/api/v1/detection/runs/${analysisRunId}${queryString({ project_id: projectId })}`),
  listDetections: (
    analysisRunId: string,
    params: {
      project_id: string
      dataset_id?: string | null
      class_name?: string | null
      min_confidence?: number | null
      // A run holds tens of thousands of detections; the response is one page.
      limit?: number | null
      offset?: number | null
    },
  ): Promise<DetectionListResponse> =>
    apiGet<DetectionListResponse>(`/api/v1/detection/runs/${analysisRunId}/detections${queryString(params)}`),
  getRunGeoJson: (
    analysisRunId: string,
    params: { project_id: string; class_name?: string | null; min_confidence?: number | null; limit?: number | null },
  ): Promise<GeoJSON.FeatureCollection> =>
    apiGet<GeoJSON.FeatureCollection>(`/api/v1/detection/runs/${analysisRunId}/geojson${queryString(params)}`),
  compareWithReference: (analysisRunId: string, projectId: string, payload: DetectionQaRequest): Promise<DetectionQaResult> =>
    apiPost<DetectionQaResult>(`/api/v1/detection/runs/${analysisRunId}/qa/reference?project_id=${encodeURIComponent(projectId)}`, payload),
}
