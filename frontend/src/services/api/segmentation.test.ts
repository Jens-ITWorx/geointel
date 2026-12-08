import { afterEach, describe, expect, it, vi } from 'vitest'
import type { SegmentationRunRequest } from '../../types'
import { segmentationApi } from './segmentation'

describe('segmentationApi.runAsync', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('starts production segmentation only through the queued endpoint', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
      data: {
        id: 'job-1',
        job_type: 'segmentation.run',
        status: 'queued',
        project_id: 'project 1',
        parameters_json: {},
      },
    }), { status: 200, headers: { 'Content-Type': 'application/json' } }))
    vi.stubGlobal('fetch', fetchMock)
    const payload: SegmentationRunRequest = {
      project_id: 'project 1',
      dataset_id: 'dataset-1',
      model_id: 'yolo-seg-configured',
      confidence_threshold: 0.5,
      tile_manifest_path: '/tiles/manifest.json',
    }

    const response = await segmentationApi.runAsync(payload)

    expect(response.status).toBe('queued')
    expect(fetchMock).toHaveBeenCalledOnce()
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/v1/segmentation/run-async?project_id=project%201')
    expect(init).toMatchObject({ method: 'POST', credentials: 'same-origin' })
    expect(JSON.parse(String(init.body))).toEqual(payload)
  })

  it('scopes a persisted run read to the active guest project', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
      data: {
        id: 'run-1',
        analysis_type: 'segmentation',
        status: 'success',
        project_id: 'project 1',
        parameters_json: {},
      },
    }), { status: 200, headers: { 'Content-Type': 'application/json' } }))
    vi.stubGlobal('fetch', fetchMock)

    await segmentationApi.getRun('run-1', 'project 1')

    expect(fetchMock).toHaveBeenCalledOnce()
    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/segmentation/runs/run-1?project_id=project+1')
  })
})
