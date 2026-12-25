import { describe, expect, it } from 'vitest'
import { DATA_THEMES, categoricalLegendClasses, datasetExtentCoversSelection, isCategoricalRaster, coverageStatusLabel, datasetCoversSelectedArea, datasetMatchesTheme, governedDatasetCoversArea, listThemeTemporalSeries, scopedVectorLayersByTheme, pickThemeDataset, selectionShareLabel } from './mapWorkspaceThemes'
import type { DatasetCreateResponse, VectorSelectionBBox } from '../../types'

const AREA_ID = 'area-mol'
const AREA_BBOX: VectorSelectionBBox = { min_x: 5.0354, min_y: 51.1535, max_x: 5.2422, max_y: 51.3227, crs: 'EPSG:4326' }
const buildingsTheme = DATA_THEMES.find((theme) => theme.id === 'buildings')!

describe('coverage result labels', () => {
  it('distinguishes a known source from an incomplete persisted dataset', () => {
    expect(coverageStatusLabel({ status: 'partial', materialized_dataset_ids: [] }))
      .toBe('Bron bekend · geen dataset voor dit kader')
    expect(coverageStatusLabel({ status: 'partial', materialized_dataset_ids: ['dataset'] }))
      .toBe('Gedeeltelijk gedekt')
  })
})

function dataset(overrides: Partial<DatasetCreateResponse>): DatasetCreateResponse {
  return {
    id: 'dataset',
    project_id: 'project',
    name: 'mol_grb_gbg_buildings.geojson',
    dataset_type: 'vector',
    source: 'grb',
    source_name: 'grb',
    dataset_role: 'reference',
    reference_layer_name: 'buildings',
    status: 'ready',
    area_id: AREA_ID,
    source_metadata: { theme: 'buildings', coverage_scope: 'municipality' },
    ...overrides,
  } as DatasetCreateResponse
}

const legacy = dataset({
  id: 'legacy',
  provenance_status: 'incomplete',
  observed_at: '2026-07-14T00:00:00Z',
})

const governed = dataset({
  id: 'governed',
  provenance_status: 'complete',
  observed_at: null,
  source_metadata: {
    theme: 'buildings',
    coverage_scope: 'municipality',
    geometry_clipped_to_area: true,
    geometry_clipped_to_selection: true,
    bbox_epsg4326: [5.0353, 51.1534, 5.2423, 51.3228],
  },
})

const boundedSelection = dataset({
  id: 'bounded',
  provenance_status: 'complete',
  source_metadata: {
    theme: 'buildings',
    geometry_clipped_to_selection: true,
    bbox_epsg4326: [5.11, 51.18, 5.12, 51.19],
  },
})

