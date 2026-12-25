import { useRectangleRetry } from '../../hooks/useRectangleRetry'
import { getFeatureBBox } from './mapWorkspaceUtils'
import { areaLabel } from '../../lib/areaLabel'
/**
 * The map-first explorer: one map, the themes beside it, results underneath.
 */

import { useEffect, useRef, useState, type CSSProperties } from 'react'
import {
  ArrowDownToLine, ArrowUpToLine, BoxSelect, Check, ChevronLeft, ChevronRight, Layers,
  Crosshair, MapPinned, Play, Search, SlidersHorizontal, Trash2,
} from 'lucide-react'
import { CoverageLens, ReviewLens } from './SelectionLenses'
import GeoMap from '../GeoMap'
import { isValueRampRasterSource } from '../../hooks/useMapImageOverlays'
import { isSourceFailure } from '../../hooks/useMapThemeSelectionInsights'
import { getDatasetDisplayName, getDatasetSourceDisplayName } from '../../lib/datasetDisplay'
import { TemporalTrendChart } from './TemporalTrendChart'
import { TemporalChangeControls, TemporalSnapshotEvidence } from './TemporalChangeEvidence'
import { ThemeMeasurementDetails } from './ThemeMeasurementDetails'
import { AnalysisResultGroups, resultRow, type AnalysisRow } from './AnalysisResultGroups'
import { MunicipalitySearch } from './MunicipalitySearch'
import { LiveAnalysisJourney, resolveJourneySources } from './LiveAnalysisJourney'
import { LandCoverHistory } from './LandCoverHistory'
import { SecondaryDisplayTarget } from '../shell/SecondaryDisplay'
import { usePanelPreference } from '../../hooks/usePanelPreference'
import { MAP_ANALYSIS_BUDGET_MS, exceedsPerformanceBudget, formatPerformanceDuration } from '../../lib/performanceBudget'
import { bboxesEqual, formatArea, formatPercentage, formatTemporalMetric, readablePropertyName, resultMetricLabel, selectionMetricLabel, productZoneCoverage } from './mapWorkspaceUtils'
import { COVERAGE_THEME_BY_MAP_THEME, DATA_THEME_MAP_STYLES, coverageStatusLabel, coverageZoneLabel, datasetCoverageZones, datasetCoversSelectedArea, datasetExtentCoversSelection, datasetProductKey, floodScenarioLabel, formatDatasetObservation, onDemandAvailabilityLabel, formatObservationDate, scopedVectorZone, type DataTheme, type DataThemeId, type ScopedVectorZone } from './mapWorkspaceThemes'
import type { AreaRead, DatasetCreateResponse, VectorSelectionBBox } from '../../types'
import type { MapWorkspaceProps } from './mapWorkspaceProps'

import type { MapWorkspaceViewModel } from './useMapWorkspaceViewModel'
import { ThemeSearchField } from './ThemeSearchField'

interface MapExplorerViewProps {
  props: MapWorkspaceProps
  view: MapWorkspaceViewModel
}

const noImageOverlays: MapWorkspaceViewModel['activeImageOverlays'] = []

interface ResultsPanelDismissProps {
  onClose: () => void
}

export function BrusselsProfileDetails({ properties }: { properties: Record<string, unknown> }) {
  const documentUrl = properties['profile_pdf_url']
  const fields = [
    ['Meetperiode bij de bron', properties['date_session']],
    ['Laagste hoogte op het profiel', properties['z_min']],
    ['Hoogste hoogte op het profiel', properties['z_max']],
  ] as const
  const validDocument = typeof documentUrl === 'string'
    && /^https:\/\/app\.bruxellesenvironnement\.be\/geodata\/water\/atlas\/[A-Za-z0-9_-]+\.pdf$/i.test(documentUrl)
  return (
    <>
      <dl>
        {fields.map(([label, value]) => (typeof value === 'string' && value.trim() || typeof value === 'number') ? (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{typeof value === 'number' ? value.toLocaleString('nl-BE', { maximumFractionDigits: 3 }) : value}</dd>
          </div>
        ) : null)}
      </dl>
      {validDocument ? <a href={documentUrl} target="_blank" rel="noreferrer">Bronprofiel bij Leefmilieu Brussel</a> : null}
    </>
  )
}

export function ResultsPanelDismiss({ onClose }: ResultsPanelDismissProps): JSX.Element {
  return (
    <button
      className="geo-panel-close"
      type="button"
      aria-label="Resultatenpaneel sluiten"
      onClick={onClose}
    >
      <ChevronRight aria-hidden="true" />
    </button>
  )
}

interface SavedMapAreaSelectProps {
  areas: Array<Pick<AreaRead, 'id' | 'name'>>
  selectedAreaId: string
  disabled: boolean
  onSelectArea: (id: string) => void
}

export function SavedMapAreaSelect({ areas, selectedAreaId, disabled, onSelectArea }: SavedMapAreaSelectProps): JSX.Element | null {
  if (areas.length < 2) return null
  return (
    <label className="geo-scope-select">
      Bewaard werkgebied
      <select
        aria-label="Bewaard werkgebied"
        value={selectedAreaId}
        disabled={disabled}
        onChange={(event) => onSelectArea(event.target.value)}
      >
        <option value="" disabled>Kies een werkgebied</option>
        {areas.map((area) => <option key={area.id} value={area.id}>{areaLabel(area.name)}</option>)}
      </select>
    </label>
  )
}

interface ScopedVectorSourcePickerProps {
  themeId: DataThemeId
  layers: DatasetCreateResponse[]
  zones: readonly ScopedVectorZone[]
  activeDatasetId: string | undefined
  onSelect: (dataset: DatasetCreateResponse) => void
}

export function ScopedVectorSourcePicker({ themeId, layers, zones, activeDatasetId, onSelect }: ScopedVectorSourcePickerProps): JSX.Element {
  const label = themeId === 'roads' ? 'Wegenbron op kaart' : 'Gebouwenbron op kaart'
  const layerName = themeId === 'roads' ? 'wegenlaag' : 'gebouwenlaag'
  const missingZones = zones.filter((zone) => !layers.some((layer) => scopedVectorZone(layer) === zone))
  return (
    <>
      {layers.length > 0 ? (
        <label className="geo-scope-select">
          {label}
          <select
            aria-label={label}
            value={activeDatasetId ?? ''}
            onChange={(event) => {
              const dataset = layers.find((item) => item.id === event.target.value)
              if (dataset) onSelect(dataset)
            }}
          >
            {layers.map((dataset) => {
              const zone = scopedVectorZone(dataset)
              return (
                <option key={dataset.id} value={dataset.id}>
                  {zone ? coverageZoneLabel(zone) + ' · ' : ''}{getDatasetSourceDisplayName(dataset)}
                </option>
              )
            })}
          </select>
        </label>
      ) : null}
      <p className="geo-data-notice" role="status">
        {missingZones.length > 0
          ? `${layers.length > 0 ? (themeId === 'roads' ? 'Gedeeltelijke wegendekking. ' : 'Gedeeltelijke gebouwendekking. ') : ''}Geen gepubliceerde ${layerName} voor ${missingZones.map(coverageZoneLabel).join(', ')}.`
          : `Afzonderlijke ${layerName.replace(/laag$/, 'lagen')} per bevoegde bron.`}
      </p>
    </>
  )
}

/**
 * Calls `onNewEvidence` whenever a different saved quality evidence layer
 * arrives, so the map can open the review lens that draws it.
 */
export function useRevealNewQualityEvidence(
  evidence: GeoJSON.FeatureCollection | null,
  onNewEvidence: () => void,
): void {
  const previous = useRef(evidence)
  const callback = useRef(onNewEvidence)
  callback.current = onNewEvidence
  useEffect(() => {
    if (evidence && evidence !== previous.current) callback.current()
    previous.current = evidence
  }, [evidence])
}

