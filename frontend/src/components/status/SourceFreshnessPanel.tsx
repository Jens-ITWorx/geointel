import type {
  GrbRefreshLayerPlan,
  GrbRefreshLayerStatus,
  GrbRefreshPlan,
  SourceCatalogComparisonStatus,
  SourceCatalogProbeItem,
  SourceCatalogProbeReport,
  SourceCatalogProbeStatus,
  SourceFreshnessItem,
  SourceFreshnessReport,
  SourceFreshnessStatus,
} from '../../types'
import { StatusNotice } from './StatusNotice'

interface SourceFreshnessPanelProps {
  report: SourceFreshnessReport | null
  loading: boolean
  error: string | null
  onRefresh: () => void
  catalogReport: SourceCatalogProbeReport | null
  catalogLoading: boolean
  catalogError: string | null
  onProbeCatalogs: (force: boolean) => void
  grbRefreshPlan: GrbRefreshPlan | null
  grbRefreshPlanLoading: boolean
  grbRefreshPlanError: string | null
}

function statusLabel(status: SourceFreshnessStatus): string {
  if (status === 'current') return 'actueel'
  if (status === 'due') return 'controle nodig'
  if (status === 'review_required') return 'nakijken'
  return 'lokaal'
}

function catalogStatusLabel(status: SourceCatalogProbeStatus): string {
  if (status === 'available') return 'bereikbaar'
  if (status === 'degraded') return 'beperkt'
  if (status === 'unavailable') return 'niet bereikbaar'
  return 'uitgeschakeld'
}

function comparisonLabel(status: SourceCatalogComparisonStatus): string {
  if (status === 'same') return 'zelfde editie'
  if (status === 'different') return 'verschil controleren'
  if (status === 'no_local_data') return 'nog niet lokaal ingeladen'
  if (status === 'not_comparable') return 'andere versienotatie'
  return 'niet vergelijkbaar'
}

function formatDate(value?: string | null): string {
  if (!value) return 'geen datum'
  return new Intl.DateTimeFormat('nl-BE', { dateStyle: 'medium' }).format(new Date(value))
}

function formatCount(value?: number | null): string {
  return value == null ? 'nog niet bekend' : value.toLocaleString('nl-BE')
}

function grbLayerStatusLabel(status: GrbRefreshLayerStatus): string {
  if (status === 'current') return 'actueel'
  if (status === 'update_available') return 'update beschikbaar'
  if (status === 'not_loaded') return 'nog niet ingeladen'
  if (status === 'remote_unavailable') return 'bron niet bereikbaar'
  return 'beoordeling nodig'
}

function GrbRefreshLayerRow({ item, remoteEdition }: { item: GrbRefreshLayerPlan; remoteEdition?: string | null }): JSX.Element {
  return (
    <div className={`grb-refresh-layer grb-refresh-layer-${item.status}`}>
      <div>
        <strong>{item.display_name}</strong>
        <span>{grbLayerStatusLabel(item.status)}</span>
      </div>
      <p>{item.action_message}</p>
      <div className="source-freshness-meta">
        <span>Lokaal: {item.local_source_version ?? 'niet aanwezig'}</span>
        <span>Officieel: {remoteEdition ?? 'onbekend'}</span>
        <span>{formatCount(item.local_feature_count)} objecten lokaal</span>
      </div>
    </div>
  )
}

function integrityIssueCount(item: SourceFreshnessItem): number {
  return Object.values(item.integrity).reduce((total, value) => total + value, 0)
}

function CatalogRow({ item }: { item: SourceCatalogProbeItem }): JSX.Element {
  const evidenceLabel = item.service_type === 'HTML' || item.service_type === 'DCAT' ? 'Publicaties' : 'Lagen'
  return (
    <div className={`source-catalog-row source-catalog-row-${item.status}`}>
      <div className="source-freshness-main">
        <div>
          <strong>{item.display_name}</strong>
          <span>{catalogStatusLabel(item.status)} / {comparisonLabel(item.comparison_status)}</span>
        </div>
        <span className="source-freshness-status">{item.remote_version ?? 'geen editie'}</span>
      </div>
      <p>{item.message}</p>
      <div className="source-freshness-meta">
        <span>Lokaal: {item.local_source_version ?? 'niet aanwezig'}</span>
        <span>{evidenceLabel}: {item.matched_layers.length}/{item.expected_layers.length} bevestigd</span>
        {item.remote_modified_at ? <span>Metadata: {formatDate(item.remote_modified_at)}</span> : null}
        {item.cached ? <span>cache gebruikt</span> : null}
      </div>
    </div>
  )
}

function SourceRow({ item }: { item: SourceFreshnessItem }): JSX.Element {
  const issueCount = integrityIssueCount(item)
  return (
    <div className={`source-freshness-row source-freshness-row-${item.status}`}>
      <div className="source-freshness-main">
        <div>
          <strong>{item.display_name}</strong>
          <span>{item.dataset_count} datasets / {item.version_count} versies</span>
        </div>
        <span className="source-freshness-status">{statusLabel(item.status)}</span>
      </div>
      <p>{item.reason}</p>
      <div className="source-freshness-meta">
        <span>Laatste import: {formatDate(item.latest_imported_at)}</span>
        {item.latest_source_version ? <span>Editie: {item.latest_source_version}</span> : null}
        {item.historical_series ? <span>Historische reeks</span> : null}
        {issueCount ? <span>{issueCount} integriteitsafwijking{issueCount === 1 ? '' : 'en'}</span> : null}
      </div>
    </div>
  )
}