describe('governed area coverage', () => {
  it.each(['dov_soil_map', 'spw_cnsw', 'brussels_soil_quality_index'])(
    'shows %s only in the soil theme, even when its attributes mention water',
    (source_name) => {
      const layer = dataset({ source_name, name: 'Water en drainageklasse', reference_layer_name: 'soil' })
      expect(DATA_THEMES.filter((theme) => datasetMatchesTheme(layer, theme)).map((theme) => theme.id)).toEqual(['soil'])
    },
  )
  it.each(['spw_sigec_agricultural_parcels', 'agentschap_landbouw_zeevisserij_agricultural_parcels'])(
    'identifies %s crop parcels as agriculture only',
    (source_name) => {
      const layer = dataset({ source_name, name: 'Agricultural parcels', reference_layer_name: 'agriculture' })
      expect(DATA_THEMES.filter((theme) => datasetMatchesTheme(layer, theme)).map((theme) => theme.id)).toEqual(['agriculture'])
    },
  )
  it.each(['space_occupation', 'land_cover'])(
    'shows UrbIS land cover blocks stored with theme %s only as land cover',
    (storedTheme) => {
      const layer = dataset({
        source_name: 'urbis',
        name: 'UrbIS land cover blocks',
        reference_layer_name: 'space_occupation',
        source_metadata: { product_key: 'urbis_land_cover_blocks', theme: storedTheme, aoi_vector_layer_complete: true },
      })
      expect(DATA_THEMES.filter((theme) => datasetMatchesTheme(layer, theme)).map((theme) => theme.id)).toEqual(['land_cover'])
    },
  )
  it('treats a governed acquisition clipped to the whole selected area as area coverage', () => {
    expect(governedDatasetCoversArea(governed, AREA_ID, AREA_BBOX)).toBe(true)
    expect(datasetCoversSelectedArea(governed, AREA_ID, 'Gemeente Mol - officiële grens', false, AREA_BBOX)).toBe(true)
  })

  it('keeps a drawn-selection dataset and a partial partition out of area coverage', () => {
    expect(datasetCoversSelectedArea(boundedSelection, AREA_ID, 'Gemeente Mol', false, AREA_BBOX)).toBe(false)
    const partition = dataset({
      ...governed,
      id: 'partition',
      source_metadata: { ...governed.source_metadata, bbox_epsg4326: [5.0353, 51.1534, 5.15, 51.3228] },
    })
    expect(governedDatasetCoversArea(partition, AREA_ID, AREA_BBOX)).toBe(false)
    expect(governedDatasetCoversArea(governed, 'other-area', AREA_BBOX)).toBe(false)
    expect(governedDatasetCoversArea(governed, AREA_ID, null)).toBe(false)
  })

  it('does not offer a stored layer from another region as local source for the work area', () => {
    const walloon = dataset({
      id: 'walous',
      source_name: 'spw_walous_land_cover',
      dataset_type: 'raster',
      source_metadata: { coverage_zones: ['wallonia'], bbox_epsg4326: [4.85, 50.45, 4.9, 50.48] },
    })
    const landCover = DATA_THEMES.find((theme) => theme.id === 'land_cover')!
    expect(datasetCoversSelectedArea(walloon, AREA_ID, 'Geel – Centrum', false, AREA_BBOX)).toBe(false)
    expect(pickThemeDataset([walloon], landCover, AREA_ID, 'Geel – Centrum', false, AREA_BBOX)).toBeNull()
    // Without a known work-area extent nothing is excluded on geometry.
    expect(datasetCoversSelectedArea(walloon, AREA_ID, 'Geel – Centrum', false, null)).toBe(true)
  })

  it('uses the recorded WGS84 bounds when a stored layer has no metadata extent', () => {
    const northSea = dataset({
      id: 'msp',
      source_name: 'rbins_msp_2026',
      crs: 'EPSG:4326',
      bounds_json: { min_x: 2.237, min_y: 51.094, max_x: 3.363, max_y: 51.875 },
      source_metadata: { coverage_zones: ['north_sea'] },
    })
    const lambert = dataset({
      id: 'ortho',
      source_name: 'digitaal_vlaanderen_orthophoto',
      crs: 'EPSG:31370',
      bounds_json: { minx: 193423, miny: 205679, maxx: 193669, maxy: 205903 },
    })
    expect(datasetCoversSelectedArea(northSea, AREA_ID, 'Geel – Centrum', false, AREA_BBOX)).toBe(false)
    // Projected bounds are not compared with a WGS84 extent.
    expect(datasetCoversSelectedArea(lambert, AREA_ID, 'Geel – Centrum', false, AREA_BBOX)).toBe(true)
  })

  it('tells whether a stored layer covers the whole selection', () => {
    const layer = dataset({ source_metadata: { bbox_epsg4326: [4.988, 51.159, 4.9935, 51.162] } })
    expect(datasetExtentCoversSelection(layer, { min_x: 4.9895, min_y: 51.1595, max_x: 4.993, max_y: 51.1615, crs: 'EPSG:4326' })).toBe(true)
    expect(datasetExtentCoversSelection(layer, { min_x: 4.98, min_y: 51.1595, max_x: 4.993, max_y: 51.1615, crs: 'EPSG:4326' })).toBe(false)
    expect(datasetExtentCoversSelection(dataset({}), AREA_BBOX)).toBe(false)
  })

  it('reads the class legend of a categorical raster for the classes present', () => {
    const bbk = dataset({
      source_name: 'digitaal_vlaanderen_land_cover',
      dataset_type: 'raster',
      source_metadata: {
        metric_kind: 'categorical_area',
        class_labels: { 1: 'Gebouwen', 2: 'Autowegen', 9: 'Bomen' },
        class_colors: { 1: '#af0000', 2: '#646464', 9: '#00c800' },
        classes_present: [1, 9],
      },
    })
    expect(categoricalLegendClasses(bbk)).toEqual([
      { code: '1', label: 'Gebouwen', color: '#af0000' },
      { code: '9', label: 'Bomen', color: '#00c800' },
    ])
    // Without a colour table there is no class legend, and no value ramp either.
    const walous = dataset({ source_name: 'spw_walous_land_cover', source_metadata: { metric_kind: 'categorical_area', class_labels: { 1: 'Sol' } } })
    expect(categoricalLegendClasses(walous)).toBeNull()
    expect(isCategoricalRaster(walous)).toBe(true)
  })

  it('maps the Flemish land-cover raster to the land-cover theme only', () => {
    const bbk = dataset({ source_name: 'digitaal_vlaanderen_land_cover', dataset_type: 'raster', name: 'bbk.tif' })
    expect(DATA_THEMES.filter((theme) => datasetMatchesTheme(bbk, theme)).map((theme) => theme.id)).toEqual(['land_cover'])
  })

  it('prefers the governed copy of the same layer over the legacy copy', () => {
    const picked = pickThemeDataset([legacy, governed, boundedSelection], buildingsTheme, AREA_ID, 'Gemeente Mol', false, AREA_BBOX)
    expect(picked?.id).toBe('governed')
  })

  it('falls back to the legacy layer when the governed copy does not cover the area', () => {
    const picked = pickThemeDataset([legacy, governed], buildingsTheme, AREA_ID, 'Gemeente Mol', false, null)
    expect(picked?.id).toBe('legacy')
  })

  it('uses a complete regional AOI layer for its own area ahead of a preferred legacy source', () => {
    const regional = dataset({
      ...governed,
      id: 'regional',
      observed_at: '2026-11-19T00:00:00Z',
      temporal_series_key: 'grb:buildings:region',
      source_metadata: { ...governed.source_metadata, aoi_vector_layer_complete: true },
    })
    const preferredLegacy = dataset({ ...legacy, source_name: 'digitaal_vlaanderen_buildings_addresses_register' })
    const stale = dataset({
      ...regional,
      id: 'stale',
      observed_at: '2026-11-20T00:00:00Z',
      source_metadata: { ...regional.source_metadata, aoi_vector_area_changed: true },
    })

    expect(pickThemeDataset([preferredLegacy, stale, regional], buildingsTheme, AREA_ID, 'Vervoerregio Kempen', true, AREA_BBOX)?.id).toBe('regional')
    expect(pickThemeDataset([preferredLegacy, stale], buildingsTheme, AREA_ID, 'Vervoerregio Kempen', true, AREA_BBOX)?.id).toBe('legacy')
    expect(listThemeTemporalSeries([stale, regional], buildingsTheme, AREA_ID)).toEqual([])
    expect(datasetCoversSelectedArea(regional, 'other-area', 'Andere regio', true, AREA_BBOX)).toBe(false)
    expect(datasetCoversSelectedArea({ ...regional, provenance_status: 'incomplete' }, AREA_ID, 'Vervoerregio Kempen', true, AREA_BBOX)).toBe(false)
  })

  it('does not promote an internal partition into a theme, even with a matching extent', () => {
    const tile = dataset({
      ...governed,
      id: 'tile',
      source_metadata: { ...governed.source_metadata, aoi_vector_partition: true },
    })

    expect(pickThemeDataset([tile, legacy], buildingsTheme, AREA_ID, 'Vervoerregio Kempen', true, AREA_BBOX)?.id).toBe('legacy')
  })
})


