import { describe, expect, it } from 'vitest'
import {
  bboxesEqual,
  datasetIntersectsSelection,
  deduplicateTemporalSnapshots,
  isMunicipalityAreaName,
  isSelectionBoundedDataset,
  normalizeBboxFromCorners,
  parseBboxInput,
  persistedDatasetSupportsSelection,
  productCoversZones,
  resultMetricLabel,
  selectedAreaCoverageZones,
  selectionAnalysisScale,
  selectionAreaSquareMetres,
  selectionDimensions,
  selectionFeatureLimit,
  splitSelectionBbox,
  temporalDatasetAreaMatch,
  vectorSelectionDownloadPayload,
} from './mapWorkspaceUtils'
import type { DatasetCreateResponse, VectorSelectionBBox, VectorSelectionResponse } from '../../types'

describe('map workspace selection guards', () => {
  it('reports the WGS84 surface area of the Walloon reference rectangle', () => {
    // Independent WGS84 Geod polygon area, within one square metre at this extent.
    const area = selectionAreaSquareMetres({ min_x: 4.886, min_y: 50.397, max_x: 4.895, max_y: 50.405 })
    expect(Math.abs(area! - 569_424.49)).toBeLessThan(1)
  })
  it('normalizes drag corners into an EPSG:4326 bbox', () => {
    expect(normalizeBboxFromCorners([5.2, 51.3], [4.8, 50.9])).toEqual({
      min_x: 4.8,
      min_y: 50.9,
      max_x: 5.2,
      max_y: 51.3,
      crs: 'EPSG:4326',
    })
  })

  it('rejects empty, inverted and degenerate manual selections', () => {
    expect(parseBboxInput({ min_x: '', min_y: '', max_x: '', max_y: '' })).toBeNull()
    expect(parseBboxInput({ min_x: '5', min_y: '51', max_x: '4', max_y: '52' })).toBeNull()
    expect(parseBboxInput({ min_x: '4', min_y: '51', max_x: '4', max_y: '52' })).toBeNull()
  })

  it('treats sub-nanodegree bbox drift as the same persisted selection', () => {
    const bbox = normalizeBboxFromCorners([4.98, 51.15], [5.02, 51.19])
    expect(bboxesEqual(bbox, { ...bbox, max_x: bbox.max_x + 1e-10 })).toBe(true)
    expect(bboxesEqual(bbox, { ...bbox, max_x: bbox.max_x + 1e-5 })).toBe(false)
  })

  it('computes a positive bounded selection area and renders governed metrics', () => {
    const bbox = normalizeBboxFromCorners([5.0, 51.0], [5.01, 51.01])
    expect(selectionAreaSquareMetres(bbox)).toBeGreaterThan(700_000)
    expect(selectionAreaSquareMetres(bbox)).toBeLessThan(900_000)

    const result = {
      feature_count: 12,
      truncated: false,
      summary: {
        metric_key: 'forest_area',
        metric_value: 14.236,
        metric_unit: 'ha',
      },
    } as unknown as VectorSelectionResponse
    expect(resultMetricLabel(result)).toBe('14,24 ha')
    expect(resultMetricLabel({ ...result, summary: { ...result.summary!, is_estimate: true } })).toBe('≈ 14,24 ha')
  })

  it('maps national work areas to regional provider zones without merging sources', () => {
    expect(selectedAreaCoverageZones('Belgium land')).toEqual([
      'belgium',
      'flanders',
      'wallonia',
      'brussels',
    ])
    expect(selectedAreaCoverageZones('RC Ardennes inland')).toEqual(['wallonia'])
    expect(selectedAreaCoverageZones('Brussels-Capital Region')).toEqual(['brussels'])
    expect(selectedAreaCoverageZones('Language boundary')).toEqual(['flanders', 'wallonia'])
    expect(productCoversZones(['wallonia'], ['flanders', 'wallonia'])).toBe(true)
    expect(productCoversZones(['brussels'], ['wallonia'])).toBe(false)
  })

  it('recognizes Dutch and release-golden municipality areas as local scope', () => {
    expect(isMunicipalityAreaName('Gemeente Mol')).toBe(true)
    expect(isMunicipalityAreaName('RC Golden - Mol municipality')).toBe(true)
    expect(isMunicipalityAreaName('Flanders')).toBe(false)
    expect(isMunicipalityAreaName('RC Golden - Kempen region')).toBe(false)
  })

  it('distinguishes selection-bounded acquisitions from reusable regional datasets', () => {
    expect(isSelectionBoundedDataset({
      geometry_clipped_to_selection: true,
      bbox_epsg4326: [4.55, 50.58, 4.56, 50.59],
    })).toBe(true)
    expect(isSelectionBoundedDataset({
      coverage_scope: 'bounded_selection',
      bbox_epsg4326: [5.1, 51.17, 5.11, 51.18],
    })).toBe(true)
    expect(isSelectionBoundedDataset({
      geometry_clipped_to_selection: false,
      bbox_epsg4326: [2.5, 49.5, 6.4, 51.6],
    })).toBe(false)
    expect(isSelectionBoundedDataset({
      geometry_clipped_to_selection: true,
    })).toBe(false)
  })

  it('distinguishes exact, unscoped and foreign temporal work-area snapshots', () => {
    expect(temporalDatasetAreaMatch({ area_id: 'wallonia-golden' }, 'wallonia-golden')).toBe('exact')
    expect(temporalDatasetAreaMatch({ area_id: 'other-area' }, 'wallonia-golden')).toBe('other')
    expect(temporalDatasetAreaMatch({ area_id: null }, 'wallonia-golden')).toBe('unscoped')
  })

  it('classifies local, regional and overview selections before provider calls', () => {
    const bbox = (widthDegrees: number, heightDegrees: number): VectorSelectionBBox => ({
      min_x: 5,
      min_y: 51,
      max_x: 5 + widthDegrees,
      max_y: 51 + heightDegrees,
      crs: 'EPSG:4326',
    })
    expect(selectionAnalysisScale(bbox(0.1, 0.1))).toBe('detail')
    expect(selectionAnalysisScale(bbox(0.35, 0.25))).toBe('regional')
    expect(selectionAnalysisScale(bbox(1, 1))).toBe('overview')
  })

  it('splits regional selections into provider-safe tiles without changing the outer bounds', () => {
    const selection: VectorSelectionBBox = {
      min_x: 5,
      min_y: 51,
      max_x: 5.5,
      max_y: 51.35,
      crs: 'EPSG:4326',
    }
    const tiles = splitSelectionBbox(selection)
    expect(tiles.length).toBeGreaterThan(1)
    expect(Math.min(...tiles.map((tile) => tile.min_x))).toBe(selection.min_x)
    expect(Math.min(...tiles.map((tile) => tile.min_y))).toBe(selection.min_y)
    expect(Math.max(...tiles.map((tile) => tile.max_x))).toBe(selection.max_x)
    expect(Math.max(...tiles.map((tile) => tile.max_y))).toBe(selection.max_y)
    for (const tile of tiles) {
      const dimensions = selectionDimensions(tile)
      expect(dimensions.widthMetres).toBeLessThanOrEqual(18_100)
      expect(dimensions.heightMetres).toBeLessThanOrEqual(18_100)
    }
  })

  it('refuses an unbounded detail fan-out', () => {
    const selection: VectorSelectionBBox = {
      min_x: 4,
      min_y: 50,
      max_x: 6,
      max_y: 52,
      crs: 'EPSG:4326',
    }
    expect(() => splitSelectionBbox(selection)).toThrow('detailpartities')
  })

  it('keeps persisted high-resolution rasters out of overview selections', () => {
    const overview: VectorSelectionBBox = {
      min_x: 2.5,
      min_y: 49.5,
      max_x: 6.4,
      max_y: 51.5,
      crs: 'EPSG:4326',
    }
    expect(persistedDatasetSupportsSelection(
      { dataset_type: 'raster', source_name: 'digitaal_vlaanderen_dhmv' },
      overview,
    )).toBe(false)
    expect(persistedDatasetSupportsSelection(
      { dataset_type: 'vector', source_name: 'statbel' },
      overview,
    )).toBe(true)
    expect(selectionFeatureLimit(overview)).toBe(25)
    expect(selectionFeatureLimit({ ...overview, min_x: 5, max_x: 5.1, min_y: 51, max_y: 51.1 })).toBe(1000)
  })

  it('uses persisted raster partitions only where their recorded bounds overlap', () => {
    const molPartition = { source_metadata: { bbox_epsg4326: [5.03, 51.15, 5.24, 51.32] } }
    expect(datasetIntersectsSelection(molPartition, {
      min_x: 5.08,
      min_y: 51.17,
      max_x: 5.12,
      max_y: 51.2,
      crs: 'EPSG:4326',
    })).toBe(true)
    expect(datasetIntersectsSelection(molPartition, {
      min_x: 4.3,
      min_y: 50.8,
      max_x: 4.4,
      max_y: 50.9,
      crs: 'EPSG:4326',
    })).toBe(false)
  })

  it('counts one canonical temporal snapshot per official observation date', () => {
    const snapshots = deduplicateTemporalSnapshots([
      { id: 'old-2025', observed_at: '2025-12-31T23:59:59Z', imported_at: '2026-07-19T00:00:00Z' },
      { id: 'new-2025', observed_at: '2025-12-31T23:59:59Z', imported_at: '2026-07-21T00:00:00Z' },
      { id: 'year-2022', observed_at: '2022-12-31T23:59:59Z', imported_at: '2026-07-21T00:00:00Z' },
    ])
    expect(snapshots.map((dataset) => dataset.id)).toEqual(['year-2022', 'new-2025'])
  })
})