export function MapExplorerView({ props, view }: MapExplorerViewProps): JSX.Element {
  const objectsRef = useRef<HTMLDetailsElement>(null)
  const [localOnly, setLocalOnly] = useState(false)
  const [mapOnly, setMapOnly] = usePanelPreference('themaPaneelIngeklapt', false)
  const [wideResults, setWideResults] = usePanelPreference('inzichtenBreed', false)
  const [objectFocus, setObjectFocus] = useState<{ feature: GeoJSON.Feature, bounds: VectorSelectionBBox } | null>(null)
  const [coordinateFocus, setCoordinateFocus] = useState<VectorSelectionBBox | null>(null)
  const [lens, setLens] = useState<'Inzichten' | 'Dekking' | 'Controle'>('Inzichten')
  const coordinatesRef = useRef<HTMLDetailsElement>(null)
  const mapButtonRef = useRef<HTMLButtonElement>(null)
  const themeHeadingRef = useRef<HTMLHeadingElement>(null)
  const mapStageRef = useRef<HTMLDivElement>(null)
  const resultsHeadingRef = useRef<HTMLHeadingElement>(null)
  const {
    readOnly = false,
    managementLocked = false,
    sourceAcquisitionEnabled = true,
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
  } = props
  const {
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
    cancelDrawing,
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
    themeResults,
    themeResultsError,
    themeResultsLoading,
    themeFailures,
    themeEmptyResults,
    allThemesSelected,
    regionalOrthophotos,
    rectangleCoverageFailed,
    toggleAllThemes,
    themeTemporalSeriesMap,
    usesDefaultOsmBasemap,
    visibleThemes,
    walloniaScopeSelected,
    trackMapViewport,
  } = view
  useRevealNewQualityEvidence(qualityEvidenceGeoJson, () => {
    setExplorerMode('current')
    setLens('Controle')
    setResultsPanelOpen(true)
  })
  useEffect(() => {
    const dismissPanel = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented || mapStageRef.current?.closest('[hidden]')) return
      if (coordinatesRef.current?.open) {
        coordinatesRef.current.open = false
        coordinatesRef.current.querySelector('summary')?.focus()
      } else if (bboxSelectionMode) {
        cancelDrawing()
      } else if (resultsPanelOpen && !secondaryResultsContainer) {
        setResultsPanelOpen(false)
        mapButtonRef.current?.focus()
      }
    }
    document.addEventListener('keydown', dismissPanel)
    return () => document.removeEventListener('keydown', dismissPanel)
  }, [resultsPanelOpen, secondaryResultsContainer, setResultsPanelOpen, mapStageRef, bboxSelectionMode, cancelDrawing])

  const currentLens = resultsPanelOpen || secondaryResultsContainer ? lens : 'Inzichten'
  const focusLens = (name: typeof lens) => {
    setLens(name)
    setResultsPanelOpen(true)
    requestAnimationFrame(() => resultsHeadingRef.current?.focus())
  }
  useEffect(() => {
    if (!resultsPanelOpen && !secondaryResultsContainer) setLens('Inzichten')
  }, [resultsPanelOpen, secondaryResultsContainer])
  const visibleImageOverlays = analysisMode === 'evolution' ? noImageOverlays : activeImageOverlays
  const mapSelectedFeature = analysisMode === 'evolution'
    ? explorerMapFeatureCollection?.features.find((feature) =>
      selectedFeature?.id !== undefined && String(feature.id) === String(selectedFeature.id)
      && feature.properties?.['change_type'] === selectedFeature.properties?.['change_type']) ?? null
    : selectedFeature
  const analyzedThemeCount = new Set([...themeResults.map((item) => item.theme.id), ...themeEmptyResults.map((item) => item.themeId)]).size
  const sourceFailures = themeFailures.filter(isSourceFailure)
  const partialSourceFailure = analyzedThemeCount > 0 && sourceFailures.length > 0
  const resultsError = (
    analysisMode === 'evolution'
      ? [temporalComparisonError]
      : [mapSelectionError, partialSourceFailure ? null : themeResultsError]
  )
    .filter((message): message is string => Boolean(message))
    .filter((message, index, messages) => messages.indexOf(message) === index)
    .join(' ')

  const retryAt = useRectangleRetry()
  const currentCoverage = coverage?.bbox && coverage.project_id === selectedProjectId && mapSelectionBbox && bboxesEqual(mapSelectionBbox, {
    min_x: coverage.bbox.minx, min_y: coverage.bbox.miny, max_x: coverage.bbox.maxx, max_y: coverage.bbox.maxy,
  }) ? coverage : null
  const marineOnly = Boolean(currentCoverage?.intersected_zones.length && currentCoverage.intersected_zones.every(
    zone => ['belgian_north_sea', 'territorial_sea', 'exclusive_economic_zone', 'continental_shelf'].includes(zone),
  ))
  const currentLayerRelevant = !currentCoverage || analysisMode !== 'current' || themeResults.some(entry => entry.theme.id === activeTheme.id)
    || currentCoverage.items.some(item => item.theme === COVERAGE_THEME_BY_MAP_THEME[activeTheme.id] && item.status !== 'unsupported')
  const zoneNames = currentCoverage?.intersected_zones.map(coverageZoneLabel).join(' · ')
  const sourceZoneCoverage = !workspaceLoading && !analysisOverlayActive
    && analysisMode !== 'evolution' && !regionalBathymetryThemeActive && !activeThemeDataset
    && activeOnDemandMapProduct
    ? productZoneCoverage(
      activeOnDemandMapProduct.coverageZones,
      currentCoverage?.project_id === selectedProjectId
        && !coverageLoading && !coverageError && !rectangleCoverageFailed
        ? currentCoverage : null,
    ) : null
  const journeySources = resolveJourneySources({
    coverage: currentCoverage?.project_id === selectedProjectId ? currentCoverage : null,
    themes: (analysisMode === 'evolution' ? [activeTheme] : selectedThemes)
      .map((theme) => COVERAGE_THEME_BY_MAP_THEME[theme.id]),
    loading: workspaceLoading || coverageLoading || officialMapProductsLoading,
    coverageFailed: Boolean(coverageError || rectangleCoverageFailed),
    acquisitionFailed: analysisMode === 'current' && sourceFailures.length > 0,
  })
  const availableOrthophotos = currentCoverage
    ? orthophotoProducts.filter((product) => currentCoverage.intersected_zones.includes(product.coverage_zone))
    : allThemesSelected ? [] : orthophotoProducts
  const preferredLocalImage = availableOrthophotos.find((product) => product.key === 'most_recent' || product.key.endsWith('_latest'))
    ?? availableOrthophotos[0]
  const needsLocalProduct = !availableOrthophotos.some((product) => product.key === selectedOrthophotoProductKey)
  useEffect(() => {
    if (currentCoverage && needsLocalProduct && preferredLocalImage && !readOnly && !orthophotoAnalysisRunning) {
      onSelectOrthophotoProduct(preferredLocalImage.key)
    }
  }, [currentCoverage, needsLocalProduct, preferredLocalImage, onSelectOrthophotoProduct, readOnly, orthophotoAnalysisRunning])
  // Een klik naast een gebouw raakt het werkgebied zelf. Dat is context, geen
  // vondst: het komt onder het resultaat in plaats van erboven.
  const selectedFeatureIsWorkArea = selectedMapFeature?.properties?.['layer_type'] === 'project_area'
  const selectedObject = analysisMode === 'current' && selectedMapFeature ? (
    <div className="geo-selected-feature">
      <span>{selectedFeatureIsWorkArea ? 'Werkgebied' : 'Geselecteerd object'}</span>
      <strong>{String(selectedMapFeature.properties?.['idprofil'] ?? selectedMapFeature.properties?.['name'] ?? selectedMapFeature.properties?.['source_feature_id'] ?? selectedMapFeature.id ?? 'Object')}</strong>
      {selectedMapFeature.properties?.['source_name'] === 'brussels_water_atlas_profiles' ? (
        <BrusselsProfileDetails properties={selectedMapFeature.properties} />
      ) : null}
      <details>
        <summary>Objectkenmerken</summary>
        <dl>
          {Object.entries(selectedMapFeature.properties ?? {}).map(([key, value]) => (
            <div key={key}>
              <dt>{readablePropertyName(key)}</dt>
              <dd>{value == null ? 'Onbekend' : typeof value === 'object' ? JSON.stringify(value) : String(value)}</dd>
            </div>
          ))}
        </dl>
      </details>
    </div>
  ) : null
  const coverageShare = !allThemesSelected && activeSelectionResult?.summary?.metric_unit === 'ha' && selectedAreaSquareMetres
    ? Math.min(100, activeSelectionResult.summary.metric_value * 1_000_000 / selectedAreaSquareMetres)
    : null
  const imageAnalysis = !readOnly && sourceAcquisitionEnabled && analysisMode === 'current' && (allThemesSelected || activeTheme.id === 'buildings') && availableOrthophotos.length > 0 && mapSelectionBbox ? (
    <div className={`geo-image-analysis geo-image-analysis-${orthophotoAnalysisStage}`}>
      <div>
        <span>Beeldanalyse</span>
        <strong>{selectedOrthophotoProduct?.supports_detection ? 'Gebouwen herkennen op luchtbeeld' : 'Regionaal luchtbeeld bekijken'}</strong>
        <small>
          {selectedOrthophotoProduct?.supports_detection
            ? 'Officieel luchtbeeld, lokaal AI-model en automatische controle met GRB.'
            : 'Bekijk het officiële mozaïek van de gekozen bron en opnameperiode.'}
        </small>
      </div>
      <label className="geo-orthophoto-product">
        <span>Luchtbeeld</span>
        <select
          value={selectedOrthophotoProductKey}
          onChange={(event) => onSelectOrthophotoProduct(event.target.value)}
          disabled={orthophotoAnalysisRunning}
        >
          {availableOrthophotos.map((product) => (
            <option key={product.key} value={product.key}>{product.display_name}</option>
          ))}
        </select>
      </label>
      <button
        className="primary-action"
        disabled={orthophotoAnalysisRunning || needsLocalProduct}
        type="button"
        onClick={() => void onRunOrthophotoAnalysis(mapSelectionBbox)}
      >
        {orthophotoAnalysisStage === 'acquiring'
          ? 'Luchtbeeld ophalen...'
          : orthophotoAnalysisStage === 'detecting'
            ? 'Gebouwen herkennen...'
            : orthophotoAnalysisStage === 'validating'
              ? 'Controleren...'
              : orthophotoAnalysisStage === 'complete'
                ? selectedOrthophotoProduct?.supports_detection ? 'Opnieuw analyseren' : 'Opnieuw tonen'
                : selectedOrthophotoProduct?.supports_detection ? 'Herken gebouwen' : 'Toon luchtbeeld'}
      </button>
      {orthophotoAnalysisStatus ? <p role="status">{orthophotoAnalysisStatus}</p> : null}
      {orthophotoAnalysisError ? <p className="error" role="alert">{orthophotoAnalysisError}</p> : null}
      {orthophotoAnalysisQuality && selectedOrthophotoProduct?.supports_detection ? (
        <>
          <div className="geo-image-quality-metrics" aria-label="Gemeten kwaliteit van de beeldanalyse">
            <div><span>AI-kandidaten</span><strong>{orthophotoAnalysisDetectionCount?.toLocaleString('nl-BE') ?? 'n.v.t.'}</strong></div>
            <div><span>GRB-bevestigd</span><strong>{orthophotoAnalysisQuality.matches.toLocaleString('nl-BE')}</strong></div>
            <div><span>AI-only, onbevestigd</span><strong>{orthophotoAnalysisQuality.false_positives.toLocaleString('nl-BE')}</strong></div>
            <div><span>GRB, gemist door AI</span><strong>{orthophotoAnalysisQuality.false_negatives.toLocaleString('nl-BE')}</strong></div>
            <div><span>AI-precision</span><strong>{formatPercentage(orthophotoAnalysisQuality.precision)}</strong></div>
            <div><span>AI-herkenningsgraad</span><strong>{formatPercentage(orthophotoAnalysisQuality.recall)}</strong></div>
            <div><span>F1</span><strong>{formatPercentage(orthophotoAnalysisQuality.f1_score)}</strong></div>
          </div>
          <p className="geo-image-quality-context">
            GRB is hier de gezagsbron voor geregistreerde gebouwen. AI-only vormen zijn onderzoeksvoorstellen en worden niet als officieel resultaat voorgesteld. De bewijslaag op de kaart toont elke categorie afzonderlijk.
          </p>
          {orthophotoAnalysisQuality.box_to_footprint_diagnostics ? (
            <p className="geo-image-quality-context">
              Rechthoekcontrole: {orthophotoAnalysisQuality.box_to_footprint_diagnostics.envelope_matches.toLocaleString('nl-BE')} matches,
              waarvan {orthophotoAnalysisQuality.box_to_footprint_diagnostics.possible_box_to_footprint_mismatch_count.toLocaleString('nl-BE')} mogelijke vormverschillen. De kerncijfers hierboven gebruiken strikte GRB-footprints.
            </p>
          ) : null}
        </>
      ) : null}
    </div>
  ) : null

    return (
      <section
        className="geo-explorer"
        data-map-only={mapOnly}
        data-wide-results={wideResults}
        data-testid="map-workspace"
        aria-label={`Gebiedsverkenner ${activeScopeLabel}`}
        aria-busy={workspaceLoading}
      >
        <button type="button" className="panel-mode theme-switch" aria-pressed={mapOnly}
          aria-label={mapOnly ? 'Toon thema’s' : 'Verberg thema’s'} title={mapOnly ? 'Toon thema’s' : 'Verberg thema’s'}
          onClick={() => setMapOnly(!mapOnly)}>{mapOnly ? <ChevronRight /> : <ChevronLeft />}</button>
        <header className="geo-explorer-header" aria-label="Gebied analyseren">
          <div className="geo-atlas-title">
            <div>
              <h2>{mapSelectionBbox && !areaIdForSelection(mapSelectionBbox)
                ? zoneNames || (coverageLoading ? 'Gebied bepalen…' : 'Kaartselectie')
                : areaLabel(selectedMapArea?.name) ?? activeScopeLabel}</h2>
              <p>{managementLocked && 'Demo · '}{mapSelectionBbox ? `Selectie van ${formatArea(selectedAreaSquareMetres)}` : 'Kies een gebied'}</p>
            </div>
            <button type="button" className="geo-mobile-jump" onClick={() => themeHeadingRef.current?.focus()}>
              <ArrowDownToLine aria-hidden="true" /> Naar thema’s
            </button>
          </div>
        {readOnly ? (
          <div className="geo-guest-preview-note" role="note">
            <MapPinned aria-hidden="true" />
            <div>
              <strong>Interactieve demo met bewaarde voorbeelddata</strong>
              <span>U kunt kaartlagen verkennen, een selectie meten en kwaliteitsbewijs bekijken. Nieuwe gebieden, bronimports en bewaarde analyses zijn uitgeschakeld.</span>
            </div>
          </div>
        ) : !managementLocked ? (
          <MunicipalitySearch
            projectId={selectedProjectId}
            activeArea={selectedMapArea ?? null}
            disabled={workspaceLoading}
            onActivate={onActivateMunicipality}
          />
        ) : null}

          <div className="geo-explorer-header-tools">
            <div className="geo-analysis-mode" role="tablist" aria-label="Analyseperiode">
            <button
              id="geo-analysis-tab-current"
              className={analysisMode === 'current' ? 'active' : ''}
              type="button"
              role="tab"
              aria-selected={analysisMode === 'current'}
              aria-controls="geo-explorer-results"
              tabIndex={analysisMode === 'current' ? 0 : -1}
              onClick={() => { setLens('Inzichten'); setExplorerMode('current') }}
              onKeyDown={(event) => handleAnalysisModeKeyDown(event, 'current')}
            >
              Laatste toestand
            </button>
            <button
              id="geo-analysis-tab-evolution"
              className={analysisMode === 'evolution' ? 'active' : ''}
              type="button"
              role="tab"
              aria-selected={analysisMode === 'evolution'}
              aria-controls="geo-explorer-results"
              tabIndex={analysisMode === 'evolution' ? 0 : -1}
              onClick={() => { setLens('Inzichten'); setExplorerMode('evolution') }}
              onKeyDown={(event) => handleAnalysisModeKeyDown(event, 'evolution')}
            >
              Evolutie
            </button>
            </div>
          </div>
        </header>

        {workspaceLoading ? (
          <div className="geo-bootstrap-status" role="status" aria-live="polite">
            <span className="geo-loading-indicator" aria-hidden="true" />
            <div>
              <strong>Databronnen worden gecontroleerd</strong>
              <small>Beschikbaarheid verschijnt zodra de nationale werkruimte volledig is geladen.</small>
            </div>
          </div>
        ) : workspaceError ? (
          <div className="geo-bootstrap-status geo-bootstrap-status-error" role="alert">
            <div>
              <strong>De werkruimte kon niet volledig worden geladen</strong>
              <small>{workspaceError}</small>
            </div>
          </div>
        ) : null}

        <div className="geo-explorer-layout">
          <aside className="geo-theme-panel" aria-label="Thema’s en modellen kiezen">
            <div className="geo-panel-heading">
              <div>
                <h3 ref={themeHeadingRef} tabIndex={-1}>Kies thema’s</h3>
              </div>
              <button type="button" className="geo-mobile-jump" onClick={() => mapStageRef.current?.focus()}>
                <ArrowUpToLine aria-hidden="true" /> Naar kaart
              </button>
            </div>
            <div className="geo-loaded-scope" aria-label="Ingeladen regiobereik">
              <span>Ingeladen bereik</span>
              <strong>{activeScopeLabel}</strong>
              <small>
                {workspaceLoading
                  ? 'Gebieden en bronnen worden geladen'
                  : managementLocked
                    ? 'Vooraf ingeladen demo; vrij tekenen blijft beschikbaar'
                  : municipalityAreaCount > 0
                    ? `${municipalityAreaCount} gemeentegrenzen · vrij tekenen mogelijk`
                    : 'Zoek een gemeente of teken vrij'}
              </small>
            </div>
            {!readOnly && !managementLocked ? (
              <SavedMapAreaSelect
                areas={areas}
                selectedAreaId={selectedMapAreaId}
                disabled={workspaceLoading}
                onSelectArea={handleSelectMapArea}
              />
            ) : null}
            {(readOnly || managementLocked) && !mapSelectionBbox && <details className="guide">
              <summary>Hoe begin ik?</summary>
              <ol>
                <li>Teken een rechthoek of kies het werkgebied.</li>
                <li>Kies een thema met beschikbare gegevens.</li>
                <li>Analyseer je selectie en controleer de bron.</li>
              </ol>
              {selectedMapArea?.name === 'Demo AOI - Geel buildings' && <p>Probeer Bebouwing in Geel. Testgegevens zijn apart gemarkeerd.</p>}
              <button type="button" className="secondary-action" disabled={!selectedAreaBbox || workspaceLoading}
                onClick={() => {
                  if (!selectedAreaBbox) return
                  applySelectionBbox(selectedAreaBbox, selectedMapArea?.id)
                  themeHeadingRef.current?.focus()
                }}>Gebruik het volledige gebied</button>
            </details>}
            <ThemeSearchField waarde={themeFilter} onChange={setThemeFilter} />
            {analysisMode === 'current' && (
              <button
                type="button"
                className="geo-select-all-themes"
                aria-pressed={allThemesSelected}
                disabled={workspaceLoading || !selectedProjectId || themeResultsLoading}
                onClick={toggleAllThemes}
              >
                <Layers aria-hidden="true" /> Alle thema’s
                {allThemesSelected && <Check aria-hidden="true" />}
              </button>
            )}
            {analysisMode === 'current' && <label className="local-filter">
              <input type="checkbox" checked={localOnly} onChange={event => setLocalOnly(event.target.checked)} />
              Alleen ingeladen bronnen
            </label>}
            <div className="geo-theme-list">
              {visibleThemes.length === 0 && (
                <div className="geo-theme-no-matches">
                  <p role="status">Geen thema’s gevonden voor ‘{themeFilter}’.</p>
                  <button type="button" className="secondary-action" onClick={() => setThemeFilter('')}>Toon alle thema’s</button>
                </div>
              )}
              {(() => {
                const localSource = (theme: DataTheme) => {
                  const local = themeDatasetMap[theme.id]
                  if (!currentCoverage || analysisMode !== 'current') return local
                  const hits = themeResults.filter(item => item.theme.id === theme.id)
                  if (hits.length) return hits[0].dataset
                  const evidence = currentCoverage.items.filter(item => item.theme === COVERAGE_THEME_BY_MAP_THEME[theme.id])
                  return [local, ...(scopedLayersByTheme[theme.id] ?? [])].find(layer =>
                    layer && evidence.some(item => item.materialized_dataset_ids.includes(layer.id)))
                }
                const isAvailable = (theme: DataTheme) => !workspaceLoading && (analysisMode === 'current'
                  ? Boolean(localSource(theme)
                    || (sourceAcquisitionEnabled && onDemandProductMap.get(theme.id)))
                  : Boolean(themeDatasetMap[theme.id])
                    && themeTemporalSeriesMap[theme.id].some((group) => group.items.length >= 2))
                const renderTheme = (theme: DataTheme) => {
                const dataset = localSource(theme)
                const scopedLayers = scopedLayersByTheme[theme.id]
                const onDemandProduct = onDemandProductMap.get(theme.id)
                const temporalGroups = themeTemporalSeriesMap[theme.id]
                const temporalGroup = temporalGroups[0]
                const evolutionAvailable = temporalGroups.some((group) => group.items.length >= 2)
                const available = isAvailable(theme)
                const active = available && selectedThemeIds.includes(theme.id)
                return (
                  <button
                    className={active ? 'geo-theme-option geo-theme-option-active' : 'geo-theme-option'}
                    disabled={!available}
                    key={theme.id}
                    type="button"
                    onClick={() => selectDataTheme(theme)}
                    aria-pressed={active}
                  >
                    <span className="geo-theme-check" aria-hidden="true">{active ? <Check /> : null}</span>
                    <span>
                      <strong>{theme.label}</strong>
                      <small>
                        {workspaceLoading
                          ? 'Controleren…'
                          : analysisMode === 'evolution'
                            ? evolutionAvailable ? `${temporalGroup.items.length} meetmomenten` : 'Geen tijdreeks'
                            : dataset
                              ? `Lokaal beschikbaar · ${getDatasetSourceDisplayName(dataset)}`
                              : scopedLayers && !currentCoverage ? 'Regionale lagen' : onDemandProduct
                                ? sourceAcquisitionEnabled ? onDemandAvailabilityLabel(onDemandProduct) : 'Operatorbron vereist'
                                : 'Niet beschikbaar'}
                      </small>
                    </span>
                    <span
                      className="geo-theme-swatch"
                      style={{ '--theme-fill': DATA_THEME_MAP_STYLES[theme.id].fill, '--theme-line': DATA_THEME_MAP_STYLES[theme.id].line } as CSSProperties}
                      aria-hidden="true"
                    />
                    <i>{workspaceLoading ? 'Laden' : active ? 'Gekozen' : available ? 'Kies' : '—'}</i>
                  </button>
                )
                }
                if (workspaceLoading) return visibleThemes.map(renderTheme)
                const localFilter = localOnly && analysisMode === 'current'
                const availableThemes = visibleThemes.filter(theme => isAvailable(theme) && (!localFilter || localSource(theme)))
                if (localFilter && visibleThemes.length && !availableThemes.length) {
                  return <button type="button" className="secondary-action" onClick={() => setLocalOnly(false)}>Geen lokale bron. Toon alle opties</button>
                }
                const unavailable = localFilter ? [] : visibleThemes.filter((theme) => !isAvailable(theme))
                return (
                  <>
                    {Object.entries(availableThemes.reduce<Record<string, DataTheme[]>>((groups, theme) => {
                      const group = themeGroup(theme)
                      groups[group] ??= []
                      groups[group].push(theme)
                      return groups
                    }, {})).map(([title, themes]) => (
                      <details className="theme-category" key={title + themeFilter} open>
                        <summary>{title} <span>{themes?.length}</span></summary>
                        {themes?.map(renderTheme)}
                      </details>
                    ))}
                    {unavailable.length > 0 ? (
                      <details className="geo-theme-unavailable" key={themeFilter ? 'gefilterd' : 'alles'} open={themeFilter ? true : undefined}>
                        <summary>
                          {unavailable.length === 1 ? '1 thema' : `${unavailable.length} thema’s`}
                          {analysisMode === 'evolution' ? ' zonder tijdreeks' : ' zonder gegevens hier'}
                        </summary>
                        {unavailable.map(renderTheme)}
                      </details>
                    ) : null}
                  </>
                )
              })()}
            </div>

            <div className="geo-theme-actions" aria-live="polite">
              <span>{selectedThemes.length === 0 ? 'Nog niets gekozen' : `${selectedThemes.length} gekozen`}</span>
              <button
                className="primary-action"
                type="button"
                disabled={!mapSelectionBbox || selectedThemes.length === 0 || themeResultsLoading || mapSelectionLoading || temporalComparisonLoading}
                onClick={() => {
                  setLens('Inzichten')
                  if (mapSelectionBbox) void analyzeSelection(mapSelectionBbox, areaIdForSelection(mapSelectionBbox))
                }}
              >
                <Play aria-hidden="true" />
                {themeResultsLoading || mapSelectionLoading || temporalComparisonLoading ? 'Bezig…' : 'Analyseer selectie'}
              </button>
              {analysisMode === 'current' && mapSelectionBbox && !allThemesSelected && !themeResultsLoading && (
                <button type="button" className="secondary-action" disabled={mapSelectionLoading || workspaceLoading || !selectedProjectId}
                  onClick={() => {
                    setLens('Inzichten')
                    void analyzeAllThemes(mapSelectionBbox, areaIdForSelection(mapSelectionBbox))
                  }}>
                  <Layers aria-hidden="true" /> Lees alle thema’s uit
                </button>
              )}
              {zoneNames && areaIdForSelection(mapSelectionBbox) && <small>{zoneNames}</small>}
              <small>
                {!mapSelectionBbox
                  ? 'Teken een rechthoek of kies “Volledig werkgebied”.'
                  : selectedThemes.length === 0
                    ? 'Kies hierboven één of meer thema’s om te analyseren.'
                    : themeResultsLoading || mapSelectionLoading || temporalComparisonLoading
                      ? 'Analyse wordt uitgevoerd…'
                      : resultsError ? 'Controleer de melding in Inzichten.'
                      : analyzedThemeCount || temporalComparison ? 'Bekijk Inzichten of voer de analyse opnieuw uit.'
                      : selectedThemes.length === 1 ? '1 thema geselecteerd' : `${selectedThemes.length} thema’s geselecteerd`}
              </small>
            </div>

            <div className="geo-source-summary">
              <span>{analysisOverlayActive ? 'Actieve analyselaag' : analysisMode === 'evolution' ? 'Tijdreeks' : 'Actieve bron'}</span>
              <strong>
                {workspaceLoading
                  ? 'Databronnen worden geladen'
                  : analysisOverlayActive
                  ? mapLayerLabel
                  : analysisMode === 'evolution'
                  ? activeTemporalSeriesGroup?.label ?? 'Nog geen historische reeks ingeladen'
                  : regionalBathymetryThemeActive
                    ? 'VHA-dwarsprofielen Vlaanderen'
                    : activeThemeDataset
                      ? getDatasetDisplayName(activeThemeDataset)
                      : activeOnDemandMapProduct?.displayName ?? 'Geen databron beschikbaar'}
              </strong>
              <small>
                {workspaceLoading
                  ? 'Even geduld; ontbrekende bronnen worden pas na de laadcontrole gemeld.'
                  : analysisOverlayActive
                  ? `${mapLayerSourceLabel} · AI-resultaat, controle vereist`
                  : analysisMode === 'evolution'
                  ? activeTemporalSeries.length >= 2
                    ? `${activeTemporalSeries.length} officiële meetmomenten · ${formatObservationDate(activeTemporalSeries[0].observed_at)} tot ${formatObservationDate(activeTemporalSeries[activeTemporalSeries.length - 1].observed_at)}`
                    : 'Voor dit thema is nog geen tweede officieel meetmoment beschikbaar.'
                  : regionalBathymetryThemeActive
                    ? `${activeThemePartitions.length} gecontroleerde gemeentepartities · selectie wordt ruimtelijk samengevoegd`
                  : activeThemeDataset
                    ? `${getDatasetSourceDisplayName(activeThemeDataset)} · ${formatDatasetObservation(activeThemeDataset)}`
                    : activeOnDemandMapProduct
                      ? `${activeOnDemandMapProduct.attribution} · wordt alleen voor de gekozen selectie ingeladen`
                    : activeTheme.description}
              </small>
              <ProductZoneCoverageStatus sourceZoneCoverage={sourceZoneCoverage} outsideSupportedScope={currentCoverage?.outside_supported_scope} />
            </div>
            {officialMapProductsLoading && selectedProjectId ? (
              <p className="geo-data-notice">Beschikbare officiële regionale kaartbronnen worden gecontroleerd…</p>
            ) : null}
            {officialMapProductsError && selectedProjectId ? (
              <p className="error">{officialMapProductsError}</p>
            ) : null}

            {activeScopedLayers ? (
              <ScopedVectorSourcePicker
                themeId={activeTheme.id}
                layers={activeScopedLayers}
                zones={displayedScopedZones}
                activeDatasetId={activeThemeDataset?.id}
                onSelect={selectScopedSource}
              />
            ) : null}
            {analysisMode === 'current' && activeTheme.id === 'elevation' && flandersScopeSelected && officialMapProducts.dhmv.length > 0 ? (
              <label className="geo-scope-select">
                Hoogtemodel
                <select
                  aria-label="Hoogtemodel"
                  value={selectedDhmvProductKey}
                  onChange={(event) => {
                    const productKey = event.target.value as 'dtm_1m' | 'dsm_1m'
                    setSelectedDhmvProductKey(productKey)
                    clearThemeInsights()
                    const dataset = availableMapDatasets.find(
                      (item) =>
                        item.source_name === 'digitaal_vlaanderen_dhmv'
                        && datasetProductKey(item) === productKey
                        && datasetCoversSelectedArea(
                          item,
                          selectedMapAreaId,
                          selectedMapArea?.name,
                          regionalScopeSelected,
                        ),
                    )
                    if (dataset) {
                      onOpenDatasetInMap(dataset)
                    }
                  }}
                >
                  {officialMapProducts.dhmv.map((product) => (
                    <option key={product.key} value={product.key}>{product.display_name}</option>
                  ))}
                </select>
                <small>DTM meet het maaiveld; DSM bevat ook gebouwen en vegetatie.</small>
              </label>
            ) : null}
            {analysisMode === 'current' && activeTheme.id === 'elevation' && walloniaScopeSelected && officialMapProducts.spwTerrain.some((product) => product.configured) ? (
              <p className="geo-data-notice">SPW MNT 2021-2022 · 1 m bron · 5 m begrensde analyse · hoogte in m DNG.</p>
            ) : null}

            {analysisMode === 'current' && activeTheme.id === 'flood_hazard' && officialMapProducts.floodHazard.length > 0 ? (
              <label className="geo-scope-select">
                Overstromingsscenario
                <select
                  aria-label="Overstromingsscenario"
                  value={selectedFloodHazardProductKey}
                  onChange={(event) => {
                    const productKey = event.target.value
                    const dataset = floodHazardDatasets.find((item) => datasetProductKey(item) === productKey)
                    setSelectedFloodHazardProductKey(productKey)
                    setSelectedFloodHazardDatasetId(dataset?.id ?? '')
                    clearThemeInsights()
                    if (dataset) {
                      onOpenDatasetInMap(dataset)
                    }
                  }}
                >
                  {officialMapProducts.floodHazard.map((product) => (
                    <option key={product.key} value={product.key}>{product.display_name}</option>
                  ))}
                </select>
                <small>Gemodelleerde maximale waterdiepte voor de gekozen kans en klimaatprojectie; geen actuele waterstand.</small>
              </label>
            ) : analysisMode === 'current' && activeTheme.id === 'flood_hazard' && floodHazardDatasets.length > 0 ? (
              <label className="geo-scope-select">
                Overstromingsscenario
                <select
                  aria-label="Overstromingsscenario"
                  value={activeThemeDataset?.id ?? ''}
                  onChange={(event) => {
                    const dataset = floodHazardDatasets.find((item) => item.id === event.target.value)
                    setSelectedFloodHazardDatasetId(event.target.value)
                    clearThemeInsights()
                    if (dataset) {
                      onOpenDatasetInMap(dataset)
                    }
                  }}
                >
                  {floodHazardDatasets.map((dataset) => (
                    <option key={dataset.id} value={dataset.id}>{floodScenarioLabel(dataset)}</option>
                  ))}
                </select>
                <small>Elke meting blijft gekoppeld aan deze kans en klimaatprojectie.</small>
              </label>
            ) : null}

            {analysisMode === 'evolution' ? (
              <>
                <div className="geo-time-controls" aria-label="Meetmomenten vergelijken">
                  {activeTemporalSeriesGroups.length > 1 ? (
                    <label className="geo-series-control">
                      Reeks
                      <select
                        value={activeTemporalSeriesGroup?.key ?? ''}
                        onChange={(event) => {
                          setSelectedTemporalSeriesKey(event.target.value)
                          clearTemporalComparison()
                        }}
                      >
                        {activeTemporalSeriesGroups.map((group) => (
                          <option key={group.key} value={group.key}>{group.label}</option>
                        ))}
                      </select>
                    </label>
                  ) : null}
                  <label>
                    Van
                    <select
                      value={earlierDatasetId}
                      onChange={(event) => {
                        const nextEarlierId = event.target.value
                        const nextEarlier = activeTemporalSeries.find((dataset) => dataset.id === nextEarlierId)
                        setEarlierDatasetId(nextEarlierId)
                        if (
                          nextEarlier
                          && new Date(selectedLaterSnapshot?.observed_at ?? 0).getTime()
                            <= new Date(nextEarlier.observed_at ?? 0).getTime()
                        ) {
                          setLaterDatasetId(activeTemporalSeries[activeTemporalSeries.length - 1]?.id ?? '')
                        }
                        clearTemporalComparison()
                      }}
                      disabled={earlierTemporalOptions.length === 0}
                    >
                      {earlierTemporalOptions.map((dataset) => (
                        <option key={dataset.id} value={dataset.id}>{formatObservationDate(dataset.observed_at)}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Naar
                    <select value={laterDatasetId} onChange={(event) => { setLaterDatasetId(event.target.value); clearTemporalComparison() }} disabled={laterTemporalOptions.length === 0}>
                      {laterTemporalOptions.map((dataset) => (
                        <option key={dataset.id} value={dataset.id}>{formatObservationDate(dataset.observed_at)}</option>
                      ))}
                    </select>
                  </label>
                  <button
                    className="primary-action"
                    type="button"
                    disabled={!mapSelectionBbox || !temporalSelectionValid || temporalComparisonLoading}
                    onClick={runTemporalComparison}
                  >
                    {temporalComparisonLoading ? 'Vergelijken…' : 'Vergelijk periode'}
                  </button>
                </div>
                {activeSeriesIsDailyGrb ? (
                  <p className="geo-data-notice">
                    Dagelijkse GRB-edities tonen wijzigingen in de officiële registratie. Ze bewijzen niet dat een fysieke verandering exact tussen deze twee kalenderdagen plaatsvond.
                  </p>
                ) : null}
                {selectedProjectId && coverage?.intersected_zones.some((zone) =>
                  ['belgium', 'flanders', 'wallonia', 'brussels'].includes(zone)) ? (
                  <LandCoverHistory
                    key={JSON.stringify([selectedProjectId, props.mapSelectionAreaId, coverage.bbox])}
                    projectId={selectedProjectId}
                    areaId={props.mapSelectionAreaId}
                    bbox={coverage.bbox}
                  />
                ) : null}
              </>
            ) : null}

          </aside>

          <div className="geo-map-stage" role="region" aria-label="Kaartselectie" tabIndex={-1} ref={mapStageRef}>
            <div className="geo-map-toolbar" aria-label="Gebied selecteren">
              <div className="geo-panel-heading geo-map-step">
                <div>
                  <h3>Kaartselectie</h3>
                  <p>
                    {bboxSelectionMode
                      ? 'Sleep nu een rechthoek op de kaart.'
                      : mapSelectionBbox
                        ? 'Gebied gekozen. Selecteer links één of meer thema’s en start de analyse.'
                        : 'Teken een rechthoek of gebruik het volledige werkgebied. Er wordt nog niets automatisch geladen.'}
                  </p>
                </div>
              </div>
              <div className="geo-map-actions">

                <button
                  className={bboxSelectionMode ? 'primary-action geo-draw-active' : 'primary-action'}
                  disabled={!selectedProjectId || workspaceLoading || mapSelectionLoading || themeResultsLoading}
                  type="button"
                  onClick={startBboxSelection}
                >
                  <BoxSelect aria-hidden="true" />
                  <span>{bboxSelectionMode ? 'Teken op de kaart…' : 'Teken rechthoek'}</span>
                </button>
                <button
                  className="secondary-action"
                  title="Volledig werkgebied"
                  disabled={!selectedAreaBbox || workspaceLoading || mapSelectionLoading || themeResultsLoading}
                  type="button"

                  onClick={() => {
                    if (!selectedAreaBbox) return
                    applySelectionBbox(selectedAreaBbox, selectedMapArea?.id)
                  }}
                >
                  <MapPinned aria-hidden="true" />
                  <span>Volledig werkgebied</span>
                </button>
                <button
                  className="secondary-action"
                  disabled={!mapSelectionBbox}
                  type="button"
                  onClick={clearAreaSelection}
                  aria-label="Wis selectie"
                >
                  <Trash2 aria-hidden="true" />
                  <span>Wis selectie</span>
                </button>
              </div>
              <div className="geo-map-tools">
                <details ref={coordinatesRef} className="geo-coordinate-selection">
                  <summary title="Coördinaten invoeren"><Crosshair aria-hidden="true" /><span>Coördinaten invoeren</span></summary>
                  <div className="geo-coordinate-selection-body" aria-label="Rechthoek invoeren in EPSG:4326">
                    <div className="geo-coordinate-selection-grid">
                      <label>
                        West
                        <input
                          type="number"
                          inputMode="decimal"
                          step="any"
                          value={bboxInput.min_x}
                          onChange={(event) => setBboxInput((previous) => ({ ...previous, min_x: event.target.value }))}
                        />
                      </label>
                      <label>
                        Zuid
                        <input
                          type="number"
                          inputMode="decimal"
                          step="any"
                          value={bboxInput.min_y}
                          onChange={(event) => setBboxInput((previous) => ({ ...previous, min_y: event.target.value }))}
                        />
                      </label>
                      <label>
                        Oost
                        <input
                          type="number"
                          inputMode="decimal"
                          step="any"
                          value={bboxInput.max_x}
                          onChange={(event) => setBboxInput((previous) => ({ ...previous, max_x: event.target.value }))}
                        />
                      </label>
                      <label>
                        Noord
                        <input
                          type="number"
                          inputMode="decimal"
                          step="any"
                          value={bboxInput.max_y}
                          onChange={(event) => setBboxInput((previous) => ({ ...previous, max_y: event.target.value }))}
                        />
                      </label>
                    </div>
                    <button
                      className="secondary-action"
                      type="button"
                      disabled={!currentSelectionBbox}
                      onClick={() => {
                        if (!currentSelectionBbox) return
                        applySelectionBbox(currentSelectionBbox)
                        setCoordinateFocus(currentSelectionBbox)
                        if (coordinatesRef.current) {
                          coordinatesRef.current.open = false
                          coordinatesRef.current.querySelector('summary')?.focus()
                        }
                      }}
                    >
                      Gebruik coördinaten
                    </button>
                    <small>Lengte- en breedtegraden in EPSG:4326. Er start pas een analyse nadat u thema’s kiest.</small>
                  </div>
                </details>
                <div className="atlas-lenses" role="group" aria-label="Selectie inspecteren">
                  {(['Dekking', 'Controle'] as const).map(name => (
                    <button key={name} type="button" aria-pressed={currentLens === name}
                      onClick={() => focusLens(currentLens === name ? 'Inzichten' : name)}>{name}</button>
                  ))}
                  {secondaryResultsContainer && <button type="button" onClick={() => focusLens('Inzichten')}>Inzichten</button>}
                </div>
                {!readOnly ? (
                  <button
                    className="secondary-action geo-explorer-advanced"
                    type="button"
                    onClick={() => setAdvancedMode(true)}
                    aria-expanded={advancedMode}
                    aria-controls="geo-advanced-workbench"
                    aria-label="Geavanceerde werkbank"
                    title="Geavanceerde werkbank"
                  >
                    <SlidersHorizontal aria-hidden="true" />
                    <span>Geavanceerde werkbank</span>
                  </button>
                ) : null}
              </div>
            </div>

            {analysisMode === 'evolution' && temporalComparison ? (
              <TemporalChangeControls comparison={temporalComparison} filter={temporalChangeFilter} onSelect={selectTemporalChangeFilter} />
            ) : null}
            <div className={bboxSelectionMode ? 'geo-map-canvas geo-map-canvas-drawing' : 'geo-map-canvas'}>
              <GeoMap
                projectId={selectedProjectId}
                onAreaVisible={onSetAreaLayerVisible}
                onAreaOpacity={onSetAreaLayerOpacity}
                onDataVisible={onSetMapLayerVisible}
                onDataOpacity={onSetMapLayerOpacity}
                qaEvidenceData={analysisMode === 'current' && currentLens === 'Controle' ? qualityEvidenceGeoJson : null}
                data={explorerMapFeatureCollection}
                dataFillColor={activeThemeMapStyle.fill}
                dataLineColor={activeThemeMapStyle.line}
                areaData={areaFeatureCollection}
                selectedFeature={mapSelectedFeature}
                selectionData={explorerSelectionFeatureCollection}
                selectionAreaOverlay={activeTheme.id === 'population' || activeTheme.id === 'marine_environment' || activeTheme.id === 'maritime_planning' || activeTheme.id === 'administrative'}
                imageOverlays={visibleImageOverlays}
                selectionBbox={mapSelectionBbox}
                focusBbox={objectFocus && explorerSelectionFeatureCollection?.features.includes(objectFocus.feature) ? objectFocus.bounds : bboxesEqual(coordinateFocus, mapSelectionBbox) ? coordinateFocus : null}
                bboxSelectionMode={bboxSelectionMode}
                visible={mapLayerVisible}
                opacity={mapLayerOpacity}
                areaVisible={areaLayerVisible}
                areaOpacity={areaLayerOpacity}
                fitDataOnChange={analysisMode === 'current' && fitMapDataOnChange}
                onFeatureSelect={feature => {
                  onSelectMapFeature(feature)
                  if (feature && analysisMode === 'current' && currentLens !== 'Controle') focusLens('Inzichten')
                }}
                onMapCoordinateSelect={handleMapCoordinateSelect}
                onMapBboxPreview={handleMapBboxPreview}
                onMapBboxSelect={handleMapBboxSelect}
                onViewportChange={(viewport) => {
                  trackMapViewport(viewport)
                  onMapViewportChange(viewport)
                }}
              />
              <div className="geo-map-legend" role="group" aria-label="Kaartlegende">
                {analysisMode === 'current' && currentLens === 'Controle' && qualityEvidenceGeoJson && <>
                  <span><i className="qa-evidence-swatch qa-evidence-swatch-match-candidate" />Kandidaat</span>
                  <span><i className="qa-evidence-swatch qa-evidence-swatch-match-reference" />Referentie</span>
                  <span><i className="qa-evidence-swatch qa-evidence-swatch-false-positive" />Onterecht</span>
                  <span><i className="qa-evidence-swatch qa-evidence-swatch-false-negative" />Gemist</span>
                </>}
                {areaLayerVisible && areaFeatureCollection?.features.length ? <span><i className="geo-legend-area" /> Werkgebied</span> : null}
                {mapSelectionBbox && <span><i className="geo-legend-bbox" /> Selectiekader</span>}
                {thematicLegendClasses && visibleImageOverlays.length > 0 ? (
                  <span className="geo-legend-classes" aria-label="Legende">
                    {thematicLegendClasses.map((item) => (
                      <span key={item.code}><i style={{ background: item.color }} />{item.label}</span>
                    ))}
                  </span>
                ) : isValueRampRasterSource(activeThemeDataset) && !thematicLegendCategorical && visibleImageOverlays.length > 0 ? (
                  <span className="geo-legend-thematic">
                    <i className={`geo-legend-ramp geo-legend-ramp-${activeTheme.id}`} />
                    <small>{thematicLegendMin} → {thematicLegendMax}</small>
                  </span>
                ) : visibleImageOverlays.length > 0 ? (
                  <span>
                    <i className="geo-legend-imagery" /> {visibleImageOverlays[0].label}
                    {visibleImageOverlays.length > 1 ? ` · ${visibleImageOverlays.length} gemeenten` : ''}
                  </span>
                ) : null}
                {analysisMode === 'current' && analysisOverlayActive ? (
                  <>
                    <span><i className="geo-legend-layer geo-legend-layer-buildings" /> AI-kandidaten</span>
                  </>
                ) : (
                  currentLayerRelevant && mapLayerVisible && explorerMapFeatureCollection?.features.length
                    ? <span><i className={`geo-legend-layer geo-legend-layer-${activeTheme.id}`} /> {activeTheme.shortLabel}</span>
                    : null
                )}
                {analysisMode === 'current' && explorerSelectionFeatureCollection?.features.length
                  ? <span><i className="geo-legend-selection" /> Geselecteerde objecten</span> : null}
              </div>
              {bboxSelectionMode ? (
                <div className="geo-draw-instruction" role="status">
                  <strong>Rechthoek tekenen</strong>
                  <span>Sleep over het gebied of klik twee hoeken aan. Esc om te stoppen.</span>
                </div>
              ) : null}
              {viewportVectorEnabled && viewportVectorStatus ? (
                <div className={`geo-viewport-status geo-viewport-status-${viewportVectorTone}`} role={viewportVectorTone === 'error' ? 'alert' : 'status'}>
                  {viewportVectorStatus}
                </div>
              ) : null}
            </div>
          </div>

          {secondaryResultsContainer ? null : (
            <button
              ref={mapButtonRef}
              className={resultsPanelOpen ? 'geo-results-toggle geo-results-toggle-open' : 'geo-results-toggle'}
              type="button"
              aria-controls="geo-explorer-results"
              aria-expanded={resultsPanelOpen}
              aria-label={resultsPanelOpen ? 'Sluit inzichten' : 'Open inzichten'}
              onClick={() => {
                if (resultsPanelOpen) setResultsPanelOpen(false)
                else focusLens('Inzichten')
              }}
            >
              {resultsPanelOpen ? <ChevronRight aria-hidden="true" /> : <ChevronLeft aria-hidden="true" />}
              <span>{resultsPanelOpen ? 'Sluit inzichten' : 'Inzichten'}</span>
            </button>
          )}

          <SecondaryDisplayTarget container={secondaryResultsContainer}>
            <aside
              id={secondaryResultsContainer ? 'geo-secondary-results' : 'geo-explorer-results'}
              className={secondaryResultsContainer ? 'geo-results-panel geo-results-panel-open geo-results-panel-secondary' : resultsPanelOpen ? 'geo-results-panel geo-results-panel-open' : 'geo-results-panel'}
              aria-label="Gebiedsanalyse"
              aria-live="polite"
              aria-hidden={secondaryResultsContainer ? false : !resultsPanelOpen}
            >
            <div className="geo-panel-heading">
              <div>
                <h3 ref={resultsHeadingRef} tabIndex={-1}>{currentLens}</h3>
                {!secondaryResultsContainer && <button className="panel-mode" type="button" aria-pressed={wideResults}
                  onClick={() => setWideResults(!wideResults)}>{wideResults ? 'Smaller' : 'Breder'}</button>}
              </div>
              {secondaryResultsContainer ? null : (
                <ResultsPanelDismiss onClose={() => {
                  setResultsPanelOpen(false)
                  mapButtonRef.current?.focus()
                }} />
              )}
            </div>

            {mapSelectionBbox && analysisMode === 'current' && activeSelectionResult && (
              <div className="result-navigation" role="group" aria-label="Onderdelen van de analyse">
                <button type="button" aria-pressed={currentLens === 'Inzichten'} onClick={() => focusLens('Inzichten')}>Overzicht</button>
                {!!explorerSelectionFeatureCollection?.features.length && (
                  <button type="button" onClick={() => {
                    focusLens('Inzichten')
                    requestAnimationFrame(() => {
                      if (!objectsRef.current) return
                      objectsRef.current.open = true
                      objectsRef.current.querySelector('summary')?.focus()
                      objectsRef.current.scrollIntoView({ block: 'nearest' })
                    })
                  }}>Objecten</button>
                )}
                <button type="button" aria-pressed={currentLens === 'Dekking'} onClick={() => focusLens('Dekking')}>Bronnen</button>
                <button type="button" aria-pressed={currentLens === 'Controle'} onClick={() => focusLens('Controle')}>Kwaliteit</button>
              </div>
            )}
            {currentLens !== 'Inzichten' && (
              <button type="button" className="atlas-back" onClick={() => focusLens('Inzichten')}>Terug naar inzichten</button>
            )}
            {currentLens === 'Dekking' ? (
              <CoverageLens coverage={currentCoverage?.project_id === selectedProjectId ? currentCoverage : null}
                loading={coverageLoading} error={coverageError}
                themes={analysisMode === 'evolution' || !selectedThemes.length ? [activeTheme] : selectedThemes}
                hasSelection={Boolean(mapSelectionBbox)} />
            ) : currentLens === 'Controle' ? <ReviewLens workspace={props} /> : <>
                {selectedFeatureIsWorkArea ? null : selectedObject}

            {themeResultsLoading && (
              <div className="geo-data-notice" role="status">
                {retryAt ? <>De demo hervat automatisch om {new Date(retryAt).toLocaleTimeString('nl-BE')}. </> :
                  managementLocked ? 'De demo verwerkt bronnen in stappen. Dit kan enkele minuten duren. ' : null}
                <button type="button" className="secondary-action" onClick={clearThemeInsights}>Uitlezen stoppen</button>
              </div>
            )}
            {!mapSelectionBbox && selectedMapFeature && analysisMode === 'current' ? null : !mapSelectionBbox ? (
              <div className="geo-results-empty">
                <strong>Nog geen gebied geselecteerd</strong>
                <p>Teken een rechthoek, kies thema’s en start daarna de analyse.</p>
              </div>
            ) : (mapSelectionLoading || themeResultsLoading || temporalComparisonLoading) && (themeResults.length === 0 && themeEmptyResults.length === 0 && themeFailures.length === 0) ? (
              <div className="geo-results-loading" role="status">
                <span />
                <strong>De gekozen bronnen worden begrensd geladen en geanalyseerd…</strong>
              </div>
            ) : resultsError && analyzedThemeCount === 0 && (!allThemesSelected || mapAnalysisDurationMs === null) ? (
              <div className="geo-results-error" role="alert">
                <strong>De analyse kon niet worden voltooid</strong>
                <p>{resultsError}</p>
                <button
                  className="secondary-action"
                  type="button"
                  disabled={analysisMode === 'evolution' ? !temporalSelectionValid : selectedThemes.length === 0}
                  onClick={() => {
                    if (analysisMode === 'evolution') {
                      runTemporalComparison()
                    } else if (mapSelectionBbox) {
                      void analyzeSelection(mapSelectionBbox, areaIdForSelection(mapSelectionBbox))
                    }
                  }}
                >
                  Opnieuw proberen
                </button>
              </div>
            ) : analysisMode === 'current' && themeInsights.length === 0 && !themeResultsLoading && !mapSelectionResult && mapAnalysisDurationMs === null ? (
              <div className="geo-results-empty">
                <strong>Nog niet geanalyseerd</strong>
                <p>Kies één of meer thema’s en gebruik “Analyseer selectie”.</p>
              </div>
            ) : (
              <>
                {analysisMode === 'evolution' ? (
                  temporalComparison ? (
                    <>
                      <TemporalSnapshotEvidence comparison={temporalComparison} />
                      <div className="geo-primary-metrics geo-temporal-metrics">
                        <div>
                          <span>{formatObservationDate(temporalComparison.earlier.observed_at)}</span>
                          <strong>{formatTemporalMetric(temporalComparison.metric.earlier_value, temporalComparison.metric.unit)}</strong>
                        </div>
                        <div>
                          <span>{formatObservationDate(temporalComparison.later.observed_at)}</span>
                          <strong>{formatTemporalMetric(temporalComparison.metric.later_value, temporalComparison.metric.unit)}</strong>
                        </div>
                        <div className={temporalComparison.metric.absolute_change >= 0 ? 'positive' : 'negative'}>
                          <span>Verschil</span>
                          <strong>
                            {temporalComparison.metric.absolute_change >= 0 ? '+' : ''}
                            {formatTemporalMetric(temporalComparison.metric.absolute_change, temporalComparison.metric.unit)}
                          </strong>
                          <small>
                            {temporalComparison.metric.percent_change == null
                              ? 'geen percentage bij nulwaarde'
                              : `${temporalComparison.metric.percent_change >= 0 ? '+' : ''}${temporalComparison.metric.percent_change.toLocaleString('nl-BE', { maximumFractionDigits: 1 })}%`}
                          </small>
                        </div>
                      </div>
                      <div className="geo-temporal-summary">
                        <div>
                          <span>Gebied</span>
                          <strong>{formatArea(selectedAreaSquareMetres)}</strong>
                        </div>
                        <div>
                          <span>Meting</span>
                          <strong>{temporalComparison.metric.label}</strong>
                        </div>
                        <div>
                          <span>Methode</span>
                          <strong>{temporalComparison.metric.is_estimate ? 'Ruimtelijke schatting' : 'Exact'}</strong>
                        </div>
                      </div>
                      <TemporalTrendChart
                        timeline={temporalComparison.timeline ?? []}
                        metricKey={temporalComparison.metric.metric_key}
                      />
                      {(temporalComparison.metrics ?? []).filter((metric) => metric.metric_key !== temporalComparison.metric.metric_key).length > 0 ? (
                        <div className="geo-supporting-metrics" aria-label="Aanvullende historische metingen">
                          {(temporalComparison.metrics ?? [])
                            .filter((metric) => metric.metric_key !== temporalComparison.metric.metric_key)
                            .map((metric) => (
                              <div key={metric.metric_key}>
                                <span>{metric.label}</span>
                                <strong>
                                  {metric.absolute_change >= 0 ? '+' : ''}
                                  {formatTemporalMetric(metric.absolute_change, metric.unit)}
                                </strong>
                              </div>
                            ))}
                        </div>
                      ) : null}
                      {temporalComparison.warnings.map((warning) => (
                        <p className="geo-data-notice" key={warning}>{warning}</p>
                      ))}
                    </>
                  ) : (
                    <div className="geo-results-empty">
                      <strong>Klaar om te vergelijken</strong>
                      <p>Kies twee meetmomenten en gebruik “Vergelijk periode”. Gebruik die knop opnieuw na het tekenen van een nieuwe rechthoek.</p>
                    </div>
                  )
                ) : (
                  <>
                    {themeResultsLoading && <p className="geo-data-notice" role="status">Bronnen worden verwerkt. {analyzedThemeCount} van {selectedThemes.length} thema’s heeft al een meting.</p>}
                    {resultsError ? <p className="geo-data-notice" role="alert">{resultsError}</p> : null}
                    {rectangleCoverageFailed && <p className="geo-data-notice" role="alert">
                      De brongebieden voor deze rechthoek konden niet worden bepaald. Start de analyse opnieuw om de dekking te controleren.
                    </p>}
                    {officialMapProductsError && <p className="geo-data-notice" role="alert">{officialMapProductsError}</p>}
                    {(activeResultDataset?.source_name === 'fixture' || activeResultDataset?.source === 'fixture' ||
                      themeResults.some(({ dataset }) => (dataset.source_name ?? dataset.source) === 'fixture')) && (
                      <div className="sample-warning" role="note"><strong>Testgegevens</strong> De voorbeeldobjecten geven de werkelijke situatie niet weer.</div>
                    )}
                    {activeResultDataset && activeSelectionResult && !allThemesSelected && <small className="geo-result-source">Bron · {getDatasetSourceDisplayName(activeResultDataset)}</small>}
                    <div className="geo-primary-metrics">
                      {allThemesSelected ? <div className="geo-lead-metric geo-zone-names">
                        <span>Brongebieden</span>
                        <strong>{currentCoverage ? currentCoverage.intersected_zones.map(coverageZoneLabel).join(', ') || 'Buiten de dekking' : 'Onbekend'}</strong>
                      </div> : <div className="geo-lead-metric">
                        <span>{activeScopedResultZone ? activeMetricLabel + ' · ' + coverageZoneLabel(activeScopedResultZone) : activeMetricLabel}</span>
                        <strong>{activeSelectionResult ? resultMetricLabel(activeSelectionResult) : 'Geen resultaat'}</strong>
                        {activeSelectionResult?.summary?.is_estimate && <small>Schatting</small>}
                        {activeSelectionResult?.summary?.metric_unit === 'ha' && <small>
                          ≈ {(activeSelectionResult.summary.metric_value * 10000).toLocaleString('nl-BE', { maximumFractionDigits: 0 })} m²
                        </small>}
                        {coverageShare === null ? null : (
                          <span
                            className="geo-coverage-share"
                            style={{ '--theme-fill': activeThemeMapStyle.fill, '--share': `${coverageShare}%` } as CSSProperties}
                            aria-hidden="true"
                          />
                        )}
                      </div>}
                      {!allThemesSelected && !activeScopedLayers && activeSecondaryMetric && activeResultDataset?.source_name !== 'brussels_water_atlas_profiles' ? <div>
                        <span>{activeSecondaryLabel}</span>
                        <strong>{activeSecondaryMetric}</strong>
                      </div> : null}
                      <div>
                        <span>Oppervlakte selectie</span>
                        <strong>{formatArea(selectedAreaSquareMetres)}</strong>
                      </div>
                    </div>

                    {!allThemesSelected && activeSupportingMetrics.length > 0 ? (
                      <div className="geo-supporting-metrics" aria-label="Aanvullende gebiedsmetingen">
                        {activeSupportingMetrics.map((metric) => (
                          <div key={metric.metric_key}>
                            <span>{metric.metric_label}</span>
                            <strong>{selectionMetricLabel(metric)}</strong>
                          </div>
                        ))}
                      </div>
                    ) : null}

                    {themeResults.length > 1 && !!selectedAreaSquareMetres && (
                      <AreaComparison rows={themeResults.flatMap(({ theme, result, dataset }) => {
                        const summary = result.summary
                        if (!summary || summary.metric_unit !== 'ha' || summary.metric_value < 0) return []
                        return [{ id: dataset.id, label: [theme.label, getDatasetSourceDisplayName(dataset)].join(' · '), area: summary.metric_value, color: DATA_THEME_MAP_STYLES[theme.id].fill }]
                      })} squareMetres={selectedAreaSquareMetres} />
                    )}
                    <div className="geo-theme-results">
                      <div className="geo-results-title-row">
                        <h4>{allThemesSelected ? 'Alle thema’s' : 'Gekozen thema’s'}</h4>
                        <span>{analyzedThemeCount} van {selectedThemes.length} met uitkomst</span>
                      </div>
                      <AnalysisResultGroups bulk={allThemesSelected} key={JSON.stringify([mapSelectionBbox, allThemesSelected])}
                        rows={selectedThemes.flatMap<AnalysisRow>((theme) => {
                        const scopedLayers = allThemesSelected || themeResults.some(entry => entry.theme.id === theme.id)
                          || themeFailures.some(entry => entry.themeId === theme.id) || themeEmptyResults.some(entry => entry.themeId === theme.id)
                          ? undefined : scopedLayersByTheme[theme.id]
                        const failures = themeFailures.filter((failure) => failure.themeId === theme.id)
                        const emptyResults = themeEmptyResults.filter((item) => item.themeId === theme.id)
                        const limitations = currentCoverage?.items.filter((item) => (
                          item.theme === COVERAGE_THEME_BY_MAP_THEME[theme.id] && item.status !== 'operational'
                        ))
                        if (scopedLayers) {
                          return displayedScopedZones.map((zone) => {
                            const layer = scopedLayers.find((item) => scopedVectorZone(item) === zone)
                            const measurement = themeResults.find((item) => item.dataset.id === layer?.id)
                            return resultRow(measurement ? 'measured' : 'gap', (
                              <div className="geo-theme-result-row" key={theme.id + ':' + zone}>
                                <span className="geo-theme-symbol" style={{ background: DATA_THEME_MAP_STYLES[theme.id].fill }} aria-hidden="true" />
                                <span>
                                  <strong>{theme.label} · {coverageZoneLabel(zone)}</strong>
                                  <small>{layer ? getDatasetSourceDisplayName(layer) : 'Gepubliceerde kaartlaag ontbreekt'}</small>
                                  {failures.filter((failure) => failure.dataset === layer?.name).map((failure) => (
                                    <small key={failure.dataset}>{failure.reason}</small>
                                  ))}
                                </span>
                                <span className="geo-theme-result-value">
                                  <b>{measurement ? resultMetricLabel(measurement.result) : 'Geen meting'}</b>
                                  {measurement?.result.summary ? <small>{measurement.result.summary.metric_label}</small> : null}
                                </span>
                                {measurement && <ThemeMeasurementDetails dataset={measurement.dataset} result={measurement.result} />}
                              </div>
                            ))
                          })
                        }
                        const dataset = themeDatasetMap[theme.id]
                        const items = themeResults.filter((result) => result.theme.id === theme.id)
                        const rows = items.length > 0 || failures.length > 0 || emptyResults.length > 0 ? items : [null]
                        const themeSupportsCurrentSelection = selectionRelevantThemes.some((candidate) => candidate.id === theme.id)
                        const measuredRows = rows.map((item, index) => {
                          const resultDataset = item?.dataset ?? (!allThemesSelected && themeSupportsCurrentSelection ? dataset : undefined)
                          const nativeZones = item?.dataset.source_metadata?.['coverage_zones']
                          const zone = item && (scopedVectorZone(item.dataset)
                            ?? (Array.isArray(nativeZones) && nativeZones.length === 1 ? String(nativeZones[0]) : null))
                          const unavailableAtScale = !themeSupportsCurrentSelection
                          const marineAdministration = marineOnly && theme.id === 'administrative'
                          const outsideTheme = marineAdministration || limitations?.length && limitations.length === currentCoverage?.intersected_zones.length && limitations.every(limit => limit.status === 'unsupported')
                          return resultRow(item ? 'measured' : outsideTheme ? 'unsupported' : themeResultsLoading ? 'pending' : 'gap', (
                            <div className="geo-theme-result-row" key={`${theme.id}:${resultDataset?.id ?? index}`}>
                              <span className="geo-theme-symbol" style={{ background: DATA_THEME_MAP_STYLES[theme.id].fill }} aria-hidden="true" />
                              <span>
                                <strong>{zone ? theme.label + ' · ' + coverageZoneLabel(zone) : theme.label}</strong>
                                <small>
                                  {marineAdministration && !item ? 'Geen gemeenten op zee. Raadpleeg Mariene rapportagezones voor de zonegrenzen.'
                                    : outsideTheme && !item ? 'Geen ondersteunde bron in deze zones' : themeResultsLoading && !item
                                    ? 'De bronnen worden gecontroleerd'
                                    : resultDataset
                                    ? getDatasetSourceDisplayName(resultDataset)
                                    : unavailableAtScale
                                      ? missingRasterSources[theme.id] ?? 'Geen geschikte bron voor dit gebied of deze schaal'
                                      : missingRasterSources[theme.id] ?? 'Geen bronmeting voor deze selectie'}
                                </small>
                                {!item && !themeResultsLoading && limitations?.map((item) => (
                                  <small key={item.zone}>{coverageZoneLabel(item.zone)} · {coverageStatusLabel(item)}</small>
                                ))}
                              </span>
                              <span className="geo-theme-result-value">
                                <b>{item ? resultMetricLabel(item.result) : outsideTheme ? 'Niet ondersteund' : themeResultsLoading ? 'Nog geen meting' : 'Geen meting'}</b>
                                {item?.result.summary ? <small>{item.result.summary.metric_label}</small> : null}
                              </span>
                              {item && <ThemeMeasurementDetails dataset={item.dataset} result={item.result} />}
                            </div>
                          ))
                        })
                        const gaps = limitations?.filter(limit => {
                          if (!items.length && !emptyResults.length) return false
                          // A marine window is acquired once for the full selection, including overlapping legal zones.
                          if (limit.status === 'partial' && !limit.materialized_dataset_ids.length
                            && limit.source_names.includes('emodnet_bathymetry')
                            && items.some(({ dataset }) => dataset.source_name === 'emodnet_bathymetry')) return false
                          // Coverage is resolved before the analysis; a layer fetched for this
                          // selection since then covers what the registry still calls partial.
                          if (limit.status === 'partial' && mapSelectionBbox && items.some(({ dataset }) =>
                            datasetCoverageZones(dataset).includes(limit.zone)
                              && datasetExtentCoversSelection(dataset, mapSelectionBbox))) return false
                          if (limit.status !== 'partial' || limit.materialized_dataset_ids.length) return true
                          if (currentCoverage?.intersected_zones.length === 1) return false
                          return !items.some(({ dataset }) => {
                            const zones = dataset.source_metadata?.['coverage_zones']
                            return scopedVectorZone(dataset) === limit.zone || (Array.isArray(zones) && zones.length === 1 && zones[0] === limit.zone)
                          })
                        })
                        const additionalGaps = !themeResultsLoading && (items.length || emptyResults.length || failures.length) && gaps?.length
                          ? [resultRow('gap', <div className="geo-theme-result-row" key={theme.id + ':coverage'}>
                            <span className="geo-theme-symbol" style={{ background: DATA_THEME_MAP_STYLES[theme.id].fill }} aria-hidden="true" />
                            <span><strong>{theme.label}</strong>{gaps.map((item) => (
                              <small key={item.zone}>{coverageZoneLabel(item.zone)} · {coverageStatusLabel(item)}</small>
                            ))}</span>
                            <span className="geo-theme-result-value">Brondekking</span>
                          </div>)] : []
                        const emptyRows = emptyResults.map(({ proofs }) => resultRow('empty', (
                          <div className="geo-theme-result-row" key={proofs[0].jobId}>
                            <span className="geo-theme-symbol" style={{ background: DATA_THEME_MAP_STYLES[theme.id].fill }} aria-hidden="true" />
                            <span><strong>{theme.label}</strong><small>{proofs[0].name} · {proofs[0].version}</small></span>
                            <span className="geo-theme-result-value"><b>0 objecten</b></span>
                            <details className="geo-measurement-details">
                              <summary>Bronbewijs</summary>
                              {proofs.map((proof) => <dl className="geo-measurement-content" key={proof.jobId}>
                                <dt>Officiële bron</dt><dd>{proof.source}</dd>
                                <dt>Opgevraagd</dt><dd>{new Date(proof.acquiredAt).toLocaleString('nl-BE')}</dd>
                                <dt>Bronantwoord (SHA-256)</dt><dd>{proof.digest}</dd>
                                <dt>Bewijsopdracht</dt><dd>{proof.jobId}</dd>
                              </dl>)}
                            </details>
                          </div>
                        )))
                        return [...measuredRows, ...emptyRows, ...additionalGaps, ...failures.map((failure, index) => resultRow(isSourceFailure(failure) ? 'failed' : 'gap', (
                          <div className="geo-theme-result-row" key={`${theme.id}:failure:${index}`}>
                            <span className="geo-theme-symbol" style={{ background: DATA_THEME_MAP_STYLES[theme.id].fill }} aria-hidden="true" />
                            <span><strong>{theme.label}</strong><small>{failure.dataset} · {failure.reason}</small></span>
                            <span className="geo-theme-result-value"><b>{failure.noProfiles ? 'Geen profiel' : failure.tooSmall ? 'Te klein' : failure.noData ? 'Geen brondata' : 'Bronfout'}</b></span>
                          </div>
                        )))]
                      })} />
                      {selectionScaleNotice ? (
                        <p className="geo-data-notice">{selectionScaleNotice}</p>
                      ) : null}
                    </div>
                    {allThemesSelected && (
                      <div className="geo-theme-results" aria-label="Regionale luchtbeelden">
                        <h4>Regionale luchtbeelden</h4>
                        {regionalOrthophotos.length === 0 && <p className="geo-data-notice">{themeResultsLoading ? 'Regionale luchtbeelden worden gecontroleerd…' : 'Geen actuele luchtbeeldbron gevonden voor deze selectie.'}</p>}
                        {regionalOrthophotos.map(({ product, imageUrl, note }) => (
                          <div className="geo-regional-orthophoto" key={product.key}>
                            <strong>{product.display_name} · {coverageZoneLabel(product.coverage_zone)}</strong>
                            <small>{product.observation_label} · {product.native_resolution_m.toLocaleString('nl-BE')} m · {product.attribution}</small>
                            {note && <small>{note}</small>}
                            <div>
                              {imageUrl && <a href={imageUrl} target="_blank" rel="noreferrer">Open luchtbeeld</a>}
                              <a href={product.catalog_url} target="_blank" rel="noreferrer">Broncatalogus</a>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </>
                )}

                {analysisMode === 'current' && activeSelectionResult?.truncated ? (
                  <p className="geo-data-notice">{activeScopedResultZone ? 'De telling voor ' + coverageZoneLabel(activeScopedResultZone) + ' is volledig' : 'De telling is volledig'}; op de kaart en in de tabel worden maximaal {activeSelectionResult.limit.toLocaleString('nl-BE')} objecten getoond.</p>
                ) : null}
                {analysisMode === 'current' && activeSelectionResult?.summary?.selection_edge_warning ? (
                  <p className="geo-data-notice">{activeSelectionResult.summary.selection_edge_warning}</p>
                ) : null}
                {analysisMode === 'current' && activeSelectionResult?.summary?.warning && activeSelectionResult.summary.warning !== activeSelectionResult.summary.selection_edge_warning ? (
                  <p className="geo-data-notice">{activeSelectionResult.summary.warning}</p>
                ) : null}
                {analysisMode === 'current' && !!explorerSelectionFeatureCollection?.features.length && (
                  <details ref={objectsRef} className="geo-result-details">
                    <summary>Objecten op de kaart ({explorerSelectionFeatureCollection.features.length})</summary>
                    <div className="result-objects">
                      {explorerSelectionFeatureCollection.features.map((feature, index) => (
                        <button className="secondary-action" key={index} type="button" onClick={() => {
                          const bounds = getFeatureBBox(feature)
                          onSelectMapFeature(feature)
                          if (bounds) setObjectFocus({ feature, bounds })
                        }}>Zoom naar object {index + 1}</button>
                      ))}
                    </div>
                  </details>
                )}
                {analysisMode === 'current' && selectedResultProperties.length > 0 && activeResultDataset?.source_name !== 'brussels_water_atlas_profiles' ? (
                  <details className="geo-result-details">
                    <summary>Kenmerken van de gevonden objecten</summary>
                    <dl>
                      {selectedResultProperties.map(({ key, values }) => (
                        <div key={key}>
                          <dt>{readablePropertyName(key)}</dt>
                          <dd>{values.join(', ')}</dd>
                        </div>
                      ))}
                    </dl>
                  </details>
                ) : null}

                {analysisMode === 'current' ? (
                  <div className="geo-result-actions">
                    <button className="secondary-action" disabled={!activeSelectionResult} type="button" onClick={downloadActiveThemeResult}>
                      {activeResultDataset?.dataset_type === 'raster' ? 'Download analyse' : 'Download GeoJSON'}
                      {activeScopedResultZone ? ' · ' + coverageZoneLabel(activeScopedResultZone) : ''}
                    </button>
                    <button className="secondary-action" disabled={!activeSelectionResult} type="button" onClick={copyActiveThemeResult}>Kopieer gegevens</button>
                  </div>
                ) : null}

                {analysisMode === 'evolution' && temporalComparison ? (
                  <div className="geo-result-actions">
                    <button className="secondary-action" type="button" onClick={downloadTemporalComparison}>Download vergelijking</button>
                    <button className="secondary-action" type="button" onClick={copyTemporalComparison}>Kopieer vergelijking</button>
                  </div>
                ) : null}

                {(analysisMode === 'evolution' ? temporalComparison : activeSelectionResult) ? (
                  readOnly ? (
                    <div className="geo-result-next-actions geo-result-next-actions-readonly" aria-label="Gastresultaat">
                      <span>
                        <strong>Analyse klaar</strong>
                        <small>Dit resultaat blijft tijdelijk in de browser. Meld u aan als operator om analyses te bewaren of verder te verwerken.</small>
                      </span>
                    </div>
                  ) : (
                    <div className="geo-result-next-actions" aria-label="Volgende stap">
                      <span>
                        <strong>Analyse klaar</strong>
                        <small>Stel een vraag over dit gebied of open je bewaarde resultaten.</small>
                      </span>
                      <button className="primary-action" type="button" onClick={onOpenAssistant}>Stel AI-vraag</button>
                      <button
                        className="secondary-action"
                        type="button"
                        disabled={selectionExporting}
                        onClick={() => void persistActiveResultAndOpenDownloads()}
                      >
                        {selectionExporting ? 'Resultaat bewaren…' : 'Bewaar in downloads'}
                        {!selectionExporting && activeScopedResultZone ? ' · ' + coverageZoneLabel(activeScopedResultZone) : ''}
                      </button>
                    </div>
                  )
                ) : null}
              </>
            )}
            {selectedFeatureIsWorkArea ? selectedObject : null}
            {!allThemesSelected && imageAnalysis}
            {mapAnalysisDurationMs !== null ? (
              <p
                className={exceedsPerformanceBudget(mapAnalysisDurationMs, MAP_ANALYSIS_BUDGET_MS)
                  ? 'geo-performance-status geo-performance-status-warning'
                  : 'geo-performance-status'}
                role={exceedsPerformanceBudget(mapAnalysisDurationMs, MAP_ANALYSIS_BUDGET_MS) ? 'alert' : 'status'}
              >
                Selectie geanalyseerd in {formatPerformanceDuration(mapAnalysisDurationMs)}.
                {exceedsPerformanceBudget(mapAnalysisDurationMs, MAP_ANALYSIS_BUDGET_MS)
                  ? ' Dit overschrijdt het releasebudget van 15 seconden.'
                  : ''}
              </p>
            ) : null}
            {allThemesSelected && imageAnalysis && <details className="geo-optional-analysis">
              <summary>Extra beeldanalyse</summary>
              {imageAnalysis}
            </details>}
            </>}
            </aside>
          </SecondaryDisplayTarget>
        </div>

        <LiveAnalysisJourney
          selectionMode={bboxSelectionMode}
          hasSelection={Boolean(mapSelectionBbox)}
          {...journeySources}
          processing={liveJourneyProcessing}
          validating={liveJourneyValidating}
          hasResult={liveJourneyHasResult || (analysisMode === 'current' && themeEmptyResults.length > 0)}
          verified={liveJourneyVerified}
          error={mapSelectionQaError ?? (partialSourceFailure && liveJourneyError === themeResultsError ? null : liveJourneyError)}
          selectionLabel={mapSelectionBbox ? 'Begrensde kaartselectie' : selectedMapArea?.name ?? 'Nog geen gebied geselecteerd'}
          statusMessage={partialSourceFailure
            ? `${analyzedThemeCount} van ${selectedThemes.length} thema’s uitgelezen`
            : liveJourneyStatus}
          resultLabel={liveJourneyResultLabel}
        />
        <footer className="geo-explorer-footer">
          <span><strong>Werkgebied:</strong> {selectedMapArea?.name ?? 'Geen werkgebied geselecteerd'}</span>
          <span>
            <strong>Bron:</strong>{' '}
            {analysisOverlayActive
              ? `${mapLayerLabel} · ${mapLayerSourceLabel}`
              : analysisMode === 'evolution'
              ? activeTemporalSeriesGroup?.label ?? 'geen vergelijkbare tijdreeks'
              : regionalBathymetryThemeActive
                ? `VHA-dwarsprofielen Vlaanderen · ${activeThemePartitions.length} gemeentepartities`
              : activeThemeDataset
                ? getDatasetDisplayName(activeThemeDataset)
                : activeOnDemandMapProduct?.displayName
                  ?? 'niet beschikbaar'}
          </span>
          {usesDefaultOsmBasemap ? <span><strong>Ondergrond:</strong> OpenStreetMap</span> : null}
        </footer>
      </section>
    )
}

export function ProductZoneCoverageStatus({ sourceZoneCoverage, outsideSupportedScope }: { sourceZoneCoverage: ReturnType<typeof productZoneCoverage> | null; outsideSupportedScope?: boolean }) {
  return sourceZoneCoverage ? (
    <small role="status">
      {sourceZoneCoverage.status === 'full' ? 'Alle bevestigde bronzones ondersteund'
        : sourceZoneCoverage.status === 'partial' ? 'Gedeeltelijke bronzonedekking'
          : sourceZoneCoverage.status === 'outside' ? 'Geen overlap met bronzones'
            : 'Bronzonedekking niet bevestigd'}
      {sourceZoneCoverage.missing.length ? ` · Niet ondersteund: ${sourceZoneCoverage.missing.map(coverageZoneLabel).join(', ')}` : ''}
      {sourceZoneCoverage.status === 'partial' && outsideSupportedScope
        ? ' · De selectie loopt buiten het ondersteunde gebied.' : ''}
    </small>
  ) : null
}

function themeGroup({ id }: DataTheme): string {
  if (['buildings', 'parcels', 'land_cover', 'space_occupation', 'open_space'].includes(id)) return 'Ruimte en bebouwing'
  if (['forest', 'nature_value', 'agriculture'].includes(id)) return 'Natuur en landbouw'
  if (['water', 'bathymetry', 'flood_hazard', 'maritime_planning', 'marine_environment'].includes(id)) return 'Water en Noordzee'
  if (['soil', 'elevation'].includes(id)) return 'Bodem en reliëf'
  if (['accessibility', 'services', 'roads'].includes(id)) return 'Mobiliteit en diensten'
  return 'Gebieden en bevolking'
}

function AreaComparison({rows, squareMetres}: {
  rows: {id: string, label: string, area: number, color: string}[]
  squareMetres: number
}) {
  if (rows.length < 2) return null
  return <figure className="area-comparison">
    <figcaption>Oppervlakte per laag</figcaption>
    {rows.map(({id, label, area, color}, index) => (
      <div key={id + index}>
        {label} · {area.toLocaleString('nl-BE', {maximumFractionDigits: 2})} ha
        <meter aria-label={label} min={0} max={Math.max(squareMetres / 10000, ...rows.map(row => row.area))} value={area} style={{ '--bar': color } as CSSProperties} />
      </div>
    ))}
    <small>De lagen kunnen elkaar overlappen.</small>
  </figure>
}
