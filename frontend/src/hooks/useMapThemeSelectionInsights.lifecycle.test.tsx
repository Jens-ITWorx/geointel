// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { cancelRectangleWaits } from '../services/api/rectangleBudget'
import { aoiOperationsApi } from '../services/api/aoiOperations'
import { datasetsApi } from '../services/api/datasets'
import { isSourceFailure, useMapThemeSelectionInsights } from './useMapThemeSelectionInsights'
import type { MapThemeQuery } from './useMapThemeSelectionInsights'

vi.mock('../services/api/rectangleBudget', () => ({ cancelRectangleWaits: vi.fn() }))
vi.mock('../services/api/aoiOperations', () => ({ aoiOperationsApi: { create: vi.fn(), get: vi.fn() } }))
vi.mock('../services/api/datasets', () => ({ datasetsApi: { get: vi.fn(), acquireGrb: vi.fn(), acquireBathymetryProfiles: vi.fn(), acquireWalous: vi.fn(), selectWalous: vi.fn() } }))

const bbox = { min_x: 4, min_y: 50, max_x: 5, max_y: 51 }
const orchestrated: MapThemeQuery<'water'> = {
  themeId: 'water',
  acquisition: { kind: 'official_vector', productKey: 'water', displayName: 'Water', serverOrchestrated: true },
}
const partitioned: MapThemeQuery<'water'> = {
  themeId: 'water',
  acquisition: { kind: 'walous', productKey: 'current', displayName: 'Water', historyProductKeys: ['old'] },
  acquisitionBboxes: [bbox, { ...bbox, min_x: 4.5 }],
}

function controlled<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((settle) => { resolve = settle })
  return { promise, resolve }
}

type Operation = Awaited<ReturnType<typeof aoiOperationsApi.create>>
type Job = Awaited<ReturnType<typeof datasetsApi.acquireWalous>>
type Dataset = Awaited<ReturnType<typeof datasetsApi.get>>
const queued = { id: 'existing', status: 'queued' } as Operation
const acquired = { id: 'completed', status: 'success', output_dataset_id: 'dataset' } as Job

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.resetAllMocks()
})

describe('selection acquisition lifecycle', () => {
  it.each(['clear', 'project switch', 'unmount'] as const)('does not poll an obsolete submitted job after %s', async (action) => {
    vi.useFakeTimers()
    vi.mocked(aoiOperationsApi.create).mockResolvedValue(queued)
    vi.mocked(aoiOperationsApi.get).mockResolvedValue({ ...queued, status: 'success' })
    const refresh = vi.fn()
    const { result, rerender, unmount } = renderHook(({ project }) => useMapThemeSelectionInsights(project, refresh), { initialProps: { project: 'one' } })
    let request!: Promise<unknown[]>
    await act(async () => { request = result.current.loadThemeInsights(bbox, [orchestrated]) })
    expect(aoiOperationsApi.create).toHaveBeenCalledTimes(1)
    vi.mocked(cancelRectangleWaits).mockClear()
    if (action === 'clear') act(() => result.current.clearThemeInsights())
    if (action === 'project switch') rerender({ project: 'two' })
    if (action === 'unmount') unmount()
    expect(cancelRectangleWaits).toHaveBeenCalled()
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1500)
      expect(await request).toEqual([])
    })
    expect(aoiOperationsApi.get).not.toHaveBeenCalled()
    expect(refresh).not.toHaveBeenCalled()
  })

  it('does not start any further acquisitions or dataset reads after clearing during the first partition', async () => {
    const first = controlled<Job>()
    vi.mocked(datasetsApi.acquireWalous).mockReturnValueOnce(first.promise).mockResolvedValue(acquired)
    vi.mocked(datasetsApi.get).mockResolvedValue({ id: 'dataset', dataset_type: 'raster', source_name: 'spw_walous_land_cover' } as Dataset)
    const { result } = renderHook(() => useMapThemeSelectionInsights('one'))
    let request!: Promise<unknown[]>
    await act(async () => { request = result.current.loadThemeInsights(bbox, [partitioned]) })
    expect(datasetsApi.acquireWalous).toHaveBeenCalledTimes(1)
    act(() => result.current.clearThemeInsights())
    await act(async () => {
      first.resolve(acquired)
      expect(await request).toEqual([])
    })
    expect(datasetsApi.acquireWalous).toHaveBeenCalledTimes(1)
    expect(datasetsApi.get).not.toHaveBeenCalled()
    expect(result.current.themeInsightsError).toBeNull()
  })

  it('shares identical acquisitions and reports failures while a different source is pending', async () => {
    const slow = controlled<Operation>()
    vi.mocked(aoiOperationsApi.create).mockRejectedValueOnce(new Error('offline')).mockReturnValueOnce(slow.promise)
    const { result } = renderHook(() => useMapThemeSelectionInsights('one'))
    let request!: Promise<unknown[]>
    await act(async () => {
      request = result.current.loadThemeInsights(bbox, [
        orchestrated,
        { ...orchestrated, themeId: 'second' },
        { ...orchestrated, themeId: 'other', acquisition: { ...orchestrated.acquisition!, coverageZone: 'brussels' } },
      ])
    })
    expect(aoiOperationsApi.create).toHaveBeenCalledTimes(2)
    expect(result.current.themeFailures.map(item => item.themeId)).toEqual(['water', 'second'])
    expect(result.current.themeInsightsLoading).toBe(true)
    await act(async () => {
      result.current.clearThemeInsights()
      slow.resolve(queued)
      await request
    })
    expect(result.current.themeFailures).toEqual([])
  })

  it('still polls and queries the selected source while the selection remains current', async () => {
    vi.useFakeTimers()
    vi.mocked(aoiOperationsApi.create).mockResolvedValue(queued)
    vi.mocked(aoiOperationsApi.get).mockResolvedValue({ ...queued, status: 'success', result_json: { output_dataset_ids: ['dataset'] } })
    vi.mocked(datasetsApi.get).mockResolvedValue({ id: 'dataset', dataset_type: 'raster', source_name: 'spw_walous_land_cover' } as Dataset)
    // An ordinary source lookup must reach the native selection API after polling.
    vi.mocked(datasetsApi.selectWalous).mockRejectedValue(new Error('synthetic source failure'))
    const { result } = renderHook(() => useMapThemeSelectionInsights('one'))
    let request!: Promise<unknown[]>
    await act(async () => { request = result.current.loadThemeInsights(bbox, [orchestrated]) })
    await act(async () => { await vi.advanceTimersByTimeAsync(1500); await request })
    expect(aoiOperationsApi.get).toHaveBeenCalledExactlyOnceWith('one', 'existing')
    expect(datasetsApi.get).toHaveBeenCalledExactlyOnceWith('one', 'dataset')
    expect(datasetsApi.selectWalous).toHaveBeenCalledExactlyOnceWith('one', 'dataset', { bbox, area_id: undefined })
    expect(result.current.themeInsightsError).toContain('synthetic source failure')
  })

  it('analyses every partition of a large selection, not only the first one', async () => {
    vi.useFakeTimers()
    vi.mocked(aoiOperationsApi.create).mockResolvedValue(queued)
    vi.mocked(aoiOperationsApi.get).mockResolvedValue({
      ...queued, status: 'success', result_json: { output_dataset_ids: ['west', 'middle', 'east'] },
    })
    const partition = (id: string, productKey = 'current') => ({
      id, dataset_type: 'raster', source_name: 'spw_walous_land_cover', source_metadata: { product_key: productKey },
    }) as unknown as Dataset
    vi.mocked(datasetsApi.get).mockImplementation(async (_project, id) => partition(id))
    vi.mocked(datasetsApi.selectWalous).mockRejectedValue(new Error('stop after the request'))
    const { result } = renderHook(() => useMapThemeSelectionInsights('one'))
    const largeWalous: MapThemeQuery<'water'> = {
      themeId: 'water',
      acquisition: { kind: 'walous', productKey: 'current', displayName: 'Water', historyProductKeys: ['old'], serverOrchestrated: true },
    }
    let request!: Promise<unknown[]>
    await act(async () => { request = result.current.loadThemeInsights(bbox, [largeWalous]) })
    await act(async () => { await vi.advanceTimersByTimeAsync(1500); await request })
    expect(datasetsApi.selectWalous).toHaveBeenCalledExactlyOnceWith('one', 'west', {
      bbox, area_id: undefined, dataset_ids: ['west', 'middle', 'east'],
    })
    // Earlier editions are not fetched whole for a server-partitioned selection.
    expect(datasetsApi.acquireWalous).not.toHaveBeenCalled()
  })
})

