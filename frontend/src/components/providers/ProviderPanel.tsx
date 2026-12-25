import { useCallback, useEffect, useState } from 'react'
import type { AoiOperation, ProviderCapability } from '../../types'
import { aoiOperationsApi } from '../../services/api'
import { SourceStockPanel } from './SourceStockPanel'

interface ProviderPanelProps {
  selectedProjectId: string | null
  providers: ProviderCapability[]
  loadingCapabilities: boolean
  capabilitiesError: string | null
  onRefresh: () => void
  onOpenSources: () => void
  onOpenStatus: () => void
  onOpenMap: () => void
}

function providerStatusLabel(provider: ProviderCapability): string {
  if (provider.configured) {
    return 'Beschikbaar'
  }
  return 'Live koppeling uit'
}

function authorityLabel(value: string): string {
  const labels: Record<string, string> = {
    authoritative: 'Officieel',
    contextual: 'Aanvullend',
    manual: 'Eigen upload',
    fixture: 'Testgegevens',
  }
  return labels[value] ?? value
}

function providerLayerLabel(value: string): string {
  const labels: Record<string, string> = {
    buildings: 'bebouwing',
    roads: 'wegen',
    parcels: 'percelen',
    water: 'water',
    landuse: 'landgebruik',
    custom: 'eigen laag',
  }
  return labels[value] ?? value
}

