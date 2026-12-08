import { act, renderHook, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { IDLE_STATUS, useFullGisWorkflow } from './useFullGisWorkflow'
import type { DatasetCreateResponse, VectorSelectionBBox } from '../types'

/**
 * The workflow's error paths are what matter. A chain that reports "afgerond"
 * after a step returned nothing tells an operator a result exists when it does
 * not — the one mistake this panel must not make.
 */

const BBOX: VectorSelectionBBox = { min_x: 5.0, min_y: 51.1, max_x: 5.2, max_y: 51.3, crs: 'EPSG:4326' }
const DATASET = { id: 'derived-1', name: 'derived.geojson' } as DatasetCreateResponse

function setup(overrides: Partial<Parameters<typeof useFullGisWorkflow>[0]> = {}) {
  const options = {
    selectedDataset: { id: 'source-1' } as DatasetCreateResponse,
    latestSelectionDataset: DATASET,
    qaReferenceDatasetId: 'reference-1',
    resolveBbox: () => BBOX,
    resolveAreaId: () => 'area-1',
    setSelectionBbox: vi.fn(),
    onRunSelectionExtract: vi.fn().mockResolvedValue({ feature_count: 3 }),
    onDeriveDataset: vi.fn().mockResolvedValue(DATASET),
    onExportSelection: vi.fn().mockResolvedValue({}),
    onRunQa: vi.fn().mockResolvedValue({ f1_score: 0.9 }),
    ...overrides,
  }
  return { options, view: renderHook(() => useFullGisWorkflow(options)) }
}

describe('the happy path', () => {
  it('walks all four steps and reports completion', async () => {
    const { options, view } = setup()

    await act(async () => void (await view.result.current.run()))

    expect(options.onRunSelectionExtract).toHaveBeenCalledWith(BBOX, 'area-1')
    expect(options.onDeriveDataset).toHaveBeenCalledWith(BBOX, 'area-1')
    expect(options.onExportSelection).toHaveBeenCalledWith(BBOX, 'area-1')
    expect(options.onRunQa).toHaveBeenCalledWith(DATASET)
    expect(view.result.current.status).toContain('afgerond')
    expect(view.result.current.error).toBeNull()
    expect(view.result.current.running).toBe(false)
  })

  it('starts idle', () => {
    const { view } = setup()

    expect(view.result.current.status).toBe(IDLE_STATUS)
    expect(view.result.current.running).toBe(false)
  })
})

describe('a step that produces nothing stops the chain', () => {
  it('stops at the selection and does not derive a dataset', async () => {
    const { options, view } = setup({ onRunSelectionExtract: vi.fn().mockResolvedValue(null) })

    await act(async () => void (await view.result.current.run()))

    expect(view.result.current.status).toBe('Stopped at query.')
    expect(view.result.current.error).toContain('ruimtelijke selectie')
    expect(options.onDeriveDataset).not.toHaveBeenCalled()
    expect(options.onExportSelection).not.toHaveBeenCalled()
  })

  it('stops at the derived dataset and does not export or check quality', async () => {
    const { options, view } = setup({ onDeriveDataset: vi.fn().mockResolvedValue(null) })

    await act(async () => void (await view.result.current.run()))

    expect(view.result.current.status).toBe('Stopped at dataset save.')
    expect(options.onExportSelection).not.toHaveBeenCalled()
    expect(options.onRunQa).not.toHaveBeenCalled()
  })

  it('reports an unfinished quality check without claiming completion', async () => {
    const { view } = setup({ onRunQa: vi.fn().mockResolvedValue(null) })

    await act(async () => void (await view.result.current.run()))

    expect(view.result.current.status).toContain('niet afgerond')
  })
})

describe('a thrown error', () => {
  it('surfaces the message and marks the workflow stopped', async () => {
    const { view } = setup({ onDeriveDataset: vi.fn().mockRejectedValue(new Error('PostGIS unavailable')) })

    await act(async () => void (await view.result.current.run()))

    expect(view.result.current.error).toBe('PostGIS unavailable')
    expect(view.result.current.status).toBe('De werkstroom is gestopt.')
  })

  it('always releases the running flag', async () => {
    const { view } = setup({ onRunSelectionExtract: vi.fn().mockRejectedValue(new Error('boom')) })

    await act(async () => void (await view.result.current.run()))

    await waitFor(() => expect(view.result.current.running).toBe(false))
  })

  it('does not present a non-Error rejection as a real message', async () => {
    const { view } = setup({ onExportSelection: vi.fn().mockRejectedValue('a string') })

    await act(async () => void (await view.result.current.run()))

    expect(view.result.current.error).toBe('De volledige GIS-werkstroom is mislukt.')
  })
})

describe('preconditions', () => {
  it('refuses to start without a selection', async () => {
    const { options, view } = setup({ resolveBbox: () => null })

    await act(async () => void (await view.result.current.run()))

    expect(view.result.current.error).toContain('werkgebied')
    expect(options.onRunSelectionExtract).not.toHaveBeenCalled()
  })

  it('refuses to start without a map layer', async () => {
    const { options, view } = setup({ selectedDataset: null })

    await act(async () => void (await view.result.current.run()))

    expect(options.onRunSelectionExtract).not.toHaveBeenCalled()
  })

  it('reports a quality check that was skipped for lack of a reference', async () => {
    const { options, view } = setup({ qaReferenceDatasetId: null })

    await act(async () => void (await view.result.current.run()))

    expect(options.onRunQa).not.toHaveBeenCalled()
    expect(view.result.current.status).toContain('Kies een referentielaag')
  })
})

describe('reuse mode', () => {
  it('checks the last saved result without redoing the selection', async () => {
    const { options, view } = setup()

    act(() => view.result.current.setMode('reuse'))
    await act(async () => void (await view.result.current.run()))

    expect(options.onRunSelectionExtract).not.toHaveBeenCalled()
    expect(options.onRunQa).toHaveBeenCalledWith(DATASET)
    expect(view.result.current.status).toContain('opnieuw gebruikt')
  })

  it('refuses without a saved selection', async () => {
    const { options, view } = setup({ latestSelectionDataset: null })

    act(() => view.result.current.setMode('reuse'))
    await act(async () => void (await view.result.current.run()))

    expect(view.result.current.error).toContain('Bewaar eerst')
    expect(options.onRunQa).not.toHaveBeenCalled()
  })

  it('refuses without a reference layer', async () => {
    const { options, view } = setup({ qaReferenceDatasetId: null })

    act(() => view.result.current.setMode('reuse'))
    await act(async () => void (await view.result.current.run()))

    expect(view.result.current.error).toContain('referentielaag')
    expect(options.onRunQa).not.toHaveBeenCalled()
  })
})
