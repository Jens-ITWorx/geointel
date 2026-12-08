import { describe, expect, it } from 'vitest'

import { floodHazardSelectionToMapSelection } from './floodHazardSelection'
import { thematicRasterSelectionToMapSelection } from './thematicRaster'
import type { FloodHazardSelectionResponse, ThematicRasterSelectionResponse } from '../types'

/**
 * Raster analyses answer over whole cells. When a selection is finer than one
 * source cell, or when the flood model does not span it, the value describes a
 * different area than the operator drew. The adapters must carry that statement
 * into the map panel; without it the number reads as an exact answer.
 */

const BBOX = { min_x: 5.0, min_y: 51.1, max_x: 5.2, max_y: 51.3, crs: 'EPSG:4326' }

function floodResponse(overrides: Partial<FloodHazardSelectionResponse> = {}): FloodHazardSelectionResponse {
  return {
    dataset_id: 'dataset-1',
    dataset_ids: ['dataset-1'],
    partition_count: 1,
    product_key: 'fluviaal_current_t100',
    mechanism: 'fluviaal',
    climate_context: 'current',
    probability_class: 'grote kans',
    return_period_years: 100,
    selection_bbox: BBOX,
    selected_cell_count: 400,
    inundated_cell_count: 200,
    inundated_fraction: 1,
    resolution_m: 5,
    summary: {
      metric_label: 'Gemodelleerd overstroomd oppervlak',
      metric_value: 0.5,
      metric_unit: 'ha',
      aggregation_method: 'positive_depth_cells_times_cell_area',
      primary_metric_key: 'modelled_inundated_area_ha',
      metrics: [],
    },
    unsupported_metrics: [],
    limitation_message: 'Scenariodiepte is geen bathymetrie.',
    generated_at: '2026-01-01T00:00:00Z',
    ...overrides,
  } as FloodHazardSelectionResponse
}

function thematicResponse(
  overrides: Partial<ThematicRasterSelectionResponse> = {},
): ThematicRasterSelectionResponse {
  return {
    dataset_id: 'dataset-2',
    product_key: 'population_density',
    selection_bbox: BBOX,
    selected_cell_count: 1,
    valid_cell_count: 1,
    coverage_ratio: 1,
    resolution_m: 100,
    summary: {
      metric_label: 'Inwoners',
      metric_value: 42,
      metric_unit: 'inwoners',
      aggregation_method: 'sum_valid_source_cells',
      primary_metric_key: 'population',
      metrics: [],
    },
    limitation_message: 'Rasterbron op 100 m.',
    generated_at: '2026-01-01T00:00:00Z',
    ...overrides,
  } as ThematicRasterSelectionResponse
}

describe('flood hazard selection adapter', () => {
  it('surfaces a partial model coverage warning and marks the result an estimate', () => {
    const mapped = floodHazardSelectionToMapSelection(
      floodResponse({ coverage_warning: 'Het VMM-model dekt 50.0% van deze selectie.' }),
    )

    expect(mapped.summary?.selection_edge_warning).toContain('50.0%')
    expect(mapped.summary?.warning).toContain('50.0%')
    expect(mapped.summary?.warning).toContain('Scenariodiepte is geen bathymetrie.')
    expect(mapped.summary?.is_estimate).toBe(true)
  })

  it('leaves a fully modelled selection exact', () => {
    const mapped = floodHazardSelectionToMapSelection(floodResponse())

    expect(mapped.summary?.selection_edge_warning).toBeNull()
    expect(mapped.summary?.is_estimate).toBe(false)
    expect(mapped.summary?.warning).toBe('Scenariodiepte is geen bathymetrie.')
  })
})

describe('thematic raster selection adapter', () => {
  it('reports that a sub-cell selection was widened to whole cells', () => {
    const mapped = thematicRasterSelectionToMapSelection(
      thematicResponse({
        cell_selection_warning: 'De selectie is kleiner dan één rastercel van deze bron.',
      }),
    )

    expect(mapped.summary?.selection_edge_warning).toContain('rastercel')
    expect(mapped.summary?.warning).toContain('rastercel')
    expect(mapped.summary?.warning).toContain('Rasterbron op 100 m.')
  })

  it('keeps a normal selection free of an invented caveat', () => {
    const mapped = thematicRasterSelectionToMapSelection(thematicResponse())

    expect(mapped.summary?.selection_edge_warning).toBeNull()
    expect(mapped.summary?.warning).toBe('Rasterbron op 100 m.')
  })
})
