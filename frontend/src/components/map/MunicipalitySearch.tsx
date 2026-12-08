import { useEffect, useRef, useState } from 'react'
import { MapPin, Search, X } from 'lucide-react'
import { areasApi } from '../../services/api/areas'
import type { AreaRead, MunicipalitySearchItem } from '../../types'

interface MunicipalitySearchProps {
  projectId: string | null
  activeArea: AreaRead | null
  disabled?: boolean
  onActivate: (niscode: string) => Promise<AreaRead | null>
}

function areaDisplayName(area: AreaRead | null): string | null {
  return area?.name.replace(/^Gemeente\s+/i, '').replace(/\s+-\s+NIS\s+\d+$/i, '') ?? null
}

export function MunicipalitySearch({ projectId, activeArea, disabled = false, onActivate }: MunicipalitySearchProps): JSX.Element {
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<MunicipalitySearchItem[]>([])
  const [searching, setSearching] = useState(false)
  const [activatingCode, setActivatingCode] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const searchSequence = useRef(0)
  const activeMunicipality = areaDisplayName(activeArea)

  useEffect(() => {
    const normalized = query.trim()
    const requestId = ++searchSequence.current
    if (!projectId || normalized.length < 2) {
      setResults([])
      setSearching(false)
      setError(null)
      return
    }
    setSearching(true)
    setError(null)
    const timeout = window.setTimeout(() => {
      void areasApi.searchMunicipalities(projectId, normalized)
        .then((response) => {
          if (requestId === searchSequence.current) setResults(response.items)
        })
        .catch((caught: unknown) => {
          if (requestId === searchSequence.current) setError(caught instanceof Error ? caught.message : 'Gemeenten zoeken is niet gelukt')
        })
        .finally(() => {
          if (requestId === searchSequence.current) setSearching(false)
        })
    }, 220)
    return () => window.clearTimeout(timeout)
  }, [projectId, query])

  const activate = async (municipality: MunicipalitySearchItem) => {
    setActivatingCode(municipality.niscode)
    setError(null)
    const area = await onActivate(municipality.niscode)
    if (area) {
      setQuery('')
      setResults([])
    } else {
      setError('De officiële gemeentegrens kon niet worden geactiveerd.')
    }
    setActivatingCode(null)
  }

  return (
    <section className="municipality-search" aria-label="Optioneel een gemeente zoeken">
      <div className="municipality-search-copy">
        <span className="municipality-shortcut"><MapPin aria-hidden="true" /> Snelkeuze</span>
        <div>
          <strong>Ga naar een gemeente <small>optioneel</small></strong>
          <p>Zoek een officiële grens, of teken straks vrij op de kaart.</p>
        </div>
      </div>
      <div className="municipality-search-control">
        <label>
          <span className="sr-only">Zoek op gemeentenaam of NIS-code</span>
          <Search aria-hidden="true" />
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Gemeentenaam of NIS-code"
            disabled={disabled || !projectId}
            autoComplete="off"
            data-testid="municipality-search-input"
          />
          {query ? <button type="button" className="municipality-search-clear" onClick={() => setQuery('')} aria-label="Zoekterm wissen"><X aria-hidden="true" /></button> : null}
        </label>
        {query.trim().length >= 2 ? (
          <div className="municipality-search-results" aria-label="Gevonden gemeenten">
            {searching ? <p role="status">Gemeenten zoeken…</p> : null}
            {!searching && results.length === 0 && !error ? <p>Geen officiële gemeente gevonden.</p> : null}
            {results.map((municipality) => (
              <button key={municipality.niscode} type="button" onClick={() => void activate(municipality)} disabled={activatingCode !== null}>
                <span><strong>{municipality.name}</strong><small>NIS {municipality.niscode}</small></span>
                <em>{activatingCode === municipality.niscode ? 'Laden…' : 'Gebruik grens'}</em>
              </button>
            ))}
            {error ? <p className="error" role="alert">{error}</p> : null}
          </div>
        ) : null}
      </div>
      <div className="municipality-search-status">
        <span>Actief werkgebied</span>
        <strong>{activeMunicipality ?? (activeArea?.name || 'Vrije kaartselectie')}</strong>
      </div>
    </section>
  )
}
