/**
 * The map-first explorer: one map, the themes beside it, results underneath.
 */

import { BoxSelect, ChevronLeft, ChevronRight, MapPinned, Play, Search, SlidersHorizontal, Trash2 } from 'lucide-react'
import GeoMap from '../GeoMap'
import { isValueRampRasterSource } from '../../hooks/useMapImageOverlays'
import { getDatasetDisplayName, getDatasetSourceDisplayName } from '../../lib/datasetDisplay'
import { TemporalTrendChart } from './TemporalTrendChart'
import { MunicipalitySearch } from './MunicipalitySearch'
import { LiveAnalysisJourney } from './LiveAnalysisJourney'
import { SecondaryDisplayTarget } from '../shell/SecondaryDisplay'
import { MAP_ANALYSIS_BUDGET_MS, exceedsPerformanceBudget, formatPerformanceDuration } from '../../lib/performanceBudget'
import { formatArea, formatPercentage, formatTemporalMetric, readablePropertyName, resultMetricLabel, selectionMetricLabel } from './mapWorkspaceUtils'
import { datasetCoversSelectedArea, datasetProductKey, floodScenarioLabel, formatDatasetObservation, formatObservationDate } from './mapWorkspaceThemes'
import type { MapWorkspaceProps } from './mapWorkspaceProps'

import type { MapWorkspaceViewModel } from './useMapWorkspaceViewModel'
import { ThemeSearchField } from './ThemeSearchField'

interface MapExplorerViewProps {
  props: MapWorkspaceProps
  view: MapWorkspaceViewModel
}

interface ResultsPanelDismissProps {
  onClose: () => void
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

export function MapExplorerView({ props, view }: MapExplorerViewProps): JSX.Element {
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
    selectedDensity,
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
    temporalComparison,
    temporalComparisonError,
    temporalComparisonLoading,
    temporalSelectionValid,
    thematicLegendMax,
    thematicLegendMin,
    themeDatasetMap,
    themeFilter,
    themeInsights,
    themeResults,
    themeResultsError,
    themeResultsLoading,
    themeTemporalSeriesMap,
    usesDefaultOsmBasemap,
    visibleThemes,
    walloniaScopeSelected,
  } = view
  const resultsError = (
    analysisMode === 'evolution'
      ? [temporalComparisonError]
      : [mapSelectionError, themeResultsError]
  )
    .filter((message): message is string => Boolean(message))
    .filter((message, index, messages) => messages.indexOf(message) === index)
    .join(' ')

