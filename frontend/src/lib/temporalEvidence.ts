import type { TemporalComparisonResponse, VectorSelectionBBox } from '../types'

const bboxKeys = ['min_x', 'min_y', 'max_x', 'max_y'] as const

export interface TemporalRequestContext {
  earlier: string
  later: string
  bbox: VectorSelectionBBox
  areaId: string | null
}

export function sameTemporalSelection(
  request: TemporalRequestContext | null,
  earlier: string,
  later: string,
  bbox: VectorSelectionBBox | null,
  areaId?: string | null,
): boolean {
  return Boolean(request && bbox && earlier && later && earlier !== later
    && request.earlier === earlier && request.later === later
    && request.areaId === (areaId || null)
    && bboxKeys.every((key) => Math.abs(request.bbox[key] - bbox[key]) < 1e-9))
}


export function temporalEvidenceMatches(
  comparison: TemporalComparisonResponse | null,
  earlier: string,
  later: string,
  bbox: VectorSelectionBBox | null,
  areaId?: string | null,
): comparison is TemporalComparisonResponse {
  if (
    !comparison || !bbox || !comparison.selection_bbox
    || !earlier || !later || earlier === later
    || comparison.earlier?.id !== earlier || comparison.later?.id !== later
    || (comparison.selection_area_id || null) !== (areaId || null)
  ) return false
  return bboxKeys.every((key) => Math.abs(comparison.selection_bbox[key] - bbox[key]) < 1e-9)
}

export const historicalChangeTypes = ['added', 'removed', 'modified'] as const
export type HistoricalChange = typeof historicalChangeTypes[number]
export type HistoricalChangeFilter = 'all' | HistoricalChange

export function isHistoricalChange(value: unknown): value is HistoricalChange {
  return value === 'added' || value === 'removed' || value === 'modified'
}

export function previewChangeCounts(comparison: TemporalComparisonResponse): Record<HistoricalChange, number> {
  const counts = { added: 0, removed: 0, modified: 0 }
  if (!comparison.object_changes.available) return counts
  for (const feature of comparison.geojson.features) {
    const kind = feature.properties?.['change_type']
    if (isHistoricalChange(kind)) counts[kind] += 1
  }
  return counts
}

export function historicalChangeOverlay(
  comparison: TemporalComparisonResponse | null,
  filter: HistoricalChangeFilter,
): GeoJSON.FeatureCollection | null {
  if (!comparison?.object_changes.available) return null
  const features = comparison.geojson.features.filter((feature) => {
    const kind = feature.properties?.['change_type']
    return isHistoricalChange(kind) && (filter === 'all' || kind === filter)
  })
  return features.length ? { type: 'FeatureCollection', features } : null
}
