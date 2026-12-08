import type { ChangeDetectionSummary, DatasetCreateResponse } from '../../types'

interface ChangeDetectionPanelProps {
  vectorDatasets: DatasetCreateResponse[]
  sourceDatasetId: string
  targetDatasetId: string
  iouThreshold: number
  includeUnchanged: boolean
  running: boolean
  result: ChangeDetectionSummary | null
  error: string | null
  onSourceDatasetChange: (value: string) => void
  onTargetDatasetChange: (value: string) => void
  onIouThresholdChange: (value: number) => void
  onIncludeUnchangedChange: (value: boolean) => void
  onRun: () => void
}

function datasetLabel(dataset: DatasetCreateResponse): string {
  const role = dataset.dataset_role ? ` (${dataset.dataset_role})` : ''
  return `${dataset.name}${role}`
}

export function ChangeDetectionPanel({
  vectorDatasets,
  sourceDatasetId,
  targetDatasetId,
  iouThreshold,
  includeUnchanged,
  running,
  result,
  error,
  onSourceDatasetChange,
  onTargetDatasetChange,
  onIouThresholdChange,
  onIncludeUnchangedChange,
  onRun,
}: ChangeDetectionPanelProps): JSX.Element {
  return (
    <section className="panel change-detection-shell">
      <div className="panel-header change-detection-heading">
        <div>
          <p className="eyebrow">Historische analyse</p>
          <h2>Veranderingen vergelijken</h2>
        </div>
        <button disabled={running || vectorDatasets.length < 2} onClick={onRun} type="button">
          {running ? 'Vergelijken...' : 'Kaartlagen vergelijken'}
        </button>
      </div>

      <div className="change-detection-input-surface" aria-label="Instellingen voor veranderingsanalyse">
        <div className="form-grid">
          <label>
            Eerdere kaartlaag
            <select value={sourceDatasetId} onChange={(event) => onSourceDatasetChange(event.target.value)}>
              <option value="">Kies de eerdere kaartlaag</option>
              {vectorDatasets.map((dataset) => (
                <option key={dataset.id} value={dataset.id}>
                  {datasetLabel(dataset)}
                </option>
              ))}
            </select>
          </label>
          <label>
            Latere kaartlaag
            <select value={targetDatasetId} onChange={(event) => onTargetDatasetChange(event.target.value)}>
              <option value="">Kies de latere kaartlaag</option>
              {vectorDatasets.map((dataset) => (
                <option key={dataset.id} value={dataset.id}>
                  {datasetLabel(dataset)}
                </option>
              ))}
            </select>
          </label>
          <label>
            Minimale geometrische overlap
            <input
              max="1"
              min="0"
              step="0.05"
              type="number"
              value={iouThreshold}
              onChange={(event) => onIouThresholdChange(Number(event.target.value))}
            />
          </label>
          <label className="checkbox-row">
            <input
              checked={includeUnchanged}
              type="checkbox"
              onChange={(event) => onIncludeUnchangedChange(event.target.checked)}
            />
            Ongewijzigde objecten opnemen
          </label>
        </div>
      </div>

      <div className="change-detection-state-stack">
        {error ? (
          <div className="result-state result-state-error">
            <strong>De veranderingsanalyse is mislukt.</strong>
            <p>{error}</p>
          </div>
        ) : null}
        {!error && vectorDatasets.length < 2 ? (
          <div className="result-state result-state-empty">
            <strong>Onvoldoende vergelijkbare kaartlagen</strong>
            <p>Voeg minstens twee vectorlagen toe om periodes te vergelijken.</p>
          </div>
        ) : null}
      </div>

      {result ? (
        <div className="change-detection-result-surface" aria-label="Samenvatting veranderingsanalyse">
          <div className="summary-grid">
            <div>
              <span className="metric">{result.added_count}</span>
              <span>Nieuw</span>
            </div>
            <div>
              <span className="metric">{result.removed_count}</span>
              <span>Verdwenen</span>
            </div>
            <div>
              <span className="metric">{result.modified_count ?? 0}</span>
              <span>Gewijzigd</span>
            </div>
            <div>
              <span className="metric">{result.unchanged_count}</span>
              <span>Ongewijzigd</span>
            </div>
            <div>
              <span className="metric">{result.geojson.features.length}</span>
              <span>Kaartobjecten</span>
            </div>
          </div>
        </div>
      ) : null}

      {result?.warnings?.length ? (
        <div className="change-detection-warning-surface">
          <strong>Aandachtspunten</strong>
          <ul className="compact-list">
            {result.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  )
}
