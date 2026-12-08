import type {
  AreaRead,
  DatasetCreateResponse,
  JobRead,
  RasterMetadataResponse,
  RasterPreviewResponse,
  RasterStatsResponse,
  RasterTileHandoff,
  VectorSummary,
} from '../../types'
import { RasterControls } from './RasterControls'
import { VectorControls } from './VectorControls'

export interface DatasetDetailPanelProps {
  areas: AreaRead[]
  availableVectorTargets: DatasetCreateResponse[]
  selectedDatasetId: string | null
  selectedDataset: DatasetCreateResponse | null
  selectedDatasetSummary: VectorSummary | null
  selectedRasterMetadata: RasterMetadataResponse | null
  selectedRasterStats: RasterStatsResponse | null
  rasterPreview: RasterPreviewResponse | null
  latestRasterTileManifestPath: string
  latestRasterTileManifest: RasterTileHandoff | null
  rasterUnavailableMessage: string | null
  selectedClipAreaId: string
  selectedIntersectTargetId: string
  rasterTileSize: number
  rasterTileOverlap: number
  rasterTileOutputName: string
  rasterReprojectCrs: string
  rasterReprojectResampling: string
  ndviNirBand: number
  ndviRedBand: number
  ndwiGreenBand: number
  ndwiNirBand: number
  ndbiSwirBand: number
  ndbiNirBand: number
  isRasterTileInputValid: boolean
  jobs: JobRead[]
  loadingDatasetDetails: boolean
  datasetDetailError: string | null
  isVectorDatasetType: (datasetType: string) => boolean
  onSetSelectedClipAreaId: (value: string) => void
  onSetSelectedIntersectTargetId: (value: string) => void
  onSetRasterTileSize: (value: number) => void
  onSetRasterTileOverlap: (value: number) => void
  onSetRasterTileOutputName: (value: string) => void
  onSetRasterReprojectCrs: (value: string) => void
  onSetRasterReprojectResampling: (value: string) => void
  onSetNdviNirBand: (value: number) => void
  onSetNdviRedBand: (value: number) => void
  onSetNdwiGreenBand: (value: number) => void
  onSetNdwiNirBand: (value: number) => void
  onSetNdbiSwirBand: (value: number) => void
  onSetNdbiNirBand: (value: number) => void
  onRunRasterInspect: () => void
  onRunRasterPreview: () => void
  onRunRasterStats: () => void
  onRunRasterReproject: () => void
  onRunRasterClip: () => void
  onRunRasterTile: () => void
  onUseTileManifestForDetection: () => void
  onUseTileManifestForSegmentation: () => void
  onRunRasterNdvi: () => void
  onRunRasterNdwi: () => void
  onRunRasterNdbi: () => void
  onRunVectorClip: () => void
  onRunVectorBuffer: () => void
  onRunVectorIntersect: () => void
  onPickDerivedDataset: (datasetId: string) => void
}

function formatBytes(value: number | null | undefined): string {
  if (!value && value !== 0) {
    return 'n.v.t.'
  }
  const units = ['B', 'KB', 'MB', 'GB']
  let size = value
  let index = 0
  while (size >= 1024 && index < units.length - 1) {
    size /= 1024
    index += 1
  }
  return `${size.toFixed(1)} ${units[index]}`
}

function formatBounds(bounds: Record<string, number> | null | undefined): string {
  if (!bounds) {
    return 'n.v.t.'
  }
  const keys = ['min_x', 'min_y', 'max_x', 'max_y']
  if (!keys.every((key) => key in bounds)) {
    return 'n.v.t.'
  }
  return `${bounds.min_x?.toFixed(4)}, ${bounds.min_y?.toFixed(4)} -> ${bounds.max_x?.toFixed(4)}, ${bounds.max_y?.toFixed(4)}`
}

