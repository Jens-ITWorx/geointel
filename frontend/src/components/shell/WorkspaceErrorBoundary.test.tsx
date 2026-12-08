import { useState } from 'react'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { WorkspaceErrorBoundary } from './WorkspaceErrorBoundary'

function Struikelt({ gooi }: { gooi: boolean }): JSX.Element {
  if (gooi) {
    throw new Error('checks is undefined')
  }
  return <p>werkblad staat</p>
}

describe('WorkspaceErrorBoundary', () => {
  afterEach(() => cleanup())

  it('houdt de schil overeind en biedt een nieuwe poging aan', () => {
    // React logt de gevangen fout zelf ook; die ruis hoort niet in de uitvoer.
    const stil = vi.spyOn(console, 'error').mockImplementation(() => {})

    function Proef(): JSX.Element {
      const [gooi, setGooi] = useState(true)
      return (
        <div>
          <button type="button" onClick={() => setGooi(false)}>herstel de bron</button>
          <WorkspaceErrorBoundary resetKey="ai" label="Beeldanalyse">
            <Struikelt gooi={gooi} />
          </WorkspaceErrorBoundary>
        </div>
      )
    }

    render(<Proef />)

    // De fout is opgevangen: de melding staat er, de schil eromheen ook.
    expect(screen.getByTestId('workspace-error')).toBeTruthy()
    expect(screen.getByText('Beeldanalyse kon niet worden getoond')).toBeTruthy()
    expect(screen.getByText('checks is undefined')).toBeTruthy()
    expect(screen.getByRole('button', { name: /herstel de bron/i })).toBeTruthy()

    // Na herstel van de oorzaak brengt "Opnieuw proberen" het werkblad terug.
    fireEvent.click(screen.getByRole('button', { name: /herstel de bron/i }))
    fireEvent.click(screen.getByRole('button', { name: /opnieuw proberen/i }))
    expect(screen.getByText('werkblad staat')).toBeTruthy()

    stil.mockRestore()
  })

  it('wist de fout zodra de gebruiker naar een ander werkblad gaat', () => {
    const stil = vi.spyOn(console, 'error').mockImplementation(() => {})

    const { rerender } = render(
      <WorkspaceErrorBoundary resetKey="ai" label="Beeldanalyse">
        <Struikelt gooi />
      </WorkspaceErrorBoundary>,
    )
    expect(screen.getByTestId('workspace-error')).toBeTruthy()

    rerender(
      <WorkspaceErrorBoundary resetKey="map" label="Kaart">
        <Struikelt gooi={false} />
      </WorkspaceErrorBoundary>,
    )
    expect(screen.getByText('werkblad staat')).toBeTruthy()
    expect(screen.queryByTestId('workspace-error')).toBeNull()

    stil.mockRestore()
  })
})
