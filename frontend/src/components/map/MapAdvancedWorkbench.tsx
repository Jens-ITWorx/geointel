import { areaLabel } from '../../lib/areaLabel'
import { SelectionCoverageBadge } from './SelectionCoverageBadge'
/**
 * The advanced workbench: layer controls, provenance and the full GIS workflow.
 */

import GeoMap from '../GeoMap'
import { formatPerformanceDuration } from '../../lib/performanceBudget'
import { getDatasetSelectionLabel } from '../../lib/datasetDisplay'
import { formatBboxLabel } from './mapWorkspaceUtils'
import { COVERAGE_THEME_BY_MAP_THEME, coverageStatusLabel, coverageZoneLabel } from './mapWorkspaceThemes'
import type { MapWorkspaceProps } from './mapWorkspaceProps'

import type { MapWorkspaceViewModel } from './useMapWorkspaceViewModel'
import { StatusNotice } from '../status/StatusNotice'

interface MapAdvancedWorkbenchProps {
  props: MapWorkspaceProps
  view: MapWorkspaceViewModel
}

export function MapAdvancedWorkbench({ props, view }: MapAdvancedWorkbenchProps): JSX.Element {
  const {
    readOnly = false,
    derivedDatasetWritesEnabled = true,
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

  return (
    <section id="geo-advanced-workbench" className="map-workspace-shell" data-testid="map-workspace">
      <button className="secondary-action" type="button" onClick={() => setAdvancedMode(false)}>
        Terug naar gebiedsverkenner
      </button>
      <div className="panel-title-row">
        <div>
          <p className="eyebrow">Ruimtelijke controle</p>
          <h2>Kaartwerkruimte</h2>
        </div>
        <span className="count-pill">
          {mapFeatureCollection ? `${mapFeatureCount} objecten` : viewportVectorEnabled ? 'zoom in om te laden' : 'geen laag'}
        </span>
      </div>

      <div className="map-control-surface" aria-label="Bediening van de kaartwerkruimte">
        {usesDefaultOsmBasemap ? (
          <div className="basemap-policy-notice" aria-label="Gebruik van de kaartondergrond">
            <strong>Publieke kaartondergrond</strong>
            <span>De publieke OpenStreetMap-ondergrond is actief. Configureer voor intensief gebruik een eigen kaartstijl.</span>
          </div>
        ) : null}
        <div className="map-toolbar">
          <div className="map-layer-mode" aria-label="Soort kaartinhoud">
            <span>Kaartinhoud</span>
            <div role="group" aria-label="Bron van de kaartinhoud">
              <button
                type="button"
                aria-pressed={mapContentMode === 'dataset'}
                onClick={() => onSetMapContentMode('dataset')}
              >
                Database
              </button>
              <button
                type="button"
                aria-pressed={mapContentMode === 'analysis'}
                disabled={!analysisLayerAvailable}
                onClick={() => onSetMapContentMode('analysis')}
              >
                Analyseresultaat
              </button>
            </div>
          </div>
          <label>
            Databaselaag
            <select
              value={selectedMapDatasetId}
              onChange={(event) => openSelectedDatabaseLayer(event.target.value)}
              disabled={availableMapDatasets.length === 0}
              data-testid="map-database-layer-select"
            >
              <option value="">Kies een bewaarde vectorlaag</option>
              {availableMapDatasets.map((dataset) => (
                <option key={dataset.id} value={dataset.id}>
                  {getDatasetSelectionLabel(dataset, areas.find((area) => area.id === dataset.area_id)?.name)}
                </option>
              ))}
            </select>
          </label>
          <label>
            Werkgebied
            <select
              aria-label="Werkgebied"
              value={selectedMapAreaId}
              onChange={(event) => handleSelectMapArea(event.target.value)}
              disabled={areas.length === 0}
              data-testid="map-area-select"
            >
              <option value="">Geen werkgebied</option>
              {areas.map((area) => (
                <option key={area.id} value={area.id}>
                  {areaLabel(area.name)}
                </option>
              ))}
            </select>
          </label>
          <div className="layer-control-card">
            <label className="checkbox-row">
              <input
                checked={areaLayerVisible}
                disabled={!areaFeatureCollection}
                type="checkbox"
                onChange={(event) => onSetAreaLayerVisible(event.target.checked)}
                data-testid="map-area-visible"
              />
              Werkgebied
            </label>
            <input
              aria-label="Dekking van het werkgebied"
              disabled={!areaFeatureCollection}
              max="0.7"
              min="0.05"
              step="0.05"
              type="range"
              value={areaLayerOpacity}
              onChange={(event) => onSetAreaLayerOpacity(Number(event.target.value))}
              data-testid="map-area-opacity"
            />
          </div>
          <div className="layer-control-card">
            <label className="checkbox-row">
              <input
                checked={mapLayerVisible}
                disabled={!mapFeatureCollection && !viewportVectorEnabled}
                type="checkbox"
                onChange={(event) => onSetMapLayerVisible(event.target.checked)}
                data-testid="map-layer-visible"
              />
              Actieve laag
            </label>
            <input
              aria-label="Dekking van de kaartlaag"
              disabled={!mapFeatureCollection && !viewportVectorEnabled}
              max="1"
              min="0.05"
              step="0.05"
              type="range"
              value={mapLayerOpacity}
              onChange={(event) => onSetMapLayerOpacity(Number(event.target.value))}
              data-testid="map-layer-opacity"
            />
          </div>
          <div className="map-status">
            <strong>{mapLayerLabel}</strong>
            <span>{selectedMapDataset ? `Databaselaag: ${selectedMapDataset.name}` : 'Geen databaselaag gekozen'}</span>
            <span>{areaFeatureCollection ? `${areaFeatureCount} werkgebiedobjecten geladen` : 'Geen werkgebied geladen'}</span>
            <span>
              {mapFeatureCollection
                ? `${mapFeatureCount} objecten geladen`
                : viewportVectorEnabled
                  ? 'Databaselaag gekozen; zichtbare objecten laden volgens de kaartuitsnede'
                  : 'Geen vector- of resultaatlaag geladen'}
            </span>
            {viewportVectorEnabled && viewportVectorStatus ? (
              <span className={`viewport-vector-status viewport-vector-status-${viewportVectorTone}`} role={viewportVectorTone === 'error' ? 'alert' : 'status'}>
                {viewportVectorStatus}
              </span>
            ) : null}
          </div>
        </div>
      </div>

      <div className="map-frame-surface">
        <GeoMap
          data={mapFeatureCollection}
          areaData={areaFeatureCollection}
          selectedFeature={selectedFeature}
          selectionData={mapSelectionResult?.geojson ?? null}
          qaEvidenceData={qualityEvidenceGeoJson}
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
      </div>

      <details className="map-layer-details">
        <summary>
          <span>Details van de kaartlagen</span>
          <strong>
            {mapFeatureCollection ? `${mapFeatureCount} getekende objecten` : viewportVectorEnabled ? 'Kaartuitsnedelaag gekozen' : 'Geen actieve laag'}
          </strong>
        </summary>
        <div className="map-context-summary" aria-label="Status van de kaartlagen">
          <div>
            <span>Werkgebied</span>
            <strong>{selectedMapArea?.name ?? 'Geen gebied geselecteerd'}</strong>
            <small>{areaFeatureCollection ? `${areaFeatureCount} werkgebiedobjecten geladen` : 'Werkgebiedlaag uitgeschakeld'}</small>
          </div>
          <div>
            <span>Actieve kaartlaag</span>
            <strong>{mapLayerLabel}</strong>
            <small>{mapLayerSourceLabel}</small>
          </div>
          <div>
            <span>Status kaartobjecten</span>
            <strong>
              {mapFeatureCollection ? `${mapFeatureCount} getekende objecten` : viewportVectorEnabled ? 'Wachten op detail van de kaartuitsnede' : 'Geen laag getekend'}
            </strong>
            <small>{mapLayerProvenance}</small>
          </div>
          <div>
            <span>Kaartbewijs kwaliteitscontrole</span>
            <strong>{qualityEvidenceGeoJson ? `${qualityEvidenceFeatureCount} bewijsobjecten` : 'Geen bewijslaag'}</strong>
            <small>{qualityEvidenceLoading ? 'Bewaard bewijs laden' : 'Overeenkomsten, onterecht gevonden en gemiste objecten'}</small>
          </div>
        </div>
        <div className="layer-provenance-rail" aria-label="Herkomst van de actieve kaartlaag">
          <div>
            <span>Bron van de kaartlaag</span>
            <strong>{mapLayerSourceLabel}</strong>
          </div>
          <div>
            <span>Herkomst</span>
            <strong>{mapLayerProvenance}</strong>
          </div>
          <div>
            <span>Weergavestatus</span>
            <strong>
              {mapFeatureCollection ? `${mapFeatureCount} getekende objecten` : viewportVectorEnabled ? 'Laden volgens kaartuitsnede actief' : 'Geen actieve vector- of resultaatlaag'}
            </strong>
          </div>
          <div>
            <span>Kaartbewijs</span>
            <strong>{qualityEvidenceGeoJson ? `${qualityEvidenceFeatureCount} getekend` : 'uitgeschakeld'}</strong>
          </div>
        </div>
      </details>

      {qualityEvidenceGeoJson || qualityEvidenceError || qualityEvidenceWarnings.length > 0 ? (
        <div className="qa-evidence-map-status" aria-label="Status van het kaartbewijs">
          <div>
            <span>Kaartbewijs kwaliteitscontrole</span>
            <strong>{qualityEvidenceGeoJson ? `${qualityEvidenceFeatureCount} bewaarde objecten` : 'Niet geladen'}</strong>
            {qualityEvidenceError ? <StatusNotice kind="error" variant="inline" message={qualityEvidenceError} /> : null}
            {qualityEvidenceWarnings.length > 0 ? (
              <p className="muted">
                {qualityEvidenceWarnings.length} {qualityEvidenceWarnings.length === 1 ? 'bewijsverwijzing kon' : 'bewijsverwijzingen konden'} niet worden teruggevonden.
              </p>
            ) : null}
          </div>
          <div className="qa-evidence-legend" aria-label="Legenda van het kaartbewijs">
            <span><i className="qa-evidence-swatch qa-evidence-swatch-match-candidate" /> Overeenkomst resultaat</span>
            <span><i className="qa-evidence-swatch qa-evidence-swatch-match-reference" /> Overeenkomst referentie</span>
            <span><i className="qa-evidence-swatch qa-evidence-swatch-false-positive" /> Onterecht gevonden</span>
            <span><i className="qa-evidence-swatch qa-evidence-swatch-false-negative" /> Gemist</span>
          </div>
          {onClearQualityEvidence ? (
            <button className="secondary-action" type="button" onClick={onClearQualityEvidence}>
              Kaartbewijs wissen
            </button>
          ) : null}
        </div>
      ) : null}

      {!mapFeatureCollection && !viewportVectorEnabled ? (
        <StatusNotice
          kind="empty"
          variant="plain"
          className="empty-state map-empty-state"
          title="Geen actieve vector- of resultaatlaag"
          message="Open een databron, beeldanalyse, segmentatie of veranderingsresultaat om het hier te tekenen."
        >
          {availableMapDatasets.length > 0 ? (
            <>
              <p className="eyebrow">Open een beschikbare vectorlaag</p>
              <div className="map-empty-action-grid">
                {availableMapDatasets.map((dataset) => (
                  <button className="secondary-action" key={dataset.id} type="button" onClick={() => onOpenDatasetInMap(dataset)}>
                    <span>{dataset.name}</span>
                    <strong>Open op kaart</strong>
                  </button>
                ))}
              </div>
            </>
          ) : (
            <p className="muted">Nog geen gebruiksklare vectorlagen beschikbaar. Voeg eerst een vectorbestand toe.</p>
          )}
        </StatusNotice>
      ) : null}

      {mapSelectionBbox ? (
        <section
          className="coverage-resolution-surface"
          aria-label="Datadekking van de kaartselectie"
          aria-busy={coverageLoading}
        >
          <div className="panel-title-row">
            <div>
              <p className="eyebrow">Dekking van deze selectie</p>
              <h3>{activeTheme.label}</h3>
            </div>
            {coverageLoading ? <span className="count-pill">controleren</span> : null}
          </div>
          {coverageError ? <StatusNotice kind="error" variant="inline" message={coverageError} /> : null}
          <SelectionCoverageBadge coverage={coverage} theme={COVERAGE_THEME_BY_MAP_THEME[activeTheme.id]} loading={coverageLoading} />
          {coverageDurationMs !== null ? (
            <p
              className={coverageBudgetExceeded
                ? 'geo-performance-status geo-performance-status-warning'
                : 'geo-performance-status'}
              role={coverageBudgetExceeded ? 'alert' : 'status'}
            >
              Dekkingscontrole voltooid in {formatPerformanceDuration(coverageDurationMs)}.
              {coverageBudgetExceeded ? ' Dit overschrijdt het releasebudget van 4 seconden.' : ''}
            </p>
          ) : null}
          {coverage ? (
            <>
              <div className="coverage-zone-row">
                {coverage.intersected_zones.map((zone) => (
                  <span key={zone}>{coverageZoneLabel(zone)}</span>
                ))}
                {coverage.outside_supported_scope ? <span className="coverage-zone-warning">buiten de bronbegrenzing</span> : null}
              </div>
              <div className="coverage-active-theme-grid">
                {activeCoverageItems.map((item) => (
                  <div className={`coverage-status-item coverage-status-${item.status}`} key={`${item.zone}:${item.theme}`}>
                    <span>{coverageZoneLabel(item.zone)}</span>
                    <strong>{coverageStatusLabel(item)}</strong>
                    <small>{item.source_names.join(', ') || 'Geen broncontract'}</small>
                  </div>
                ))}
                {activeCoverageItems.length === 0 ? (
                  <p className="muted">Deze selectie raakt geen bewaarde Belgische land- of zeezone.</p>
                ) : null}
              </div>
              <div className="coverage-summary-row" aria-label="Samenvatting van alle themas">
                <span>{coverageCounts.operational} beschikbaar</span>
                <span>{coverageCounts.partial} nog niet volledig gedekt</span>
                <span>{coverageCounts.not_configured} niet gekoppeld</span>
                <span>{coverageCounts.unsupported} niet ondersteund</span>
              </div>
              {coverage.warnings.map((warning) => <p className="muted" key={warning}>{warning}</p>)}
            </>
          ) : !coverageLoading && !coverageError ? (
            <p className="muted">De dekkingsmatrix wordt bepaald zodra de selectie volledig is.</p>
          ) : null}
        </section>
      ) : null}

      <div className="map-inspection-surface">
        <div className="gis-test-run-surface" aria-label="Operationele GIS-controle">
          <div className="panel-title-row">
            <div>
              <p className="eyebrow">Operationele GIS-controle</p>
              <h3>Databaselaag doorzoeken</h3>
            </div>
            <span className="count-pill">{mapSelectionResult ? `${mapSelectionResult.feature_count} resultaten` : 'gereed'}</span>
          </div>
          <p className="muted">
            Kies een bewaarde vectorlaag en doorzoek daarna de objecten in PostGIS binnen het werkgebied of de volledige laag.
          </p>
          <div className="gis-test-run-grid">
            <div>
              <span>Databaselaag</span>
              <strong>{selectedMapDataset?.name ?? 'Kies een laag'}</strong>
            </div>
            <div>
              <span>Begrenzing werkgebied</span>
              <strong>{selectedAreaBbox ? 'beschikbaar' : 'ontbreekt'}</strong>
            </div>
            <div>
              <span>Begrenzing kaartlaag</span>
              <strong>{activeLayerBbox ? 'beschikbaar' : 'ontbreekt'}</strong>
            </div>
            <div>
              <span>Resultaat</span>
              <strong>{mapSelectionResult ? `${mapSelectionResult.feature_count} objecten` : 'nog niet uitgevoerd'}</strong>
            </div>
          </div>
          <div className="feature-extract-actions">
            <button
              className="primary-action"
              disabled={!selectedMapDataset || !mapFeatureCollection || (!selectedAreaBbox && !activeLayerBbox) || mapSelectionLoading}
              type="button"
              onClick={runQuickAoiExtract}
            >
              {mapSelectionLoading ? 'Selectie uitvoeren...' : 'Werkgebied of laag doorzoeken'}
            </button>
            <button
              className="secondary-action"
              disabled={!selectedAreaBbox}
              type="button"
              onClick={() => setSelectionBbox(selectedAreaBbox, selectedMapArea?.id)}
            >
              Begrenzing werkgebied gebruiken
            </button>
            <button
              className="secondary-action"
              disabled={!activeLayerBbox}
              type="button"
              onClick={() => setSelectionBbox(activeLayerBbox)}
            >
              Begrenzing kaartlaag gebruiken
            </button>
          </div>
          {mapSelectionError ? <StatusNotice kind="error" variant="inline" message={mapSelectionError} /> : null}
          {derivedDatasetWritesEnabled ? <div className="guided-gis-flow" aria-label="Begeleide operationele GIS-werkstroom">
            <div className="guided-gis-steps">
              <div className={selectedMapDataset ? 'complete' : ''}>
                <span>1</span>
                <strong>Kaartlaag</strong>
                <small>{selectedMapDataset ? selectedMapDataset.name : 'Kies een databaselaag'}</small>
              </div>
              <div className={currentSelectionBbox ? 'complete' : ''}>
                <span>2</span>
                <strong>Begrenzing</strong>
                <small>{currentSelectionBbox ? 'Gebiedsbegrenzing gereed' : 'Gebruik het werkgebied of de laagbegrenzing'}</small>
              </div>
              <div className={mapSelectionResult ? 'complete' : ''}>
                <span>3</span>
                <strong>Selectie</strong>
                <small>{mapSelectionResult ? `${mapSelectionResult.feature_count} bewaarde objecten` : 'Voer de ruimtelijke selectie uit'}</small>
              </div>
              <div className={latestSelectionDatasetName ? 'complete' : ''}>
                <span>4</span>
                <strong>Resultaatlaag</strong>
                <small>{latestSelectionDatasetName ?? 'Bewaar het selectieresultaat'}</small>
              </div>
              <div className={mapSelectionQaResult ? 'complete' : ''}>
                <span>5</span>
                <strong>Kwaliteitscontrole</strong>
                <small>{mapSelectionQaResult ? `F1 ${mapSelectionQaResult.f1_score ?? 'n.v.t.'}` : 'Vergelijk met een referentielaag'}</small>
              </div>
              <div className={latestSelectionExportPath ? 'complete' : ''}>
                <span>6</span>
                <strong>Download</strong>
                <small>{latestSelectionExportPath ? 'GeoJSON-bestand gereed' : 'Bewaar een downloadbestand'}</small>
              </div>
            </div>
            <div className="guided-gis-actions">
              <label className="guided-gis-run-mode">
                Uitvoermodus
                <select
                  value={fullWorkflowMode}
                  onChange={(event) => setFullWorkflowMode(event.target.value === 'reuse' ? 'reuse' : 'new')}
                  disabled={fullWorkflowRunning}
                >
                  <option value="new">Nieuwe resultaatlaag en download maken</option>
                  <option value="reuse" disabled={!latestSelectionDataset}>
                    Laatste resultaatlaag opnieuw controleren
                  </option>
                </select>
              </label>
              <button
                className="primary-action guided-gis-full-run"
                disabled={
                  fullWorkflowRunning ||
                  (fullWorkflowMode === 'new' && (!selectedMapDataset || !mapFeatureCollection || (!currentSelectionBbox && !selectedAreaBbox && !activeLayerBbox))) ||
                  (fullWorkflowMode === 'reuse' && (!latestSelectionDataset || !selectedMapQaReferenceDatasetId))
                }
                type="button"
                onClick={runFullGisWorkflow}
              >
                {fullWorkflowRunning ? 'Volledige werkstroom uitvoeren...' : 'Volledige GIS-werkstroom uitvoeren'}
              </button>
              <div className="guided-gis-batch-status" aria-live="polite">
                <strong>Selecteren, bewaren, controleren en downloaden</strong>
                <span>{fullWorkflowStatus}</span>
              </div>
              <button
                className="secondary-action"
                disabled={!mapSelectionResult || !currentSelectionBbox || selectionDatasetSaving}
                type="button"
                onClick={saveAreaSelectionDataset}
              >
                {selectionDatasetSaving ? 'Resultaatlaag bewaren...' : 'Resultaatlaag bewaren'}
              </button>
              <button
                className="secondary-action"
                disabled={!mapSelectionResult || !currentSelectionBbox || selectionExporting}
                type="button"
                onClick={saveAreaSelectionExport}
              >
                {selectionExporting ? 'Download bewaren...' : 'GeoJSON-download bewaren'}
              </button>
              <label>
                Referentielaag
                <select
                  value={selectedMapQaReferenceDatasetId}
                  onChange={(event) => onSelectMapQaReferenceDataset(event.target.value)}
                  disabled={!latestSelectionDatasetName || mapQaReferenceDatasets.length === 0 || mapSelectionQaRunning}
                >
                  <option value="">Kies een referentielaag</option>
                  {mapQaReferenceDatasets.map((dataset) => (
                    <option key={dataset.id} value={dataset.id}>
                      {getDatasetSelectionLabel(dataset, areas.find((area) => area.id === dataset.area_id)?.name)}
                    </option>
                  ))}
                </select>
              </label>
              <button
                className="primary-action"
                disabled={!latestSelectionDatasetName || !selectedMapQaReferenceDatasetId || mapSelectionQaRunning}
                type="button"
                onClick={() => onRunMapSelectionQa()}
              >
                {mapSelectionQaRunning ? 'Kwaliteit controleren...' : 'Kwaliteit controleren'}
              </button>
              <button
                className="secondary-action"
                disabled={!latestMapSelectionQualityCheckId}
                type="button"
                onClick={onOpenMapSelectionQualityEvidence}
              >
                Kaartbewijs openen
              </button>
            </div>
            {selectionDatasetError ? <StatusNotice kind="error" variant="inline" message={selectionDatasetError} /> : null}
            {selectionExportError ? <StatusNotice kind="error" variant="inline" message={selectionExportError} /> : null}
            {mapSelectionQaError ? <StatusNotice kind="error" variant="inline" message={mapSelectionQaError} /> : null}
            {fullWorkflowError ? <StatusNotice kind="error" variant="inline" message={fullWorkflowError} /> : null}
          </div> : (
            <p className="geo-data-notice" role="note">
              U kunt selecties analyseren, controleren en downloaden. Nieuwe databronnen en afgeleide lagen worden alleen door een operator bewaard.
            </p>
          )}
        </div>
        <details className="map-advanced-tools">
          <summary>
            <span>Geavanceerde selectie en inspectie</span>
            <strong>Coördinaten, objectextractie en ruwe eigenschappen</strong>
          </summary>
          <div className="map-advanced-tools-body">
        <div className="bbox-select-surface" aria-label="Gebiedsselectie en extractie">
          <div className="panel-title-row">
            <div>
              <p className="eyebrow">Bewaarde vectorobjecten</p>
              <h3>Gebiedsselectie</h3>
            </div>
            <span className="count-pill">
              {mapSelectionResult ? `${mapSelectionResult.feature_count} geselecteerd` : bboxSelectionMode ? 'selecteren' : 'gereed'}
            </span>
          </div>
          <div className="bbox-select-status">
            <span>{bboxSelectionMode ? (rectangle.firstCorner ? 'Klik de tegenoverliggende hoek' : 'Sleep een rechthoek of klik twee hoeken op de kaart') : 'Begrenzing EPSG:4326'}</span>
            <strong>{formatBboxLabel(currentSelectionBbox)}</strong>
          </div>
          <div className="bbox-select-grid" aria-label="Coördinaten van de gebiedsselectie">
            <label>
              Min lon
              <input
                inputMode="decimal"
                value={bboxInput.min_x}
                onChange={(event) => setBboxInput((previous) => ({ ...previous, min_x: event.target.value }))}
              />
            </label>
            <label>
              Min lat
              <input
                inputMode="decimal"
                value={bboxInput.min_y}
                onChange={(event) => setBboxInput((previous) => ({ ...previous, min_y: event.target.value }))}
              />
            </label>
            <label>
              Max lon
              <input
                inputMode="decimal"
                value={bboxInput.max_x}
                onChange={(event) => setBboxInput((previous) => ({ ...previous, max_x: event.target.value }))}
              />
            </label>
            <label>
              Max lat
              <input
                inputMode="decimal"
                value={bboxInput.max_y}
                onChange={(event) => setBboxInput((previous) => ({ ...previous, max_y: event.target.value }))}
              />
            </label>
          </div>
          <div className="bbox-select-actions">
            <button className="primary-action" type="button" onClick={startBboxSelection}>
              Rechthoek op kaart tekenen
            </button>
            <button
              className="secondary-action"
              disabled={!selectedFeatureBbox}
              type="button"
              onClick={() => setSelectionBbox(selectedFeatureBbox)}
            >
              Begrenzing van object gebruiken
            </button>
            <button
              className="secondary-action"
              disabled={!selectedAreaBbox}
              type="button"
              onClick={() => setSelectionBbox(selectedAreaBbox, selectedMapArea?.id)}
            >
              Begrenzing van werkgebied gebruiken
            </button>
            <button
              className="secondary-action"
              disabled={!activeLayerBbox}
              type="button"
              onClick={() => setSelectionBbox(activeLayerBbox)}
            >
              Begrenzing van laag gebruiken
            </button>
            <button className="primary-action" disabled={!currentSelectionBbox || mapSelectionLoading} type="button" onClick={runAreaExtract}>
              {mapSelectionLoading ? 'Objecten ophalen...' : 'Objecten in gebied ophalen'}
            </button>
            <button className="secondary-action" type="button" onClick={clearAreaSelection}>
              Gebied wissen
            </button>
          </div>
          {mapSelectionError ? <StatusNotice kind="error" variant="inline" message={mapSelectionError} /> : null}
          {mapSelectionResult ? (
            <div className="bbox-selection-result" aria-label="Resultaat van de gebiedsselectie">
              <div className="feature-extract-grid">
                <div>
                  <span>Objecten</span>
                  <strong>{mapSelectionResult.feature_count}</strong>
                </div>
                <div>
                  <span>Limiet</span>
                  <strong>{mapSelectionResult.limit}</strong>
                </div>
                <div>
                  <span>Afgekapt</span>
                  <strong>{mapSelectionResult.truncated ? 'ja' : 'nee'}</strong>
                </div>
                <div>
                  <span>Bron</span>
                  <strong>Bewaarde databankobjecten</strong>
                </div>
              </div>
              <div className="feature-extract-actions">
                <button className="primary-action" type="button" onClick={downloadAreaSelection}>
                  GeoJSON downloaden
                </button>
                <button className="secondary-action" type="button" onClick={copyAreaSelection}>
                  GeoJSON kopiëren
                </button>
                <button
                  className="secondary-action"
                  disabled={!currentSelectionBbox || selectionExporting}
                  type="button"
                  onClick={saveAreaSelectionExport}
                >
                  {selectionExporting ? 'Download bewaren...' : 'Gebiedsdownload bewaren'}
                </button>
                {derivedDatasetWritesEnabled ? <button
                  className="secondary-action"
                  disabled={!currentSelectionBbox || selectionDatasetSaving}
                  type="button"
                  onClick={saveAreaSelectionDataset}
                >
                  {selectionDatasetSaving ? 'Resultaatlaag bewaren...' : 'Als resultaatlaag bewaren'}
                </button> : null}
              </div>
              {selectionExportError ? <StatusNotice kind="error" variant="inline" message={selectionExportError} /> : null}
              {latestSelectionExportPath ? (
                <p className="muted">De geselecteerde download is bewaard.</p>
              ) : null}
              {selectionDatasetError ? <StatusNotice kind="error" variant="inline" message={selectionDatasetError} /> : null}
              {latestSelectionDatasetName ? (
                <p className="muted">Bewaarde afgeleide laag: {latestSelectionDatasetName}</p>
              ) : null}
              {latestSelectionDatasetName ? (
                <div className="map-selection-qa-surface" aria-label="Snelkoppeling naar de kwaliteitscontrole van de selectie">
                  <label>
                    Referentielaag
                    <select
                      value={selectedMapQaReferenceDatasetId}
                      onChange={(event) => onSelectMapQaReferenceDataset(event.target.value)}
                      disabled={mapQaReferenceDatasets.length === 0 || mapSelectionQaRunning}
                    >
                      <option value="">Kies een referentielaag</option>
                      {mapQaReferenceDatasets.map((dataset) => (
                        <option key={dataset.id} value={dataset.id}>
                          {getDatasetSelectionLabel(dataset, areas.find((area) => area.id === dataset.area_id)?.name)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <button
                    className="primary-action"
                    disabled={!selectedMapQaReferenceDatasetId || mapSelectionQaRunning}
                    type="button"
                    onClick={() => onRunMapSelectionQa()}
                  >
                    {mapSelectionQaRunning ? 'Kwaliteit controleren...' : 'Bewaarde laag controleren'}
                  </button>
                  {mapSelectionQaError ? <StatusNotice kind="error" variant="inline" message={mapSelectionQaError} /> : null}
                  {mapSelectionQaResult ? (
                    <div className="map-selection-qa-evidence" aria-label="Kwaliteitsresultaat van de kaartselectie">
                      <div className="panel-title-row">
                        <div>
                          <p className="eyebrow">Kaartbewijs</p>
                          <h4>Vergelijking van de bewaarde selectie</h4>
                        </div>
                        <button
                          className="secondary-action"
                          disabled={!latestMapSelectionQualityCheckId}
                          type="button"
                          onClick={onOpenMapSelectionQualityEvidence}
                        >
                          Kaartbewijs openen
                        </button>
                      </div>
                      <div className="feature-extract-grid">
                        <div>
                          <span>Precisie</span>
                          <strong>{mapSelectionQaResult.precision ?? 'n.v.t.'}</strong>
                        </div>
                        <div>
                          <span>Herkenningsgraad</span>
                          <strong>{mapSelectionQaResult.recall ?? 'n.v.t.'}</strong>
                        </div>
                        <div>
                          <span>F1</span>
                          <strong>{mapSelectionQaResult.f1_score ?? 'n.v.t.'}</strong>
                        </div>
                        <div>
                          <span>Gemiddelde overlap</span>
                          <strong>{mapSelectionQaResult.mean_iou ?? 'n.v.t.'}</strong>
                        </div>
                        <div>
                          <span>Overeenkomsten</span>
                          <strong>{mapSelectionQaResult.matches}</strong>
                        </div>
                        <div>
                          <span>Onterecht gevonden</span>
                          <strong>{mapSelectionQaResult.false_positives}</strong>
                        </div>
                        <div>
                          <span>Gemist</span>
                          <strong>{mapSelectionQaResult.false_negatives}</strong>
                        </div>
                        <div>
                          <span>Status bewijs</span>
                          <strong>{latestMapSelectionQualityCheckId ? 'bewaard' : 'niet bewaard'}</strong>
                        </div>
                      </div>
                      {mapSelectionQaResult.warnings.length > 0 ? (
                        <div className="map-selection-qa-warnings" aria-label="Aandachtspunten bij de kwaliteitscontrole">
                          <span>Aandachtspunten</span>
                          <ul>
                            {mapSelectionQaResult.warnings.map((warning) => (
                              <li key={warning}>{warning}</li>
                            ))}
                          </ul>
                        </div>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              ) : null}
              {areaSelectionPreviewFeatures.length > 0 ? (
                <div className="table-scroll feature-property-table" aria-label="Tabel met objecten in de gebiedsselectie">
                  <table>
                    <thead>
                      <tr>
                        <th>Object</th>
                        <th>Klasse</th>
                        <th>Bronreferentie</th>
                      </tr>
                    </thead>
                    <tbody>
                      {areaSelectionPreviewFeatures.map((feature, index) => (
                        <tr key={String(feature.id ?? index)}>
                          <td>{String(feature.properties?.['name'] ?? feature.properties?.['vector_feature_id'] ?? feature.id ?? index + 1)}</td>
                          <td>{String(feature.properties?.['feature_class'] ?? 'n.v.t.')}</td>
                          <td>{String(feature.properties?.['source_feature_id'] ?? 'n.v.t.')}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="muted">Geen bewaarde vectorobjecten kruisen deze selectie.</p>
              )}
            </div>
          ) : null}
        </div>
        <div className="feature-extract-surface" aria-label="Selectie en objectextractie">
          <div className="panel-title-row">
            <div>
              <p className="eyebrow">Geselecteerd object</p>
              <h3>Selectie en extractie</h3>
            </div>
            <span className="count-pill">{selectedMapFeature ? 'gereed' : 'wachten'}</span>
          </div>
          {selectedMapFeature ? (
            <>
              {isBathymetryProfile ? (
                <div className="bathymetry-profile-summary" aria-label="Samenvatting VHA-dwarsprofiel">
                  <div>
                    <span>Waterloop</span>
                    <strong>{String(featureProperties?.['watercourse_name'] ?? 'Onbekende waterloop')}</strong>
                  </div>
                  <div>
                    <span>Profiel</span>
                    <strong>{String(featureProperties?.['profile_number'] ?? 'n.v.t.')}</strong>
                  </div>
                  <div>
                    <span>Meetdatum</span>
                    <strong>{String(featureProperties?.['measurement_date'] ?? 'Niet geregistreerd')}</strong>
                  </div>
                  <div>
                    <span>Geregistreerde diepte</span>
                    <strong>
                      {typeof featureProperties?.['recorded_depth_m'] === 'number'
                        ? `${featureProperties['recorded_depth_m'].toLocaleString('nl-BE')} m`
                        : 'Niet als veld beschikbaar'}
                    </strong>
                  </div>
                  {bathymetryDocumentUrl ? (
                    <a href={bathymetryDocumentUrl} target="_blank" rel="noreferrer">
                      Officieel profielblad openen
                    </a>
                  ) : (
                    <small>Voor dit meetpunt is geen digitaal profielblad gekoppeld.</small>
                  )}
                  <p>
                    Historisch dwarsprofiel. Dit punt is geen continue actuele bodemkaart en levert zonder
                    gelijktijdig waterpeil geen actueel watervolume.
                  </p>
                </div>
              ) : null}
              <div className="feature-extract-grid" aria-label="Geometrie van het geselecteerde object">
                <div>
                  <span>Geometrie</span>
                  <strong>{featureGeometrySummary.geometryType}</strong>
                </div>
                <div>
                  <span>Coördinaten</span>
                  <strong>{featureGeometrySummary.coordinateCount}</strong>
                </div>
                <div>
                  <span>Eigenschappen</span>
                  <strong>{featureExtractionEntries.length}</strong>
                </div>
                <div>
                  <span>BBox EPSG:4326</span>
                  <strong>{featureGeometrySummary.bboxLabel}</strong>
                </div>
              </div>
              <div className="feature-extract-actions">
                <button className="primary-action" type="button" onClick={downloadSelectedMapFeature}>
                  Geselecteerde GeoJSON downloaden
                </button>
                <button className="secondary-action" type="button" onClick={copySelectedMapFeatureProperties}>
                  Eigenschappen kopiëren
                </button>
                <button className="secondary-action" type="button" onClick={() => onSelectMapFeature(null)}>
                  Selectie wissen
                </button>
              </div>
              {featureExtractionEntries.length > 0 ? (
                <div className="table-scroll feature-property-table" aria-label="Eigenschappen van het geselecteerde object">
                  <table>
                    <thead>
                      <tr>
                        <th>Eigenschap</th>
                        <th>Waarde</th>
                      </tr>
                    </thead>
                    <tbody>
                      {featureExtractionEntries.map(([key, value]) => (
                        <tr key={key}>
                          <td>{key}</td>
                          <td>{typeof value === 'object' ? JSON.stringify(value) : String(value)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="muted">Het geselecteerde object heeft geometrie maar geen bewaarde eigenschappen.</p>
              )}
            </>
          ) : (
            <StatusNotice
              kind="empty"
              variant="plain"
              className="feature-extract-empty"
              title="Geen object geselecteerd"
              message="Klik op een zichtbaar kaartobject om de eigenschappen en GeoJSON te bekijken."
            />
          )}
        </div>
        <div className="feature-inspector">
          <div className="panel-title-row">
            <h3>Objectinspectie</h3>
            <span className="count-pill">{selectedMapFeature?.geometry?.type ?? 'geen'}</span>
          </div>
          {selectedMapFeature ? (
            <>
              {featureSummaryEntries.length > 0 ? (
                <div className="feature-summary-grid" aria-label="Samenvatting van het geselecteerde object">
                  {featureSummaryEntries.map(([key, value]) => (
                    <div className="feature-property-chip" key={key}>
                      <span>{key}</span>
                      <strong>{String(value)}</strong>
                    </div>
                  ))}
                </div>
              ) : null}
              <pre className="job-result">{JSON.stringify(selectedMapFeature.properties ?? {}, null, 2)}</pre>
            </>
          ) : (
            <p className="muted">Klik op een zichtbaar kaartobject om de eigenschappen te bekijken.</p>
          )}
        </div>
          </div>
        </details>
      </div>
    </section>
  )
}