export function DatasetDetailPanel({
  areas,
  availableVectorTargets,
  selectedDatasetId,
  selectedDataset,
  selectedDatasetSummary,
  selectedRasterMetadata,
  selectedRasterStats,
  rasterPreview,
  latestRasterTileManifestPath,
  latestRasterTileManifest,
  rasterUnavailableMessage,
  selectedClipAreaId,
  selectedIntersectTargetId,
  rasterTileSize,
  rasterTileOverlap,
  rasterTileOutputName,
  rasterReprojectCrs,
  rasterReprojectResampling,
  ndviNirBand,
  ndviRedBand,
  ndwiGreenBand,
  ndwiNirBand,
  ndbiSwirBand,
  ndbiNirBand,
  isRasterTileInputValid,
  jobs,
  loadingDatasetDetails,
  datasetDetailError,
  isVectorDatasetType,
  onSetSelectedClipAreaId,
  onSetSelectedIntersectTargetId,
  onSetRasterTileSize,
  onSetRasterTileOverlap,
  onSetRasterTileOutputName,
  onSetRasterReprojectCrs,
  onSetRasterReprojectResampling,
  onSetNdviNirBand,
  onSetNdviRedBand,
  onSetNdwiGreenBand,
  onSetNdwiNirBand,
  onSetNdbiSwirBand,
  onSetNdbiNirBand,
  onRunRasterInspect,
  onRunRasterPreview,
  onRunRasterStats,
  onRunRasterReproject,
  onRunRasterClip,
  onRunRasterTile,
  onUseTileManifestForDetection,
  onUseTileManifestForSegmentation,
  onRunRasterNdvi,
  onRunRasterNdwi,
  onRunRasterNdbi,
  onRunVectorClip,
  onRunVectorBuffer,
  onRunVectorIntersect,
  onPickDerivedDataset,
}: DatasetDetailPanelProps) {
  return (
    <section className="dataset-detail-panel">
      <h2>Details van de databron</h2>
      {!selectedDatasetId ? <p>Geen databron geselecteerd.</p> : null}
      {selectedDataset ? (
        <div>
          <p>
            <strong>{selectedDataset.name}</strong>
          </p>
          <p>Type: {selectedDataset.dataset_type}</p>
          <p>Status: {selectedDataset.status}</p>
          <p>Aantal objecten: {selectedDatasetSummary?.feature_count ?? selectedDataset.feature_count ?? 'n.v.t.'}</p>
          <p>Ruimtelijke begrenzing: {formatBounds(selectedDatasetSummary?.bounds_json ?? selectedDataset.bounds_json)}</p>
          <details className="technical-inline-details">
            <summary>Technische bestandsgegevens</summary>
            <div className="entity-meta">
              <span>Dataset-ID: {selectedDataset.id}</span>
              <span>Oorspronkelijk bestand: {selectedDataset.original_filename ?? 'n.v.t.'}</span>
              <span>Bewaard bestand: {selectedDataset.stored_filename ?? 'n.v.t.'}</span>
              <span>Inhoudstype: {selectedDataset.content_type ?? 'n.v.t.'}</span>
              <span>Bestandsgrootte: {formatBytes(selectedDataset.size_bytes)}</span>
              <span>SHA-256: {selectedDataset.checksum_sha256 ?? 'n.v.t.'}</span>
            </div>
          </details>
          {selectedDataset.dataset_type === 'raster' ? (
            <RasterControls
              areas={areas}
              selectedDatasetId={selectedDatasetId}
              selectedRasterMetadata={selectedRasterMetadata}
              selectedRasterStats={selectedRasterStats}
              rasterPreview={rasterPreview}
              latestRasterTileManifestPath={latestRasterTileManifestPath}
              latestRasterTileManifest={latestRasterTileManifest}
              rasterUnavailableMessage={rasterUnavailableMessage}
              selectedClipAreaId={selectedClipAreaId}
              rasterTileSize={rasterTileSize}
              rasterTileOverlap={rasterTileOverlap}
              rasterTileOutputName={rasterTileOutputName}
              rasterReprojectCrs={rasterReprojectCrs}
              rasterReprojectResampling={rasterReprojectResampling}
              ndviNirBand={ndviNirBand}
              ndviRedBand={ndviRedBand}
              ndwiGreenBand={ndwiGreenBand}
              ndwiNirBand={ndwiNirBand}
              ndbiSwirBand={ndbiSwirBand}
              ndbiNirBand={ndbiNirBand}
              isRasterTileInputValid={isRasterTileInputValid}
              onSetSelectedClipAreaId={onSetSelectedClipAreaId}
              onSetRasterTileSize={onSetRasterTileSize}
              onSetRasterTileOverlap={onSetRasterTileOverlap}
              onSetRasterTileOutputName={onSetRasterTileOutputName}
              onSetRasterReprojectCrs={onSetRasterReprojectCrs}
              onSetRasterReprojectResampling={onSetRasterReprojectResampling}
              onSetNdviNirBand={onSetNdviNirBand}
              onSetNdviRedBand={onSetNdviRedBand}
              onSetNdwiGreenBand={onSetNdwiGreenBand}
              onSetNdwiNirBand={onSetNdwiNirBand}
              onSetNdbiSwirBand={onSetNdbiSwirBand}
              onSetNdbiNirBand={onSetNdbiNirBand}
              onRunRasterInspect={onRunRasterInspect}
              onRunRasterPreview={onRunRasterPreview}
              onRunRasterStats={onRunRasterStats}
              onRunRasterReproject={onRunRasterReproject}
              onRunRasterClip={onRunRasterClip}
              onRunRasterTile={onRunRasterTile}
              onUseTileManifestForDetection={onUseTileManifestForDetection}
              onUseTileManifestForSegmentation={onUseTileManifestForSegmentation}
              onRunRasterNdvi={onRunRasterNdvi}
              onRunRasterNdwi={onRunRasterNdwi}
              onRunRasterNdbi={onRunRasterNdbi}
            />
          ) : null}

          {isVectorDatasetType(selectedDataset.dataset_type) ? (
            <VectorControls
              areas={areas}
              availableVectorTargets={availableVectorTargets}
              selectedClipAreaId={selectedClipAreaId}
              selectedIntersectTargetId={selectedIntersectTargetId}
              onSetSelectedClipAreaId={onSetSelectedClipAreaId}
              onSetSelectedIntersectTargetId={onSetSelectedIntersectTargetId}
              onRunVectorClip={onRunVectorClip}
              onRunVectorBuffer={onRunVectorBuffer}
              onRunVectorIntersect={onRunVectorIntersect}
            />
          ) : null}

          <details className="technical-inline-details">
          <summary>Technische verwerking ({jobs.length})</summary>
          {jobs.length === 0 ? <p>Nog geen verwerkingen.</p> : null}
          <ul>
            {jobs.map((job) => (
              <li key={job.id}>
                <div>
                  {job.job_type} - {job.status}
                </div>
                {job.result_json ? (
                  <pre className="job-result">{JSON.stringify(job.result_json, null, 2)}</pre>
                ) : null}
                {job.error_message ? <div className="error">Fout: {job.error_message}</div> : null}
                {job.result_json?.output_dataset_id ? (
                  <button type="button" onClick={() => onPickDerivedDataset(String(job.result_json?.output_dataset_id))}>
                    Open afgeleide databron
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
          </details>
        </div>
      ) : null}
      {loadingDatasetDetails ? <p>Details van de databron laden...</p> : null}
      {datasetDetailError ? <p className="error">De details konden niet worden geladen: {datasetDetailError}</p> : null}
    </section>
  )
}
