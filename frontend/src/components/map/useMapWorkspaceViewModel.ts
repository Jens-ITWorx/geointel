/**
 * Everything the map workspace derives from its props: selected themes, the
 * datasets that answer them, the overlays, the temporal series, the handlers.
 *
 * Extracted so the two render paths — the explorer and the advanced workbench —
 * can each be their own module while naming one typed object instead of a
 * hundred loose values. `MapWorkspaceViewModel` is derived from what this
 * returns, so the shape cannot drift from what it actually produces.
 */

import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import type { CoverageStatus, DatasetCreateResponse, MapResultExportRequest, MapViewportState, TemporalComparisonResponse, VectorSelectionBBox } from '../../types'
import { useMapThemeSelectionInsights, type MapThemeQuery } from '../../hooks/useMapThemeSelectionInsights'
import { useOfficialMapProducts } from '../../hooks/useOfficialMapProducts'
import { useTemporalComparison } from '../../hooks/useTemporalComparison'
import { historicalChangeOverlay, sameTemporalSelection, temporalEvidenceMatches, type HistoricalChangeFilter } from '../../lib/temporalEvidence'
import { useMapImageOverlays } from '../../hooks/useMapImageOverlays'
import { useMapRectangleSelection } from '../../hooks/useMapRectangleSelection'
import { useFullGisWorkflow } from '../../hooks/useFullGisWorkflow'
import { FLANDERS_WORKSPACE_PROJECT_NAME } from '../../config/primaryFocus'
import { bboxesEqual, copyText, datasetIntersectsSelection, downloadJsonFile, getAreaBBox, getFeatureBBox, getFeatureCollectionBBox, getFeatureGeometrySummary, isMunicipalityAreaName, operationalScopeProjectLabel, parseBboxInput, persistedDatasetSupportsSelection, productCoversZones, safeFileStem, selectedAreaCoverageZones, selectedFeatureCollection, selectionAnalysisScale, selectionAreaSquareMetres, selectionDimensions, selectionFeatureLimit, selectionMetricLabel, splitSelectionBbox, vectorSelectionDownloadPayload } from './mapWorkspaceUtils'
import { COVERAGE_THEME_BY_MAP_THEME, DATA_THEMES, categoricalLegendClasses, isCategoricalRaster, DATA_THEME_MAP_STYLES, DEFAULT_AREA_SELECTION_FILENAME, DEFAULT_SELECTED_FEATURE_FILENAME, EMPTY_TEMPORAL_SERIES, SCOPED_VECTOR_ZONES, coverageZoneLabel, datasetCoversSelectedArea, datasetExtentCoversSelection, datasetExtentEpsg4326, datasetProductKey, floodScenarioLabel, isPartitionedBathymetry, isPartitionedRaster, listThemeTemporalSeries, scopedVectorZone, scopedVectorLayersByTheme, pickThemeDataset, productSupportsSelection, rasterPartitionsForDataset, themeIdForDataset, type DataTheme, type DataThemeId, type ScopedVectorZone, type OnDemandMapProduct, type PlannedOnDemandMapProduct, type TemporalSeriesGroup } from './mapWorkspaceThemes'
import type { MapWorkspaceProps } from './mapWorkspaceProps'
import { datasetMatchesTheme, selectionShareLabel } from './mapWorkspaceThemes'
import { analyzeRegionalOrthophotos, type RegionalOrthophoto } from './regionalOrthophotos'

