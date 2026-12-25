import { useCallback, useEffect, useState } from 'react'
import type { SourceStockProductStatus, SourceStockStatus } from '../../types'
import { externalApi } from '../../services/api'

const PRODUCT_LABELS: Record<string, string> = {
  'grb/buildings': 'Gebouwen (GRB)',
  'grb/parcels': 'Percelen (GRB)',
  'grb/roads': 'Wegen (GRB)',
  'grb/water': 'Water (GRB)',
  'official_vector/bwk_natura2000_2025': 'Natuurwaarde (BWK 2025)',
  'official_vector/spw_picc_buildings': 'Gebouwen (PICC)',
  'official_vector/aapd_cadastral_parcels': 'Kadastrale percelen (AAPD)',
  'official_vector/spw_flood_hazard_2021': 'Overstromingsgevaar (SPW 2021)',
}

const ZONE_LABELS: Record<string, string> = {
  flanders: 'Vlaanderen',
  wallonia: 'Wallonië',
  brussels: 'Brussel',
}

const PAUSE_LABELS: Record<string, string> = {
  outside_window: 'wacht op het nachtvenster',
  disk_guard: 'gepauzeerd: te weinig vrije schijfruimte',
  complete: 'volledig en vers',
  disabled: 'uitgeschakeld',
  no_boundary: 'geen gewestgrens beschikbaar',
}

function productRef(item: SourceStockProductStatus): string {
  return `${item.provider}/${item.product_key}`
}

export function sourceStockTileLabel(tile: string): string {
  const separator = tile.lastIndexOf('/')
  const ref = tile.slice(0, separator)
  return `${PRODUCT_LABELS[ref] ?? ref}, vak ${tile.slice(separator + 1)}`
}

export function sourceStockStateLabel(status: SourceStockStatus): string {
  if (!status.enabled) return 'uitgeschakeld'
  if (status.active && status.last_tile) return `bezig: ${sourceStockTileLabel(status.last_tile)}`
  if (status.paused_reason && PAUSE_LABELS[status.paused_reason]) return PAUSE_LABELS[status.paused_reason]
  return status.window.open ? 'nachtvenster open' : 'wacht op het nachtvenster'
}

export function sourceStockZones(products: SourceStockProductStatus[]): Array<{ zone: string; label: string; products: SourceStockProductStatus[] }> {
  const zones = [...new Set(products.map((item) => item.zone))]
  return zones.map((zone) => ({
    zone,
    label: ZONE_LABELS[zone] ?? zone,
    products: products.filter((item) => item.zone === zone),
  }))
}

function fetchDate(value: string | null): string {
  if (!value) return '—'
  return new Date(value).toLocaleDateString('nl-BE', { day: 'numeric', month: 'short' })
}

function storedSize(bytes: number): string {
  const megabytes = bytes / 1_000_000
  return megabytes >= 1000 ? `${(megabytes / 1000).toLocaleString('nl-BE', { maximumFractionDigits: 1 })} GB` : `${Math.round(megabytes)} MB`
}

function ProductCard({ item }: { item: SourceStockProductStatus }): JSX.Element {
  const label = PRODUCT_LABELS[productRef(item)] ?? item.product_key
  const complete = item.cell_count > 0 && item.ready === item.cell_count
  return (
    <li className="system-provider-card">
      <div className="system-provider-header">
        <div>
          <strong>{label}</strong>
          <span>{item.feature_count.toLocaleString('nl-BE')} objecten, {storedSize(item.stored_bytes)}</span>
        </div>
        <span className={complete ? 'status-badge status-badge-ready' : 'status-badge'}>
          {item.enabled ? `${item.ready} van ${item.cell_count}` : 'uit'}
        </span>
      </div>
      <progress value={item.cell_count > 0 ? item.ready / item.cell_count : 0} max={1} aria-label={`Voorraad ${label}`} />
      <div className="entity-meta">
        <span>{item.missing} ontbrekend</span>
        <span>{item.stale} verouderd</span>
        <span>{item.failed} mislukt</span>
        <span>vers tot {item.max_age_days} dagen</span>
        <span>opgehaald {fetchDate(item.oldest_fetched_at)} – {fetchDate(item.newest_fetched_at)}</span>
      </div>
    </li>
  )
}

export function SourceStockPanel(): JSX.Element {
  const [status, setStatus] = useState<SourceStockStatus | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      setStatus(await externalApi.getSourceStockStatus())
      setError(null)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'De bronvoorraad kon niet worden geladen.')
    }
  }, [])

  useEffect(() => {
    void load()
    const timer = window.setInterval(() => void load(), 30000)
    return () => window.clearInterval(timer)
  }, [load])

  return (
    <section className="system-provider-capability-surface" aria-label="Bronvoorraad">
      <div className="panel-title-row">
        <div>
          <strong>Bronvoorraad</strong>
          <p className="muted">
            Zware bronnen worden één keer opgehaald per vak van {status ? status.cell_size_m / 1000 : 5} km en lokaal geknipt voor elke selectie.
          </p>
        </div>
        <button type="button" className="secondary-action" onClick={() => void load()}>Vernieuwen</button>
      </div>
      {error ? <div className="result-state result-state-error"><strong>Voorraadstatus niet bereikbaar.</strong><p>{error}</p></div> : null}
      {status ? (
        <>
          <div className="entity-meta">
            <span>{sourceStockStateLabel(status)}</span>
            <span>nachtvenster {status.window.start_hour}:00–{status.window.end_hour}:00</span>
            {status.disk_free_gb !== null ? <span>{Math.round(status.disk_free_gb)} GB vrij (minimum {Math.round(status.min_free_gb)})</span> : null}
          </div>
          {sourceStockZones(status.products).map((group) => (
            <div className="provider-detail-stack" key={group.zone}>
              <strong>{group.label}</strong>
              <ul className="system-provider-list">
                {group.products.map((item) => <ProductCard item={item} key={productRef(item)} />)}
              </ul>
            </div>
          ))}
          {status.last_error ? <p className="inline-error">Laatste fout: {status.last_error}</p> : null}
        </>
      ) : null}
    </section>
  )
}
