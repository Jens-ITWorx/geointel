import { cleanup, render } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useDeferredBackground } from './useDeferredBackground'

function Blok(): JSX.Element {
  const ref = useDeferredBackground<HTMLDivElement>()
  return <div data-testid="blok" ref={ref} />
}

describe('useDeferredBackground', () => {
  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
  })

  it('zet de achtergrond pas wanneer het blok in beeld komt', () => {
    type Terugroep = (invoeren: { isIntersecting: boolean }[]) => void
    const waarnemers: { melden: Terugroep }[] = []
    const disconnect = vi.fn()
    vi.stubGlobal('IntersectionObserver', class {
      melden: Terugroep
      constructor(terugroep: Terugroep) {
        this.melden = terugroep
        waarnemers.push(this)
      }
      observe() {}
      disconnect = disconnect
    })
    const meldIntersectie = (invoeren: { isIntersecting: boolean }[]) => {
      for (const w of waarnemers) w.melden(invoeren)
    }

    const { getByTestId } = render(<Blok />)
    expect(getByTestId('blok').getAttribute('data-achtergrond')).toBeNull()

    meldIntersectie([{ isIntersecting: false }])
    expect(getByTestId('blok').getAttribute('data-achtergrond')).toBeNull()

    meldIntersectie([{ isIntersecting: true }])
    expect(getByTestId('blok').getAttribute('data-achtergrond')).toBe('geladen')
    // Eenmaal geladen hoeft er niet verder gekeken te worden.
    expect(disconnect).toHaveBeenCalled()
  })

  it('zet de achtergrond meteen wanneer de browser niet kan waarnemen', () => {
    vi.stubGlobal('IntersectionObserver', undefined)
    const { getByTestId } = render(<Blok />)
    // Liever een afbeelding te vroeg dan een leeg vlak dat nooit vult.
    expect(getByTestId('blok').getAttribute('data-achtergrond')).toBe('geladen')
  })
})
