import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, describe, expect, it } from 'vitest'
import { historicalChangeOverlay, temporalEvidenceMatches, type HistoricalChangeFilter } from '../../lib/temporalEvidence'
import type { TemporalComparisonResponse } from '../../types'
import { TemporalChangeControls, TemporalSnapshotEvidence } from './TemporalChangeEvidence'

const bbox = { min_x: 4, min_y: 50, max_x: 5, max_y: 51 }
const evidence = {
  earlier: { id: 'old', name: 'Gebouwen 2018', observed_at: '2018-01-01', source_version: '2018-a' },
  later: { id: 'new', name: 'Gebouwen 2021', observed_at: '2021-01-01', source_version: '2021-b' },
  selection_bbox: bbox,
  selection_area_id: 'aoi-1',
  object_changes: { available: true, added_count: 600, removed_count: 2, modified_count: 0 },
  geojson: {
    type: 'FeatureCollection',
    features: [
      { type: 'Feature', id: 'roof-7', properties: { change_type: 'added' }, geometry: { type: 'Point', coordinates: [4.1, 50.2] } },
      { type: 'Feature', id: 'baseline-point', properties: {}, geometry: { type: 'Point', coordinates: [4.2, 50.3] } },
    ],
  },
} as unknown as TemporalComparisonResponse

afterEach(cleanup)

describe('historical analysis evidence', () => {
  it('does not stretch an analysis to a different box, saved polygon or snapshot pair', () => {
    expect(temporalEvidenceMatches(evidence, 'old', 'new', bbox, 'aoi-1')).toBe(true)
    expect(temporalEvidenceMatches(evidence, 'old', 'new', bbox, null)).toBe(false)
    expect(temporalEvidenceMatches(evidence, 'old', 'new', { ...bbox, min_y: 50.1 }, 'aoi-1')).toBe(false)
    expect(temporalEvidenceMatches(evidence, 'first', 'new', bbox, 'aoi-1')).toBe(false)
  })

  it('keeps whole-result counts while filtering the bounded real change preview', () => {
    function TestSurface() {
      const [filter, select] = useState<HistoricalChangeFilter>('all')
      const overlay = historicalChangeOverlay(evidence, filter)
      return <>
        <TemporalSnapshotEvidence comparison={evidence} />
        <TemporalChangeControls comparison={evidence} filter={filter} onSelect={select} />
        <output aria-label="Kaartlaag">{overlay?.features.map((feature) => String(feature.id)).join(',') ?? 'lege kaartlaag'}</output>
      </>
    }
    render(<TestSurface />)
    const sources = screen.getByRole('region', { name: 'Bronnen van de vergelijking' })
    expect(within(sources).getByText('Bronversie 2018-a')).toBeTruthy()
    expect(within(sources).getByText('Bronversie 2021-b')).toBeTruthy()
    expect(screen.getByLabelText('Kaartlaag').textContent).toBe('roof-7')
    const removed = screen.getByRole('button', { name: 'Verdwenen 2' })
    fireEvent.click(removed)
    expect(removed.getAttribute('aria-pressed')).toBe('true')
    expect(screen.getByText('Geen kaartobjecten in de voorvertoning (verdwenen). De aantallen bij de filters gelden voor de hele selectie.')).toBeTruthy()
    expect(screen.getByLabelText('Kaartlaag').textContent).toBe('lege kaartlaag')
    fireEvent.click(screen.getByRole('button', { name: 'Nieuw 600' }))
    expect(screen.getByLabelText('Kaartlaag').textContent).toBe('roof-7')
    expect(evidence.geojson.features).toHaveLength(2)
  })
})