export function SourceFreshnessPanel({
  report,
  loading,
  error,
  onRefresh,
  catalogReport,
  catalogLoading,
  catalogError,
  onProbeCatalogs,
  grbRefreshPlan,
  grbRefreshPlanLoading,
  grbRefreshPlanError,
}: SourceFreshnessPanelProps): JSX.Element {
  // Eén normalisatie aan de kop in plaats van een guard per gebruiksplek; de
  // vorige versie had er één op de filter en geen op de map.
  const bronnen = report?.items ?? []
  const attentionItems = bronnen.filter((item) => item.status === 'due' || item.status === 'review_required')
  const summary = report?.summary

  return (
    <section className="source-freshness-panel" aria-label="Bronactualiteit en versie-integriteit">
      <div className="source-freshness-header">
        <div>
          <p className="eyebrow">Bronbeheer</p>
          <h2>Actualiteit en versiecontrole</h2>
          <p>Controleert lokale publicaties en kan op aanvraag officiële basiskaart-, luchtfoto-, bevolkings- en landbouwedities uitlezen.</p>
        </div>
        <div className="source-freshness-actions">
          <button className="secondary-action" type="button" onClick={onRefresh} disabled={loading}>
            {loading ? 'Controleren...' : 'Lokale status vernieuwen'}
          </button>
          <button
            className="primary-action"
            type="button"
            onClick={() => onProbeCatalogs(Boolean(catalogReport))}
            disabled={catalogLoading}
          >
            {catalogLoading ? 'Officiële bronnen lezen...' : catalogReport ? 'Opnieuw bij bron controleren' : 'Officiële edities controleren'}
          </button>
        </div>
      </div>

      {error ? <StatusNotice kind="error" variant="inline" className="inline-error" message={error} /> : null}
      {!report && !error ? (
        <StatusNotice
          kind={loading ? 'loading' : 'empty'}
          variant="inline"
          className="empty-state"
          message={loading ? 'Bronstatus wordt gecontroleerd...' : 'Geen projectbronstatus beschikbaar.'}
        />
      ) : null}
      {report && summary ? (
        <>
          <div className="source-freshness-summary" aria-label="Samenvatting broncontrole">
            <span><strong>{summary.current_count}</strong> actueel</span>
            <span><strong>{summary.due_count}</strong> controle nodig</span>
            <span><strong>{summary.review_required_count}</strong> nakijken</span>
            <span><strong>{summary.integrity_issue_count}</strong> integriteitsfouten</span>
          </div>
          {attentionItems.length ? (
            <div className="source-freshness-attention" aria-label="Bronnen die aandacht vragen">
              {attentionItems.map((item) => <SourceRow item={item} key={item.source_name} />)}
            </div>
          ) : (
            <p className="source-freshness-ok">Alle externe bronpublicaties hebben geldige lokale versie-evidentie.</p>
          )}
          <details className="source-freshness-details">
            <summary>
              <span>Alle {summary.source_count} bronnen bekijken</span>
              <strong>gecontroleerd {formatDate(report.generated_at)}</strong>
            </summary>
            <div className="source-freshness-list">
              {bronnen.map((item) => <SourceRow item={item} key={item.source_name} />)}
            </div>
            <p className="source-freshness-limitation">{report.limitations.join(' ')}</p>
          </details>
          <div className="source-catalog-section" aria-live="polite">
            <div className="source-catalog-heading">
              <div>
                <strong>Officiële catalogusedities</strong>
                <span>Alleen na jouw expliciete controle; er wordt niets ingeladen of vervangen.</span>
              </div>
              {catalogReport ? (
                <span>{catalogReport.summary.available_count}/{catalogReport.summary.provider_count} bereikbaar</span>
              ) : null}
            </div>
            {catalogError ? <StatusNotice kind="error" variant="inline" className="inline-error" message={catalogError} /> : null}
            {!catalogReport && !catalogError ? (
              <p className="source-catalog-empty">Vergelijk lokale GRB-, orthofoto-, Statbel- en landbouwversies met hun officiële publicatie-evidentie.</p>
            ) : null}
            {catalogReport ? (
              <>
                <div className="source-catalog-list">
                  {catalogReport.items.map((item) => <CatalogRow item={item} key={item.source_name} />)}
                </div>
                <p className="source-freshness-limitation">
                  Gecontroleerd {formatDate(catalogReport.generated_at)}. Een verschil vraagt menselijke beoordeling en start nooit automatisch een import.
                </p>
              </>
            ) : null}
            {grbRefreshPlanLoading ? <StatusNotice kind="loading" variant="inline" className="source-catalog-empty" message="Veilig vernieuwingsplan wordt opgebouwd..." /> : null}
            {grbRefreshPlanError ? <StatusNotice kind="error" variant="inline" className="inline-error" message={grbRefreshPlanError} /> : null}
            {grbRefreshPlan ? (
              <div className="grb-refresh-plan">
                <div className="grb-refresh-plan-heading">
                  <div>
                    <strong>Veilige GRB-vernieuwing</strong>
                    <span>{grbRefreshPlan.message}</span>
                  </div>
                  <span>{grbRefreshPlan.summary.update_available_count} updates</span>
                </div>
                <div className="grb-refresh-layer-list">
                  {grbRefreshPlan.layers.map((item) => (
                    <GrbRefreshLayerRow item={item} remoteEdition={grbRefreshPlan.remote_edition_date} key={item.theme} />
                  ))}
                </div>
                <p className="source-freshness-limitation">
                  Een serveroperator controleert eerst exacte aantallen en checksums. Bestaande snapshots blijven altijd behouden.
                </p>
              </div>
            ) : null}
          </div>
        </>
      ) : null}
    </section>
  )
}