    return (
      <section
        className="geo-explorer"
        data-testid="map-workspace"
        aria-label={`Gebiedsverkenner ${activeScopeLabel}`}
        aria-busy={workspaceLoading}
      >
        <header className="geo-explorer-header">
          <div>
            <p className="eyebrow">{activeScopeLabel} · geografische verkenner</p>
            <h2>Gebied analyseren</h2>
            <p>Kies een gebied en verwerk alleen de thema’s die u nodig hebt.</p>
          </div>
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
              onClick={() => setExplorerMode('current')}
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
              onClick={() => setExplorerMode('evolution')}
              onKeyDown={(event) => handleAnalysisModeKeyDown(event, 'evolution')}
            >
              Evolutie
            </button>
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
        </header>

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
                <h3>Kies thema’s</h3>
                <p>Alleen uw keuze wordt verwerkt.</p>
              </div>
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
            <ThemeSearchField waarde={themeFilter} onChange={setThemeFilter} />
            <div className="geo-theme-list">
              {visibleThemes.map((theme) => {
                const dataset = themeDatasetMap[theme.id]
                const onDemandProduct = onDemandProductMap.get(theme.id)
                const temporalGroups = themeTemporalSeriesMap[theme.id]
                const temporalGroup = temporalGroups[0]
                const evolutionAvailable = temporalGroups.some((group) => group.items.length >= 2)
                const available = !workspaceLoading && (analysisMode === 'current'
                  ? Boolean(dataset || (sourceAcquisitionEnabled && onDemandProduct))
                  : Boolean(dataset) && evolutionAvailable)
                const active = selectedThemeIds.includes(theme.id)
                return (
                  <button
                    className={active ? 'geo-theme-option geo-theme-option-active' : 'geo-theme-option'}
                    disabled={!available}
                    key={theme.id}
                    type="button"
                    onClick={() => selectDataTheme(theme)}
                    aria-pressed={active}
                  >
                    <span className={`geo-theme-symbol geo-theme-symbol-${theme.id}`} aria-hidden="true" />
                    <span>
                      <strong>{theme.label}</strong>
                      <small>
                        {workspaceLoading
                          ? 'Controleren…'
                          : analysisMode === 'evolution'
                            ? evolutionAvailable ? `${temporalGroup.items.length} meetmomenten` : 'Geen tijdreeks'
                            : dataset
                              ? 'Lokaal beschikbaar'
                              : onDemandProduct
                                ? sourceAcquisitionEnabled ? 'Op aanvraag' : 'Operatorbron vereist'
                                : 'Niet beschikbaar'}
                      </small>
                    </span>
                    <i>{workspaceLoading ? 'Laden' : active ? 'Gekozen' : available ? 'Kies' : '—'}</i>
                  </button>
                )
              })}
            </div>

            <div className="geo-theme-actions" aria-live="polite">
              <span>{selectedThemes.length === 0 ? 'Nog niets gekozen' : `${selectedThemes.length} gekozen`}</span>
              <button
                className="primary-action"
                type="button"
                disabled={!mapSelectionBbox || selectedThemes.length === 0 || themeResultsLoading || mapSelectionLoading}
                onClick={() => mapSelectionBbox && void analyzeSelection(mapSelectionBbox, areaIdForSelection(mapSelectionBbox))}
              >
                <Play aria-hidden="true" />
                Analyseer selectie
              </button>
              <small>{mapSelectionBbox ? 'Start alleen de gekozen analyses.' : 'Teken eerst een gebied.'}</small>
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
            </div>
            {officialMapProductsLoading && selectedProjectId ? (
              <p className="geo-data-notice">Beschikbare officiële regionale kaartbronnen worden gecontroleerd…</p>
            ) : null}
            {officialMapProductsError && selectedProjectId ? (
              <p className="error">{officialMapProductsError}</p>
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
              </>
            ) : null}

          </aside>

          <div className="geo-map-stage">
            <div className="geo-map-toolbar" aria-label="Gebied selecteren">
              <div className="geo-panel-heading geo-map-step">
                <div>
                  <h3>Baken uw onderzoeksvraag af</h3>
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
                  disabled={!selectedAreaBbox || workspaceLoading || mapSelectionLoading || themeResultsLoading}
                  type="button"

                  onClick={() => {
                    if (!selectedAreaBbox) return
                    clearThemeInsights()
                    clearTemporalComparison()
                    setResultsPanelOpen(false)
                    setSelectionBbox(selectedAreaBbox)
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
              <details className="geo-coordinate-selection">
                <summary>Coördinaten invoeren</summary>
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
                      clearThemeInsights()
                      clearTemporalComparison()
                      setResultsPanelOpen(false)
                      setSelectionBbox(currentSelectionBbox)
                    }}
                  >
                    Gebruik coördinaten
                  </button>
                  <small>Lengte- en breedtegraden in EPSG:4326. Er start pas een analyse nadat u thema’s kiest.</small>
                </div>
              </details>
            </div>

            <div className={bboxSelectionMode ? 'geo-map-canvas geo-map-canvas-drawing' : 'geo-map-canvas'}>
              <GeoMap
                data={explorerMapFeatureCollection}
                dataFillColor={activeThemeMapStyle.fill}
                dataLineColor={activeThemeMapStyle.line}
                areaData={areaFeatureCollection}
                selectedFeature={selectedFeature}
                selectionData={explorerSelectionFeatureCollection}
                imageOverlays={activeImageOverlays}
                selectionBbox={mapSelectionBbox}
                bboxSelectionMode={bboxSelectionMode}
                visible={mapLayerVisible}
                opacity={mapLayerOpacity}
                areaVisible={areaLayerVisible}
                areaOpacity={areaLayerOpacity}
                fitDataOnChange={fitMapDataOnChange}
                onFeatureSelect={onSelectMapFeature}
                onMapCoordinateSelect={handleMapCoordinateSelect}
                onMapBboxPreview={handleMapBboxPreview}
                onMapBboxSelect={handleMapBboxSelect}
                onViewportChange={onMapViewportChange}
              />
              <LiveAnalysisJourney
                selectionMode={bboxSelectionMode}
                hasSelection={Boolean(mapSelectionBbox)}
                sourceLoading={workspaceLoading || coverageLoading || officialMapProductsLoading}
                sourceReady={selectedThemes.length > 0 && !workspaceLoading}
                processing={liveJourneyProcessing}
                validating={liveJourneyValidating}
                hasResult={liveJourneyHasResult}
                verified={liveJourneyVerified}
                error={liveJourneyError}
                selectionLabel={mapSelectionBbox ? 'Begrensde kaartselectie' : selectedMapArea?.name ?? 'Nog geen gebied geselecteerd'}
                sourceLabel={selectedThemes.length > 0 ? `${selectedThemes.length} gekozen` : 'Kies thema’s'}
                statusMessage={liveJourneyStatus}
                resultLabel={liveJourneyResultLabel}
              />
              <div className="geo-map-legend" aria-label="Kaartlegende">
                <span><i className="geo-legend-area" /> Werkgebied</span>
                {isValueRampRasterSource(activeThemeDataset) && activeImageOverlays.length > 0 ? (
                  <span className="geo-legend-thematic">
                    <i className={`geo-legend-ramp geo-legend-ramp-${activeTheme.id}`} />
                    <small>{thematicLegendMin} → {thematicLegendMax}</small>
                  </span>
                ) : activeImageOverlays.length > 0 ? (
                  <span>
                    <i className="geo-legend-imagery" /> {activeImageOverlays[0].label}
                    {activeImageOverlays.length > 1 ? ` · ${activeImageOverlays.length} gemeenten` : ''}
                  </span>
                ) : null}
                {analysisOverlayActive ? (
                  <>
                    <span><i className="geo-legend-layer geo-legend-layer-buildings" /> AI-kandidaten</span>
                    <span><i className="geo-legend-selection" /> Selectie</span>
                  </>
                ) : analysisMode === 'evolution' && temporalComparison?.object_changes.available ? (
                  <>
                    <span><i className="geo-legend-added" /> Nieuw</span>
                    <span><i className="geo-legend-removed" /> Verdwenen</span>
                    <span><i className="geo-legend-modified" /> Gewijzigd</span>
                  </>
                ) : (
                  <>
                    <span><i className={`geo-legend-layer geo-legend-layer-${activeTheme.id}`} /> {activeTheme.shortLabel}</span>
                    <span><i className="geo-legend-selection" /> Selectie</span>
                  </>
                )}
              </div>
              {bboxSelectionMode ? (
                <div className="geo-draw-instruction" role="status">
                  <strong>Rechthoek tekenen</strong>
                  <span>Houd de linkermuisknop ingedrukt, sleep over het gewenste gebied en laat los.</span>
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
              className={resultsPanelOpen ? 'geo-results-toggle geo-results-toggle-open' : 'geo-results-toggle'}
              type="button"
              aria-controls="geo-explorer-results"
              aria-expanded={resultsPanelOpen}
              aria-label={resultsPanelOpen ? 'Sluit inzichten' : 'Open inzichten'}
              onClick={() => setResultsPanelOpen((open) => !open)}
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
                <h3>Inzichten</h3>
                <p>Resultaten van de gekozen analyses.</p>
              </div>
              {secondaryResultsContainer ? null : (
                <ResultsPanelDismiss onClose={() => setResultsPanelOpen(false)} />
              )}
            </div>

            {!readOnly && sourceAcquisitionEnabled && analysisMode === 'current' && activeTheme.id === 'buildings' && mapSelectionBbox ? (
              <div className={`geo-image-analysis geo-image-analysis-${orthophotoAnalysisStage}`}>
                <div>
                  <span>Beeldanalyse</span>
                  <strong>{selectedOrthophotoProduct?.supports_detection ? 'Gebouwen herkennen op luchtbeeld' : 'Historisch luchtbeeld bekijken'}</strong>
                  <small>
                    {selectedOrthophotoProduct?.supports_detection
                      ? 'Officieel luchtbeeld, lokaal AI-model en automatische controle met GRB.'
                      : 'Officieel historisch mozaïek. Geen vergelijking met de actuele GRB-toestand.'}
                  </small>
                </div>
                <label className="geo-orthophoto-product">
                  <span>Luchtbeeld</span>
                  <select
                    value={selectedOrthophotoProductKey}
                    onChange={(event) => onSelectOrthophotoProduct(event.target.value)}
                    disabled={orthophotoAnalysisRunning}
                  >
                    {orthophotoProducts.map((product) => (
                      <option key={product.key} value={product.key}>{product.display_name}</option>
                    ))}
                  </select>
                </label>
                <button
                  className="primary-action"
                  disabled={orthophotoAnalysisRunning}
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
                {orthophotoAnalysisQuality ? (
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
            ) : null}

            {!mapSelectionBbox ? (
              <div className="geo-results-empty">
                <strong>Nog geen gebied geselecteerd</strong>
                <p>Teken een rechthoek, kies thema’s en start daarna de analyse.</p>
              </div>
            ) : mapSelectionLoading || themeResultsLoading || temporalComparisonLoading ? (
              <div className="geo-results-loading" role="status">
                <span />
                <strong>De gekozen bronnen worden begrensd geladen en geanalyseerd…</strong>
              </div>
            ) : resultsError ? (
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
            ) : analysisMode === 'current' && themeInsights.length === 0 && !mapSelectionResult ? (
              <div className="geo-results-empty">
                <strong>Nog niet geanalyseerd</strong>
                <p>Kies één of meer thema’s en gebruik “Analyseer selectie”.</p>
              </div>
            ) : (
              <>
                {analysisMode === 'evolution' ? (
                  temporalComparison ? (
                    <>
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
                      {temporalComparison.object_changes.available ? (
                        <div className="geo-change-counts" aria-label="Objectwijzigingen">
                          <span><strong>{temporalComparison.object_changes.added_count ?? 0}</strong> nieuw</span>
                          <span><strong>{temporalComparison.object_changes.removed_count ?? 0}</strong> verdwenen</span>
                          <span><strong>{temporalComparison.object_changes.modified_count ?? 0}</strong> gewijzigd</span>
                        </div>
                      ) : null}
                      {temporalComparison.warnings.map((warning) => (
                        <p className="geo-data-notice" key={warning}>{warning}</p>
                      ))}
                    </>
                  ) : (
                    <div className="geo-results-empty">
                      <strong>Klaar om te vergelijken</strong>
                      <p>Kies twee meetmomenten en gebruik “Vergelijk periode”. Bij een nieuwe rechthoek wordt de vergelijking automatisch herhaald.</p>
                    </div>
                  )
                ) : (
                  <>
                    <div className="geo-primary-metrics">
                      <div>
                        <span>Oppervlakte selectie</span>
                        <strong>{formatArea(selectedAreaSquareMetres)}</strong>
                      </div>
                      <div>
                        <span>{activeMetricLabel}</span>
                        <strong>{activeSelectionResult ? resultMetricLabel(activeSelectionResult) : 'Geen resultaat'}</strong>
                      </div>
                      <div>
                        <span>{activeSecondaryLabel}</span>
                        <strong>{activeSecondaryMetric ?? (selectedDensity === null ? 'n.v.t.' : `${selectedDensity.toLocaleString('nl-BE', { maximumFractionDigits: 1 })} / km2`)}</strong>
                      </div>
                    </div>

                    {activeSupportingMetrics.length > 0 ? (
                      <div className="geo-supporting-metrics" aria-label="Aanvullende gebiedsmetingen">
                        {activeSupportingMetrics.map((metric) => (
                          <div key={metric.metric_key}>
                            <span>{metric.metric_label}</span>
                            <strong>{selectionMetricLabel(metric)}</strong>
                          </div>
                        ))}
                      </div>
                    ) : null}

                    <div className="geo-theme-results">
                      <div className="geo-results-title-row">
                        <h4>Gekozen thema’s</h4>
                        <span>{themeResults.length}/{selectedThemes.length} uitgelezen</span>
                      </div>
                      {selectedThemes.flatMap((theme) => {
                        const dataset = themeDatasetMap[theme.id]
                        const items = themeResults.filter((result) => result.theme.id === theme.id)
                        const rows = items.length > 0 ? items : [null]
                        const themeSupportsCurrentSelection = selectionRelevantThemes.some((candidate) => candidate.id === theme.id)
                        return rows.map((item, index) => {
                          const resultDataset = item?.dataset ?? (themeSupportsCurrentSelection ? dataset : undefined)
                          const unavailableAtScale = !themeSupportsCurrentSelection
                          return (
                            <div className="geo-theme-result-row" key={`${theme.id}:${resultDataset?.id ?? index}`}>
                              <span className={`geo-theme-symbol geo-theme-symbol-${theme.id}`} aria-hidden="true" />
                              <span>
                                <strong>{theme.label}</strong>
                                <small>
                                  {resultDataset
                                    ? getDatasetSourceDisplayName(resultDataset)
                                    : unavailableAtScale
                                      ? 'Niet geschikt voor deze selectieschaal of zone'
                                      : 'Bronanalyse niet voltooid'}
                                </small>
                              </span>
                              <span className="geo-theme-result-value">
                                <b>{item ? resultMetricLabel(item.result) : unavailableAtScale ? 'Kies kleiner gebied' : 'Geen meting'}</b>
                                {item?.result.summary ? <small>{item.result.summary.metric_label}</small> : null}
                              </span>
                            </div>
                          )
                        })
                      })}
                      {selectionScaleNotice ? (
                        <p className="geo-data-notice">{selectionScaleNotice}</p>
                      ) : null}
                    </div>
                  </>
                )}

                {analysisMode === 'current' && activeSelectionResult?.truncated ? (
                  <p className="geo-data-notice">De telling is volledig; op de kaart en in de tabel worden maximaal {activeSelectionResult.limit.toLocaleString('nl-BE')} objecten getoond.</p>
                ) : null}
                {analysisMode === 'current' && activeSelectionResult?.summary?.selection_edge_warning ? (
                  <p className="geo-data-notice">{activeSelectionResult.summary.selection_edge_warning}</p>
                ) : null}
                {analysisMode === 'current' && activeSelectionResult?.summary?.warning ? (
                  <p className="geo-data-notice">{activeSelectionResult.summary.warning}</p>
                ) : null}
                {analysisMode === 'current' && selectedResultProperties.length > 0 ? (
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

                {analysisMode === 'current' && selectedMapFeature ? (
                  <div className="geo-selected-feature">
                    <span>Geselecteerd object</span>
                    <strong>{String(selectedMapFeature.properties?.['name'] ?? selectedMapFeature.properties?.['source_feature_id'] ?? selectedMapFeature.id ?? 'Object')}</strong>
                    <small>Klik elders op de kaart om een ander object uit te lezen.</small>
                  </div>
                ) : null}

                {analysisMode === 'current' ? (
                  <div className="geo-result-actions">
                    <button className="secondary-action" disabled={!activeSelectionResult} type="button" onClick={downloadActiveThemeResult}>
                      {activeResultDataset?.dataset_type === 'raster' ? 'Download analyse' : 'Download GeoJSON'}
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

                {activeSelectionResult || temporalComparison ? (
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
                      </button>
                    </div>
                  )
                ) : null}
              </>
            )}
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
            </aside>
          </SecondaryDisplayTarget>
        </div>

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