export function ProviderPanel({
  selectedProjectId,
  providers,
  loadingCapabilities,
  capabilitiesError,
  onRefresh,
  onOpenSources,
  onOpenStatus,
  onOpenMap,
}: ProviderPanelProps): JSX.Element {
  // Eén normalisatie aan de kop, in plaats van op elke gebruiksplek een guard.
  // Een antwoord zonder deze lijst liet het paneel eerder vallen.
  const koppelingen = providers ?? []
  const configuredCount = koppelingen.filter((provider) => provider.configured).length
  const [operations, setOperations] = useState<AoiOperation[]>([])
  const [operationsError, setOperationsError] = useState<string | null>(null)
  const [loadingOperations, setLoadingOperations] = useState(false)
  const loadOperations = useCallback(async () => {
    if (!selectedProjectId) {
      setOperations([])
      return
    }
    setLoadingOperations(true)
    try {
      const response = await aoiOperationsApi.list(selectedProjectId)
      setOperations(response.items)
      setOperationsError(null)
    } catch (error) {
      setOperationsError(error instanceof Error ? error.message : 'AOI-verwerking kon niet worden geladen.')
    } finally {
      setLoadingOperations(false)
    }
  }, [selectedProjectId])

  useEffect(() => {
    void loadOperations()
    const timer = window.setInterval(() => void loadOperations(), 5000)
    return () => window.clearInterval(timer)
  }, [loadOperations])

  return (
    <section className="system-provider-panel">
      <div className="system-provider-shell">
        <div className="panel-title-row">
          <div>
            <h2>Systeem & databronnen</h2>
            <p className="muted">Operationele beschikbaarheid, bronherkomst en directe routes naar beheeracties.</p>
          </div>
          <button type="button" className="secondary-action" onClick={onRefresh} disabled={loadingCapabilities}>
            Status vernieuwen
          </button>
        </div>

        <div className="system-command-surface" aria-label="Systeemacties">
          <div><span>Bronkoppelingen</span><strong>{configuredCount} van {koppelingen.length} actief</strong></div>
          <div><span>Werkmodus</span><strong>Begrensde bronopvraging</strong></div>
          <div className="system-command-actions">
            <button type="button" className="primary-action" onClick={onOpenMap}>Open operationele kaart</button>
            <button type="button" className="secondary-action" onClick={onOpenSources}>Beheer gebieden en bronnen</button>
            <button type="button" className="secondary-action" onClick={onOpenStatus}>Bekijk gereedheid</button>
          </div>
        </div>

        <div className="system-provider-state-stack">
          {loadingCapabilities ? (
            <div className="result-state result-state-loading">
              <strong>Databronnen laden.</strong>
              <p>De lokale en externe bronstatus wordt gecontroleerd.</p>
            </div>
          ) : null}
          {capabilitiesError ? (
            <div className="result-state result-state-error">
              <strong>Bronregister niet bereikbaar.</strong>
              <p>{capabilitiesError}</p>
            </div>
          ) : null}
          {koppelingen.length === 0 && !loadingCapabilities ? (
            <div className="result-state result-state-empty">
              <strong>Geen databronnen gemeld.</strong>
              <p>Vernieuw de status zodra de backend bereikbaar is.</p>
            </div>
          ) : null}
        </div>

        <section className="system-provider-capability-surface" aria-label="AOI-verwerkingsvoortgang">
          <div className="panel-title-row">
            <div>
              <strong>Gebiedsverwerking</strong>
              <p className="muted">Server-side partities, hervatbare voortgang en bronfouten voor grote selecties.</p>
            </div>
            <button type="button" className="secondary-action" onClick={() => void loadOperations()} disabled={loadingOperations || !selectedProjectId}>Vernieuwen</button>
          </div>
          {loadingOperations && operations.length === 0 ? <div className="result-state result-state-loading"><strong>Verwerkingen laden.</strong></div> : null}
          {operationsError ? <div className="result-state result-state-error"><strong>Verwerkingsstatus niet bereikbaar.</strong><p>{operationsError}</p></div> : null}
          {!loadingOperations && !operationsError && operations.length === 0 ? <div className="result-state result-state-empty"><strong>Nog geen gebiedsverwerking.</strong><p>Grote officiële bronselecties verschijnen hier met één gezamenlijke voortgang.</p></div> : null}
          {operations.length > 0 ? (
            <ul className="system-provider-list">
              {operations.map((operation) => (
                <li className="system-provider-card" key={operation.id}>
                  <div className="system-provider-header"><div><strong>{operation.operation_type}</strong><span>{String(operation.plan_json.provider_key ?? 'bron')} · {String(operation.plan_json.product_key ?? 'product')}</span></div><span className={operation.status === 'success' ? 'status-badge status-badge-ready' : 'status-badge'}>{operation.status}</span></div>
                  <progress value={operation.progress} max={1} aria-label={`Voortgang ${operation.operation_type}`} />
                  <div className="entity-meta"><span>{Math.round(operation.progress * 100)}%</span><span>{operation.partitions.length} partities</span><span>{operation.partition_counts.failed ?? 0} mislukt</span></div>
                  {operation.error_message ? <p className="inline-error">{operation.error_message}</p> : null}
                </li>
              ))}
            </ul>
          ) : null}
        </section>

        <SourceStockPanel />

        <div className="system-provider-capability-surface" aria-label="Provider capability registry">
          <div className="provider-detail-stack">
            <strong>Officiële referentiebronnen</strong>
            <div>
              GRB is beschikbaar voor expliciet begrensde kaartselecties en wordt daarna lokaal bewaard.
              OSM blijft uitgeschakeld; geen enkele bron haalt ongemerkt gegevens op.
            </div>
          </div>
          <ul className="system-provider-list">
            {koppelingen.map((provider) => (
              <li className="system-provider-card" key={provider.provider_name}>
                <div className="system-provider-header">
                  <div>
                    <strong>{provider.display_name}</strong>
                    <span>{provider.provider_name}</span>
                  </div>
                  <span className={provider.configured ? 'status-badge status-badge-ready' : 'status-badge'}>{providerStatusLabel(provider)}</span>
                </div>
                <div className="system-provider-grid">
                  <div>
                    <span>Herkomst</span>
                    <strong>{authorityLabel(provider.authority_level)}</strong>
                  </div>
                  <div>
                    <span>Status</span>
                    <strong>{providerStatusLabel(provider)}</strong>
                  </div>
                </div>
                <div className="provider-layer-list" aria-label={`${provider.provider_name} supported layers`}>
                  {provider.supported_layers.map((layer) => (
                    <span className="provider-layer-chip" key={layer}>
                      {providerLayerLabel(layer)}
                    </span>
                  ))}
                </div>
                <details className="provider-technical-details">
                  <summary>Herkomst en technische mogelijkheden</summary>
                  <div className="provider-detail-stack">
                    <div>{provider.limitation_message}</div>
                    {!provider.configured && provider.not_configured_reason ? (
                      <div>{provider.not_configured_reason}</div>
                    ) : null}
                  </div>
                  <div className="provider-provenance-grid">
                    <div className="provider-provenance-card">
                      <span>Naamsvermelding</span>
                      <strong>{provider.attribution}</strong>
                    </div>
                    <div className="provider-provenance-card">
                      <span>Licentie</span>
                      <strong>{provider.license_note}</strong>
                    </div>
                  </div>
                  <div className="entity-meta">
                    <span>Geometrie: {provider.supported_geometry_types.join(', ')}</span>
                    <span>Zoekwijzen: {provider.supported_query_modes.join(', ')}</span>
                  </div>
                </details>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  )
}
