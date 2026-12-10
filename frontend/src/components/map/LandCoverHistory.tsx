import { useState } from 'react'
import { externalApi } from '../../services/api/external'
import type { CoverageResolveResponse, LandCoverHistoryResponse } from '../../types'
import { StatusNotice } from '../status/StatusNotice'

const hectares = new Intl.NumberFormat('nl-BE', { maximumFractionDigits: 2 })

export function LandCoverHistory({ projectId, bbox, areaId }: {
  projectId: string
  bbox: CoverageResolveResponse['bbox']
  areaId?: string
}) {
  const [result, setResult] = useState<LandCoverHistoryResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  async function compare() {
    setLoading(true)
    setError(null)
    setResult(null)
    try {
      setResult(await externalApi.compareLandCoverHistory(projectId, bbox, areaId))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Landbedekkingshistoriek kon niet worden vergeleken.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="coverage-status-item">
      <button className="secondary-action" type="button" onClick={compare} disabled={loading}>
        Vergelijk landbedekking 2018–2021
      </button>
      {loading ? <p role="status">Bronrasters worden vergeleken…</p> : null}
      {error ? <StatusNotice kind="error" variant="inline" message={error} /> : null}
      {result ? (
        <>
          <p role="status">
            {hectares.format(result.changed_cells / 100)} ha met een andere klasse.
            {' '}{hectares.format(result.comparable_cells / 100)} van {hectares.format(result.selection_cells / 100)} ha vergelijkbaar.
          </p>
          <table>
            <caption>Oppervlakte per landbedekkingsklasse</caption>
            <thead><tr><th scope="col">Klasse</th><th scope="col">2018 (ha)</th><th scope="col">2021 (ha)</th></tr></thead>
            <tbody>{result.classes.map((row) => (
              <tr key={row.code}>
                <th scope="row">{row.label}</th>
                <td>{hectares.format(row.area_2018_ha)}</td>
                <td>{hectares.format(row.area_2021_ha)}</td>
              </tr>
            ))}</tbody>
          </table>
          {result.selection_warning ? <p>{result.selection_warning}</p> : null}
          <p>{result.limitation}</p>
          <details>
            <summary>Bronbewijs</summary>
            <p>{result.attribution}</p>
            {result.sources.map((source) => (
              <p key={source.year}>
                <a href={source.doi} target="_blank" rel="noreferrer">CLCplus {source.year}</a>
                {' · '}SHA-256 van het rastervenster <code style={{ overflowWrap: 'anywhere' }}>{source.window_sha256}</code>
              </p>
            ))}
          </details>
        </>
      ) : null}
    </div>
  )
}