describe('scoped vector jurisdictions', () => {
  const golden = 'RC Golden - language boundary'
  const bothZones = ['flanders', 'wallonia'] as const

  it.each(['roads', 'buildings'] as const)('uses the latest ready %s layer per authority', (theme) => {
    const flanders = dataset({
      ...governed,
      id: 'flanders',
      observed_at: '2026-11-21T00:00:00Z',
      reference_layer_name: theme,
      source_metadata: {
        ...governed.source_metadata,
        theme,
        aoi_vector_layer_complete: true,
        aoi_vector_coverage_zone: 'flanders',
        coverage_zones: ['flanders'],
        geometry_clipped_to_area: false,
      },
    })
    const wallonia = dataset({
      ...flanders,
      id: 'wallonia',
      source_name: 'spw_picc',
      source_metadata: {
        ...flanders.source_metadata,
        aoi_vector_coverage_zone: 'wallonia',
        coverage_zones: ['wallonia'],
      },
    })
    const newer = '2026-11-22T00:00:00Z'
    expect(scopedVectorLayersByTheme([
      { ...flanders, id: 'old', observed_at: '2026-11-20T00:00:00Z' },
      { ...wallonia, id: 'other-area', observed_at: newer, area_id: 'wrong' },
      { ...flanders, id: 'stale', observed_at: newer, source_metadata: { ...flanders.source_metadata, aoi_vector_area_changed: true } },
      { ...wallonia, id: 'tile', observed_at: newer, source_metadata: { ...wallonia.source_metadata, aoi_vector_partition: true } },
      { ...wallonia, id: 'wrong-source', observed_at: newer, source_name: 'grb' },
      { ...wallonia, id: 'wrong-scope', observed_at: newer, source_metadata: { ...wallonia.source_metadata, coverage_zones: ['flanders', 'wallonia'] } },
      wallonia,
      flanders,
    ], AREA_ID, bothZones, golden)).toMatchObject({ [theme]: [flanders, wallonia] })
    expect(scopedVectorLayersByTheme([flanders], AREA_ID, bothZones, golden)[theme]).toEqual([flanders])
    expect(scopedVectorLayersByTheme([flanders], AREA_ID, bothZones, 'Custom area')[theme]).toEqual([flanders])
    expect(scopedVectorLayersByTheme([], AREA_ID, bothZones, golden)[theme]).toEqual([])
  })

  it('keeps ordinary Mol and Kempen datasets on the original single-layer path', () => {
    const kempen = { ...governed, source_metadata: { ...governed.source_metadata, aoi_vector_layer_complete: true } }
    expect(scopedVectorLayersByTheme([governed, kempen], AREA_ID, ['flanders'], 'Vervoerregio Kempen')).toEqual({})
    expect(scopedVectorLayersByTheme([], null, bothZones, golden)).toEqual({})
  })

  it('keeps existing building layers in other areas intersecting both jurisdictions', () => {
    expect(scopedVectorLayersByTheme([governed], AREA_ID, bothZones, 'RC Golden - Belgium land')).toEqual({ roads: [] })
  })
})

