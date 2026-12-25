import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { LiveAnalysisJourney, resolveJourneySources, resolveLiveAnalysisJourney } from './LiveAnalysisJourney'

const baseState = {
  selectionMode: false,
  hasSelection: false,
  sourceLoading: false,
  sourceReady: false,
  processing: false,
  validating: false,
  hasResult: false,
  verified: false,
  error: null,
}

describe('resolveJourneySources', () => {
  const coverage = {
    outside_supported_scope: false,
    intersected_zones: ['flanders', 'wallonia'],
    items: ['flanders', 'wallonia'].map((zone) => ({ zone, theme: 'roads', status: 'operational' as const })),
  }
  const input = {
    themes: ['roads'], coverage, loading: false, coverageFailed: false, acquisitionFailed: false,
  }

  it('requires current coverage for every requested zone and theme', () => {
    expect(resolveJourneySources(input).sourceReady).toBe(true)
    expect(resolveJourneySources({ ...input, coverage: null }).sourceReady).toBe(false)
    expect(resolveJourneySources({ ...input, loading: true }).sourceReady).toBe(false)
    expect(resolveJourneySources({ ...input, themes: [] }).sourceReady).toBe(false)
    expect(resolveJourneySources({ ...input, themes: ['roads', 'buildings'] }).sourceReady).toBe(false)
    expect(resolveJourneySources({ ...input, coverage: { ...coverage, items: coverage.items.slice(1) } }).sourceReady).toBe(false)
    expect(resolveJourneySources({ ...input, coverage: { ...coverage, outside_supported_scope: true } }).sourceReady).toBe(false)
    expect(resolveJourneySources({ ...input, coverage: { ...coverage, intersected_zones: [] } }).sourceReady).toBe(false)
  })

  it('shows a pending coverage check even before the first theme is selected', () => {
    const selection = { ...input, themes: [], coverage: null }
    expect(resolveJourneySources({ ...selection, loading: true }).sourceLabel).toBe('Bronnen controleren…')
    expect(resolveJourneySources({ ...selection, loading: false }).sourceLabel).toBe('Kies thema’s')
  })

  it.each(['partial', 'not_configured', 'unsupported'] as const)('reports incomplete coverage for %s', (status) => {
    const items = [coverage.items[0], { ...coverage.items[1], status }]
    expect(resolveJourneySources({ ...input, coverage: { ...coverage, items } })).toMatchObject({
      sourceReady: false, sourceFailed: false, sourceLabel: 'Onvolledige brondekking',
    })
  })

  it('keeps verified partial results visible without claiming full coverage', () => {
    for (const failure of [{ acquisitionFailed: true }, { coverageFailed: true }]) {
      const source = resolveJourneySources({ ...input, ...failure })
      expect(source).toMatchObject({ sourceReady: false, sourceFailed: true })
      const view = resolveLiveAnalysisJourney({ ...baseState, ...source, hasSelection: true, hasResult: true, verified: true })
      expect(view.status).not.toBe('complete')
      expect(view.steps).toEqual(['complete', 'error', 'complete', 'active'])
    }
  })
})

describe('resolveLiveAnalysisJourney', () => {
  it('follows real workflow state without assuming completion', () => {
    expect(resolveLiveAnalysisJourney(baseState).currentLabel).toBe('Selecteer')
    expect(resolveLiveAnalysisJourney({ ...baseState, hasSelection: true, sourceLoading: true }).currentLabel).toBe('Bronnen')
    expect(resolveLiveAnalysisJourney({ ...baseState, hasSelection: true, sourceReady: true, processing: true }).currentLabel).toBe('Verwerk')
    expect(resolveLiveAnalysisJourney({ ...baseState, hasSelection: true, sourceReady: true, hasResult: true }).currentLabel).toBe('Controleer')
    expect(resolveLiveAnalysisJourney({ ...baseState, hasSelection: true, sourceReady: true, hasResult: true, verified: true }).status).toBe('complete')
  })

  it('marks the reached stage as failed', () => {
    const view = resolveLiveAnalysisJourney({
      ...baseState,
      hasSelection: true,
      sourceReady: true,
      processing: true,
      error: 'Bron tijdelijk niet beschikbaar.',
    })
    expect(view.status).toBe('error')
    expect(view.steps[2]).toBe('error')
  })

  it('keeps processing while a batch yields results and only accepts verification when finished', () => {
    const result = { ...baseState, hasSelection: true, sourceReady: true, hasResult: true }
    const pending = resolveLiveAnalysisJourney({ ...result, processing: true, verified: true })
    expect(pending.status).toBe('running')
    expect(pending.steps).toEqual(['complete', 'complete', 'active', 'waiting'])
    expect(resolveLiveAnalysisJourney({ ...result, validating: true, verified: true }).status).toBe('running')
    expect(resolveLiveAnalysisJourney({ ...result, sourceLoading: true, verified: true }).steps[1]).toBe('active')
    expect(resolveLiveAnalysisJourney({ ...result, hasSelection: false, verified: true }).currentIndex).toBe(0)
    expect(resolveLiveAnalysisJourney({ ...result, hasResult: false, verified: true }).status).not.toBe('complete')
  })
})

describe('LiveAnalysisJourney', () => {
  it('accepts a confirmed empty result for review without claiming a QA check', () => {
    const { container, unmount } = render(
      <LiveAnalysisJourney {...baseState} hasSelection sourceReady hasResult
        selectionLabel="Vrije selectie" sourceLabel="Dekking bevestigd"
        statusMessage="Klaar om de selectie te verwerken" resultLabel="Geen objecten" />,
    )
    expect(container.querySelector('[aria-current="step"]')?.textContent).toBe('Controleer')
    expect(container.textContent).toContain('Resultaat wacht op controle')
    expect(container.textContent).not.toContain('Klaar om de selectie te verwerken')
    unmount()
  })

  it('announces verified evidence only when verification exists', () => {
    render(
      <LiveAnalysisJourney
        {...baseState}
        hasSelection
        sourceReady
        hasResult
        verified
        selectionLabel="Vrije kaartselectie"
        sourceLabel="Gebouwen"
        statusMessage="Analyse voltooid"
        resultLabel="Kwaliteitsbewijs beschikbaar"
      />,
    )
    expect(screen.getAllByText('Kwaliteitsbewijs beschikbaar')).toHaveLength(2)
    expect(screen.getByTestId('live-analysis-journey').getAttribute('data-stage')).toBe('controleer')
  })
})
