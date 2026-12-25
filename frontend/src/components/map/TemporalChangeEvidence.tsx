import "./temporalEvidence.css"
import { historicalChangeTypes, previewChangeCounts, type HistoricalChangeFilter } from '../../lib/temporalEvidence'
import type { TemporalComparisonResponse } from '../../types'
import { formatObservationDate } from './mapWorkspaceThemes'

const changeNames = { added: 'Nieuw', removed: 'Verdwenen', modified: 'Gewijzigd' } as const

function number(value: number): string {
  return value.toLocaleString('nl-BE')
}

function count(value: number | null | undefined): string {
  return value == null ? 'niet gemeld' : number(value)
}

export function TemporalSnapshotEvidence({ comparison }: { comparison: TemporalComparisonResponse }) {
  return (
    <section className="geo-temporal-evidence" aria-label="Bronnen van de vergelijking">
      {([['Van', comparison.earlier], ['Naar', comparison.later]] as const).map(([label, snapshot]) => (
        <div key={label}>
          <span>{label} · <time dateTime={snapshot.observed_at}>{formatObservationDate(snapshot.observed_at)}</time></span>
          <strong>{snapshot.name}</strong>
          <small>{snapshot.source_version ? `Bronversie ${snapshot.source_version}` : 'Geen bronversie gemeld'}</small>
        </div>
      ))}
    </section>
  )
}

export function TemporalChangeControls({
  comparison, filter, onSelect,
}: {
  comparison: TemporalComparisonResponse
  filter: HistoricalChangeFilter
  onSelect: (filter: HistoricalChangeFilter) => void
}) {
  if (!comparison.object_changes.available) {
    return <p className="geo-temporal-preview-note">Deze vergelijking bevat metingen, maar geen objectwijzigingen om op de kaart te tonen.</p>
  }
  const counts = previewChangeCounts(comparison)
  const totals = {
    added: comparison.object_changes.added_count,
    removed: comparison.object_changes.removed_count,
    modified: comparison.object_changes.modified_count,
  }
  const shown = filter === 'all' ? Object.values(counts).reduce((total, value) => total + value, 0) : counts[filter]
  const scope = filter === 'all' ? 'alle typen' : changeNames[filter].toLocaleLowerCase('nl-BE')

  return (
    <div className="geo-temporal-change-controls">
      <div role="group" aria-label="Objectwijzigingen op de kaart">
        <button type="button" aria-pressed={filter === 'all'} onClick={() => onSelect('all')}>Alles</button>
        {historicalChangeTypes.map((kind) => (
          <button type="button" key={kind} aria-pressed={filter === kind} onClick={() => onSelect(kind)}>
            <i aria-hidden="true" className={`geo-legend-${kind}`} />
            {changeNames[kind]} <strong>{count(totals[kind])}</strong>
          </button>
        ))}
      </div>
      <p role="status">{shown === 0
        ? `Geen kaartobjecten in de voorvertoning (${scope}).`
        : `${number(shown)} objecten in de kaartvoorvertoning (${scope}).`} De aantallen bij de filters gelden voor de hele selectie.</p>
    </div>
  )
}
