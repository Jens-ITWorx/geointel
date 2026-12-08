import type { FloodHazardSelectionResponse, VectorSelectionResponse } from '../types'

export function floodHazardSelectionToMapSelection(result: FloodHazardSelectionResponse): VectorSelectionResponse {
  return {
    selection_bbox: result.selection_bbox,
    selection_area_id: result.selection_area_id,
    feature_count: result.inundated_cell_count,
    total_feature_count: result.inundated_cell_count,
    limit: 0,
    truncated: false,
    geojson: { type: 'FeatureCollection', features: [] },
    summary: {
      ...result.summary,
      feature_count: result.inundated_cell_count,
      // Coverage is not certain when the model does not span the selection, or
      // when the selection was widened to whole cells.
      is_estimate: Boolean(result.coverage_warning),
      warning: [result.coverage_warning, result.limitation_message].filter(Boolean).join(' '),
      selection_edge_warning: result.coverage_warning ?? null,
      metrics: result.summary.metrics.map((metric) => ({
        ...metric,
        is_estimate: Boolean(result.coverage_warning),
      })),
    },
  }
}
