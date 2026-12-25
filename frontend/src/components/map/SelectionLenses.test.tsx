import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import type { CoverageResolveResponse } from '../../types'
import { CoverageLens } from './SelectionLenses'
import { DATA_THEMES } from './mapWorkspaceThemes'

afterEach(cleanup)

const themes = DATA_THEMES.filter(theme => theme.id === 'roads' || theme.id === 'accessibility')
const coverage: CoverageResolveResponse = {
  project_id: 'p', bbox: { minx: 4, miny: 50, maxx: 5, maxy: 51 },
  requested_themes: ['roads'], intersected_zones: ['flanders', 'wallonia'],
  warnings: [], outside_supported_scope: false,
  items: [
    { zone: 'flanders', theme: 'roads', source_names: ['GRB'], materialized_dataset_ids: ['a'], evidence: [], status: 'partial', limitation_message: '' },
    { zone: 'wallonia', theme: 'roads', source_names: ['PICC'], materialized_dataset_ids: [], evidence: [], status: 'partial', limitation_message: '' },
  ],
}

it('groups shared coverage categories per zone without converting absent data to zero', () => {
  expect(themes.length).toBe(2)
  render(<CoverageLens hasSelection themes={themes} coverage={coverage} error={null} loading={false} />)
  expect(screen.getAllByText('Gedeeltelijk gedekt')).toHaveLength(1)
  expect(screen.getAllByText(/geen dataset voor dit kader/)).toHaveLength(1)
  expect(screen.getByText('Vlaanderen')).toBeTruthy()
  expect(screen.getByText('Wallonië')).toBeTruthy()
})

it('suppresses old evidence while loading and on error', () => {
  const view = render(<CoverageLens hasSelection themes={themes} coverage={coverage} error={null} loading />)
  expect(screen.queryByText('GRB')).toBeNull()
  expect(screen.getByRole('status')).toBeTruthy()
  view.rerender(<CoverageLens hasSelection themes={themes} coverage={coverage} error="Bronfout" loading={false} />)
  expect(screen.getByRole('alert').textContent).toBe('Bronfout')
  expect(screen.queryByText('GRB')).toBeNull()
})
