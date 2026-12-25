import { apiGet, apiPost, apiPatch } from './client'
import type { AdminUnitKind, AdminUnitSearchResponse, AreaCreate, AreaListResponse, AreaRead, MunicipalitySearchResponse } from '../../types'

const AREA_PAGE_SIZE = 200

async function listProjectAreas(projectId: string): Promise<AreaListResponse> {
  const items: AreaRead[] = []
  let offset = 0
  let total: number | null = null
  do {
    const page = await apiGet<AreaListResponse>(
      // The workspace only draws the outlines; analyses use the stored geometry
      // and the exact `bbox`. See docs/API_CONTRACTS.md.
      `/api/v1/projects/${projectId}/areas?limit=${AREA_PAGE_SIZE}&offset=${offset}&geometry=display`,
    )
    if (total === null) {
      total = page.total
    } else if (page.total !== total) {
      throw new Error('De gebiedslijst wijzigde tijdens het laden. Vernieuw de werkruimte.')
    }
    items.push(...page.items)
    if (page.items.length === 0) {
      break
    }
    offset += page.items.length
  } while (offset < (total ?? 0))
  if (total !== null && items.length !== total) {
    throw new Error(`Niet alle gebieden konden worden geladen (${items.length}/${total}).`)
  }
  return { items, total: total ?? 0, limit: items.length, offset: 0 }
}

export const areasApi = {
  list: listProjectAreas,
  searchLocations: (projectId: string, query: string, region: 'flanders_brussels' | 'wallonia') =>
    apiPost<Array<{ label: string, center: [number, number], zoom: number }>>(
      `/api/v1/projects/${projectId}/areas/locations`, {query, region},
    ),
  create: (projectId: string, payload: AreaCreate): Promise<AreaRead> =>
    apiPost<AreaRead>(`/api/v1/projects/${projectId}/areas`, payload),
  get: (projectId: string, areaId: string): Promise<AreaRead> =>
    apiGet<AreaRead>(`/api/v1/projects/${projectId}/areas/${areaId}`),
  update: (projectId: string, areaId: string, payload: Partial<AreaCreate>): Promise<AreaRead> =>
    apiPatch<AreaRead>(`/api/v1/projects/${projectId}/areas/${areaId}`, payload),
  searchMunicipalities: (projectId: string, query: string): Promise<MunicipalitySearchResponse> =>
    apiGet<MunicipalitySearchResponse>(`/api/v1/projects/${projectId}/areas/municipalities?query=${encodeURIComponent(query)}&limit=12`),
  activateMunicipality: (projectId: string, niscode: string): Promise<AreaRead> =>
    apiPost<AreaRead>(`/api/v1/projects/${projectId}/areas/municipalities/${encodeURIComponent(niscode)}/activate`, {}),
  searchAdminUnits: (projectId: string, query: string): Promise<AdminUnitSearchResponse> =>
    apiGet<AdminUnitSearchResponse>(`/api/v1/projects/${projectId}/areas/admin-units?query=${encodeURIComponent(query)}&limit=12`),
  activateAdminUnit: (projectId: string, kind: AdminUnitKind, niscode: string): Promise<AreaRead> =>
    apiPost<AreaRead>(`/api/v1/projects/${projectId}/areas/admin-units/${kind}/${encodeURIComponent(niscode)}/activate`, {}),
}