export function useMapWorkspaceViewModel({

  readOnly = false,
  managementLocked = false,
  sourceAcquisitionEnabled = true,
  queryConcurrency = 3,
  secondaryResultsContainer = null,
  selectedProjectId,
  projects,
  areas,
  selectedMapAreaId,
  areaFeatureCollection,
  mapFeatureCollection,
  qualityEvidenceGeoJson = null,
  qualityEvidenceFeatureCount = 0,
  qualityEvidenceLoading = false,
  qualityEvidenceError = null,
  qualityEvidenceWarnings = [],
  mapLayerLabel,
  mapLayerSourceLabel,
  mapLayerProvenance,
  mapLayerVisible,
  mapLayerOpacity,
  areaLayerVisible,
  areaLayerOpacity,
  mapFeatureCount,
  areaFeatureCount,
  viewportVectorEnabled,
  viewportVectorStatus,
  viewportVectorTone,
  fitMapDataOnChange,
  mapContentMode,
  analysisLayerAvailable,
  selectedMapFeature,
  selectedFeature = selectedMapFeature,
  mapSelectionBbox,
  mapSelectionAreaId,
  mapSelectionResult,
  mapSelectionLoading,
  mapSelectionError,
  coverage,
  coverageLoading,
  coverageError,
  coverageDurationMs,
  coverageBudgetExceeded,
  workspaceLoading,
  workspaceError,
  selectionExporting,
  selectionExportError,
  latestSelectionExportPath,
  selectionDatasetSaving,
  selectionDatasetError,
  latestSelectionDataset,
  latestSelectionDatasetName,
  mapQaReferenceDatasets,
  selectedMapQaReferenceDatasetId,
  mapSelectionQaRunning,
  mapSelectionQaError,
  mapSelectionQaResult,
  latestMapSelectionQualityCheckId,
  orthophotoAnalysisStage,
  orthophotoAnalysisStatus,
  orthophotoAnalysisError,
  orthophotoAnalysisRunning,
  orthophotoAnalysisQuality,
  orthophotoAnalysisDetectionCount,
  orthophotoProducts,
  selectedOrthophotoProductKey,
  orthophotoResult,
  orthophotoImageUrl,
  availableMapDatasets,
  selectedMapDatasetId,
  onSelectMapArea,
  onActivateMunicipality,
  onSetContextSourceLabel,
  onSetContextLayerLabel,
  onSelectionPreview,
  onOpenDatasetInMap,
  onSetAreaLayerVisible,
  onSetAreaLayerOpacity,
  onSetMapLayerVisible,
  onSetMapLayerOpacity,
  onSetMapContentMode,
  onSelectMapFeature,
  onMapViewportChange,
  onSetMapSelectionBbox,
  onRunMapSelectionExtract,
  onClearMapSelectionExtract,
  onExportMapSelection,
  onPersistMapResult,
  onDeriveMapSelectionDataset,
  onSelectMapQaReferenceDataset,
  onRunMapSelectionQa,
  onOpenMapSelectionQualityEvidence,
  onRunOrthophotoAnalysis,
  onSelectOrthophotoProduct,
  onClearQualityEvidence,
  onRefreshProjectData,
  onOpenAssistant,
  onOpenExports,
}: MapWorkspaceProps) {
  const [advancedMode, setAdvancedMode] = useState(false)
  useEffect(() => {
    if (readOnly && advancedMode) setAdvancedMode(false)
  }, [advancedMode, readOnly])
  const [activeThemeId, setActiveThemeId] = useState<DataThemeId>(() => {
    const selectedDataset = availableMapDatasets.find((dataset) => dataset.id === selectedMapDatasetId) ?? null
    return themeIdForDataset(selectedDataset) ?? 'buildings'
  })
  const [selectedThemeIds, setSelectedThemeIds] = useState<DataThemeId[]>([])
  const [themeFilter, setThemeFilter] = useState('')
  const [resultsPanelOpen, setResultsPanelOpen] = useState(false)
  const activeScopeProject = projects.find((project) => project.id === selectedProjectId) ?? null
  const activeScopeLabel = activeScopeProject ? operationalScopeProjectLabel(activeScopeProject) : 'Werkgebied'
  const selectedMapArea = areas.find((area) => area.id === selectedMapAreaId)
  const selectedMapAreaBBox = useMemo(
    () => getAreaBBox(selectedMapArea),
    [selectedMapArea],
  )
  // Stored layers count as a local source only where they overlap the place
  // the operator works on: the chosen area, else the drawn selection, else
  // the map view. A layer elsewhere in Belgium is no source for this place.
  const [mapViewportBBox, setMapViewportBBox] = useState<VectorSelectionBBox | null>(null)
  const trackMapViewport = useCallback((viewport: MapViewportState) => {
    setMapViewportBBox((current) => (bboxesEqual(current, viewport.bbox) ? current : viewport.bbox))
  }, [])
  const localReferenceBBox = selectedMapAreaBBox ?? mapSelectionBbox ?? mapViewportBBox
  const selectedCoverageZones = useMemo(
    () => selectedAreaCoverageZones(selectedMapArea?.name),
    [selectedMapArea?.name],
  )
  const flandersScopeSelected = Boolean(
    selectedCoverageZones?.includes('flanders')
      || (!selectedCoverageZones && activeScopeProject?.name === FLANDERS_WORKSPACE_PROJECT_NAME),
  )
  const walloniaScopeSelected = Boolean(selectedCoverageZones?.includes('wallonia'))
  const dhmvScopeSelected = flandersScopeSelected || Boolean(selectedCoverageZones?.includes('brussels'))
  const {
    themeInsights,
    themeEmptyResults = [],
    themeFailures,
    themeInsightsLoading,
    themeInsightsError: themeResultsError,
    loadThemeInsights,
    clearThemeInsights: resetInsightResults,
  } = useMapThemeSelectionInsights<DataThemeId>(
    selectedProjectId, onRefreshProjectData, readOnly || managementLocked ? Math.min(queryConcurrency, 2) : queryConcurrency,
  )
  const {
    products: officialMapProducts,
    loading: officialMapProductsLoading,
    error: officialMapProductsError,
    resolveCoverage,
    cancelCoverage,
  } = useOfficialMapProducts(selectedProjectId)
  const {
    temporalComparison: comparisonResponse,
    temporalRequest,
    temporalComparisonLoading: comparisonLoading,
    temporalComparisonError: comparisonError,
    compareTemporalSnapshots,
    clearTemporalComparison,
  } = useTemporalComparison(selectedProjectId)
  const [analysisMode, setAnalysisMode] = useState<'current' | 'evolution'>('current')
  const [selectedFloodHazardDatasetId, setSelectedFloodHazardDatasetId] = useState('')
  const [selectedDhmvProductKey, setSelectedDhmvProductKey] = useState<'dtm_1m' | 'dsm_1m'>('dtm_1m')
  const [selectedFloodHazardProductKey, setSelectedFloodHazardProductKey] = useState('pluviaal_current_t100')
  const [selectedTemporalSeriesKey, setSelectedTemporalSeriesKey] = useState('')
  const [earlierDatasetId, setEarlierDatasetId] = useState('')
  const [laterDatasetId, setLaterDatasetId] = useState('')
  // The AOI can change through panning/drawing, props or a saved polygon
  // selection with identical bounds. Match it at render time, not just in handlers.
  const temporalRequestCurrent = analysisMode === 'evolution' && sameTemporalSelection(
    temporalRequest, earlierDatasetId, laterDatasetId, mapSelectionBbox, mapSelectionAreaId,
  )
  const temporalComparisonLoading = temporalRequestCurrent && comparisonLoading
  const temporalComparisonError = temporalRequestCurrent ? comparisonError : null
  const temporalComparison = analysisMode === 'evolution' && temporalEvidenceMatches(
    comparisonResponse, earlierDatasetId, laterDatasetId, mapSelectionBbox, mapSelectionAreaId,
  ) ? comparisonResponse : null
  const [changeSelection, setChangeSelection] = useState<{
    comparison: TemporalComparisonResponse
    filter: HistoricalChangeFilter
  } | null>(null)
  const temporalChangeFilter = changeSelection?.comparison === temporalComparison
    ? changeSelection?.filter ?? 'all'
    : 'all'
  const selectTemporalChangeFilter = (filter: HistoricalChangeFilter) => {
    if (!temporalComparison) return
    setChangeSelection({ comparison: temporalComparison, filter })
    onSelectMapFeature(null)
  }

  const rectangle = useMapRectangleSelection(mapSelectionBbox)
  const {
    drawing: bboxSelectionMode,
    setDrawing: setBboxSelectionMode,
    bboxInput,
    setBboxInput,
  } = rectangle
  const [mapAnalysisDurationMs, setMapAnalysisDurationMs] = useState<number | null>(null)
  const mapAnalysisRequestSequence = useRef(0)
  const analysisInFlight = useRef(false)
  const [analysisPending, setAnalysisPending] = useState(false)
  const [regionalOrthophotos, setRegionalOrthophotos] = useState<RegionalOrthophoto[]>([])
  const [rectangleCoverageFailed, setRectangleCoverageFailed] = useState(false)
  const themeResultsLoading = themeInsightsLoading || analysisPending
  useEffect(() => {
    mapAnalysisRequestSequence.current += 1
    setRegionalOrthophotos([])
    setRectangleCoverageFailed(false)
    analysisInFlight.current = false
    setAnalysisPending(false)
    setMapAnalysisDurationMs(null)
  }, [selectedProjectId])
  const clearThemeInsights = () => {
    cancelCoverage()
    mapAnalysisRequestSequence.current += 1
    analysisInFlight.current = false
    setAnalysisPending(false)
    setRegionalOrthophotos([])
    setRectangleCoverageFailed(false)
    setMapAnalysisDurationMs(null)
    resetInsightResults()
  }
  const regionalScopeSelected = Boolean(selectedMapArea && !isMunicipalityAreaName(selectedMapArea.name))
  const featureProperties = selectedMapFeature?.properties ?? null
  const isBathymetryProfile = featureProperties?.['provider'] === 'vmm_vha_bathymetry_profiles'
    || featureProperties?.['measurement_semantics'] === 'historical_cross_section_profile_point'
  const bathymetryDocumentUrl = typeof featureProperties?.['source_document_url'] === 'string'
    && featureProperties['source_document_url'].startsWith('https://vha.waterinfo.be/')
    ? featureProperties['source_document_url']
    : null
  const featureSummaryEntries = featureProperties
    ? Object.entries(featureProperties)
        .filter(([, value]) => value !== null && value !== undefined && typeof value !== 'object')
        .slice(0, 6)
    : []
  const featureExtractionEntries = featureProperties ? Object.entries(featureProperties).slice(0, 48) : []
  const featureGeometrySummary = getFeatureGeometrySummary(selectedMapFeature)
  const selectedFeatureGeoJson = selectedMapFeature ? selectedFeatureCollection(selectedMapFeature) : null
  const selectedFeatureBbox = useMemo(() => getFeatureBBox(selectedMapFeature), [selectedMapFeature])
  const activeLayerBbox = useMemo(() => getFeatureCollectionBBox(mapFeatureCollection), [mapFeatureCollection])
  // Only while the area layer is on the map, as before; the bounds are the
  // exact ones, not those of the (possibly simplified) drawn outline.
  const selectedAreaBbox = useMemo(
    () => (areaFeatureCollection ? getAreaBBox(selectedMapArea) : null),
    [areaFeatureCollection, selectedMapArea],
  )
  const currentSelectionBbox = parseBboxInput(bboxInput)
  const areaSelectionFeatures = mapSelectionResult?.geojson.features ?? []
  const areaSelectionPreviewFeatures = areaSelectionFeatures.slice(0, 12)
  const selectedFeatureStem = safeFileStem(
    featureProperties?.['name'] ?? featureProperties?.['id'] ?? featureProperties?.['source_feature_id'] ?? 'selected-feature',
  )
  const selectedFeatureFilename = selectedFeatureStem === 'selected-feature' ? DEFAULT_SELECTED_FEATURE_FILENAME : `${selectedFeatureStem}.geojson`
  const selectedMapDataset = availableMapDatasets.find((dataset) => dataset.id === selectedMapDatasetId) ?? null
  const usesDefaultOsmBasemap = !import.meta.env.VITE_MAP_STYLE_URL
  const floodHazardDatasets = useMemo(
    () => {
      const scoped = availableMapDatasets
        .filter(
          (dataset) =>
            dataset.source_name === 'vmm_flood_hazard'
            && datasetCoversSelectedArea(dataset, selectedMapAreaId, selectedMapArea?.name, regionalScopeSelected, localReferenceBBox),
        )
        .sort((left, right) => floodScenarioLabel(left).localeCompare(floodScenarioLabel(right), 'nl'))
      if (!regionalScopeSelected) {
        return scoped
      }
      const products = new Map<string, DatasetCreateResponse>()
      for (const dataset of scoped) {
        const key = datasetProductKey(dataset)
        if (key && !products.has(key)) {
          products.set(key, dataset)
        }
      }
      return Array.from(products.values())
    },
    [availableMapDatasets, regionalScopeSelected, selectedMapArea?.name, localReferenceBBox, selectedMapAreaId],
  )
  const exactCoverageForArea = mapSelectionAreaId === selectedMapAreaId && selectedMapAreaBBox && coverage?.bbox && bboxesEqual(selectedMapAreaBBox, {
    min_x: coverage.bbox.minx,
    min_y: coverage.bbox.miny,
    max_x: coverage.bbox.maxx,
    max_y: coverage.bbox.maxy,
    crs: 'EPSG:4326',
  }) ? coverage.intersected_zones : null
  const areaCoverageZones = exactCoverageForArea ?? selectedCoverageZones
  const scopedZonesForArea = useMemo(
    () => SCOPED_VECTOR_ZONES.filter((zone) => areaCoverageZones?.includes(zone)),
    [areaCoverageZones],
  )
  const scopedLayersByTheme = useMemo(
    () => scopedVectorLayersByTheme(availableMapDatasets, selectedMapAreaId, scopedZonesForArea, selectedMapArea?.name),
    [availableMapDatasets, selectedMapAreaId, scopedZonesForArea, selectedMapArea?.name],
  )
  const displayedScopedZones = scopedZonesForArea.length > 0 ? scopedZonesForArea : SCOPED_VECTOR_ZONES
  const [selectedScopedZoneByTheme, setSelectedScopedZoneByTheme] = useState<Partial<Record<DataThemeId, ScopedVectorZone>>>({})
  const themeDatasetMap = useMemo(() => {
    const result = Object.fromEntries(
      DATA_THEMES.map((theme) => [
        theme.id,
        pickThemeDataset(
          availableMapDatasets,
          theme,
          selectedMapAreaId,
          selectedMapArea?.name,
          regionalScopeSelected,
          localReferenceBBox,
        ),
      ]),
    ) as Record<DataThemeId, DatasetCreateResponse | null>
    for (const theme of DATA_THEMES) {
      const layers = scopedLayersByTheme[theme.id]
      if (layers) {
        result[theme.id] = layers.find((item) => scopedVectorZone(item) === selectedScopedZoneByTheme[theme.id])
          ?? layers[0] ?? null
      }
    }
    const selectedFloodHazard = floodHazardDatasets.find(
      (dataset) =>
        dataset.id === selectedFloodHazardDatasetId
        || (flandersScopeSelected && datasetProductKey(dataset) === selectedFloodHazardProductKey),
    )
    if (selectedFloodHazard) {
      result.flood_hazard = selectedFloodHazard
    } else if (flandersScopeSelected && officialMapProducts.floodHazard.length > 0) {
      result.flood_hazard = null
    }
    if (dhmvScopeSelected && officialMapProducts.dhmv.length > 0) {
      result.elevation = availableMapDatasets.find(
        (dataset) =>
          dataset.source_name === 'digitaal_vlaanderen_dhmv'
          && datasetProductKey(dataset) === selectedDhmvProductKey
          && datasetCoversSelectedArea(dataset, selectedMapAreaId, selectedMapArea?.name, regionalScopeSelected, localReferenceBBox),
      ) ?? null
    }
    if (walloniaScopeSelected && officialMapProducts.spwTerrain.some((product) => product.configured)) {
      result.elevation = availableMapDatasets.find(
        (dataset) =>
          dataset.source_name === 'spw_terrain'
          && datasetProductKey(dataset) === 'spw_mnt_1m_2021_2022'
          && datasetCoversSelectedArea(dataset, selectedMapAreaId, selectedMapArea?.name, regionalScopeSelected, localReferenceBBox),
      ) ?? null
    }
    if (flandersScopeSelected && officialMapProducts.thematic.length > 0) {
      for (const product of officialMapProducts.thematic) {
        if (!result[product.theme]) {
          result[product.theme] = null
        }
      }
    }
    if (flandersScopeSelected && officialMapProducts.grb.length > 0) {
      for (const product of officialMapProducts.grb) {
        if (!result[product.key]) {
          result[product.key] = null
        }
      }
    }
    if (officialMapProducts.officialVector.length > 0) {
      for (const product of officialMapProducts.officialVector.filter((item) =>
        productCoversZones(item.coverage_zones, selectedCoverageZones),
      )) {
        if (!result[product.theme]) {
          result[product.theme] = null
        }
      }
    }
    return result
  }, [
    availableMapDatasets,
    flandersScopeSelected,
    dhmvScopeSelected,
    floodHazardDatasets,
    officialMapProducts.dhmv.length,
    officialMapProducts.spwTerrain,
    officialMapProducts.floodHazard.length,
    officialMapProducts.grb,
    officialMapProducts.officialVector,
    officialMapProducts.thematic,
    regionalScopeSelected,
    selectedDhmvProductKey,
    selectedFloodHazardDatasetId,
    selectedFloodHazardProductKey,
    selectedMapArea?.name,
    localReferenceBBox,
    selectedMapAreaId,
    selectedCoverageZones,
    scopedLayersByTheme,
    selectedScopedZoneByTheme,
    walloniaScopeSelected,
  ])
  const themePartitionMap = useMemo(
    () =>
      Object.fromEntries(
        DATA_THEMES.map((theme) => [
          theme.id,
          rasterPartitionsForDataset(
            availableMapDatasets,
            themeDatasetMap[theme.id],
            selectedMapAreaId,
            selectedMapArea?.name,
            regionalScopeSelected,
          ),
        ]),
      ) as Record<DataThemeId, DatasetCreateResponse[]>,
    [availableMapDatasets, regionalScopeSelected, selectedMapArea?.name, selectedMapAreaId, themeDatasetMap],
  )
  const activeTheme = DATA_THEMES.find((theme) => theme.id === activeThemeId) ?? DATA_THEMES[0]
  const activeCoverageTheme = COVERAGE_THEME_BY_MAP_THEME[activeTheme.id]
  // Eén normalisatie: hiervoor stond er een guard op de filter, geen op de
  // reduce en geen op de some. Half geguard is de eigenlijke fout — het wekt
  // zekerheid zonder die te bieden.
  const dekkingsItems = coverage?.items ?? []
  const activeCoverageItems = dekkingsItems.filter((item) => item.theme === activeCoverageTheme)
  const coverageCounts = useMemo(
    () => dekkingsItems.reduce<Record<CoverageStatus, number>>(
      (counts, item) => ({ ...counts, [item.status]: counts[item.status] + 1 }),
      { operational: 0, partial: 0, not_configured: 0, unsupported: 0 },
    ),
    [dekkingsItems],
  )
  const onDemandProductsForZones = useCallback((zones: string[] | null): OnDemandMapProduct[] => {
    const result: OnDemandMapProduct[] = []
    const effectiveZones = zones ?? selectedCoverageZones
    // Before a selection the region is unknown: list every regional product so
    // the theme list can say a source per region will be fetched. An analysis
    // always passes the resolved zones, never null.
    const regionUnknown = !effectiveZones
    const includesFlanders = Boolean(regionUnknown || effectiveZones?.includes('flanders'))
    const includesWallonia = Boolean(regionUnknown || effectiveZones?.includes('wallonia'))
    if (includesFlanders) {
      for (const product of officialMapProducts.thematic) {
        result.push({
          kind: 'thematic_raster',
          sourceName: 'department_omgeving_thematic_raster',
          productKey: product.key,
          displayName: product.display_name,
          theme: product.theme,
          availabilityLabel: `${product.native_resolution_m} m · ${product.observation_year} · automatisch bij selectie`,
          attribution: product.attribution,
          limitationMessage: product.limitation_message,
          coverageZones: ['flanders'],
        })
      }
      for (const product of officialMapProducts.grb) {
        result.push({
          kind: 'grb',
          sourceName: 'grb',
          productKey: product.key,
          displayName: product.display_name,
          theme: product.key,
          availabilityLabel: 'officiële vectorbron · automatisch bij selectie',
          attribution: product.attribution,
          limitationMessage: product.limitation_message,
          coverageZones: ['flanders'],
        })
      }
      for (const source of officialMapProducts.bathymetry.filter(
        (item) =>
          item.key === 'vha_inland_profiles'
          && item.acquisition_supported
          && item.configured,
      )) {
        result.push({
          kind: 'bathymetry_profiles',
          sourceName: 'vmm_vha_bathymetry_profiles',
          productKey: source.key,
          displayName: source.display_name,
          theme: 'bathymetry',
          availabilityLabel: 'historische profielpunten · automatisch bij selectie',
          attribution: source.attribution,
          limitationMessage: source.limitation_message,
          coverageZones: ['flanders'],
        })
      }
    }
    const marineZones = ['belgian_north_sea', 'territorial_sea', 'exclusive_economic_zone', 'continental_shelf']
    const emodnet = officialMapProducts.bathymetry.find((source) => source.key === 'emodnet_mean_lat_2024'
      && source.acquisition_supported && source.configured)
    if (emodnet && productCoversZones(marineZones, effectiveZones)) {
      result.push({
        kind: 'emodnet_bathymetry',
        sourceName: 'emodnet_bathymetry',
        productKey: emodnet.key,
        displayName: emodnet.display_name,
        theme: 'bathymetry',
        availabilityLabel: '1/16 boogminuut · editie 2024 · automatisch bij selectie',
        attribution: emodnet.attribution,
        limitationMessage: emodnet.limitation_message,
        coverageZones: marineZones,
      })
    }
    const latestWalous = officialMapProducts.walous
      .filter((product) => product.configured && productCoversZones(product.coverage_zones, effectiveZones))
      .sort((left, right) => right.observation_year - left.observation_year)[0]
    if (latestWalous) {
      result.push({
        kind: 'walous',
        sourceName: 'spw_walous_land_cover',
        productKey: latestWalous.key,
        historyProductKeys: officialMapProducts.walous
          .filter(
            (product) =>
              product.configured
              && product.key !== latestWalous.key
              && productCoversZones(product.coverage_zones, effectiveZones),
          )
          .map((product) => product.key),
        displayName: latestWalous.display_name,
        theme: 'land_cover',
        availabilityLabel: `${latestWalous.analysis_resolution_m ?? latestWalous.native_resolution_m} m analyse · ${latestWalous.observation_year} · automatisch bij selectie`,
        attribution: latestWalous.attribution,
        limitationMessage: latestWalous.limitation_message,
        coverageZones: latestWalous.coverage_zones,
      })
    }
    const flandersLandCover = officialMapProducts.flandersLandCover
      .filter((product) => product.configured && productCoversZones(product.coverage_zones, effectiveZones))
      .sort((left, right) => right.observation_year - left.observation_year)[0]
    if (flandersLandCover) {
      result.push({
        kind: 'flanders_land_cover',
        sourceName: 'digitaal_vlaanderen_land_cover',
        productKey: flandersLandCover.key,
        displayName: flandersLandCover.display_name,
        theme: 'land_cover',
        availabilityLabel: `${flandersLandCover.analysis_resolution_m ?? flandersLandCover.native_resolution_m} m analyse · ${flandersLandCover.observation_year} · automatisch bij selectie`,
        attribution: flandersLandCover.attribution,
        limitationMessage: flandersLandCover.limitation_message,
        coverageZones: flandersLandCover.coverage_zones,
      })
    }
    for (const product of officialMapProducts.officialVector.filter((item) =>
      productCoversZones(item.coverage_zones, effectiveZones),
    )) {
      result.push({
        kind: 'official_vector',
        sourceName: product.source_name,
        productKey: product.key,
        displayName: product.display_name,
        theme: product.theme,
        availabilityLabel: `${product.observation_label} · officiële vectorbron · automatisch bij selectie`,
        attribution: product.attribution,
        limitationMessage: product.limitation_message,
        coverageZones: product.coverage_zones,
      })
    }
    const brusselsTerrainProduct = effectiveZones?.includes('brussels')
      ? officialMapProducts.brusselsTerrain.find((product) => product.configured)
      : null
    if (brusselsTerrainProduct) {
      result.push({
        kind: 'brussels_terrain',
        sourceName: 'brussels_terrain',
        productKey: brusselsTerrainProduct.key,
        displayName: brusselsTerrainProduct.display_name,
        theme: 'elevation',
        availabilityLabel: `${brusselsTerrainProduct.analysis_resolution_m} m analyse · ${brusselsTerrainProduct.acquisition_period}`,
        attribution: brusselsTerrainProduct.attribution,
        limitationMessage: brusselsTerrainProduct.limitation_message,
        coverageZones: brusselsTerrainProduct.coverage_zones,
      })
    }
    const dhmvZones = ['flanders', 'brussels']
    const dhmvProduct = includesFlanders || effectiveZones?.includes('brussels')
      ? officialMapProducts.dhmv.find((product) => product.key === selectedDhmvProductKey)
      : null
    if (dhmvProduct) {
      result.push({
        kind: 'dhmv',
        sourceName: 'digitaal_vlaanderen_dhmv',
        productKey: dhmvProduct.key,
        displayName: dhmvProduct.display_name,
        theme: 'elevation',
        availabilityLabel: `${dhmvProduct.native_resolution_m} m · ${dhmvProduct.acquisition_period} · automatisch bij selectie`,
        attribution: dhmvProduct.attribution,
        limitationMessage: dhmvProduct.limitation_message,
        coverageZones: dhmvZones,
      })
    }
    const spwTerrainProduct = includesWallonia
      ? officialMapProducts.spwTerrain.find((product) => product.configured)
      : null
    if (spwTerrainProduct) {
      result.push({
        kind: 'spw_terrain',
        sourceName: 'spw_terrain',
        productKey: spwTerrainProduct.key,
        displayName: spwTerrainProduct.display_name,
        theme: 'elevation',
        availabilityLabel: `${spwTerrainProduct.analysis_resolution_m} m analyse · ${spwTerrainProduct.acquisition_period} · automatisch bij selectie`,
        attribution: spwTerrainProduct.attribution,
        limitationMessage: spwTerrainProduct.limitation_message,
        coverageZones: spwTerrainProduct.coverage_zones,
      })
    }
    const floodProduct = includesFlanders
      ? officialMapProducts.floodHazard.find(
          (product) => product.key === selectedFloodHazardProductKey,
        )
      : null
    if (floodProduct) {
      result.push({
        kind: 'flood_hazard',
        sourceName: 'vmm_flood_hazard',
        productKey: floodProduct.key,
        displayName: floodProduct.display_name,
        theme: 'flood_hazard',
        availabilityLabel: `${floodProduct.native_resolution_m} m · ${floodProduct.climate_context} · T${floodProduct.return_period_years} · automatisch bij selectie`,
        attribution: floodProduct.attribution,
        limitationMessage: floodProduct.limitation_message,
        coverageZones: ['flanders'],
      })
    }
    return result
  }, [
    officialMapProducts,
    selectedCoverageZones,
    selectedDhmvProductKey,
    selectedFloodHazardProductKey,
  ])
  const onDemandProductMap = useMemo(() => {
    const result = new Map<DataThemeId, OnDemandMapProduct>()
    const productsByTheme = new Map<DataThemeId, OnDemandMapProduct[]>()
    const zones = coverage?.intersected_zones ?? selectedCoverageZones
    for (const product of onDemandProductsForZones(zones)) {
      productsByTheme.set(product.theme, [...(productsByTheme.get(product.theme) ?? []), product])
    }
    for (const [theme, products] of productsByTheme) {
      if (products.length === 1) {
        const product = products[0]
        // Before a selection the region is unknown: name no regional source.
        if (!zones?.length) {
          result.set(theme, { ...product, perRegion: true })
          continue
        }
        const scopeZones = product.coverageZones.filter((zone) => zones?.includes(zone) ?? true)
        result.set(theme, zones && zones.length > 1
          ? {
              ...product,
              availabilityLabel: `${product.availabilityLabel} · alleen ${scopeZones.map(coverageZoneLabel).join(', ')}`,
            }
          : product)
        continue
      }
      const coverageZones = Array.from(new Set(
        products.flatMap((product) => product.coverageZones)
          .filter((zone) => zones?.includes(zone) ?? true),
      ))
      result.set(theme, {
        ...products[0],
        displayName: 'Officiële bron per regio',
        perRegion: true,
        availabilityLabel: `${coverageZones.map(coverageZoneLabel).join(', ')} · bron wordt na selectie bepaald`,
        attribution: 'Officiële Belgische en gewestelijke databronnen',
        limitationMessage: 'GeoIntel bepaalt na de getekende selectie welke regionale bron van toepassing is en voegt alleen semantisch gelijkwaardige resultaten samen.',
        coverageZones,
      })
    }
    return result
  }, [coverage?.intersected_zones, onDemandProductsForZones, selectedCoverageZones])
  const mapSelectionScale = mapSelectionBbox ? selectionAnalysisScale(mapSelectionBbox) : null
  const missingRasterSources: Partial<Record<DataThemeId, string>> = {}
  if (coverage?.intersected_zones.includes('wallonia')) {
    if (officialMapProducts.walous.length && !officialMapProducts.walous.some((product) => product.configured)) {
      missingRasterSources.land_cover = 'De WALOUS-bronrasters voor Wallonië zijn op deze server niet beschikbaar.'
    }
    if (officialMapProducts.spwTerrain.length && !officialMapProducts.spwTerrain.some((product) => product.configured)) {
      missingRasterSources.elevation = 'Het SPW-terreinraster voor Wallonië is op deze server niet beschikbaar.'
    }
  }
  const selectionRelevantThemes = useMemo(() => {
    if (!mapSelectionBbox || !coverage) {
      return DATA_THEMES
    }
    const boundedThemes = new Set(
      (mapSelectionBbox
        ? onDemandProductsForZones(coverage.intersected_zones).filter(
            (product) => productSupportsSelection(product, mapSelectionBbox),
          )
        : [])
        .map((product) => product.theme),
    )
    return DATA_THEMES.filter((theme) => {
      const scopedLayers = scopedLayersByTheme[theme.id]
      if (scopedLayers?.some((layer) => datasetIntersectsSelection(layer, mapSelectionBbox))) return true
      if (boundedThemes.has(theme.id)) {
        return true
      }
      const dataset = themeDatasetMap[theme.id]
      if (!dataset || !persistedDatasetSupportsSelection(dataset, mapSelectionBbox)) {
        return false
      }
      const coverageTheme = COVERAGE_THEME_BY_MAP_THEME[theme.id]
      return dekkingsItems.some(
        (item) => item.theme === coverageTheme && item.status === 'operational',
      )
    })
  }, [coverage, mapSelectionBbox, mapSelectionScale, onDemandProductsForZones, scopedLayersByTheme, themeDatasetMap])
  const activeThemeSupportsCurrentSelection = selectionRelevantThemes.some((theme) => theme.id === activeTheme.id)
  const activeOnDemandMapProduct = mapSelectionScale === 'overview' || themeDatasetMap[activeTheme.id] || scopedLayersByTheme[activeTheme.id]
    ? null
    : onDemandProductMap.get(activeTheme.id) ?? null
  const activeThemeMapStyle = DATA_THEME_MAP_STYLES[activeTheme.id]
  const evolutionMode = analysisMode === 'evolution'
  const analysisOverlayActive = !evolutionMode && mapContentMode === 'analysis' && analysisLayerAvailable && Boolean(mapFeatureCollection)
  const liveJourneyError = (evolutionMode
    ? temporalComparisonError
    : mapSelectionError ?? themeResultsError ?? orthophotoAnalysisError)
    ?? coverageError
    ?? workspaceError
  const liveJourneyHasResult = evolutionMode
    ? Boolean(temporalComparison)
    : Boolean(mapSelectionResult || themeInsights.length > 0 || orthophotoResult || analysisOverlayActive)
  const liveJourneyVerified = !evolutionMode && Boolean(mapSelectionQaResult || orthophotoAnalysisQuality)
  const liveJourneyProcessing = evolutionMode
    ? temporalComparisonLoading
    : Boolean(mapSelectionLoading || themeResultsLoading || orthophotoAnalysisRunning)
  const liveJourneyValidating = !evolutionMode && Boolean(
    mapSelectionQaRunning || orthophotoAnalysisStage === 'validating',
  )
  const liveJourneyStatus = evolutionMode
    ? temporalComparisonLoading ? 'Officiële meetmomenten vergelijken…'
      : temporalComparison ? 'Vergelijking klaar voor deze selectie' : 'Kies en vergelijk twee meetmomenten'
    : orthophotoAnalysisStatus
      || (themeResultsLoading ? 'Begrensde bronnen verwerken…' : '')
      || (mapSelectionLoading ? 'Objecten binnen de selectie ophalen…' : '')
      || (liveJourneyHasResult ? 'Resultaat op de kaart beschikbaar' : 'Klaar om de selectie te verwerken')
  const liveJourneyResultLabel = liveJourneyVerified
    ? 'Kwaliteitsbewijs beschikbaar'
    : !evolutionMode && latestMapSelectionQualityCheckId
      ? 'Bewaard kwaliteitsbewijs beschikbaar'
      : 'Controleerbaar resultaat'
  const selectedOrthophotoProduct = orthophotoProducts.find((item) => item.key === selectedOrthophotoProductKey) ?? null
  const orthophotoImageOverlay = useMemo(
    () => orthophotoResult && orthophotoImageUrl && orthophotoResult.bbox_epsg4326.length === 4
      ? {
          url: orthophotoImageUrl,
          bbox: orthophotoResult.bbox_epsg4326 as [number, number, number, number],
          label: orthophotoResult.display_name,
          opacity: 0.9,
        }
      : null,
    [orthophotoImageUrl, orthophotoResult],
  )
  const activeThemeDataset = themeDatasetMap[activeTheme.id]
  const activeThemePartitions = themePartitionMap[activeTheme.id]
  const regionalRasterThemeActive = regionalScopeSelected && isPartitionedRaster(activeThemeDataset)
  const regionalBathymetryThemeActive = regionalScopeSelected && isPartitionedBathymetry(activeThemeDataset)
  const regionalPartitionedThemeActive = regionalRasterThemeActive || regionalBathymetryThemeActive
  const onDemandThemeActive = analysisMode === 'current' && Boolean(activeOnDemandMapProduct)
  const regionalOnDemandThemeActive = regionalScopeSelected && onDemandThemeActive
  const activeThemeAvailable = Boolean(activeThemeDataset) || onDemandThemeActive

  const visibleThemes = useMemo(() => {
    const query = themeFilter.trim().toLocaleLowerCase('nl-BE')
    if (!query) return DATA_THEMES
    return DATA_THEMES.filter((theme) => theme.label.toLocaleLowerCase('nl-BE').includes(query))
  }, [themeFilter])
  const selectedThemes = useMemo(
    () => DATA_THEMES.filter((theme) => selectedThemeIds.includes(theme.id)),
    [selectedThemeIds],
  )
  const allThemesSelected = selectedThemes.length === DATA_THEMES.length
  const toggleAllThemes = () => {
    if (analysisMode !== 'current') return
    setSelectedThemeIds(allThemesSelected ? [] : DATA_THEMES.map((theme) => theme.id))
    clearThemeInsights()
  }

  useEffect(() => {
    if (
      analysisMode !== 'current'
      || activeThemeAvailable
      || (
        selectedProjectId
        && officialMapProductsLoading
        && onDemandProductMap.size === 0
        && !officialMapProductsError
      )
    ) {
      return
    }
    const fallbackTheme = DATA_THEMES.find((theme) =>
      flandersScopeSelected
      && theme.id === 'space_occupation'
      && Boolean(themeDatasetMap[theme.id] || onDemandProductMap.get(theme.id)),
    ) ?? DATA_THEMES.find((theme) =>
      Boolean(themeDatasetMap[theme.id] || onDemandProductMap.get(theme.id)),
    )
    if (!fallbackTheme) {
      return
    }
    setActiveThemeId(fallbackTheme.id)
    const fallbackDataset = themeDatasetMap[fallbackTheme.id]
    if (fallbackDataset) {
      // An automatic layer choice: never leave the view the user is on.
      onOpenDatasetInMap(fallbackDataset, { navigate: false })
    }
  }, [
    activeThemeAvailable,
    analysisMode,
    flandersScopeSelected,
    officialMapProductsError,
    officialMapProductsLoading,
    onDemandProductMap,
    onOpenDatasetInMap,
    selectedProjectId,
    themeDatasetMap,
  ])

  const thematicLegendMin = String(activeThemeDataset?.source_metadata?.['legend_min_label'] ?? 'Lagere waarde')
  const thematicLegendMax = String(activeThemeDataset?.source_metadata?.['legend_max_label'] ?? 'Hogere waarde')
  const thematicLegendClasses = useMemo(() => categoricalLegendClasses(activeThemeDataset), [activeThemeDataset])
  const thematicLegendCategorical = isCategoricalRaster(activeThemeDataset)
  const activeImageOverlays = useMapImageOverlays({
    selectedProjectId,
    activeThemeId: activeTheme.id,
    activeThemeDataset,
    activeThemePartitions,
    orthophotoImageOverlay,
    floodScenarioLabel,
  })
  const municipalityAreaCount = areas.filter((area) => /^Gemeente\s/i.test(area.name)).length
  const themeTemporalSeriesMap = useMemo(
    () =>
      Object.fromEntries(
        DATA_THEMES.map((theme) => [theme.id, listThemeTemporalSeries(availableMapDatasets, theme, selectedMapAreaId)]),
      ) as Record<DataThemeId, TemporalSeriesGroup[]>,
    [availableMapDatasets, selectedMapAreaId],
  )
  const activeTemporalSeriesGroups = themeTemporalSeriesMap[activeTheme.id]
  const availableEvolutionThemes = DATA_THEMES.filter((theme) =>
    themeTemporalSeriesMap[theme.id].some((group) => group.items.length >= 2),
  )
  const activeTemporalSeriesGroup = activeTemporalSeriesGroups.find((group) => group.key === selectedTemporalSeriesKey)
    ?? activeTemporalSeriesGroups[0]
  const activeTemporalSeries = activeTemporalSeriesGroup?.items ?? EMPTY_TEMPORAL_SERIES
  const earlierTemporalOptions = activeTemporalSeries.slice(0, -1)
  const selectedEarlierSnapshot = activeTemporalSeries.find((dataset) => dataset.id === earlierDatasetId)
  const selectedLaterSnapshot = activeTemporalSeries.find((dataset) => dataset.id === laterDatasetId)
  const selectedEarlierTime = new Date(selectedEarlierSnapshot?.observed_at ?? 0).getTime()
  const laterTemporalOptions = activeTemporalSeries.filter(
    (dataset) => new Date(dataset.observed_at ?? 0).getTime() > selectedEarlierTime,
  )
  const temporalSelectionValid = Boolean(
    selectedEarlierSnapshot
    && selectedLaterSnapshot
    && selectedEarlierSnapshot.id !== selectedLaterSnapshot.id
    && selectedEarlierTime < new Date(selectedLaterSnapshot.observed_at ?? 0).getTime(),
  )
  const activeSeriesIsDailyGrb = activeTemporalSeries.length >= 2
    && activeTemporalSeries.every((dataset) => dataset.source_name === 'grb')
    && new Date(activeTemporalSeries[activeTemporalSeries.length - 1].observed_at ?? 0).getTime()
      - new Date(activeTemporalSeries[0].observed_at ?? 0).getTime() <= 7 * 24 * 60 * 60 * 1000

  useEffect(() => {
    const contextSourceLabel = analysisMode === 'evolution' ? activeTemporalSeriesGroup?.label ?? null
      : regionalBathymetryThemeActive ? 'VHA-dwarsprofielen Vlaanderen'
      : activeOnDemandMapProduct?.displayName ?? null
    onSetContextSourceLabel(contextSourceLabel)
    return () => onSetContextSourceLabel(null)
  }, [
    activeTemporalSeriesGroup?.label,
    activeOnDemandMapProduct?.displayName,
    analysisMode,
    onSetContextSourceLabel,
    regionalBathymetryThemeActive,
  ])

  const themeResults = useMemo(
    () =>
      themeInsights.flatMap((insight) => {
        const theme = DATA_THEMES.find((candidate) => candidate.id === insight.themeId)
        return theme ? [{ theme, dataset: insight.dataset, result: insight.result }] : []
      }),
    [themeInsights],
  )
  const activeScopedLayers = analysisMode === 'current' ? scopedLayersByTheme[activeThemeId] : undefined
  const activeThemeInsight = themeResults.find((item) =>
    item.theme.id === activeThemeId && item.dataset.id === activeThemeDataset?.id,
  ) ?? themeResults.find((item) => item.theme.id === activeThemeId)
  const activeResultDataset = activeThemeInsight?.dataset ?? activeThemeDataset
  const activeScopedResultZone = activeScopedLayers ? scopedVectorZone(activeResultDataset) : null
  const activeResultSlug = activeScopedResultZone ? [activeTheme.id, activeScopedResultZone].join('-') : activeTheme.id
  const activeSelectionResult = activeThemeInsight?.result
    ?? (!activeScopedLayers && !regionalPartitionedThemeActive && selectedMapDataset?.id === activeThemeDataset?.id ? mapSelectionResult : null)
  useEffect(() => {
    onSelectionPreview?.(analysisMode === 'current' ? activeSelectionResult ?? null : null)
    return () => onSelectionPreview?.(null)
  }, [activeSelectionResult, analysisMode, onSelectionPreview])
  useEffect(() => {
    const contextLayerLabel = analysisMode === 'current' && activeOnDemandMapProduct
      ? activeSelectionResult
        ? `${(
            activeSelectionResult.total_feature_count
            ?? activeSelectionResult.feature_count
          ).toLocaleString('nl-BE')} objecten gemeten`
        : 'Automatisch bij selectie'
      : null
    onSetContextLayerLabel(contextLayerLabel)
    return () => onSetContextLayerLabel(null)
  }, [
    activeOnDemandMapProduct,
    activeSelectionResult,
    analysisMode,
    onSetContextLayerLabel,
  ])
  const temporalChangeLayer = useMemo(
    () => historicalChangeOverlay(temporalComparison, temporalChangeFilter),
    [temporalComparison, temporalChangeFilter],
  )
  const explorerMapFeatureCollection = analysisMode === 'evolution'
    ? temporalChangeLayer
    : regionalBathymetryThemeActive || onDemandThemeActive
      ? null
      : mapFeatureCollection
  const explorerSelectionFeatureCollection = analysisMode === 'current'
    ? activeSelectionResult?.geojson ?? null
    : null
  const selectedAreaSquareMetres = useMemo(
    () =>
      mapSelectionAreaId === selectedMapArea?.id && bboxesEqual(mapSelectionBbox, selectedAreaBbox) && selectedMapArea?.area_m2
        ? selectedMapArea.area_m2
        : selectionAreaSquareMetres(mapSelectionBbox),
    [mapSelectionAreaId, mapSelectionBbox, selectedAreaBbox, selectedMapArea?.area_m2, selectedMapArea?.id],
  )
  const selectionScaleNotice = useMemo(() => {
    if (!mapSelectionBbox || !mapSelectionScale) return null
    const dimensions = selectionDimensions(mapSelectionBbox)
    const widthKm = dimensions.widthMetres / 1000
    const heightKm = dimensions.heightMetres / 1000
    if (mapSelectionScale === 'regional') {
      const partitionCount = splitSelectionBbox(mapSelectionBbox).length
      return `Regionale selectie van ${widthKm.toLocaleString('nl-BE', { maximumFractionDigits: 1 })} x ${heightKm.toLocaleString('nl-BE', { maximumFractionDigits: 1 })} km. De server verwerkt dit thema hervatbaar over ${partitionCount} of meer bronafhankelijke partities en presenteert één gezamenlijke status.`
    }
    if (mapSelectionScale === 'overview') {
      return `Overzichtsselectie van ${widthKm.toLocaleString('nl-BE', { maximumFractionDigits: 1 })} x ${heightKm.toLocaleString('nl-BE', { maximumFractionDigits: 1 })} km. De server kiest automatisch bronlimieten, checkpoints en partities; resolutie en beschikbare dekking blijven die van de officiële bron.`
    }
    return null
  }, [mapSelectionBbox, mapSelectionScale])
  const selectedResultTotal = activeSelectionResult?.total_feature_count ?? activeSelectionResult?.feature_count ?? 0
  const activeMetricValue = activeSelectionResult?.summary?.metric_value ?? selectedResultTotal
  const activeMetricUnit = activeSelectionResult?.summary?.metric_unit ?? 'objecten'
  const activeMetricLabel = activeSelectionResult?.summary?.metric_label ?? activeTheme.shortLabel
  const activeSupportingMetrics = (activeSelectionResult?.summary?.metrics ?? []).filter(
    (metric) => metric.metric_key !== activeSelectionResult?.summary?.primary_metric_key,
  )
  const terrainReliefMetric = activeSupportingMetrics.find((metric) => metric.metric_key === 'relief_m')
  const populationDensityMetric = activeSupportingMetrics.find((metric) => metric.metric_key === 'population_density_mean_per_ha')
  const scoreMedianMetric = activeSupportingMetrics.find((metric) => metric.metric_key.endsWith('_median'))
  const activeSecondaryMetric = !activeSelectionResult ? null
    : activeMetricUnit === 'm TAW' || activeMetricUnit === 'm DNG'
    ? terrainReliefMetric ? `${terrainReliefMetric.metric_value.toLocaleString('nl-BE', { maximumFractionDigits: 2 })} m reliëf` : null
    : activeMetricUnit === 'inwoners'
      ? populationDensityMetric ? selectionMetricLabel(populationDensityMetric) : null
      : activeMetricUnit.startsWith('score')
        ? scoreMedianMetric ? selectionMetricLabel(scoreMedianMetric) : null
        : selectedAreaSquareMetres && selectedAreaSquareMetres > 0
          ? activeMetricUnit === 'ha'
      ? selectionShareLabel(activeMetricValue, selectedAreaSquareMetres)
      : `${(activeMetricValue / (selectedAreaSquareMetres / 1_000_000)).toLocaleString('nl-BE', { maximumFractionDigits: 1 })} ${activeMetricUnit} / km2`
      : null
  const activeSecondaryLabel = activeMetricUnit === 'ha'
    ? 'Aandeel selectie'
    : activeMetricUnit === 'm TAW' || activeMetricUnit === 'm DNG'
      ? 'Reliëf'
      : activeMetricUnit === 'inwoners'
        ? 'Gemiddelde dichtheid'
        : activeMetricUnit.startsWith('score')
          ? 'Mediaan'
          : 'Dichtheid'
  const selectedResultProperties = useMemo(() => {
    const keys = new Map<string, Set<string>>()
    for (const feature of activeSelectionResult?.geojson.features ?? []) {
      for (const [key, value] of Object.entries(feature.properties ?? {})) {
        if (value === null || value === undefined || typeof value === 'object' || key.endsWith('_id')) {
          continue
        }
        const values = keys.get(key) ?? new Set<string>()
        if (values.size < 4) {
          values.add(String(value))
        }
        keys.set(key, values)
      }
    }
    return Array.from(keys.entries())
      .filter(([, values]) => values.size > 0)
      .slice(0, 8)
      .map(([key, values]) => ({ key, values: Array.from(values) }))
  }, [activeSelectionResult])

  useEffect(() => {
    rectangle.showBbox((mapSelectionBbox))
  }, [mapSelectionBbox])

  useEffect(() => {
    setSelectedTemporalSeriesKey((current) =>
      activeTemporalSeriesGroups.some((group) => group.key === current)
        ? current
        : activeTemporalSeriesGroups[0]?.key ?? '',
    )
  }, [activeTemporalSeriesGroups])

  useEffect(() => {
    const selected = floodHazardDatasets.find(
      (dataset) => datasetProductKey(dataset) === selectedFloodHazardProductKey,
    )
    if (selected) {
      if (selected.id !== selectedFloodHazardDatasetId) {
        setSelectedFloodHazardDatasetId(selected.id)
      }
      return
    }
    if (flandersScopeSelected && officialMapProducts.floodHazard.length > 0) {
      setSelectedFloodHazardDatasetId('')
      return
    }
    const preferred = floodHazardDatasets.find(
      (dataset) => dataset.source_metadata?.['product_key'] === 'pluviaal_current_t100',
    ) ?? floodHazardDatasets[0]
    setSelectedFloodHazardDatasetId(preferred?.id ?? '')
    if (preferred && datasetProductKey(preferred)) {
      setSelectedFloodHazardProductKey(datasetProductKey(preferred))
    }
  }, [
    flandersScopeSelected,
    floodHazardDatasets,
    officialMapProducts.floodHazard.length,
    selectedFloodHazardDatasetId,
    selectedFloodHazardProductKey,
  ])

  useEffect(() => {
    const first = activeTemporalSeries[0]
    const last = activeTemporalSeries[activeTemporalSeries.length - 1]
    setEarlierDatasetId(first?.id ?? '')
    setLaterDatasetId(last?.id ?? '')
    clearTemporalComparison()
  }, [activeTemporalSeries])

  const lastSeenMapDatasetId = useRef<string | null>(null)
  useEffect(() => {
    const selectionChanged = lastSeenMapDatasetId.current !== (selectedMapDataset?.id ?? null)
    lastSeenMapDatasetId.current = selectedMapDataset?.id ?? null
    if (advancedMode || !activeThemeDataset || selectedMapDataset?.id === activeThemeDataset.id) {
      return
    }
    // A layer that was just opened for another theme moves the active theme
    // (the effect below). Opening this theme's layer over it would make both
    // effects undo each other on every render.
    const selectedTheme = themeIdForDataset(selectedMapDataset)
    if (selectionChanged && selectedTheme && selectedTheme !== activeTheme.id) {
      return
    }
    onOpenDatasetInMap(activeThemeDataset, { navigate: false })
  }, [activeTheme, activeThemeDataset, advancedMode, onOpenDatasetInMap, selectedMapDataset])

  useEffect(() => {
    if (!selectedMapDataset) {
      return
    }
    const selectedProductKey = datasetProductKey(selectedMapDataset)
    if (
      selectedMapDataset.source_name === 'digitaal_vlaanderen_dhmv'
      && (selectedProductKey === 'dtm_1m' || selectedProductKey === 'dsm_1m')
    ) {
      setSelectedDhmvProductKey(selectedProductKey)
    }
    if (selectedMapDataset.source_name === 'vmm_flood_hazard' && selectedProductKey) {
      setSelectedFloodHazardProductKey(selectedProductKey)
      setSelectedFloodHazardDatasetId(selectedMapDataset.id)
    }
    const matchingThemeId = themeIdForDataset(selectedMapDataset)
    if (matchingThemeId) {
      setActiveThemeId(matchingThemeId)
    }
  }, [selectedMapDataset])

  const downloadSelectedMapFeature = () => {
    if (!selectedFeatureGeoJson) {
      return
    }
    downloadJsonFile(selectedFeatureFilename, selectedFeatureGeoJson, 'application/geo+json')
  }

  const copySelectedMapFeatureProperties = () => {
    copyText(JSON.stringify(featureProperties ?? {}, null, 2))
  }

  const setSelectionBbox = (bbox: VectorSelectionBBox | null, areaId?: string) => {
    onSetMapSelectionBbox(bbox, areaId)
    rectangle.showBbox((bbox))
  }

  const isThemeSelectable = (theme: DataTheme): boolean => {
    if (workspaceLoading) return false
    if (analysisMode === 'evolution') {
      const temporalGroups = themeTemporalSeriesMap[theme.id]
      return Boolean(themeDatasetMap[theme.id]) && temporalGroups.some((group) => group.items.length >= 2)
    }
    return Boolean(
      scopedLayersByTheme[theme.id]
        || themeDatasetMap[theme.id]
        || (sourceAcquisitionEnabled && onDemandProductMap.get(theme.id)),
    )
  }

  const ensureDefaultThemeSelected = () => {
    if (analysisMode !== 'current') return
    setSelectedThemeIds((current) => {
      if (current.length > 0) return current
      const preferred = isThemeSelectable(activeTheme)
        ? activeTheme
        : DATA_THEMES.find((theme) => Boolean(themeDatasetMap[theme.id]) && isThemeSelectable(theme))
          ?? DATA_THEMES.find(isThemeSelectable)
      return preferred ? [preferred.id] : current
    })
  }

  const applySelectionBbox = (bbox: VectorSelectionBBox, areaId?: string) => {
    rectangle.reset()
    clearThemeInsights()
    clearTemporalComparison()
    setResultsPanelOpen(false)
    setSelectionBbox(bbox, areaId)
    ensureDefaultThemeSelected()
  }

  const areaIdForSelection = (bbox: VectorSelectionBBox | null): string | undefined => (
    bboxesEqual(bbox, mapSelectionBbox) ? mapSelectionAreaId : undefined
  )

  const startBboxSelection = () => {
    rectangle.reset()
    clearThemeInsights()
    clearTemporalComparison()
    setResultsPanelOpen(false)
    setBboxSelectionMode(true)
  }

  const handleMapCoordinateSelect = (coordinate: [number, number]) => {
    // The first click only places a corner; there is no rectangle to act on yet.
    const bbox = rectangle.placeCorner(coordinate)
    if (!bbox) return
    applySelectionBbox(bbox)
  }

  const runAreaExtract = () => {
    const bbox = parseBboxInput(bboxInput)
    if (!bbox) {
      return
    }
    void analyzeSelection(bbox, areaIdForSelection(bbox))
  }

  const clearAreaSelection = () => {
    mapAnalysisRequestSequence.current += 1
    setMapAnalysisDurationMs(null)
    rectangle.reset()
    rectangle.showBbox((null))
    setResultsPanelOpen(false)
    clearThemeInsights()
    clearTemporalComparison()
    onClearMapSelectionExtract()
  }

  const handleSelectMapArea = (areaId: string) => {
    clearAreaSelection()
    onSelectMapArea(areaId)
  }

  const downloadAreaSelection = () => {
    if (!mapSelectionResult) {
      return
    }
    downloadJsonFile(
      DEFAULT_AREA_SELECTION_FILENAME,
      vectorSelectionDownloadPayload(mapSelectionResult, selectedMapDataset),
      'application/geo+json',
    )
  }

  const copyAreaSelection = () => {
    copyText(JSON.stringify(mapSelectionResult?.geojson ?? { type: 'FeatureCollection', features: [] }, null, 2))
  }

  const selectScopedSource = (dataset: DatasetCreateResponse) => {
    const zone = scopedVectorZone(dataset)
    if (!zone) return
    setSelectedScopedZoneByTheme((current) => ({ ...current, [activeThemeId]: zone }))
    onOpenDatasetInMap(dataset)
  }

  const downloadActiveThemeResult = () => {
    if (!activeSelectionResult) {
      return
    }
    if (activeResultDataset?.dataset_type === 'raster') {
      downloadJsonFile(`${activeTheme.id}-analysis.json`, {
        project_id: selectedProjectId,
        area_id: areaIdForSelection(mapSelectionBbox) ?? null,
        area_name: mapSelectionAreaId === selectedMapArea?.id ? selectedMapArea?.name ?? null : null,
        theme: activeTheme,
        dataset_id: activeResultDataset.id,
        dataset_name: activeResultDataset.name,
        source_name: activeResultDataset.source_name,
        result: activeSelectionResult,
      })
      return
    }
    downloadJsonFile(
      activeScopedResultZone ? `${activeResultSlug}-selection.geojson` : `${activeTheme.id}-selection.geojson`,
      vectorSelectionDownloadPayload(activeSelectionResult, activeResultDataset),
      'application/geo+json',
    )
  }

  const copyActiveThemeResult = () => {
    copyText(JSON.stringify(activeSelectionResult ?? {}, null, 2))
  }

  const downloadTemporalComparison = () => {
    if (!temporalComparison) {
      return
    }
    downloadJsonFile(`${activeTheme.id}-evolution-${temporalComparison.earlier.observed_at.slice(0, 10)}-${temporalComparison.later.observed_at.slice(0, 10)}.json`, temporalComparison)
  }

  const copyTemporalComparison = () => {
    if (temporalComparison) copyText(JSON.stringify(temporalComparison, null, 2))
  }

  const persistActiveResultAndOpenDownloads = async () => {
    if (!selectedProjectId || !mapSelectionBbox) {
      onOpenExports()
      return
    }
    const areaId = areaIdForSelection(mapSelectionBbox)
    const payload: MapResultExportRequest | null = analysisMode === 'evolution'
      ? temporalComparison
        ? {
            project_id: selectedProjectId,
            mode: 'evolution',
            bbox: { ...temporalComparison.selection_bbox, crs: 'EPSG:4326' },
            earlier_dataset_id: temporalComparison.earlier.id,
            later_dataset_id: temporalComparison.later.id,
            area_id: temporalComparison.selection_area_id ?? undefined,
            theme_id: activeTheme.id,
            name: `${activeTheme.id}-evolution`,
          }
        : null
      : activeSelectionResult && activeResultDataset
        ? {
            project_id: selectedProjectId,
            mode: 'current',
            bbox: { ...mapSelectionBbox, crs: 'EPSG:4326' },
            dataset_id: activeResultDataset.id,
            area_id: areaId,
            partitioned: regionalPartitionedThemeActive,
            product_key: regionalRasterThemeActive
              ? String(activeResultDataset.source_metadata?.['product_key'] ?? '') || undefined
              : undefined,
            partition_scope_key: regionalBathymetryThemeActive
              ? String(activeResultDataset.source_metadata?.['partition_scope_key'] ?? 'flanders')
              : undefined,
            theme_id: activeTheme.id,
            name: `${activeResultSlug}-analysis`,
          }
        : null
    if (!payload) {
      onOpenExports()
      return
    }
    const persisted = await onPersistMapResult(payload)
    if (persisted) {
      onOpenExports()
    }
  }

  const saveAreaSelectionExport = () => {
    const bbox = parseBboxInput(bboxInput)
    if (!bbox) {
      return
    }
    onExportMapSelection(bbox, areaIdForSelection(bbox))
  }

  const saveAreaSelectionDataset = () => {
    const bbox = parseBboxInput(bboxInput)
    if (!bbox) {
      return
    }
    onDeriveMapSelectionDataset(bbox, areaIdForSelection(bbox))
  }

  const openSelectedDatabaseLayer = (datasetId: string) => {
    const dataset = availableMapDatasets.find((item) => item.id === datasetId)
    if (dataset) {
      onOpenDatasetInMap(dataset)
    }
  }

  const selectDataTheme = (theme: DataTheme) => {
    const temporalGroup = themeTemporalSeriesMap[theme.id][0]
    const dataset = analysisMode === 'evolution'
      ? temporalGroup?.items[temporalGroup.items.length - 1] ?? null
      : themeDatasetMap[theme.id]
    const onDemandProduct = analysisMode === 'current'
      ? onDemandProductMap.get(theme.id)
      : null
    if (!dataset && !onDemandProduct && !(analysisMode === 'current' && scopedLayersByTheme[theme.id])) {
      return
    }
    setSelectedThemeIds((current) => (
      current.includes(theme.id)
        ? current.filter((themeId) => themeId !== theme.id)
        : [...current, theme.id]
    ))
    setActiveThemeId(theme.id)
    clearThemeInsights()
    clearTemporalComparison()
    if (dataset) {
      onOpenDatasetInMap(dataset)
    }
  }

  const setExplorerMode = (mode: 'current' | 'evolution') => {
    setAnalysisMode(mode)
    setSelectedThemeIds([])
    setResultsPanelOpen(false)
    clearThemeInsights()
    clearTemporalComparison()
    if (mode !== 'evolution' || activeTemporalSeriesGroups.length > 0) {
      return
    }
    const fallbackTheme = availableEvolutionThemes[0]
    const fallbackGroup = fallbackTheme ? themeTemporalSeriesMap[fallbackTheme.id][0] : null
    const fallbackDataset = fallbackGroup?.items[fallbackGroup.items.length - 1]
    if (fallbackTheme && fallbackDataset) {
      setActiveThemeId(fallbackTheme.id)
      onOpenDatasetInMap(fallbackDataset)
    }
  }

  const handleAnalysisModeKeyDown = (
    event: KeyboardEvent<HTMLButtonElement>,
    mode: 'current' | 'evolution',
  ) => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
    event.preventDefault()
    const nextMode = event.key === 'ArrowLeft' || event.key === 'Home'
      ? 'current'
      : event.key === 'ArrowRight' || event.key === 'End'
        ? 'evolution'
        : mode
    setExplorerMode(nextMode)
    window.requestAnimationFrame(() => {
      document.getElementById(`geo-analysis-tab-${nextMode}`)?.focus()
    })
  }

  const loadSelectedThemeResult = async (
    bbox: VectorSelectionBBox, areaId: string | undefined, requestId: number, requested: readonly DataTheme[],
  ) => {
    const includeAll = requested.length === DATA_THEMES.length
    const scale = selectionAnalysisScale(bbox)
    let resolvedCoverage: typeof coverage = null
    if (selectedProjectId) {
      const sameSelection = coverage?.bbox && areaId === mapSelectionAreaId && bboxesEqual(bbox, {
        min_x: coverage.bbox.minx, min_y: coverage.bbox.miny, max_x: coverage.bbox.maxx, max_y: coverage.bbox.maxy,
      }) && bboxesEqual(bbox, mapSelectionBbox)
      resolvedCoverage = (sameSelection && coverage) || await resolveCoverage({
        minx: bbox.min_x,
        miny: bbox.min_y,
        maxx: bbox.max_x,
        maxy: bbox.max_y,
      }, areaId)
      if (mapAnalysisRequestSequence.current !== requestId) return
      setRectangleCoverageFailed(!resolvedCoverage)
    }
    const resolvedZones = resolvedCoverage?.intersected_zones ?? []
    // Resolve the same jurisdictions for a single theme and a complete report.
    // The AOI service partitions regional requests per product and authority.
    const resolvedProducts: PlannedOnDemandMapProduct[] = sourceAcquisitionEnabled
      ? onDemandProductsForZones(resolvedZones)
          .filter(product => productSupportsSelection(product, bbox))
          .map(product => ({ ...product, acquisitionBboxes: [bbox] }))
      : []
    const availableThemes: Array<MapThemeQuery<DataThemeId>> = []
    const resultFeatureLimit = selectionFeatureLimit(bbox)
    for (const theme of requested) {
      // The rectangle can be anywhere in Belgium, including outside the saved
      // workspace. Use the server's intersecting evidence per authority there.
      const coveredProducts = new Set<string>()
      // Zones this theme measures over the whole selection, from a stored layer
      // or a fresh acquisition. A smaller stored snapshot of another product
      // in such a zone would be shown as if it described the selection.
      const wholeSelectionZones = new Set<string>()
      const partialSnapshots: Array<{ query: MapThemeQuery<DataThemeId>; zone: string }> = []
      for (const item of resolvedCoverage?.items ?? []) {
        if (!resolvedZones.includes(item.zone)) continue
        if (item.theme !== COVERAGE_THEME_BY_MAP_THEME[theme.id]) continue
        const sourceIds = new Set(item.materialized_dataset_ids)
        const candidates = availableMapDatasets.filter((layer) => sourceIds.has(layer.id)
          && datasetMatchesTheme(layer, theme) && persistedDatasetSupportsSelection(layer, bbox)
          && datasetIntersectsSelection(layer, bbox))
        // Equivalent editions of one product are alternatives. Prefer the
        // active product where possible, otherwise the latest observation.
        const ordered = candidates.sort((left, right) =>
          Number(right.id === themeDatasetMap[theme.id]?.id) - Number(left.id === themeDatasetMap[theme.id]?.id)
          || (right.observed_at ?? right.imported_at ?? '').localeCompare(left.observed_at ?? left.imported_at ?? '')
          || left.id.localeCompare(right.id))
        const coversSelection = (layer: DatasetCreateResponse) => item.evidence.some((entry) =>
          entry.dataset_id === layer.id && entry.source_name === layer.source_name && entry.covers_selection === true)
        const productOf = (layer: DatasetCreateResponse) => JSON.stringify([
          layer.source_name || layer.source, datasetProductKey(layer), layer.reference_layer_name,
        ])
        // Snapshots of one product with different extents can be complementary
        // parts. Once one layer of the product covers the whole selection, the
        // smaller snapshots beside it would only repeat part of its result.
        const coveringProducts = new Set(ordered.filter(coversSelection).map(productOf))
        const seenSources = new Set<string>()
        for (const layer of ordered) {
          const product = productOf(layer)
          const covering = coversSelection(layer)
          if (coveringProducts.has(product) && !covering) continue
          const source = coveringProducts.has(product) ? product : JSON.stringify([
            layer.source_name || layer.source, datasetProductKey(layer), layer.reference_layer_name,
            layer.area_id, layer.source_metadata?.['bbox_epsg4326'],
          ])
          if (seenSources.has(source)) continue
          seenSources.add(source)
          if (covering) {
            coveredProducts.add(JSON.stringify([item.zone, layer.source_name, datasetProductKey(layer)]))
            wholeSelectionZones.add(item.zone)
          }
          const query: MapThemeQuery<DataThemeId> = {
            themeId: theme.id,
            queryKey: [theme.id, layer.id].join(':'),
            dataset: layer,
            featureLimit: resultFeatureLimit,
          }
          availableThemes.push(query)
          // Only a layer with a known, smaller extent is a partial snapshot.
          if (!covering && datasetExtentEpsg4326(layer) && !datasetExtentCoversSelection(layer, bbox)) {
            partialSnapshots.push({ query, zone: item.zone })
          }
        }
      }
      for (const onDemandProduct of resolvedProducts) {
        if (onDemandProduct.theme !== theme.id) continue
        // The latest population report uses the governed national census.
        // Do not mix in a 2019 density raster when all land zones have Statbel.
        if (theme.id === 'population' && onDemandProduct.kind === 'thematic_raster'
          && resolvedZones.filter(zone => ['flanders', 'brussels', 'wallonia'].includes(zone))
            .every(zone => resolvedCoverage?.items.some(item => item.zone === zone && item.theme === 'population'
              && item.evidence.some(entry => (entry.covers_selection === true || (entry.covers_selection == null && item.status === 'operational'))
                && entry.source_name === 'statbel'
                && availableThemes.some(query => query.themeId === theme.id && query.dataset?.id === entry.dataset_id))))) continue
        const missingZones = onDemandProduct.coverageZones.filter((zone) => resolvedZones?.includes(zone)
          && !coveredProducts.has(JSON.stringify([zone, onDemandProduct.sourceName, onDemandProduct.productKey])))
        // Detail endpoints query the rectangle once. Regional jobs take a single jurisdiction.
        const direct = scale === 'detail' || onDemandProduct.kind === 'emodnet_bathymetry'
        if (missingZones.length > 0) {
          // The fresh acquisition covers the whole selection; older partial
          // snapshots of the same product would only repeat part of it.
          for (let index = availableThemes.length - 1; index >= 0; index -= 1) {
            const stored = availableThemes[index].dataset
            if (availableThemes[index].themeId === theme.id && stored
              && stored.source_name === onDemandProduct.sourceName
              && datasetProductKey(stored) === onDemandProduct.productKey) {
              availableThemes.splice(index, 1)
            }
          }
        }
        // A direct request fetches the whole rectangle once; a server job
        // covers the selection within its zone.
        missingZones.forEach(zone => wholeSelectionZones.add(zone))
        for (const zone of direct ? missingZones.slice(0, 1) : missingZones) {
          availableThemes.push({
            themeId: theme.id,
            queryKey: [theme.id, onDemandProduct.kind, onDemandProduct.productKey, zone].join(':'),
            acquisition: {
              kind: onDemandProduct.kind,
              productKey: onDemandProduct.productKey,
              displayName: onDemandProduct.displayName,
              historyProductKeys: onDemandProduct.historyProductKeys,
              coverageZone: zone,
              serverOrchestrated: !direct,
            },
            acquisitionBboxes: onDemandProduct.acquisitionBboxes,
            featureLimit: resultFeatureLimit,
          })
        }
      }
      for (const { query, zone } of partialSnapshots) {
        if (!wholeSelectionZones.has(zone)) continue
        const index = availableThemes.indexOf(query)
        if (index >= 0) availableThemes.splice(index, 1)
      }
    }
    const distinctSources = new Map(availableThemes.map((query) => [query.queryKey ?? query.themeId, query]))
    const images = includeAll && selectedProjectId
      ? analyzeRegionalOrthophotos(selectedProjectId, bbox, areaId, resolvedCoverage, orthophotoProducts, sourceAcquisitionEnabled)
      : Promise.resolve([])
    const extractActiveLayer = advancedMode && !includeAll && !activeScopedLayers
      && activeThemeAvailable && !regionalPartitionedThemeActive && !onDemandThemeActive
      && selectedMapDataset && availableThemes.some(query => query.dataset?.id === selectedMapDataset.id)
    await Promise.all([
      extractActiveLayer ? onRunMapSelectionExtract(bbox, areaId) : null,
      loadThemeInsights(bbox, [...distinctSources.values()], areaId),
      images.then((orthophotos) => {
        if (mapAnalysisRequestSequence.current === requestId) setRegionalOrthophotos(orthophotos)
      }),
    ])
  }

  const runAnalysis = async (bbox: VectorSelectionBBox, areaId: string | undefined, includeAll: boolean) => {
    const requested = includeAll ? DATA_THEMES : selectedThemes
    const mode = includeAll ? 'current' : analysisMode
    if (analysisInFlight.current || (mode === 'current' && requested.length === 0)) {
      return
    }
    if (includeAll) {
      setAnalysisMode('current')
      setSelectedThemeIds(requested.map(theme => theme.id))
      clearTemporalComparison()
    }
    setResultsPanelOpen(true)
    resetInsightResults()
    setRegionalOrthophotos([])
    setRectangleCoverageFailed(false)
    analysisInFlight.current = true
    setAnalysisPending(true)
    const requestId = mapAnalysisRequestSequence.current + 1
    mapAnalysisRequestSequence.current = requestId
    const startedAt = Date.now()
    setMapAnalysisDurationMs(null)
    setSelectionBbox(bbox, areaId)
    const tasks: Array<Promise<unknown>> = mode === 'current'
      ? [loadSelectedThemeResult(bbox, areaId, requestId, requested)]
      : []
    if (mode === 'evolution' && temporalSelectionValid) {
      tasks.push(compareTemporalSnapshots(earlierDatasetId, laterDatasetId, bbox, areaId))
    }
    try {
      await Promise.all(tasks)
    } finally {
      if (mapAnalysisRequestSequence.current === requestId) {
        analysisInFlight.current = false
        setAnalysisPending(false)
        setMapAnalysisDurationMs(Date.now() - startedAt)
      }
    }
  }

  const analyzeSelection = (bbox: VectorSelectionBBox, areaId?: string) => runAnalysis(bbox, areaId, false)
  const analyzeAllThemes = (bbox: VectorSelectionBBox, areaId?: string) => runAnalysis(bbox, areaId, true)

  const runTemporalComparison = () => {
    if (!mapSelectionBbox || !temporalSelectionValid) {
      return
    }
    setResultsPanelOpen(true)
    onSelectMapFeature(null)
    void compareTemporalSnapshots(
      earlierDatasetId,
      laterDatasetId,
      mapSelectionBbox,
      areaIdForSelection(mapSelectionBbox),
    )
  }

  const handleMapBboxPreview = (bbox: VectorSelectionBBox) => {
    setSelectionBbox(bbox)
  }

  const handleMapBboxSelect = (bbox: VectorSelectionBBox) => {
    applySelectionBbox(bbox)
  }

  const runQuickAoiExtract = () => {
    const bbox = selectedAreaBbox ?? activeLayerBbox
    if (!bbox) {
      return
    }
    const areaId = selectedAreaBbox ? selectedMapArea?.id : undefined
    setSelectionBbox(bbox, areaId)
    void analyzeSelection(bbox, areaId)
  }

  const fullWorkflow = useFullGisWorkflow({
    selectedDataset: selectedMapDataset,
    latestSelectionDataset,
    qaReferenceDatasetId: selectedMapQaReferenceDatasetId,
    resolveBbox: () => currentSelectionBbox ?? selectedAreaBbox ?? activeLayerBbox,
    resolveAreaId: (bbox) => currentSelectionBbox ? areaIdForSelection(bbox) : selectedAreaBbox ? selectedMapArea?.id : undefined,
    setSelectionBbox,
    onRunSelectionExtract: onRunMapSelectionExtract,
    onDeriveDataset: onDeriveMapSelectionDataset,
    onExportSelection: onExportMapSelection,
    onRunQa: onRunMapSelectionQa,
  })
  const {
    running: fullWorkflowRunning,
    status: fullWorkflowStatus,
    error: fullWorkflowError,
    mode: fullWorkflowMode,
    setMode: setFullWorkflowMode,
    run: runFullGisWorkflow,
  } = fullWorkflow

  return {
    trackMapViewport,
    activeScopedLayers,
    activeScopedResultZone,
    displayedScopedZones,
    scopedLayersByTheme,
    selectScopedSource,
    activeCoverageItems,
    activeImageOverlays,
    activeLayerBbox,
    activeMetricLabel,
    activeOnDemandMapProduct,
    activeResultDataset,
    activeScopeLabel,
    activeSecondaryLabel,
    activeSecondaryMetric,
    activeSelectionResult,
    activeSeriesIsDailyGrb,
    activeSupportingMetrics,
    activeTemporalSeries,
    activeTemporalSeriesGroup,
    activeTemporalSeriesGroups,
    activeTheme,
    activeThemeDataset,
    activeThemeMapStyle,
    activeThemePartitions,
    advancedMode,
    analysisMode,
    analysisOverlayActive,
    analyzeSelection,
    analyzeAllThemes,
    applySelectionBbox,
    areaIdForSelection,
    areaSelectionPreviewFeatures,
    bathymetryDocumentUrl,
    bboxInput,
    bboxSelectionMode,
    clearAreaSelection,
    clearTemporalComparison,
    clearThemeInsights,
    copyActiveThemeResult,
    copyAreaSelection,
    copySelectedMapFeatureProperties,
    copyTemporalComparison,
    coverageCounts,
    currentSelectionBbox,
    downloadActiveThemeResult,
    downloadAreaSelection,
    downloadSelectedMapFeature,
    downloadTemporalComparison,
    earlierDatasetId,
    earlierTemporalOptions,
    explorerMapFeatureCollection,
    explorerSelectionFeatureCollection,
    featureExtractionEntries,
    featureGeometrySummary,
    featureProperties,
    featureSummaryEntries,
    flandersScopeSelected,
    floodHazardDatasets,
    fullWorkflowError,
    fullWorkflowMode,
    fullWorkflowRunning,
    fullWorkflowStatus,
    handleAnalysisModeKeyDown,
    handleMapBboxPreview,
    handleMapBboxSelect,
    handleMapCoordinateSelect,
    handleSelectMapArea,
    isBathymetryProfile,
    laterDatasetId,
    laterTemporalOptions,
    liveJourneyError,
    liveJourneyHasResult,
    liveJourneyProcessing,
    liveJourneyResultLabel,
    liveJourneyStatus,
    liveJourneyValidating,
    liveJourneyVerified,
    mapAnalysisDurationMs,
    municipalityAreaCount,
    officialMapProducts,
    officialMapProductsError,
    officialMapProductsLoading,
    onDemandProductMap,
    openSelectedDatabaseLayer,
    persistActiveResultAndOpenDownloads,
    rectangle,
    regionalBathymetryThemeActive,
    regionalScopeSelected,
    resultsPanelOpen,
    runAreaExtract,
    runFullGisWorkflow,
    runQuickAoiExtract,
    runTemporalComparison,
    saveAreaSelectionDataset,
    saveAreaSelectionExport,
    selectDataTheme,
    selectedAreaBbox,
    selectedAreaSquareMetres,
    selectedDhmvProductKey,
    selectedFeatureBbox,
    selectedFloodHazardProductKey,
    selectedLaterSnapshot,
    selectedMapArea,
    selectedMapDataset,
    selectedOrthophotoProduct,
    selectedResultProperties,
    selectedThemeIds,
    selectedThemes,
    selectionRelevantThemes,
    missingRasterSources,
    selectionScaleNotice,
    setAdvancedMode,
    setBboxInput,
    setEarlierDatasetId,
    setExplorerMode,
    setFullWorkflowMode,
    setLaterDatasetId,
    setResultsPanelOpen,
    setSelectedDhmvProductKey,
    setSelectedFloodHazardDatasetId,
    setSelectedFloodHazardProductKey,
    setSelectedTemporalSeriesKey,
    setSelectionBbox,
    setThemeFilter,
    startBboxSelection,
    cancelDrawing: rectangle.reset,
    temporalComparison,
    temporalChangeFilter,
    selectTemporalChangeFilter,
    temporalComparisonError,
    temporalComparisonLoading,
    temporalSelectionValid,
    thematicLegendClasses,
    thematicLegendCategorical,
    thematicLegendMax,
    thematicLegendMin,
    themeDatasetMap,
    themeFilter,
    themeInsights,
    themeEmptyResults,
    themeFailures,
    allThemesSelected,
    regionalOrthophotos,
    rectangleCoverageFailed,
    toggleAllThemes,
    themeResults,
    themeResultsError,
    themeResultsLoading,
    themeTemporalSeriesMap,
    usesDefaultOsmBasemap,
    visibleThemes,
    walloniaScopeSelected,
  }
}

export type MapWorkspaceViewModel = ReturnType<typeof useMapWorkspaceViewModel>