describe('vector selection downloads', () => {
  it('records the published manifest and reports capped downloads as incomplete', () => {
    const manifest = 'a'.repeat(64)
    const result: VectorSelectionResponse = {
      selection_bbox: normalizeBboxFromCorners([4.8, 51.0], [5.2, 51.2]),
      selection_area_id: 'area',
      feature_count: 1,
      total_feature_count: 2,
      truncated: true,
      limit: 1,
      geojson: { type: 'FeatureCollection', features: [] },
    }
    const published: DatasetCreateResponse = {
      id: 'published',
      project_id: 'project',
      name: 'Regional buildings',
      dataset_type: 'vector',
      source: 'grb',
      source_name: 'grb',
      status: 'ready',
      provenance_status: 'complete',
      source_metadata: {
        aoi_vector_layer_complete: true,
        partition_manifest_sha256: manifest,
        aoi_vector_coverage_zone: 'flanders',
        attribution: 'Digitaal Vlaanderen',
        license_note: 'Hergebruik met bronvermelding.',
      },
    }

    expect(vectorSelectionDownloadPayload(result, published)).toMatchObject({
      ...result.geojson,
      geointel_provenance: {
        dataset_id: 'published',
        project_id: 'project',
        source_name: 'grb',
        selection_area_id: 'area',
        selection_bbox: result.selection_bbox,
        partition_manifest_sha256: manifest,
        coverage_zone: 'flanders',
        attribution: 'Digitaal Vlaanderen',
        license_note: 'Hergebruik met bronvermelding.',
        complete: false,
        feature_count: 1,
        total_feature_count: 2,
      },
    })
    expect(vectorSelectionDownloadPayload(result, { ...published, source_metadata: {} })).toBe(result.geojson)
  })
})