it('accepts a verified GRB intersection with no retained candidates and never loads a quarantined layer', async () => {
  vi.mocked(datasetsApi.acquireGrb).mockResolvedValueOnce({
    id: 'proof', status: 'success', result_json: {
      verified_empty: true, source_name: 'grb', product_key: 'water', evidence_kind: 'grb_exact_intersection',
      area_id: null, feature_count: 0, candidate_feature_count: 1, bbox_epsg4326: [4, 50, 5, 51],
      response_sha256: ['a'.repeat(64)], display_name: 'GRB', source_version: '2026', acquired_at: '2026-12-19',
    },
  } as unknown as Job)
  const { result } = renderHook(() => useMapThemeSelectionInsights('one', vi.fn()))
  await act(async () => {
    await result.current.loadThemeInsights(bbox, [{ themeId: 'water', acquisition: { kind: 'grb', productKey: 'water', displayName: 'GRB' } }])
  })
  expect(result.current.themeEmptyResults).toHaveLength(1)
  expect(datasetsApi.get).not.toHaveBeenCalled()
})

it('distinguishes no matching VHA profiles from a provider outage', async () => {
  vi.mocked(datasetsApi.acquireBathymetryProfiles).mockRejectedValueOnce({ code: 'BATHYMETRY_NO_PROFILES' })
  const { result } = renderHook(() => useMapThemeSelectionInsights('one', vi.fn()))
  await act(async () => {
    await result.current.loadThemeInsights(bbox, [{ themeId: 'bathymetry', acquisition: { kind: 'bathymetry_profiles', productKey: 'vha', displayName: 'VHA' } }])
  })
  expect(result.current.themeFailures[0]?.noProfiles).toBe(true)
  expect(result.current.themeInsightsError).toBeNull()
})

it('reports a selection below a source minimum as too small, not as a source failure', async () => {
  vi.mocked(datasetsApi.acquireGrb).mockRejectedValueOnce(Object.assign(
    new Error('Kies voor deze bron een gebied van minstens 100 bij 100 meter.'),
    { code: 'GRB_SELECTION_TOO_SMALL' },
  ))
  const { result } = renderHook(() => useMapThemeSelectionInsights('one', vi.fn()))
  await act(async () => {
    await result.current.loadThemeInsights(bbox, [{ themeId: 'buildings', acquisition: { kind: 'grb', productKey: 'buildings', displayName: 'GRB' } }])
  })
  expect(result.current.themeFailures[0]).toMatchObject({
    tooSmall: true,
    reason: 'Kies voor deze bron een gebied van minstens 100 bij 100 meter.',
  })
  expect(isSourceFailure(result.current.themeFailures[0])).toBe(false)
  expect(result.current.themeInsightsError).toBeNull()
})
