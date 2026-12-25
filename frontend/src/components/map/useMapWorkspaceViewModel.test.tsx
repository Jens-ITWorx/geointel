import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { BathymetrySourceRead, BrusselsTerrainProductRead, CoverageResolveResponse, OfficialVectorProductRead, SpwTerrainProductRead, TemporalComparisonResponse, ThematicRasterProductRead } from '../../types'
import type { MapWorkspaceProps } from './mapWorkspaceProps'
import { DATA_THEMES } from './mapWorkspaceThemes'
import { useMapWorkspaceViewModel } from './useMapWorkspaceViewModel'

// De drie hooks die de backend aanspreken worden vervangen; de rest
// (rechthoekselectie, overlays, volledige GIS-flow) draait echt mee.
// Stabiele objecten: de hook gebruikt ze in effect-afhankelijkheden.
const mocks = vi.hoisted(() => {
  const clearThemeInsights = vi.fn()
  const clearTemporalComparison = vi.fn()
  return {
    clearThemeInsights,
    clearTemporalComparison,
    insights: {
      themeInsights: [],
      themeFailures: [],
      themeInsightsLoading: false,
      themeInsightsError: null,
      loadThemeInsights: vi.fn(),
      clearThemeInsights,
    },
    official: {
      products: {
        thematic: [],
        walous: [],
        flandersLandCover: [],
        dhmv: [],
        spwTerrain: [],
        brusselsTerrain: [],
        floodHazard: [],
        grb: [],
        officialVector: [],
        bathymetry: [],
      },
      loading: false,
      error: null,
      resolveCoverage: vi.fn(),
      cancelCoverage: vi.fn(),
    },
    temporal: {
      temporalComparison: null as TemporalComparisonResponse | null,
      temporalRequest: null as import("../../lib/temporalEvidence").TemporalRequestContext | null,
      temporalComparisonLoading: false,
      temporalComparisonError: null as string | null,
      compareTemporalSnapshots: vi.fn(),
      clearTemporalComparison,
    },
  }
})
const { clearThemeInsights, clearTemporalComparison } = mocks

vi.mock('../../hooks/useMapThemeSelectionInsights', () => ({
  useMapThemeSelectionInsights: () => mocks.insights,
}))
vi.mock('../../hooks/useOfficialMapProducts', () => ({
  useOfficialMapProducts: () => mocks.official,
}))
vi.mock('../../hooks/useTemporalComparison', () => ({
  useTemporalComparison: () => mocks.temporal,
}))

