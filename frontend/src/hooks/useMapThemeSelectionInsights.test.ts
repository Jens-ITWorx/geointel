import { act, renderHook } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { aoiOperationsApi } from '../services/api/aoiOperations'
import { datasetsApi } from '../services/api/datasets'
import { ApiHttpError } from '../services/api/client'
import type { AoiOperation, DatasetCreateResponse, VectorSelectionBBox } from '../types'
import { isNoSourceData, isSourceFailure, settleWithConcurrency, useMapThemeSelectionInsights } from './useMapThemeSelectionInsights'

describe('settleWithConcurrency', () => {
  it('displays a verified zero without opening a dataset and rejects evidence for a different rectangle', async () => {
    const bbox = { min_x: 4.886, min_y: 50.397, max_x: 4.895, max_y: 50.405 }
    const productKey = 'spw_sigec_agricultural_parcels_2025'
    const acquisition = { kind: 'official_vector' as const, productKey, displayName: 'SIGEC 2025' }
    const proof = { verified_empty: true, product_key: productKey, feature_count: 0, candidate_feature_count: 0,
      area_id: null, bbox_epsg4326: [4.886, 50.397, 4.895, 50.405], source_name: 'spw_sigec_agricultural_parcels',
      display_name: 'SIGEC', source_version: '2025', acquired_at: '2026-12-01T22:00:00Z',
      evidence_kind: 'arcgis_object_ids', response_sha256: ['a'.repeat(64)] }
    const job = { id: 'job', job_type: 'vector.official.acquire', project_id: 'p', status: 'success', parameters_json: {}, result_json: proof }
    const source = vi.spyOn(datasetsApi, 'acquireOfficialVector').mockResolvedValue(job)
    const get = vi.spyOn(datasetsApi, 'get')
    const { result } = renderHook(() => useMapThemeSelectionInsights('p'))
    await act(async () => { await result.current.loadThemeInsights(bbox, [{ themeId: 'agriculture', acquisition }]) })
    expect(result.current.themeEmptyResults[0]?.proofs[0]).toMatchObject({ name: 'SIGEC', jobId: 'job', version: '2025' })
    expect(result.current.themeFailures).toEqual([])
    source.mockResolvedValue({ ...job, result_json: { ...proof, bbox_epsg4326: [4, 50, 5, 51] } })
    await act(async () => { await result.current.loadThemeInsights(bbox, [{ themeId: 'agriculture', acquisition }]) })
    expect(result.current.themeEmptyResults).toEqual([])
    expect(result.current.themeFailures).toHaveLength(1)
    expect(get).not.toHaveBeenCalled()
  })
  it('accepts candidates proven outside the exact selection as a verified zero', async () => {
    const bbox = { min_x: 2.9163, min_y: 51.2405, max_x: 2.9193, max_y: 51.2425 }
    const productKey = 'dov_soil_types'
    const acquisition = { kind: 'official_vector' as const, productKey, displayName: 'Bodemkaart' }
    const proof = { verified_empty: true, product_key: productKey, feature_count: 0, candidate_feature_count: 4,
      area_id: null, bbox_epsg4326: [2.9163, 51.2405, 2.9193, 51.2425], source_name: 'dov_soil_map',
      display_name: 'Bodemkaart', source_version: '2017', acquired_at: '2026-12-23T18:00:00Z',
      evidence_kind: 'candidates_outside_selection', response_sha256: ['a'.repeat(64)] }
    const job = { id: 'job', job_type: 'vector.official.acquire', project_id: 'p', status: 'success', parameters_json: {}, result_json: proof }
    const source = vi.spyOn(datasetsApi, 'acquireOfficialVector').mockResolvedValue(job)
    const { result } = renderHook(() => useMapThemeSelectionInsights('p'))
    await act(async () => { await result.current.loadThemeInsights(bbox, [{ themeId: 'soil', acquisition }]) })
    expect(result.current.themeEmptyResults[0]?.proofs[0]).toMatchObject({ name: 'Bodemkaart', jobId: 'job' })
    source.mockResolvedValue({ ...job, result_json: { ...proof, evidence_kind: 'wfs_matched_count' } })
    await act(async () => { await result.current.loadThemeInsights(bbox, [{ themeId: 'soil', acquisition }]) })
    expect(result.current.themeEmptyResults).toEqual([])
    source.mockRestore()
  })
  it('reports a source without valid cells in the selection as a coverage gap, not a source failure', () => {
    expect(isNoSourceData(new ApiHttpError('geen cellen', 'DHMV_NO_VALID_DATA', undefined, 422))).toBe(true)
    expect(isNoSourceData(new ApiHttpError('geen cellen', 'EMODNET_NO_VALID_CELLS', undefined, 422))).toBe(true)
    expect(isNoSourceData(new ApiHttpError('kapot', 'OFFICIAL_VECTOR_SELECTION_UNVERIFIED_EMPTY', undefined, 502))).toBe(false)
    expect(isSourceFailure({ noData: true })).toBe(false)
    expect(isSourceFailure({})).toBe(true)
  })
  it('keeps result order and never exceeds the acquisition limit', async () => {
    let active = 0
    let maximumActive = 0

    const results = await settleWithConcurrency([0, 1, 2, 3, 4, 5], 3, async (value) => {
      active += 1
      maximumActive = Math.max(maximumActive, active)
      await new Promise((resolve) => setTimeout(resolve, (5 - value) * 2))
      active -= 1
      return value * 10
    })

    expect(maximumActive).toBe(3)
    expect(results).toEqual([
      { status: 'fulfilled', value: 0 },
      { status: 'fulfilled', value: 10 },
      { status: 'fulfilled', value: 20 },
      { status: 'fulfilled', value: 30 },
      { status: 'fulfilled', value: 40 },
      { status: 'fulfilled', value: 50 },
    ])
  })

  it('retains individual acquisition failures without stopping the queue', async () => {
    const results = await settleWithConcurrency(['ok', 'fail', 'later'], 2, async (value) => {
      if (value === 'fail') {
        throw new Error('provider unavailable')
      }
      return value.toUpperCase()
    })

    expect(results[0]).toEqual({ status: 'fulfilled', value: 'OK' })
    expect(results[1].status).toBe('rejected')
    expect(results[2]).toEqual({ status: 'fulfilled', value: 'LATER' })
  })
})


