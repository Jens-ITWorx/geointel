import { describe, expect, it } from 'vitest'

import { buildRasterOverlays, pickActiveOverlays } from './useMapImageOverlays'
import type { DatasetCreateResponse } from '../types'

/**
 * Five near-identical useMemo blocks in MapWorkspace each filtered partitions by
 * source name, read `bbox_epsg4326`, and built the same overlay shape. Collapsing
 * them into one builder makes the rule testable and the differences — which
 * source, which label, which opacity — visible instead of buried in repetition.
 */

function dataset(overrides: Partial<DatasetCreateResponse> = {}): DatasetCreateResponse {
  return {
    id: 'dataset-1',
    project_id: 'project-1',
    name: 'dhmv.tif',
    dataset_type: 'raster',
    source: 'digitaal_vlaanderen_dhmv',
    source_name: 'digitaal_vlaanderen_dhmv',
    status: 'ready',
    source_metadata: { bbox_epsg4326: [4.0, 51.0, 4.1, 51.1] },
    ...overrides,
  } as DatasetCreateResponse
}

describe('buildRasterOverlays', () => {
  it('builds an overlay for each matching partition', () => {
    const overlays = buildRasterOverlays({
      datasets: [dataset(), dataset({ id: 'dataset-2' })],
      sourceNames: ['digitaal_vlaanderen_dhmv'],
      opacity: 0.82,
      url: (id) => `/terrain/${id}`,
      label: () => 'Hoogtemodel',
    })

    expect(overlays.map((item) => item.url)).toEqual(['/terrain/dataset-1', '/terrain/dataset-2'])
    expect(overlays[0].bbox).toEqual([4.0, 51.0, 4.1, 51.1])
    expect(overlays[0].opacity).toBe(0.82)
  })

  it('skips a dataset from another source', () => {
    const overlays = buildRasterOverlays({
      datasets: [dataset({ source_name: 'vmm_flood_hazard' })],
      sourceNames: ['digitaal_vlaanderen_dhmv'],
      opacity: 0.82,
      url: (id) => `/terrain/${id}`,
      label: () => 'Hoogtemodel',
    })

    expect(overlays).toEqual([])
  })

  it('skips a dataset without usable bounds rather than drawing it wrong', () => {
    const cases = [
      dataset({ source_metadata: {} }),
      dataset({ source_metadata: { bbox_epsg4326: [null, 51, 4.1, 51.1] } }),
      dataset({ source_metadata: { bbox_epsg4326: [4, false, 4.1, 51.1] } }),
      dataset({ source_metadata: { bbox_epsg4326: ['4', 51, 4.1, 51.1] } }),
      dataset({ source_metadata: { bbox_epsg4326: [4.1, 51, 4, 51.1] } }),
      dataset({ source_metadata: { bbox_epsg4326: [4, 51, 4.1, 51] } }),
      dataset({ source_metadata: { bbox_epsg4326: [4, 51, 4.1, 91] } }),
      dataset({ source_metadata: { bbox_epsg4326: [-181, 51, 4.1, 51.1] } }),
      dataset({ source_metadata: { bbox_epsg4326: [4.0, 51.0] } }),
      dataset({ source_metadata: { bbox_epsg4326: 'not-an-array' } }),
    ]

    for (const item of cases) {
      expect(
        buildRasterOverlays({
          datasets: [item],
          sourceNames: ['digitaal_vlaanderen_dhmv'],
          opacity: 0.82,
          url: (id) => `/terrain/${id}`,
          label: () => 'Hoogtemodel',
        }),
      ).toEqual([])
    }
  })

  it('accepts several source names for one theme', () => {
    const overlays = buildRasterOverlays({
      datasets: [dataset({ source_name: 'spw_terrain' })],
      sourceNames: ['digitaal_vlaanderen_dhmv', 'spw_terrain'],
      opacity: 0.82,
      url: (id) => `/terrain/${id}`,
      label: () => 'Terrein',
    })

    expect(overlays).toHaveLength(1)
  })

  it('takes the label from the dataset so a scenario can name itself', () => {
    const overlays = buildRasterOverlays({
      datasets: [dataset({ source_name: 'vmm_flood_hazard', name: 'T100' })],
      sourceNames: ['vmm_flood_hazard'],
      opacity: 0.82,
      url: (id) => `/flood/${id}`,
      label: (item) => `Scenario ${item.name}`,
    })

    expect(overlays[0].label).toBe('Scenario T100')
  })
})

describe('pickActiveOverlays', () => {
  const overlay = (label: string) => ({ url: `/${label}`, bbox: [0, 0, 1, 1] as [number, number, number, number], label, opacity: 1 })

  it('draws the most specific raster the theme resolved to', () => {
    const active = pickActiveOverlays({
      candidates: [[], [overlay('walous')], [overlay('terrain')]],
      fallback: overlay('orthophoto'),
    })

    expect(active.map((item) => item.label)).toEqual(['walous'])
  })

  it('falls back to the orthophoto when no raster theme is active', () => {
    const active = pickActiveOverlays({ candidates: [[], []], fallback: overlay('orthophoto') })

    expect(active.map((item) => item.label)).toEqual(['orthophoto'])
  })

  it('draws nothing when there is neither a raster nor an orthophoto', () => {
    expect(pickActiveOverlays({ candidates: [[], []], fallback: null })).toEqual([])
  })
})