function makeProps(overrides: Partial<MapWorkspaceProps> = {}): MapWorkspaceProps {
  return {
    selectedProjectId: null,
    projects: [],
    areas: [],
    selectedMapAreaId: '',
    areaFeatureCollection: null,
    mapFeatureCollection: null,
    mapLayerLabel: '',
    mapLayerSourceLabel: '',
    mapLayerProvenance: '',
    mapLayerVisible: true,
    mapLayerOpacity: 1,
    areaLayerVisible: true,
    areaLayerOpacity: 1,
    mapFeatureCount: 0,
    areaFeatureCount: 0,
    viewportVectorEnabled: false,
    viewportVectorStatus: null,
    viewportVectorTone: 'pending',
    fitMapDataOnChange: false,
    mapContentMode: 'dataset',
    analysisLayerAvailable: false,
    selectedMapFeature: null,
    mapSelectionBbox: null,
    mapSelectionResult: null,
    mapSelectionLoading: false,
    mapSelectionError: null,
    coverage: null,
    coverageLoading: false,
    coverageError: null,
    coverageDurationMs: null,
    coverageBudgetExceeded: false,
    workspaceLoading: false,
    workspaceError: null,
    selectionExporting: false,
    selectionExportError: null,
    latestSelectionExportPath: null,
    selectionDatasetSaving: false,
    selectionDatasetError: null,
    latestSelectionDataset: null,
    latestSelectionDatasetName: null,
    mapQaReferenceDatasets: [],
    selectedMapQaReferenceDatasetId: '',
    mapSelectionQaRunning: false,
    mapSelectionQaError: null,
    mapSelectionQaResult: null,
    latestMapSelectionQualityCheckId: null,
    orthophotoAnalysisStage: 'idle',
    orthophotoAnalysisStatus: '',
    orthophotoAnalysisError: null,
    orthophotoAnalysisRunning: false,
    orthophotoAnalysisQuality: null,
    orthophotoAnalysisDetectionCount: null,
    orthophotoProducts: [],
    selectedOrthophotoProductKey: '',
    orthophotoResult: null,
    orthophotoImageUrl: null,
    availableMapDatasets: [],
    selectedMapDatasetId: '',
    onSelectMapArea: vi.fn(),
    onActivateMunicipality: vi.fn(async () => null),
    onSetContextSourceLabel: vi.fn(),
    onSetContextLayerLabel: vi.fn(),
    onOpenDatasetInMap: vi.fn(),
    onSetAreaLayerVisible: vi.fn(),
    onSetAreaLayerOpacity: vi.fn(),
    onSetMapLayerVisible: vi.fn(),
    onSetMapLayerOpacity: vi.fn(),
    onSetMapContentMode: vi.fn(),
    onSelectMapFeature: vi.fn(),
    onMapViewportChange: vi.fn(),
    onSetMapSelectionBbox: vi.fn(),
    onRunMapSelectionExtract: vi.fn(async () => null),
    onClearMapSelectionExtract: vi.fn(),
    onExportMapSelection: vi.fn(async () => null),
    onPersistMapResult: vi.fn(async () => null),
    onDeriveMapSelectionDataset: vi.fn(async () => null),
    onSelectMapQaReferenceDataset: vi.fn(),
    onRunMapSelectionQa: vi.fn(async () => null),
    onOpenMapSelectionQualityEvidence: vi.fn(),
    onRunOrthophotoAnalysis: vi.fn(async () => false),
    onSelectOrthophotoProduct: vi.fn(),
    onRefreshProjectData: vi.fn(async () => undefined),
    onOpenAssistant: vi.fn(),
    onOpenExports: vi.fn(),
    ...overrides,
  }
}

