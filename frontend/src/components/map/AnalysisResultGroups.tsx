import { useState, type ReactElement } from 'react'

const groups = {
  measured: 'Metingen',
  empty: 'Bevestigd leeg',
  failed: 'Bronfouten',
  gap: 'Dekkingshiaten',
  pending: 'In afwachting',
  unsupported: 'Niet ondersteund in deze zones',
} as const

type ResultKind = keyof typeof groups
export interface AnalysisRow { kind: ResultKind; content: ReactElement }

export function resultRow(kind: ResultKind, content: ReactElement): AnalysisRow {
  return { kind, content }
}

export function AnalysisResultGroups({ rows, bulk }: { rows: AnalysisRow[]; bulk: boolean }) {
  const [selected, setSelected] = useState<ResultKind | 'all'>('all')
  if (!bulk) return <>{rows.map((row) => row.content)}</>

  const categories = (Object.keys(groups) as ResultKind[]).map((kind) => ({
    kind, label: groups[kind], entries: rows.filter((row) => row.kind === kind),
  })).filter((group) => group.entries.length)
  const filter = categories.some((group) => group.kind === selected) ? selected : 'all'
  return (
    <>
      {categories.length > 1 && <div className="geo-result-filters" role="group" aria-label="Bronresultaten filteren">
        <button type="button" aria-pressed={filter === 'all'} onClick={() => setSelected('all')}>Alles</button>
        {categories.map(({ kind, label, entries }) => (
          <button type="button" key={kind} aria-pressed={filter === kind} onClick={() => setSelected(kind)}>
            {label} <span>{entries.length}</span>
          </button>
        ))}
      </div>}
      {categories.filter((group) => filter === 'all' || group.kind === filter).map(({ kind, label, entries }) => (
        <section key={kind} className="geo-outcome-group" data-result-kind={kind} aria-label={label}>
          <h5>{label} <span>{entries.length}</span></h5>
          {entries.map((row) => row.content)}
        </section>
      ))}
    </>
  )
}
