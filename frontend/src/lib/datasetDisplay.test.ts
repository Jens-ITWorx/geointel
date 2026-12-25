import { describe, expect, it } from 'vitest'

import type { DatasetCreateResponse } from '../types'
import { getDatasetSelectionLabel, getDatasetSourceDisplayName } from './datasetDisplay'

function dataset(overrides: Partial<DatasetCreateResponse> = {}): DatasetCreateResponse {
  return {
    id: '7bc07783-82b5-4f32-b280-a035614c0ab1',
    project_id: 'project-1',
    name: 'demo_context_raster.tif',
    dataset_type: 'raster',
    source: 'orthophoto',
    source_name: 'digitaal_vlaanderen_orthophoto',
    status: 'ready',
    ...overrides,
  }
}

describe('dataset selection labels', () => {
  it('shows a winter mosaic year without an invented acquisition day', () => {
    const label = getDatasetSelectionLabel(dataset({
      name: 'orthofoto_2025_a123bc.tif', temporal_granularity: 'year',
      observed_at: '2025-01-01T00:00:00Z', source_version: '2025',
      source_metadata: { product_display_name: 'Winterluchtbeeld 2025' },
    }))
    expect(label).toContain('Winterluchtbeeld 2025')
    expect(label).not.toMatch(/jan|\.tif|jaargang/)
  })
  it.each([
    ['pluvial', 'Hevige neerslag'],
    ['fluvial', 'Waterlopen'],
  ])('labels the Brussels %s flood origin separately', (origin, label) => {
    expect(getDatasetSourceDisplayName(dataset({
      source_name: 'brussels_flood_hazard',
      source_metadata: { product_key: `brussels_flood_hazard_${origin}_2025` },
    }))).toBe(`Leefmilieu Brussel · ${label}`)
  })

  it('disambiguates identical filenames with governed operational context', () => {
    const label = getDatasetSelectionLabel(dataset({
      observed_at: '2025-07-14T00:00:00Z',
      area_id: '92bfe017-6432-4e91-87d2-c94bf44b02c1',
      source_metadata: { analysis_resolution_m: 0.25 },
    }), 'Gemeente Mol')

    expect(label).toContain('demo_context_raster.tif')
    expect(label).toContain('Digitaal Vlaanderen')
    expect(label).toContain('waarneming 14 jul 2025')
    expect(label).toContain('Gemeente Mol')
    expect(label).toContain('resolutie 0,25 m')
  })

  it('uses explicit coverage metadata without inventing missing evidence', () => {
    const label = getDatasetSelectionLabel(dataset({
      source: 'manual',
      source_name: null,
      source_metadata: { coverage_scope: 'bounded_selection', observation_year: 2023 },
    }))

    expect(label).toBe('demo_context_raster.tif · manual · waarneming 2023 · bounded selection')
  })

  it('labels import time separately and never reports geographic resolution as metres', () => {
    const label = getDatasetSelectionLabel(dataset({
      imported_at: '2026-08-30T00:00:00Z',
      crs: 'EPSG:4326',
      metadata_json: { resolution: [0.00001, 0.00001] },
    }))

    expect(label).toContain('ingeladen 30 aug 2026')
    expect(label).toContain('resolutie 0,00001 °')
    expect(label).not.toContain('0,00001 m')
  })
})