describe('useMapWorkspaceViewModel', () => {
  beforeEach(() => {
    clearThemeInsights.mockClear()
    clearTemporalComparison.mockClear()
  })

  it('derives neutral defaults without a project or selection', () => {
    const { result } = renderHook(() => useMapWorkspaceViewModel(makeProps()))
    const vm = result.current
    expect(vm.activeScopeLabel).toBe('Werkgebied')
    expect(vm.coverageCounts).toEqual({ operational: 0, partial: 0, not_configured: 0, unsupported: 0 })
    expect(vm.visibleThemes).toBe(DATA_THEMES)
    expect(vm.selectedThemes).toEqual([])
    expect(vm.selectedMapArea).toBeUndefined()
    expect(vm.featureSummaryEntries).toEqual([])
    expect(vm.areaSelectionPreviewFeatures).toEqual([])
    expect(vm.resultsPanelOpen).toBe(false)
  })

  it('never draws the current layer as historical evidence before a comparison', () => {
    const current: GeoJSON.FeatureCollection = {
      type: 'FeatureCollection',
      features: [{ type: 'Feature', properties: {}, geometry: { type: 'Point', coordinates: [5, 51] } }],
    }
    const props = makeProps({ mapFeatureCollection: current })
    const { result } = renderHook(() => useMapWorkspaceViewModel(props))
    expect(result.current.explorerMapFeatureCollection).toBe(current)
    act(() => result.current.setExplorerMode('evolution'))
    expect(result.current.explorerMapFeatureCollection).toBeNull()
  })

  it('exports only evidence for the active rectangle and saved-area identity', async () => {
    const bbox = { min_x: 4, min_y: 50, max_x: 5, max_y: 51 }
    const selected = makeProps({ selectedProjectId: 'p1', mapSelectionBbox: bbox, mapSelectionAreaId: 'area-a' })
    const fixture = {
      earlier: { id: 'old', name: 'Oud', observed_at: '2018-01-01' },
      later: { id: 'new', name: 'Nieuw', observed_at: '2021-01-01' },
      selection_bbox: bbox, selection_area_id: 'area-a',
      geojson: { type: 'FeatureCollection', features: [] }, object_changes: { available: false },
    } as unknown as TemporalComparisonResponse
    mocks.temporal.temporalComparison = fixture
    try {
      const { result, rerender } = renderHook(({ props }) => useMapWorkspaceViewModel(props), { initialProps: { props: selected } })
      act(() => {
        result.current.setExplorerMode('evolution')
        result.current.setEarlierDatasetId('old')
        result.current.setLaterDatasetId('new')
      })
      expect(result.current.temporalComparison).toBe(fixture)
      await act(async () => { await result.current.persistActiveResultAndOpenDownloads() })
      expect(selected.onPersistMapResult).toHaveBeenCalledWith(expect.objectContaining({
        earlier_dataset_id: 'old', later_dataset_id: 'new', area_id: 'area-a',
      }))

      mocks.temporal.temporalRequest = { earlier: 'old', later: 'new', bbox, areaId: 'area-a' }
      mocks.temporal.temporalComparisonError = 'Old-area failure'
      rerender({ props: { ...selected, mapSelectionAreaId: 'area-b' } })
      expect(result.current.temporalComparison).toBeNull()
      expect(result.current.temporalComparisonError).toBeNull()
      await act(async () => { await result.current.persistActiveResultAndOpenDownloads() })
      expect(selected.onPersistMapResult).toHaveBeenCalledTimes(1)
    } finally {
      mocks.temporal.temporalComparison = null
      mocks.temporal.temporalRequest = null
      mocks.temporal.temporalComparisonError = null
    }
  })

  it('labels the active scope from the selected project', () => {
    const { result } = renderHook(() =>
      useMapWorkspaceViewModel(makeProps({
        selectedProjectId: 'p1',
        projects: [{ id: 'p1', name: 'Testproject', region: 'BE', status: 'active' }],
      })),
    )
    expect(result.current.activeScopeLabel).toBe('Testproject')
  })

  it('only exposes a population density when it has a population unit', () => {
    const bbox = { min_x: 4.369, min_y: 50.861, max_x: 4.375, max_y: 50.865 }
    const { result } = renderHook(() => useMapWorkspaceViewModel(makeProps({
      mapSelectionBbox: bbox,
      mapSelectionResult: {
        selection_bbox: bbox, feature_count: 4, limit: 500, truncated: false,
        geojson: { type: 'FeatureCollection', features: [] },
        summary: {
          metric_label: 'Inwoners', metric_value: 4898.2, metric_unit: 'inwoners',
          aggregation_method: 'area_weighted_sum', feature_count: 4, is_estimate: true,
        },
      },
    })))
    expect(result.current.activeSelectionResult?.summary?.metric_unit).toBe('inwoners')
    expect(result.current.activeSecondaryMetric).toBeNull()
    expect(result.current).not.toHaveProperty('selectedDensity')
  })

  it('counts coverage items per status, including not_configured', () => {
    const coverage = {
      project_id: 'p1',
      bbox: { min_x: 0, min_y: 0, max_x: 1, max_y: 1 },
      requested_themes: [],
      intersected_zones: [],
      outside_supported_scope: false,
      warnings: [],
      items: [
        { status: 'operational', theme: 'buildings' },
        { status: 'operational', theme: 'roads' },
        { status: 'not_configured', theme: 'roads' },
        { status: 'partial', theme: 'water' },
      ],
    } as unknown as CoverageResolveResponse
    const { result } = renderHook(() => useMapWorkspaceViewModel(makeProps({ coverage })))
    expect(result.current.coverageCounts).toEqual({ operational: 2, partial: 1, not_configured: 1, unsupported: 0 })
  })

  it('filters the theme list case-insensitively', () => {
    const { result } = renderHook(() => useMapWorkspaceViewModel(makeProps()))
    const target = DATA_THEMES[0]
    act(() => result.current.setThemeFilter(target.label.toUpperCase()))
    expect(result.current.visibleThemes.map((theme) => theme.id)).toContain(target.id)
    expect(result.current.visibleThemes.every((theme) => theme.label.toLowerCase().includes(target.label.toLowerCase()))).toBe(true)
    act(() => result.current.setThemeFilter('zzz-geen-thema'))
    expect(result.current.visibleThemes).toEqual([])
  })

  it('summarises only scalar feature properties, at most six', () => {
    const selectedMapFeature: GeoJSON.Feature = {
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [5.1, 51.2] },
      properties: { a: 1, b: 'x', c: null, d: { nested: true }, e: 2, f: 3, g: 4, h: 5, i: 6 },
    }
    const { result } = renderHook(() => useMapWorkspaceViewModel(makeProps({ selectedMapFeature })))
    const keys = result.current.featureSummaryEntries.map(([key]) => key)
    expect(keys).toEqual(['a', 'b', 'e', 'f', 'g', 'h'])
    expect(result.current.isBathymetryProfile).toBe(false)
    expect(result.current.bathymetryDocumentUrl).toBeNull()
  })

  it('only trusts bathymetry document links on the official host', () => {
    const feature = (url: string): GeoJSON.Feature => ({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [3, 51] },
      properties: { provider: 'vmm_vha_bathymetry_profiles', source_document_url: url },
    })
    const trusted = renderHook(() =>
      useMapWorkspaceViewModel(makeProps({ selectedMapFeature: feature('https://vha.waterinfo.be/doc.pdf') })),
    )
    expect(trusted.result.current.isBathymetryProfile).toBe(true)
    expect(trusted.result.current.bathymetryDocumentUrl).toBe('https://vha.waterinfo.be/doc.pdf')
    const untrusted = renderHook(() =>
      useMapWorkspaceViewModel(makeProps({ selectedMapFeature: feature('https://evil.example/doc.pdf') })),
    )
    expect(untrusted.result.current.bathymetryDocumentUrl).toBeNull()
  })

  it('turns two map clicks into a normalised selection rectangle', () => {
    const props = makeProps()
    const { result } = renderHook(() => useMapWorkspaceViewModel(props))
    act(() => result.current.startBboxSelection())
    expect(result.current.bboxSelectionMode).toBe(true)
    act(() => result.current.handleMapCoordinateSelect([5.2, 51.3]))
    expect(props.onSetMapSelectionBbox).not.toHaveBeenCalled()
    act(() => result.current.handleMapCoordinateSelect([5.0, 51.1]))
    expect(props.onSetMapSelectionBbox).toHaveBeenCalledTimes(1)
    const bbox = vi.mocked(props.onSetMapSelectionBbox).mock.calls[0][0]
    expect(bbox).toMatchObject({ min_x: 5.0, min_y: 51.1, max_x: 5.2, max_y: 51.3 })
    expect(result.current.bboxSelectionMode).toBe(false)
    expect(clearThemeInsights).toHaveBeenCalled()
  })

  it('clears the current selection before switching area', () => {
    const props = makeProps()
    const { result } = renderHook(() => useMapWorkspaceViewModel(props))
    act(() => result.current.handleSelectMapArea('area-2'))
    expect(props.onClearMapSelectionExtract).toHaveBeenCalled()
    expect(clearTemporalComparison).toHaveBeenCalled()
    expect(props.onSelectMapArea).toHaveBeenCalledWith('area-2')
  })

  it('keeps the saved polygon only for an explicitly area-bound selection', () => {
    const bbox = { min_x: 4.05, min_y: 50.70, max_x: 4.20, max_y: 50.80 }
    const props = makeProps({ mapSelectionBbox: bbox, mapSelectionAreaId: 'saved-area' })
    const { result, rerender } = renderHook(
      (options: MapWorkspaceProps) => useMapWorkspaceViewModel(options),
      { initialProps: props },
    )
    expect(result.current.areaIdForSelection(bbox)).toBe('saved-area')
    expect(result.current.areaIdForSelection({ ...bbox, min_y: 50.75 })).toBeUndefined()

    act(() => result.current.handleMapBboxSelect(bbox))
    expect(props.onSetMapSelectionBbox).toHaveBeenCalledWith(bbox, undefined)
    rerender({ ...props, mapSelectionAreaId: undefined })
    expect(result.current.areaIdForSelection(bbox)).toBeUndefined()
  })

  it('resolves every theme for the drawn rectangle and dispatches once while coverage is pending', async () => {
    const bbox = { min_x: 4.0, min_y: 50.70, max_x: 4.001, max_y: 50.701 }
    const props = makeProps({
      selectedProjectId: 'national',
      availableMapDatasets: [
        { id: 'walloon-soil', project_id: 'national', name: 'CNSW', source: 'spw_cnsw', source_name: 'spw_cnsw', dataset_type: 'vector', status: 'ready' },
        { id: 'other-area', project_id: 'national', name: 'CNSW', source: 'spw_cnsw', source_name: 'spw_cnsw', dataset_type: 'vector', status: 'ready' },
      ],
    })
    let finish!: (value: Partial<CoverageResolveResponse>) => void
    mocks.official.resolveCoverage.mockImplementationOnce(() => new Promise((resolve) => { finish = resolve }))
    const { result } = renderHook(() => useMapWorkspaceViewModel(props))
    act(() => result.current.toggleAllThemes())
    expect(result.current.selectedThemes).toHaveLength(DATA_THEMES.length)
    let first!: Promise<void>
    act(() => { first = result.current.analyzeSelection(bbox) })
    await act(async () => { await result.current.analyzeSelection(bbox) })
    expect(mocks.official.resolveCoverage).toHaveBeenCalledTimes(1)
    await act(async () => {
      finish({
        intersected_zones: ['wallonia'],
        items: [{
          zone: 'wallonia', theme: 'soil', status: 'operational', materialized_dataset_ids: ['walloon-soil'],
          evidence: [], source_names: ['spw_cnsw'], limitation_message: '',
        }],
      })
      await first
    })
    expect(mocks.insights.loadThemeInsights).toHaveBeenCalledWith(bbox, [
      expect.objectContaining({ themeId: 'soil', dataset: expect.objectContaining({ id: 'walloon-soil' }) }),
    ], undefined)
    act(() => result.current.toggleAllThemes())
    expect(result.current.selectedThemes).toHaveLength(0)
  })

  it.each([
    ['brussels', 4.355, true],
    ['wallonia', 4.355, false],
    ['brussels', 4.420, false],
  ] as const)('acquires UrbIS terrain only for eligible %s detail selections (%s)', async (zone, maxX, eligible) => {
    const terrain = mocks.official.products.brusselsTerrain as BrusselsTerrainProductRead[]
    const bbox = { min_x: 4.350, min_y: 50.84, max_x: maxX, max_y: 50.846 }
    const scope: CoverageResolveResponse = {
      project_id: 'national',
      intersected_zones: [zone],
      bbox: { minx: bbox.min_x, miny: bbox.min_y, maxx: bbox.max_x, maxy: bbox.max_y },
      outside_supported_scope: false, requested_themes: [], warnings: [], items: [],
    }
    terrain.push({
      key: 'urbis_dtm_2021', configured: true, coverage_zones: ['brussels'], display_name: 'UrbIS DTM',
    } as BrusselsTerrainProductRead)
    try {
      mocks.official.resolveCoverage.mockResolvedValueOnce(scope)
      const { result } = renderHook(() => useMapWorkspaceViewModel(makeProps({ selectedProjectId: 'national', coverage: scope })))
      act(() => result.current.toggleAllThemes())
      await act(async () => { await result.current.analyzeSelection(bbox) })
      const queries = mocks.insights.loadThemeInsights.mock.lastCall?.[1] ?? []
      expect(queries).toEqual(eligible ? [expect.objectContaining({
        themeId: 'elevation',
        acquisition: expect.objectContaining({ kind: 'brussels_terrain', productKey: 'urbis_dtm_2021', coverageZone: 'brussels' }),
      })] : [])
    } finally {
      terrain.length = 0
    }
  })

  it.each([true, false])('plans Walloon rasters only when their catalogues confirm local provisioning (%s)', async (configured) => {
    const walous = mocks.official.products.walous as ThematicRasterProductRead[]
    const terrain = mocks.official.products.spwTerrain as SpwTerrainProductRead[]
    const bbox = { min_x: 4.886, min_y: 50.397, max_x: 4.895, max_y: 50.405 }
    const scope: CoverageResolveResponse = { project_id: 'national', intersected_zones: ['wallonia'],
      bbox: { minx: bbox.min_x, miny: bbox.min_y, maxx: bbox.max_x, maxy: bbox.max_y },
      outside_supported_scope: false, requested_themes: [], warnings: [], items: [] }
    walous.push({ key: 'walous_land_cover_2023', configured, coverage_zones: ['wallonia'] } as ThematicRasterProductRead)
    terrain.push({ key: 'spw_mnt_1m_2021_2022', configured, coverage_zones: ['wallonia'] } as SpwTerrainProductRead)
    try {
      mocks.official.resolveCoverage.mockResolvedValueOnce(scope)
      const { result } = renderHook(() => useMapWorkspaceViewModel(makeProps({ selectedProjectId: 'national', coverage: scope })))
      act(() => result.current.toggleAllThemes())
      await act(async () => { await result.current.analyzeSelection(bbox) })
      const queries = mocks.insights.loadThemeInsights.mock.lastCall?.[1] ?? []
      expect(queries.map((query: { acquisition: { kind: string } }) => query.acquisition.kind).sort()).toEqual(configured ? ['spw_terrain', 'walous'] : [])
      expect(Object.keys(result.current.missingRasterSources).sort()).toEqual(configured ? [] : ['elevation', 'land_cover'])
    } finally {
      walous.length = 0
      terrain.length = 0
    }
  })

  it.each(['operational', 'partial'])('checks national Statbel before loading historical density (%s)', async status => {
    const products: unknown[] = mocks.official.products.thematic
    products.push({ key: 'density', theme: 'population', display_name: 'Density 2019' })
    try {
      const props = makeProps({
        selectedProjectId: 'national',
        availableMapDatasets: [{
          id: 'sectors', project_id: 'national', name: 'Statbel', source: 'statbel',
          source_name: 'statbel', reference_layer_name: 'statistical_sectors', dataset_type: 'vector', status: 'ready',
        }],
      })
      mocks.official.resolveCoverage.mockResolvedValueOnce({
        intersected_zones: ['flanders'], items: [{
          zone: 'flanders', theme: 'population', status, materialized_dataset_ids: ['sectors'],
          evidence: [{ dataset_id: 'sectors', source_name: 'statbel', covers_selection: null }],
        }],
      })
      const { result } = renderHook(() => useMapWorkspaceViewModel(props))
      act(() => result.current.toggleAllThemes())
      await act(async () => result.current.analyzeSelection({ min_x: 5.109, min_y: 51.183, max_x: 5.112, max_y: 51.185 }))
      const queries = mocks.insights.loadThemeInsights.mock.lastCall?.[1] ?? []
      expect(queries).toContainEqual(expect.objectContaining({ dataset: expect.objectContaining({ id: 'sectors' }) }))
      expect(queries).toHaveLength(status === 'operational' ? 1 : 2)
    } finally {
      products.length = 0
    }
  })

  it.each([true, false, null, 'single'])('checks each PICC water product against its own coverage evidence (%s)', async (mode) => {
    const covers = mode === 'single' ? true : mode
    const bbox = { min_x: 4.88, min_y: 50.39, max_x: 4.885, max_y: 50.395 }
    const products = mocks.official.products.officialVector as OfficialVectorProductRead[]
    const keys = ['spw_picc_waterways', 'spw_picc_water_surfaces']
    products.push(...keys.map((key) => ({
      key, display_name: key, theme: 'water', coverage_zones: ['wallonia'], source_name: 'spw_picc',
    }) as OfficialVectorProductRead))
    try {
      const props = makeProps({
        selectedProjectId: 'national',
        availableMapDatasets: [{
          id: 'waterways', project_id: 'national', name: 'PICC waterways', source: 'spw_picc',
          source_name: 'spw_picc', dataset_type: 'vector', status: 'ready',
          source_metadata: { product_key: keys[0] },
        }],
      })
      mocks.official.resolveCoverage.mockResolvedValueOnce({
        intersected_zones: ['wallonia'], items: [{
          zone: 'wallonia', theme: 'surface_water', status: 'operational', materialized_dataset_ids: ['waterways'],
          evidence: [{ dataset_id: 'waterways', source_name: 'spw_picc', covers_selection: covers }],
        }],
      })
      const { result } = renderHook(() => useMapWorkspaceViewModel(props))
      if (mode === 'single') {
        act(() => result.current.selectDataTheme(DATA_THEMES.find(theme => theme.id === 'water')!))
      } else {
        act(() => result.current.toggleAllThemes())
      }
      await act(async () => result.current.analyzeSelection(bbox))
      const queries = mocks.insights.loadThemeInsights.mock.lastCall?.[1] ?? []
      const acquisitions = queries.flatMap((query: { acquisition?: { productKey: string } }) =>
        query.acquisition ? [query.acquisition.productKey] : [])
      expect(acquisitions).toEqual(covers ? [keys[1]] : keys)
    } finally {
      products.length = 0
    }
  })

  it('drops a smaller stored snapshot once another source measures the whole selection', async () => {
    // 2 km over central Brussels: too large for the UrbIS terrain request,
    // so DHMV measures it. An older 200 m UrbIS terrain clip must not be
    // reported beside it as if it described the selection.
    const bbox = { min_x: 4.34, min_y: 50.84, max_x: 4.37, max_y: 50.86 }
    const dhmv = mocks.official.products.dhmv as unknown[]
    dhmv.push({ key: 'dtm_1m', display_name: 'DHMV II DTM', configured: true })
    try {
      const props = makeProps({
        selectedProjectId: 'national',
        availableMapDatasets: [{
          id: 'old-clip', project_id: 'national', name: 'UrbIS DTM', source: 'brussels_terrain',
          source_name: 'brussels_terrain', dataset_type: 'raster', status: 'ready',
          source_metadata: { product_key: 'urbis_dtm_2021', coverage_zones: ['brussels'], bbox_epsg4326: [4.35, 50.846, 4.353, 50.848] },
        }],
      })
      mocks.official.resolveCoverage.mockResolvedValueOnce({
        intersected_zones: ['brussels'], items: [{
          zone: 'brussels', theme: 'elevation', status: 'partial', materialized_dataset_ids: ['old-clip'],
          evidence: [{ dataset_id: 'old-clip', source_name: 'brussels_terrain', covers_selection: false }],
          source_names: ['brussels_terrain'], limitation_message: '',
        }],
      })
      const { result } = renderHook(() => useMapWorkspaceViewModel(props))
      act(() => result.current.selectDataTheme(DATA_THEMES.find(theme => theme.id === 'elevation')!))
      await act(async () => result.current.analyzeSelection(bbox))
      const queries = mocks.insights.loadThemeInsights.mock.lastCall?.[1] ?? []
      expect(queries).toEqual([expect.objectContaining({
        themeId: 'elevation', acquisition: expect.objectContaining({ kind: 'dhmv', coverageZone: 'brussels' }),
      })])
    } finally {
      dhmv.length = 0
    }
  })

  it('starts all themes without waiting for React to commit the selection', async () => {
    const bbox = { min_x: 2.71, min_y: 51.45, max_x: 2.72, max_y: 51.46 }
    const products = mocks.official.products.bathymetry as BathymetrySourceRead[]
    products.push({ key: 'emodnet_mean_lat_2024', acquisition_supported: true, configured: true } as BathymetrySourceRead)
    try {
      mocks.official.resolveCoverage.mockResolvedValueOnce({
        intersected_zones: ['belgian_north_sea', 'territorial_sea', 'continental_shelf'], items: [],
      })
      const { result } = renderHook(() => useMapWorkspaceViewModel(makeProps({ selectedProjectId: 'sea' })))
      await act(async () => result.current.analyzeAllThemes(bbox, 'offshore'))
      expect(result.current.selectedThemes).toHaveLength(DATA_THEMES.length)
      expect(mocks.insights.loadThemeInsights).toHaveBeenCalledWith(bbox, [
        expect.objectContaining({ themeId: 'bathymetry', acquisition: expect.objectContaining({ kind: 'emodnet_bathymetry' }) }),
      ], 'offshore')
    } finally {
      products.length = 0
    }
  })

  it('reports a failed rectangle coverage lookup separately from an empty geographic result', async () => {
    const bbox = { min_x: 4, min_y: 50, max_x: 4.001, max_y: 50.001 }
    const props = makeProps({ selectedProjectId: 'national' })
    mocks.official.resolveCoverage.mockResolvedValueOnce(null)
    const { result } = renderHook(() => useMapWorkspaceViewModel(props))
    act(() => result.current.toggleAllThemes())
    await act(async () => result.current.analyzeSelection(bbox))
    expect(result.current.rectangleCoverageFailed).toBe(true)
    expect(mocks.insights.loadThemeInsights).toHaveBeenLastCalledWith(bbox, [], undefined)
    mocks.official.resolveCoverage.mockResolvedValueOnce({ intersected_zones: [], items: [] })
    await act(async () => result.current.analyzeSelection(bbox))
    expect(result.current.rectangleCoverageFailed).toBe(false)
  })

  it('shows an automatically chosen layer without opening the map view', () => {
    const props = makeProps({
      selectedProjectId: 'national',
      availableMapDatasets: [{
        id: 'sectors', project_id: 'national', name: 'Statbel', source: 'statbel',
        source_name: 'statbel', reference_layer_name: 'statistical_sectors', dataset_type: 'vector', status: 'ready',
      }],
    } as never)
    renderHook(() => useMapWorkspaceViewModel(props))
    expect(props.onOpenDatasetInMap).toHaveBeenCalled()
    for (const call of (props.onOpenDatasetInMap as ReturnType<typeof vi.fn>).mock.calls) {
      expect(call[1]).toEqual({ navigate: false })
    }
  })

  it('does not activate a theme that has no dataset or on-demand product', () => {
    const props = makeProps()
    const { result } = renderHook(() => useMapWorkspaceViewModel(props))
    act(() => result.current.selectDataTheme(DATA_THEMES[0]))
    expect(result.current.selectedThemeIds).toEqual([])
    expect(props.onOpenDatasetInMap).not.toHaveBeenCalled()
  })
})