describe('useMapThemeSelectionInsights', () => {
  it('only presents a completed and scope-bound empty AOI as a verified zero', async () => {
    const bbox = { min_x: 4.8, min_y: 51.0, max_x: 5.2, max_y: 51.2 }
    const acquisition = {
      kind: 'official_vector' as const, productKey: 'spw_natura2000', displayName: 'Natura 2000',
      coverageZone: 'wallonia', serverOrchestrated: true,
    }
    const receipt = {
      partition_key: 'tile-west', product_key: acquisition.productKey, area_id: null,
      source_name: 'spw_natura2000', source_version: '2025', request_hash: 'b'.repeat(64),
      scope_bbox_epsg4326: [4.8, 51.0, 5.0, 51.2], bbox_epsg4326: [4.79, 51, 5, 51.2],
      evidence_kind: 'arcgis_count', response_sha256: ['c'.repeat(64), 'd'.repeat(64)],
      verified_empty: true, feature_count: 0, candidate_feature_count: 0,
    }
    const reply: AoiOperation = {
      id: 'operation', project_id: 'p', operation_type: 'acquire', status: 'success',
      request_json: {}, plan_json: {}, progress: 1, partition_counts: { success: 1 }, partitions: [],
      finished_at: '2026-12-01T22:00:00Z',
      result_json: { output_dataset_ids: [], verified_empty_partitions: [receipt], complete_coverage: true },
    }
    const create = vi.spyOn(aoiOperationsApi, 'create').mockResolvedValue(reply)
    try {
      const { result } = renderHook(() => useMapThemeSelectionInsights('p'))
      const analyze = async () => act(async () => {
        await result.current.loadThemeInsights(bbox, [{ themeId: 'nature', acquisition }])
      })
      await analyze()
      expect(result.current.themeEmptyResults[0]?.proofs[0]).toMatchObject({
        source: 'spw_natura2000', jobId: 'operation:tile-west', digest: 'c'.repeat(64),
      })
      expect(result.current.themeFailures).toEqual([])
      for (const result_json of [
        { ...reply.result_json, complete_coverage: false },
        { ...reply.result_json, verified_empty_partitions: [{ ...receipt, scope_bbox_epsg4326: [4, 51, 5, 51.2] }] },
      ]) {
        create.mockResolvedValue({ ...reply, result_json })
        await analyze()
        expect(result.current.themeEmptyResults).toEqual([])
        expect(result.current.themeFailures).toHaveLength(1)
      }
    } finally {
      create.mockRestore()
    }
  })

  it('analyzes a published AOI layer through the regular dataset selection API', async () => {
    const bbox: VectorSelectionBBox = { min_x: 4.8, min_y: 51.0, max_x: 5.2, max_y: 51.2, crs: 'EPSG:4326' }
    const layer: DatasetCreateResponse = {
      id: 'published',
      project_id: 'project',
      name: 'Regional buildings',
      dataset_type: 'vector',
      source: 'grb',
      status: 'ready',
      source_metadata: { aoi_vector_layer_complete: true },
    }
    const select = vi.spyOn(datasetsApi, 'selectVectorFeatures').mockResolvedValue({
      selection_bbox: bbox,
      feature_count: 1,
      total_feature_count: 1,
      limit: 1000,
      truncated: false,
      geojson: { type: 'FeatureCollection', features: [] },
    })
    const selectPartitions = vi.spyOn(datasetsApi, 'selectVectorFeaturePartitions').mockRejectedValue(new Error('Unexpected partition read'))
    const acquire = vi.spyOn(aoiOperationsApi, 'create').mockRejectedValue(new Error('Unexpected acquisition'))
    try {
      const { result } = renderHook(() => useMapThemeSelectionInsights('project'))
      await act(async () => {
        await result.current.loadThemeInsights(bbox, [{ themeId: 'buildings', dataset: layer }], 'area')
      })
      expect(select).toHaveBeenCalledWith('project', 'published', { bbox, area_id: 'area', limit: 1000 })
      expect(result.current.themeInsights[0]?.dataset.id).toBe('published')
      await act(async () => {
        await result.current.loadThemeInsights(bbox, [
          { themeId: 'roads', queryKey: 'flanders', dataset: { ...layer, id: 'flanders' } },
          { themeId: 'roads', queryKey: 'wallonia', dataset: { ...layer, id: 'wallonia', source: 'spw_picc' } },
        ], 'area')
      })
      expect(result.current.themeInsights.map((insight) => insight.dataset.id)).toEqual(['flanders', 'wallonia'])
      expect(select).toHaveBeenCalledWith('project', 'flanders', { bbox, area_id: 'area', limit: 1000 })
      expect(select).toHaveBeenCalledWith('project', 'wallonia', { bbox, area_id: 'area', limit: 1000 })
      expect(selectPartitions).not.toHaveBeenCalled()
      expect(acquire).not.toHaveBeenCalled()

      select.mockResolvedValueOnce({
        selection_bbox: { ...bbox, max_x: 5.3 }, feature_count: 0, limit: 1000, truncated: false,
        geojson: { type: 'FeatureCollection', features: [] },
      })
      await act(async () => {
        await result.current.loadThemeInsights(bbox, [{ themeId: 'buildings', dataset: layer }])
      })
      expect(result.current.themeInsights).toEqual([])
      expect(result.current.themeFailures[0]?.reason).toContain('ander gebied')

      select.mockClear()
      select.mockRejectedValueOnce(new Error('bron tijdelijk offline'))
      await act(async () => {
        await result.current.loadThemeInsights(bbox, [
          { themeId: 'broken', dataset: { ...layer, id: 'offline' } },
          { themeId: 'first', dataset: layer },
          { themeId: 'second', dataset: layer },
        ])
      })
      expect(select).toHaveBeenCalledTimes(2)
      expect(result.current.themeInsights.map((row) => row.themeId)).toEqual(['first', 'second'])
      expect(result.current.themeFailures).toEqual([{
        themeId: 'broken', dataset: layer.name, reason: expect.stringContaining('bron tijdelijk offline'),
      }])
    } finally {
      select.mockRestore()
      selectPartitions.mockRestore()
      acquire.mockRestore()
    }
  })
})

