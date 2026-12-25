import { areasApi } from '../../services/api/areas'
import { backgroundNotes } from './referenceMaps'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Layers, LocateFixed, Search, X } from 'lucide-react'
import { Marker, type Map as GeoMap } from 'maplibre-gl'
import './MapTools.css'
import { featureCollectionBounds } from '../../lib/geojsonBounds'

type Position = [number, number]
interface Hit { label: string; center: Position; zoom: number }
export function parsePosition(value: string): Position | null {
  const match = value.trim().match(/^(\d+(?:\.\d+)?)\s*[,; ]\s*(\d+(?:\.\d+)?)$/)
  if (!match) return null
  const [lat, lon] = match.slice(1).map(Number)
  if (lat > 90 || lon > 180) throw new Error('Gebruik breedtegraad, lengtegraad in decimale graden.')
  return [lon, lat]
}

export function MapTools({ projectId, map, onReset, styles, onStyle, active, layers, error }: {
  error?: string
  projectId?: string | null
  layers: Array<{
    name: string
    collection?: GeoJSON.FeatureCollection | null
    show: boolean
    alpha: number
    toggle?: (visible: boolean) => void
    adjust?: (alpha: number) => void
  }>
  map: GeoMap
  onReset: () => void
  styles: Record<string, string>
  onStyle: (style: string) => void
  active: string
}) {
  const [region, setRegion] = useState<'flanders_brussels' | 'wallonia'>('flanders_brussels')
  const [query, setQuery] = useState('')
  const [panel, setPanel] = useState<'search' | 'layers' | null>(null)
  const [status, setStatus] = useState('')
  const [hits, setHits] = useState<Hit[]>([])
  const marker = useRef<Marker | null>(null)
  const request = useRef<AbortController | null>(null)
  const input = useRef<HTMLInputElement>(null)
  const searchButton = useRef<HTMLButtonElement>(null)
  const layersButton = useRef<HTMLButtonElement>(null)
  const [announcement, setAnnouncement] = useState('')
  const dismiss = useCallback(() => {
    request.current?.abort()
    setPanel(null)
    setStatus('')
    setHits([])
    if (panel === 'layers') layersButton.current?.focus()
    else searchButton.current?.focus()
  }, [panel])
  const form = useRef<HTMLFormElement>(null)
  useEffect(() => {
    const target = form.current
    if (!target || !panel) return
    const close = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      event.stopPropagation()
      dismiss()
    }
    target.addEventListener('keydown', close)
    return () => target.removeEventListener('keydown', close)
  }, [dismiss, panel])
  useEffect(() => () => {
    request.current?.abort()
    marker.current?.remove()
  }, [map])

  function locate(hit: Hit) {
    marker.current?.remove()
    marker.current = new Marker({ color: '#096676' }).setLngLat(hit.center).addTo(map)
    marker.current.getElement().setAttribute('aria-label', hit.label)
    map.jumpTo({ center: hit.center, zoom: hit.zoom })
    dismiss()
    setAnnouncement('Kaart verplaatst naar ' + hit.label)
    setQuery(hit.label)
  }

  async function search() {
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    setPanel('search')
    setHits([])
    setStatus('')
    try {
      const center = parsePosition(query)
      if (center) return locate({ center, label: query, zoom: 16 })
      if (/^[\d\s,.;+-]+$/.test(query) && !/^\d{4}$/.test(query.trim())) {
        setStatus('Gebruik een postcode of breedtegraad, lengtegraad (51.16, 4.98).')
        return
      }
      if (query.trim().length < 2) {
        setStatus('Voer minstens twee tekens in.')
        return
      }
      setStatus('Locaties zoeken…')
      if (!projectId) throw new Error()
      const results = await areasApi.searchLocations(projectId, query.trim(), region)
      if (controller.signal.aborted) return
      setHits(results)
      setStatus(results.length ? (results.length === 1 ? '1 locatie gevonden.' : results.length + ' locaties gevonden.') : 'Geen locatie gevonden. Probeer een straat en gemeente.')
    } catch (error) {
      if (!controller.signal.aborted) setStatus(error instanceof Error && error.message.startsWith('Gebruik') ? error.message : 'Zoekdienst niet bereikbaar. Gebruik coördinaten.')
    }
  }

  return <div role="region" className="gi-locator" aria-label="Kaartbediening" data-panel={panel}
    onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) {
      request.current?.abort()
      setStatus('')
      setPanel(null)
    } }}>
    <span className="sr-only" role="status">{announcement}</span>
    <form ref={form} onSubmit={event => { event.preventDefault(); void search() }}>
      <button type="button" ref={searchButton} aria-expanded={panel === 'search'} aria-label="Locatie zoeken" onClick={() => { setPanel('search'); requestAnimationFrame(() => input.current?.focus()) }}><Search /></button>
      <input maxLength={120} ref={input} aria-label="Adres, gemeente of coördinaten" placeholder="Adres, gemeente of GPS…" value={query} onFocus={() => setPanel('search')}
        onChange={event => { request.current?.abort(); setQuery(event.target.value); setHits([]); setStatus(''); setPanel('search') }} />
      {query && <button type="button" aria-label="Locatie wissen" onClick={() => { request.current?.abort(); marker.current?.remove(); setQuery(''); setAnnouncement('Locatie gewist.'); dismiss() }}><X /></button>}
      <button type="button" ref={layersButton} aria-label="Kaartstijlen" aria-expanded={panel === 'layers'} onClick={() => setPanel(panel === 'layers' ? null : 'layers')}><Layers /></button>
      <button type="button" aria-label="Zoom naar werkgebied" title="Zoom naar werkgebied" onClick={() => { onReset(); setPanel(null) }}><LocateFixed /></button>
      {panel === 'search' && <div>
        <label>Zoekregio
          <select value={region} onChange={event => {
            request.current?.abort()
            setHits([])
            setStatus('')
            setRegion(event.target.value === 'wallonia' ? 'wallonia' : 'flanders_brussels')
          }}>
            <option value="flanders_brussels">Vlaanderen en Brussel</option>
            <option value="wallonia">Wallonië</option>
          </select>
        </label>
        <small>Adres of postcode via {region === 'wallonia' ? 'SPW ICAR' : 'Digitaal Vlaanderen'}. GPS lokaal als 51.16, 4.98. Zoeken verplaatst alleen de kaart.</small>
        <button type="submit">Zoeken</button>
        <span role="status">{status}</span>
        {hits.map((hit, i) => <button key={i} type="button" onClick={() => locate(hit)}>{hit.label}</button>)}
      </div>}
      {panel === 'layers' && <div>
        <strong>{Object.keys(styles).length ? 'Achtergrondkaart' : 'Kaartlagen'}</strong>
        <div className="gi-basemaps">
          {Object.entries(styles).map(([id, name]) => <button key={id} type="button" aria-pressed={active === id} onClick={() => onStyle(id)}><i aria-hidden="true" data-style={id} />{name}</button>)}
        </div>
        {Object.keys(styles).length > 0 && <small role="status">{backgroundNotes[active] ?? '© OpenStreetMap contributors'}</small>}
        {layers.map(({ name, collection, show, alpha, toggle, adjust }) => {
          if (!collection?.features.length || !toggle || !adjust) return null
          return <fieldset key={name}>
            <label><input type="checkbox" checked={show} onChange={event => toggle(event.target.checked)} /> {name}</label>
            <label>Vulling {Math.round(alpha * 100)}%
              <input type="range" min="0" max="1" step="0.01" value={alpha} disabled={!show} onChange={event => adjust(Number(event.target.value))} />
            </label>
            <button type="button" onClick={() => {
              const b = featureCollectionBounds(collection)
              if (b) map.fitBounds([[b.minX, b.minY], [b.maxX, b.maxY]], { padding: 48, maxZoom: 18, duration: 0 })
              dismiss()
            }}>Zoom naar laag {name.toLowerCase()}</button>
          </fieldset>
        })}
      </div>}
    </form>
    {error && <button className="gi-base-error" type="button" onClick={() => onStyle('auto')}><span role="alert">{error}</span><X /></button>}
  </div>
}
