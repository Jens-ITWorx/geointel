import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { AnalysisResultGroups, resultRow } from './AnalysisResultGroups'

describe('bulk rectangle results', () => {
  it('orders measurements first and filters each outcome independently for a mixed theme', () => {
    const rows = [
      resultRow('gap', <p key="gap">Bodem · Brussel · gedeeltelijk</p>),
      resultRow('failed', <p key="failed">Bodem · Vlaamse bronfout</p>),
      resultRow('empty', <p key="empty">Landbouw · SIGEC · 0 objecten</p>),
      resultRow('measured', <p key="measured">Bodem · Wallonië · 56 ha</p>),
    ]
    const { rerender } = render(<AnalysisResultGroups rows={rows} bulk />)
    expect(screen.getAllByRole('region').map((group) => group.getAttribute('aria-label'))).toEqual([
      'Metingen', 'Bevestigd leeg', 'Bronfouten', 'Dekkingshiaten',
    ])
    const filters = screen.getByRole('group', { name: 'Bronresultaten filteren' })
    const errors = within(filters).getByRole('button', { name: 'Bronfouten 1' })
    fireEvent.click(errors)
    expect(errors.getAttribute('aria-pressed')).toBe('true')
    expect(screen.queryByText(/56 ha/)).toBeNull()
    expect(screen.getByText(/Vlaamse bronfout/)).toBeTruthy()
    fireEvent.click(within(filters).getByRole('button', { name: 'Bevestigd leeg 1' }))
    expect(screen.getByText(/0 objecten/)).toBeTruthy()
    expect(screen.queryByText(/Vlaamse bronfout/)).toBeNull()
    fireEvent.click(within(filters).getByRole('button', { name: 'Alles' }))
    expect(screen.getByText(/56 ha/)).toBeTruthy()
    rerender(<AnalysisResultGroups rows={rows} bulk={false} />)
    expect(screen.queryByRole('group', { name: 'Bronresultaten filteren' })).toBeNull()
    expect(screen.getByText(/56 ha/)).toBeTruthy()
  })
})
