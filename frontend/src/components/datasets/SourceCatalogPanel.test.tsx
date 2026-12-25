import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import type { DatasetCreateResponse } from '../../types'
import { SourceCatalogPanel } from './SourceCatalogPanel'

afterEach(cleanup)

it('distinguishes partial availability and filters only ready datasets', () => {
  const ready = {
    id: 'one', name: 'Geel', source_name: 'grb', reference_layer_name: 'buildings',
    observed_at: '2025-01-01', status: 'ready',
  } as DatasetCreateResponse
  render(<SourceCatalogPanel datasets={[ready, { ...ready, id: 'two', name: 'Mol', status: 'failed' }]} />)
  expect(screen.getAllByText('Deels ingeladen').length).toBeGreaterThan(0)
  const search = screen.getByRole('searchbox')
  fireEvent.change(search, { target: { value: 'Mol' } })
  expect(screen.getByText('0 van 1 gegevenssets')).toBeTruthy()
  fireEvent.change(search, { target: { value: '2025' } })
  expect(screen.getByText('1 van 1 gegevenssets')).toBeTruthy()
})
