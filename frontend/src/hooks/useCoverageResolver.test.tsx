import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { CoverageResolveResponse, VectorSelectionBBox } from '../types'

const mocks = vi.hoisted(() => ({
  resolveCoverage: vi.fn(),
}))

vi.mock('../services/api', () => ({
  externalApi: {
    resolveCoverage: mocks.resolveCoverage,
  },
}))

import { useCoverageResolver } from './useCoverageResolver'

const bbox: VectorSelectionBBox = {
  min_x: 4.98,
  min_y: 51.15,
  max_x: 5.02,
  max_y: 51.19,
  crs: 'EPSG:4326',
}

const coverageResult = {
  intersected_zones: ['flanders'],
  outside_supported_scope: false,
  items: [],
  warnings: [],
} as unknown as CoverageResolveResponse

describe('useCoverageResolver', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    mocks.resolveCoverage.mockResolvedValue(coverageResult)
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('does not query until both project and bbox exist', async () => {
    const { result, rerender } = renderHook(
      ({ projectId, selection }) => useCoverageResolver({ projectId, bbox: selection }),
      { initialProps: { projectId: 'project-1' as string | null, selection: null as VectorSelectionBBox | null } },
    )

    await act(async () => {
      await vi.advanceTimersByTimeAsync(500)
    })
    expect(mocks.resolveCoverage).not.toHaveBeenCalled()
    expect(result.current.loadingCoverage).toBe(false)

    rerender({ projectId: 'project-1', selection: bbox })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(249)
    })
    expect(mocks.resolveCoverage).not.toHaveBeenCalled()

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1)
    })
    expect(result.current.coverage).toEqual(coverageResult)
    expect(mocks.resolveCoverage).toHaveBeenCalledWith({
      projectId: 'project-1',
      bbox: { minx: 4.98, miny: 51.15, maxx: 5.02, maxy: 51.19 },
    })
  })

  it('never renders the previous saved polygon result for a free rectangle with the same bbox', async () => {
    const seen: Array<CoverageResolveResponse | null> = []
    const { rerender } = renderHook(
      ({ areaId }) => {
        const value = useCoverageResolver({ projectId: 'project-1', bbox, areaId })
        seen.push(value.coverage)
        return value
      },
      { initialProps: { areaId: 'saved-area' as string | undefined } },
    )
    await act(async () => { await vi.advanceTimersByTimeAsync(250) })
    expect(seen.at(-1)).toBe(coverageResult)
    seen.length = 0

    rerender({ areaId: undefined })

    expect(seen.length).toBeGreaterThan(0)
    expect(seen.every((result) => result === null)).toBe(true)
  })

  it('clears stale coverage when the selection is removed', async () => {
    const { result, rerender } = renderHook(
      ({ selection }) => useCoverageResolver({ projectId: 'project-1', bbox: selection }),
      { initialProps: { selection: bbox as VectorSelectionBBox | null } },
    )

    await act(async () => {
      await vi.advanceTimersByTimeAsync(250)
    })
    expect(result.current.coverage).toEqual(coverageResult)

    rerender({ selection: null })
    expect(result.current.coverage).toBeNull()
    expect(result.current.coverageError).toBeNull()
    expect(result.current.loadingCoverage).toBe(false)
    expect(result.current.coverageDurationMs).toBeNull()
  })

  it('resolves a saved polygon again when a free rectangle has the same extent', async () => {
    const { result, rerender } = renderHook(
      ({ areaId }) => useCoverageResolver({ projectId: 'project-1', bbox, areaId }),
      { initialProps: { areaId: 'saved-area' as string | undefined } },
    )
    await act(async () => { await vi.advanceTimersByTimeAsync(250) })
    expect(mocks.resolveCoverage).toHaveBeenLastCalledWith(expect.objectContaining({ areaId: 'saved-area' }))

    rerender({ areaId: undefined })
    expect(result.current.coverage).toBeNull()
    await act(async () => { await vi.advanceTimersByTimeAsync(250) })
    expect(mocks.resolveCoverage).toHaveBeenLastCalledWith(expect.objectContaining({ areaId: undefined }))
  })

  it('clears stale coverage as soon as a different selection starts resolving', async () => {
    const nextBbox = { ...bbox, min_x: 5.1, max_x: 5.2 }
    const { result, rerender } = renderHook(
      ({ selection }) => useCoverageResolver({ projectId: 'project-1', bbox: selection }),
      { initialProps: { selection: bbox } },
    )

    await act(async () => {
      await vi.advanceTimersByTimeAsync(250)
    })
    expect(result.current.coverage).toEqual(coverageResult)

    rerender({ selection: nextBbox })

    expect(result.current.coverage).toBeNull()
    expect(result.current.loadingCoverage).toBe(true)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(249)
    })
    expect(mocks.resolveCoverage).toHaveBeenCalledTimes(1)
  })

  it('exposes provider failures without retaining stale results', async () => {
    mocks.resolveCoverage.mockRejectedValueOnce(new Error('provider unavailable'))
    const { result } = renderHook(() => useCoverageResolver({ projectId: 'project-1', bbox }))

    await act(async () => {
      await vi.advanceTimersByTimeAsync(250)
    })
    expect(result.current.coverageError).toBe('provider unavailable')
    expect(result.current.coverage).toBeNull()
    expect(result.current.loadingCoverage).toBe(false)
  })

  it('records duration and exposes a slow coverage response', async () => {
    let resolveRequest: ((value: CoverageResolveResponse) => void) | null = null
    mocks.resolveCoverage.mockImplementationOnce(
      () => new Promise<CoverageResolveResponse>((resolve) => {
        resolveRequest = resolve
      }),
    )
    const { result } = renderHook(() => useCoverageResolver({ projectId: 'project-1', bbox }))

    await act(async () => {
      await vi.advanceTimersByTimeAsync(250)
    })
    expect(result.current.loadingCoverage).toBe(true)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(4_001)
      resolveRequest?.(coverageResult)
      await Promise.resolve()
    })

    expect(result.current.coverageDurationMs).toBe(4_001)
    expect(result.current.coverageBudgetExceeded).toBe(true)
  })
})