it('prefers the clipped GRB buildings over demo fixtures only for the covered area', () => {
  const name = 'Demo AOI - Geel buildings'
  const fixture = dataset({ id: 'test', name: 'demo_reference_buildings.geojson', source: 'fixture', source_name: 'fixture', source_metadata: {} })
  const metadata = {
    theme: 'buildings', coverage_scope: 'bounded_selection', geometry_clipped_to_area: true,
    bbox_epsg4326: [AREA_BBOX.min_x, AREA_BBOX.min_y, AREA_BBOX.max_x, AREA_BBOX.max_y],
  }
  const clipped = dataset({ id: 'grb', provenance_status: 'complete', source_metadata: metadata })
  const pick = (layer: DatasetCreateResponse) => pickThemeDataset([fixture, layer], buildingsTheme, AREA_ID, name, false, AREA_BBOX)
  expect(pick(clipped)?.id).toBe('grb')
  expect(pick({ ...clipped, area_id: null })?.id).toBe('test')
  expect(pick({ ...clipped, source_metadata: { ...metadata, bbox_epsg4326: [5.1,51.2,5.2,51.3] } })?.id).toBe('test')
})

describe('selection share', () => {
  it('never reports more of the selection than all of it', () => {
    expect(selectionShareLabel(0.8032, 8_000)).toBe('100% dekking')
    expect(selectionShareLabel(0.4, 8_000)).toBe('50% dekking')
  })
})
