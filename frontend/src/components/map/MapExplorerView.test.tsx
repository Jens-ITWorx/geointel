import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ResultsPanelDismiss } from './MapExplorerView'

vi.mock('../GeoMap', () => ({ default: () => null }))

afterEach(() => cleanup())

describe('ResultsPanelDismiss', () => {
  it('offers an explicit mobile-safe way to close the results drawer', () => {
    const onClose = vi.fn()

    render(<ResultsPanelDismiss onClose={onClose} />)
    fireEvent.click(screen.getByRole('button', { name: 'Resultatenpaneel sluiten' }))

    expect(onClose).toHaveBeenCalledOnce()
  })
})
