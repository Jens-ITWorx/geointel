import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import type { CoverageResolveResponse } from '../../types'
import { CoverageLens } from './SelectionLenses'
import type { DataTheme } from './mapWorkspaceThemes'

afterEach(cleanup)

it('keeps verified whole-area coverage distinct from zones and clears it when the scope changes', () => {
  const themes = [{ id: 'roads', label: 'Wegen' }] as DataTheme[]
  const coverage: CoverageResolveResponse = {
    project_id: 'p',
    bbox: { minx: 4, miny: 50, maxx: 5, maxy: 51 },
    requested_themes: ['roads'],
    intersected_zones: ['wallonia', 'flanders'],
    outside_supported_scope: false,
    selection_coverage: { roads: 'partial' },
    items: [],
    warnings: [],
  }
  const { rerender } = render(<CoverageLens coverage={coverage} hasSelection loading={false} error={null} themes={themes} />)
  const summary = screen.getByRole('region', { name: 'Brondekking van de volledige selectie' })
  expect(within(summary).getByRole('status').textContent).toContain('Gedeeltelijke brondekking')
  expect(screen.getAllByText('Wegen · Dekking onbekend')).toHaveLength(2)
  rerender(<CoverageLens coverage={null} hasSelection loading error={null} themes={themes} />)
  expect(screen.queryByRole('region', { name: 'Brondekking van de volledige selectie' })).toBeNull()
  expect(screen.getByRole('status').textContent).toContain('Bronnen per zone controleren')
  rerender(<CoverageLens coverage={{ ...coverage, selection_coverage: undefined }} hasSelection loading={false} error={null} themes={themes} />)
  expect(screen.getByRole('status').textContent).toContain('Brondekking niet bevestigd')
})
