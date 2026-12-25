import { apiGet, apiPost } from './client'
import type {
  CoverageCatalogResponse,
  CoverageResolveResponse,
  LandCoverHistoryResponse,
  ProviderCapability,
  ProviderCapabilitiesResponse,
  ProviderImportResponse,
  ProviderLayersResponse,
  ProviderStatusResponse,
  SourceStockStatus,
  SystemCapabilitiesResponse,
} from '../../types'

const normalize = (layers: string[] = []) => layers.filter((value) => value.trim().length > 0)

export const externalApi = {
  listSystemCapabilities: (): Promise<SystemCapabilitiesResponse> =>
    apiGet<SystemCapabilitiesResponse>('/api/v1/system/capabilities'),
  getSourceStockStatus: (): Promise<SourceStockStatus> =>
    apiGet<SourceStockStatus>('/api/v1/system/source-stock'),
  getCoverageCatalog: (): Promise<CoverageCatalogResponse> =>
    apiGet<CoverageCatalogResponse>('/api/v1/external/coverage/catalog'),
  resolveCoverage: (payload: {
    projectId: string
    areaId?: string
    bbox: { minx: number; miny: number; maxx: number; maxy: number }
    themes?: string[]
  }): Promise<CoverageResolveResponse> =>
    apiPost<CoverageResolveResponse>('/api/v1/external/coverage/resolve', {
      project_id: payload.projectId,
      area_id: payload.areaId,
      bbox: payload.bbox,
      themes: payload.themes ?? [],
    }),
  compareLandCoverHistory: (projectId: string, bbox: CoverageResolveResponse['bbox'], areaId?: string): Promise<LandCoverHistoryResponse> =>
    apiPost<LandCoverHistoryResponse>('/api/v1/external/coverage/land-cover-history', {
      project_id: projectId,
      area_id: areaId,
      bbox,
    }),
  listProviders: (): Promise<ProviderCapabilitiesResponse> =>
    apiGet<ProviderCapabilitiesResponse>('/api/v1/external/providers'),
  listProviderCapabilities: (): Promise<ProviderCapabilitiesResponse> =>
    apiGet<ProviderCapabilitiesResponse>('/api/v1/external/providers/capabilities'),
  getProvider: (providerName: string): Promise<ProviderCapability> =>
    apiGet<ProviderCapability>(`/api/v1/external/providers/${providerName}`),
  getProviderLayers: (providerName: string): Promise<ProviderLayersResponse> =>
    apiGet<ProviderLayersResponse>(`/api/v1/external/providers/${providerName}/layers`),
  getProviderStatus: (providerName: string): Promise<ProviderStatusResponse> =>
    apiGet<ProviderStatusResponse>(`/api/v1/external/providers/${providerName}/status`),
  requestProviderImport: (providerName: string, payload: {
    projectId: string
    areaId?: string
    layers: string[]
    datasetRole?: string
  }): Promise<ProviderImportResponse> =>
    apiPost<ProviderImportResponse>(`/api/v1/external/providers/${providerName}/import`, {
      project_id: payload.projectId,
      area_id: payload.areaId ?? null,
      layers: normalize(payload.layers),
      dataset_role: payload.datasetRole ?? null,
    }),
  runOsmFetch: (payload: {
    projectId: string
    areaId?: string
    layers: string[]
  }): Promise<ProviderFetchResponse> =>
    apiPost<ProviderFetchResponse>('/api/v1/external/osm/fetch', {
      project_id: payload.projectId,
      area_id: payload.areaId ?? null,
      layers: normalize(payload.layers),
    }),
  runGrbFetch: (payload: {
    projectId: string
    areaId?: string
    layers: string[]
  }): Promise<ProviderFetchResponse> =>
    apiPost<ProviderFetchResponse>('/api/v1/external/grb/fetch', {
      project_id: payload.projectId,
      area_id: payload.areaId ?? null,
      layers: normalize(payload.layers),
    }),
}

export interface ProviderFetchResponse {
  provider: string
  status: string
  message: string
  requested_layers: string[]
  project_id: string
  area_id: string | null
}
