import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import type { CoverageResolveResponse } from '../../types'
import { SelectionCoverageBadge } from './SelectionCoverageBadge'

const coverage: CoverageResolveResponse = {
  project_id: 'p',
  bbox: { minx: 4, miny: 50, maxx: 5, maxy: 51 },
  requested_themes: ['roads', 'buildings'],
  intersected_zones: ['wallonia', 'flanders'],
  outside_supported_scope: false,
  selection_coverage: { roads: 'partial', buildings: 'full' },
  items: [],
  warnings: [],
}

afterEach(cleanup)

describe('selection coverage', () => {
  it('distinguishes confirmed partial from full for the same rectangle', () => {
    const { rerender } = render(<SelectionCoverageBadge coverage={coverage} theme="roads" loading={false} />)
    expect(screen.getByRole('status').textContent).toContain('Gedeeltelijke brondekking')
    rerender(<SelectionCoverageBadge coverage={coverage} theme="buildings" loading={false} />)
    expect(screen.getByRole('status').textContent).toContain('Volledige brondekking')
  })

  it('does not re-use the previous result while resolving or infer coverage from a legacy response', () => {
    const { rerender } = render(<SelectionCoverageBadge coverage={coverage} theme="roads" loading />)
    expect(screen.getByRole('status').textContent).toContain('Brondekking controleren')
    rerender(<SelectionCoverageBadge coverage={{ ...coverage, selection_coverage: undefined }} theme="roads" loading={false} />)
    expect(screen.getByRole('status').textContent).toContain('Brondekking niet bevestigd')
  })
})
