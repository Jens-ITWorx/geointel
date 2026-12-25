import { cleanup, fireEvent, render, renderHook, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { BrusselsProfileDetails, ResultsPanelDismiss, useRevealNewQualityEvidence, SavedMapAreaSelect, ScopedVectorSourcePicker, ProductZoneCoverageStatus } from './MapExplorerView'
import { productZoneCoverage } from './mapWorkspaceUtils'
import type { DatasetCreateResponse } from '../../types'

vi.mock('../GeoMap', () => ({ default: () => null }))

afterEach(() => cleanup())

describe('BrusselsProfileDetails', () => {
  it('shows the observed range for the selected profile and links the official sheet', () => {
    const url = 'https://app.bruxellesenvironnement.be/geodata/water/atlas/MOL_2183_profil.pdf'
    const { rerender } = render(<BrusselsProfileDetails properties={{
      date_session: '14/01/2015 - 16/06/2015',
      z_min: 24.405,
      z_max: 25.335,
      profile_pdf_url: url,
    }} />)
    expect(screen.getByText('14/01/2015 - 16/06/2015')).toBeDefined()
    expect(screen.getByText('24,405')).toBeDefined()
    expect(screen.getByText('25,335')).toBeDefined()
    expect(screen.getByRole('link', { name: 'Bronprofiel bij Leefmilieu Brussel' }).getAttribute('href')).toBe(url)

    rerender(<BrusselsProfileDetails properties={{ profile_pdf_url: 'https://example.com/profile.pdf' }} />)
    expect(screen.queryByRole('link')).toBeNull()
  })
})

describe('ResultsPanelDismiss', () => {
  it('offers an explicit mobile-safe way to close the results drawer', () => {
    const onClose = vi.fn()

    render(<ResultsPanelDismiss onClose={onClose} />)
    fireEvent.click(screen.getByRole('button', { name: 'Resultatenpaneel sluiten' }))

    expect(onClose).toHaveBeenCalledOnce()
  })
})


describe('SavedMapAreaSelect', () => {
  it('keeps the active area and selects another saved area through the shared callback', () => {
    const onSelectArea = vi.fn()
    render(
      <SavedMapAreaSelect
        areas={[{ id: 'wallonia', name: 'Wallonia' }, { id: 'boundary', name: 'RC Golden - language boundary' }]}
        selectedAreaId="wallonia"
        disabled={false}
        onSelectArea={onSelectArea}
      />,
    )

    const select = screen.getByRole('combobox', { name: 'Bewaard werkgebied' })
    expect((select as HTMLSelectElement).value).toBe('wallonia')
    fireEvent.change(select, { target: { value: 'boundary' } })
    expect(onSelectArea).toHaveBeenCalledWith('boundary')
  })
})

describe('ScopedVectorSourcePicker', () => {
  it.each([
    ['roads', 'Wegenbron op kaart', 'wegen'],
    ['buildings', 'Gebouwenbron op kaart', 'gebouwen'],
  ] as const)('switches the %s authority and shows incomplete coverage', (themeId, label, layerName) => {
    const flanders: DatasetCreateResponse = {
      id: 'flanders',
      project_id: 'project',
      name: 'GRB',
      dataset_type: 'vector',
      source: 'grb',
      source_name: 'grb',
      status: 'ready',
      provenance_status: 'complete',
      source_metadata: {
        aoi_vector_layer_complete: true,
        aoi_vector_coverage_zone: 'flanders',
        theme: themeId,
      },
    }
    const wallonia = {
      ...flanders,
      id: 'wallonia',
      name: 'PICC',
      source: 'spw_picc',
      source_name: 'spw_picc',
      source_metadata: { ...flanders.source_metadata, aoi_vector_coverage_zone: 'wallonia' },
    }
    const onSelect = vi.fn()
    const picker = (layers: DatasetCreateResponse[]) => (
      <ScopedVectorSourcePicker
        themeId={themeId}
        layers={layers}
        zones={['flanders', 'wallonia']}
        activeDatasetId="flanders"
        onSelect={onSelect}
      />
    )
    const { rerender } = render(picker([flanders, wallonia]))
    const select = screen.getByRole('combobox', { name: label })
    expect((select as HTMLSelectElement).value).toBe('flanders')
    expect(screen.getByRole('option', { name: 'Wallonië · SPW PICC' })).toBeDefined()
    fireEvent.change(select, { target: { value: 'wallonia' } })
    expect(onSelect).toHaveBeenCalledWith(wallonia)
    expect(screen.getByRole('status').textContent).toBe(`Afzonderlijke ${layerName}lagen per bevoegde bron.`)

    rerender(picker([flanders]))
    expect(screen.getByRole('status').textContent).toBe(
      `Gedeeltelijke ${layerName}dekking. Geen gepubliceerde ${layerName}laag voor Wallonië.`,
    )

    rerender(picker([]))
    expect(screen.queryByRole('combobox', { name: label })).toBeNull()
    expect(screen.getByRole('status').textContent).toBe(`Geen gepubliceerde ${layerName}laag voor Vlaanderen, Wallonië.`)
  })
})

it('announces actual coverage and clears old zones when coverage is unavailable', () => {
  const { rerender } = render(<ProductZoneCoverageStatus sourceZoneCoverage={productZoneCoverage(['flanders'], { intersected_zones: ['flanders', 'wallonia'], outside_supported_scope: false })} />)
  expect(screen.getByRole('status').textContent).toMatch(/Gedeeltelijke bronzonedekking.*Walloni/)
  rerender(<ProductZoneCoverageStatus sourceZoneCoverage={productZoneCoverage(['flanders'], null)} />)
  expect(screen.getByRole('status').textContent).toBe('Bronzonedekking niet bevestigd')
})

describe('useRevealNewQualityEvidence', () => {
  const evidence = (): GeoJSON.FeatureCollection => ({ type: 'FeatureCollection', features: [] })

  it('opens the review lens only when a different evidence layer arrives', () => {
    const onNewEvidence = vi.fn()
    const first = evidence()
    const { rerender } = renderHook(({ value }) => useRevealNewQualityEvidence(value, onNewEvidence), {
      initialProps: { value: null as GeoJSON.FeatureCollection | null },
    })
    expect(onNewEvidence).not.toHaveBeenCalled()

    rerender({ value: first })
    expect(onNewEvidence).toHaveBeenCalledOnce()

    rerender({ value: first })
    rerender({ value: null })
    expect(onNewEvidence).toHaveBeenCalledOnce()

    rerender({ value: evidence() })
    expect(onNewEvidence).toHaveBeenCalledTimes(2)
  })

  it('does not reopen the lens for evidence that was already shown at mount', () => {
    const onNewEvidence = vi.fn()
    renderHook(() => useRevealNewQualityEvidence(evidence(), onNewEvidence))
    expect(onNewEvidence).not.toHaveBeenCalled()
  })
})
