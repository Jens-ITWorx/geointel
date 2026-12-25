import { act, renderHook } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { TemporalComparisonResponse, VectorSelectionBBox } from '../types'

const mocks = vi.hoisted(() => ({
  compare: vi.fn(),
}))

vi.mock('../services/api/temporal', () => ({
  temporalApi: {
    compare: mocks.compare,
  },
}))

import { useTemporalComparison } from './useTemporalComparison'

const bbox: VectorSelectionBBox = {
  min_x: 4.98,
  min_y: 51.15,
  max_x: 5.02,
  max_y: 51.19,
  crs: 'EPSG:4326',
}

function comparison(earlier: string, area: string | null = null): TemporalComparisonResponse {
  return {
    earlier: { id: earlier, name: 'Oud', observed_at: '2018-01-01' },
    later: { id: 'later', name: 'Nieuw', observed_at: '2021-01-01' },
    selection_bbox: bbox,
    selection_area_id: area,
    warnings: [],
  } as unknown as TemporalComparisonResponse
}

describe('useTemporalComparison', () => {
  it('fails locally when no project is active', async () => {
    const { result } = renderHook(() => useTemporalComparison(null))
    let response: TemporalComparisonResponse | null = null
    await act(async () => {
      response = await result.current.compareTemporalSnapshots('earlier', 'later', bbox)
    })
    expect(response).toBeNull()
    expect(result.current.temporalComparisonError).toContain('project')
    expect(mocks.compare).not.toHaveBeenCalled()
  })

  it('requires two explicit snapshots before calling the API', async () => {
    const { result } = renderHook(() => useTemporalComparison('project-1'))
    await act(async () => {
      await result.current.compareTemporalSnapshots('', 'later', bbox)
    })
    expect(result.current.temporalComparisonError).toContain('twee meetmomenten')
    expect(mocks.compare).not.toHaveBeenCalled()
  })

  it('persists the compatible comparison result in hook state', async () => {
    const data = comparison('earlier', 'area-1')
    mocks.compare.mockResolvedValueOnce(data)
    const { result } = renderHook(() => useTemporalComparison('project-1'))

    let response: TemporalComparisonResponse | null = null
    await act(async () => {
      response = await result.current.compareTemporalSnapshots('earlier', 'later', bbox, 'area-1')
    })

    expect(response).toEqual(data)
    expect(result.current.temporalComparison).toEqual(data)
    expect(result.current.temporalComparisonError).toBeNull()
    expect(mocks.compare).toHaveBeenCalledWith('project-1', {
      earlier_dataset_id: 'earlier',
      later_dataset_id: 'later',
      bbox,
      area_id: 'area-1',
      preview_limit: 500,
    })
  })

  it('keeps a newer comparison when an older request finishes last', async () => {
    const resolvers: Array<(value: TemporalComparisonResponse) => void> = []
    mocks.compare.mockImplementation(() => new Promise<TemporalComparisonResponse>((resolve) => {
      resolvers.push(resolve)
    }))
    const older = comparison('older')
    const newer = comparison('newer')
    const { result } = renderHook(() => useTemporalComparison('project-1'))

    let olderRequest: Promise<TemporalComparisonResponse | null>
    let newerRequest: Promise<TemporalComparisonResponse | null>
    await act(async () => {
      olderRequest = result.current.compareTemporalSnapshots('older', 'later', bbox)
      newerRequest = result.current.compareTemporalSnapshots('newer', 'later', bbox)
      await Promise.resolve()
    })
    await act(async () => {
      resolvers[1](newer)
      await newerRequest!
    })
    expect(result.current.temporalComparison).toEqual(newer)

    await act(async () => {
      resolvers[0](older)
      await olderRequest!
    })
    expect(result.current.temporalComparison).toEqual(newer)
    expect(result.current.temporalComparisonLoading).toBe(false)
  })
  it('rejects a response for a different area with an identical rectangle', async () => {
    mocks.compare.mockResolvedValueOnce(comparison('earlier', 'old-area'))
    const { result } = renderHook(() => useTemporalComparison('project-1'))
    await act(async () => {
      expect(await result.current.compareTemporalSnapshots('earlier', 'later', bbox, 'new-area')).toBeNull()
    })
    expect(result.current.temporalComparison).toBeNull()
    expect(result.current.temporalComparisonError).toContain('komt niet overeen')
  })

  it('clears the previous comparison as soon as a new request starts', async () => {
    mocks.compare.mockResolvedValueOnce(comparison('earlier'))
    const { result } = renderHook(() => useTemporalComparison('project-1'))
    await act(async () => { await result.current.compareTemporalSnapshots('earlier', 'later', bbox) })
    let settle!: (data: TemporalComparisonResponse) => void
    mocks.compare.mockReturnValueOnce(new Promise((resolve) => { settle = resolve }))
    let pending!: Promise<TemporalComparisonResponse | null>
    act(() => { pending = result.current.compareTemporalSnapshots('earlier', 'later', bbox, 'other') })
    expect(result.current.temporalComparisonLoading).toBe(true)
    expect(result.current.temporalComparison).toBeNull()
    await act(async () => { settle(comparison('earlier', 'other')); await pending })
  })

})