describe('server acquisitions and read slots', () => {
  it('reads stored sources while server acquisitions are still waiting on the worker', async () => {
    vi.useFakeTimers()
    const bbox: VectorSelectionBBox = { min_x: 3.65, min_y: 50.92, max_x: 4.08, max_y: 51.19, crs: 'EPSG:4326' }
    const running: AoiOperation = {
      id: 'slow', project_id: 'p', operation_type: 'acquire', status: 'running',
      request_json: {}, plan_json: {}, progress: 0.25, partition_counts: { running: 1, queued: 3 }, partitions: [],
      result_json: null,
    }
    const create = vi.spyOn(aoiOperationsApi, 'create').mockResolvedValue(running)
    const get = vi.spyOn(aoiOperationsApi, 'get').mockResolvedValue(running)
    const select = vi.spyOn(datasetsApi, 'selectVectorFeatures').mockImplementation(async (_project, datasetId) => ({
      selection_bbox: bbox, feature_count: 1, total_feature_count: 1, limit: 1000, truncated: false,
      geojson: { type: 'FeatureCollection', features: [] }, dataset_id: datasetId,
    }))
    const stored = (id: string): DatasetCreateResponse => ({
      id, project_id: 'p', name: id, dataset_type: 'vector', source: 'ngi', status: 'ready',
    })
    const slow = (productKey: string) => ({
      themeId: 'buildings', acquisition: {
        kind: 'grb' as const, productKey, displayName: productKey, coverageZone: 'flanders', serverOrchestrated: true,
      },
    })
    try {
      const { result } = renderHook(() => useMapThemeSelectionInsights('p'))
      let finished = false
      act(() => {
        void result.current.loadThemeInsights(bbox, [
          slow('buildings'), slow('roads'), slow('water'),
          { themeId: 'boundaries', dataset: stored('municipalities') },
          { themeId: 'population', dataset: stored('statbel') },
        ]).then(() => { finished = true })
      })
      await act(async () => { await vi.advanceTimersByTimeAsync(5_000) })
      // Three waiting acquisitions no longer fill the three read slots.
      expect(select.mock.calls.map(call => call[1]).sort()).toEqual(['municipalities', 'statbel'])
      expect(result.current.themeInsights.map(item => item.dataset.id).sort()).toEqual(['municipalities', 'statbel'])
      expect(finished).toBe(false)
      await act(async () => { await vi.advanceTimersByTimeAsync(61 * 60 * 1000) })
      expect(finished).toBe(true)
      expect(result.current.themeFailures).toHaveLength(3)
      expect(result.current.themeFailures[0].reason).toContain('wordt nog opgehaald (25%)')
    } finally {
      create.mockRestore()
      get.mockRestore()
      select.mockRestore()
      vi.useRealTimers()
    }
  })
  it('keeps waiting on a server acquisition while the backend restarts', async () => {
    vi.useFakeTimers()
    const bbox: VectorSelectionBBox = { min_x: 4.65, min_y: 50.35, max_x: 5.07, max_y: 50.62, crs: 'EPSG:4326' }
    const operation = (status: AoiOperation['status'], error_message?: string): AoiOperation => ({
      id: 'restart', project_id: 'p', operation_type: 'acquire', status,
      request_json: {}, plan_json: {}, progress: 0.5, partition_counts: {}, partitions: [],
      result_json: null, ...(error_message ? { error_message } : {}),
    })
    const create = vi.spyOn(aoiOperationsApi, 'create').mockResolvedValue(operation('running'))
    const get = vi.spyOn(aoiOperationsApi, 'get')
      .mockResolvedValueOnce(operation('running'))
      .mockRejectedValueOnce(new ApiHttpError('De server is tijdelijk niet beschikbaar.', 'REQUEST_ERROR', undefined, 503))
      .mockRejectedValueOnce(new ApiHttpError('De server is niet bereikbaar.', 'NETWORK_UNREACHABLE'))
      .mockRejectedValueOnce(new ApiHttpError('De server antwoordde niet op tijd.', 'REQUEST_ERROR', undefined, 504))
      .mockResolvedValueOnce(operation('running'))
      .mockResolvedValue(operation('failed', 'provider weigerde het vak'))
    try {
      const { result } = renderHook(() => useMapThemeSelectionInsights('p'))
      let finished = false
      act(() => {
        void result.current.loadThemeInsights(bbox, [{
          themeId: 'soil', acquisition: {
            kind: 'official_vector', productKey: 'spw_cnsw', displayName: 'CNSW', coverageZone: 'wallonia', serverOrchestrated: true,
          },
        }]).then(() => { finished = true })
      })
      await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
      expect(finished).toBe(true)
      expect(get).toHaveBeenCalledTimes(6)
      expect(result.current.themeFailures).toHaveLength(1)
      expect(result.current.themeFailures[0].reason).toContain('provider weigerde het vak')
    } finally {
      create.mockRestore()
      get.mockRestore()
      vi.useRealTimers()
    }
  })

  it('stops waiting on a server acquisition after a definite error', async () => {
    vi.useFakeTimers()
    const bbox: VectorSelectionBBox = { min_x: 4.65, min_y: 50.35, max_x: 5.07, max_y: 50.62, crs: 'EPSG:4326' }
    const running: AoiOperation = {
      id: 'gone', project_id: 'p', operation_type: 'acquire', status: 'running',
      request_json: {}, plan_json: {}, progress: 0, partition_counts: {}, partitions: [], result_json: null,
    }
    const create = vi.spyOn(aoiOperationsApi, 'create').mockResolvedValue(running)
    const get = vi.spyOn(aoiOperationsApi, 'get')
      .mockRejectedValue(new ApiHttpError('Gebiedsbewerking niet gevonden.', 'AOI_OPERATION_NOT_FOUND', undefined, 404))
    try {
      const { result } = renderHook(() => useMapThemeSelectionInsights('p'))
      act(() => {
        void result.current.loadThemeInsights(bbox, [{
          themeId: 'soil', acquisition: {
            kind: 'official_vector', productKey: 'spw_cnsw', displayName: 'CNSW', coverageZone: 'wallonia', serverOrchestrated: true,
          },
        }])
      })
      await act(async () => { await vi.advanceTimersByTimeAsync(10_000) })
      expect(get).toHaveBeenCalledTimes(1)
      expect(result.current.themeFailures[0].reason).toContain('niet gevonden')
    } finally {
      create.mockRestore()
      get.mockRestore()
      vi.useRealTimers()
    }
  })
})
