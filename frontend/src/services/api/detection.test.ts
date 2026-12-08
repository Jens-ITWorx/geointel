import { afterEach, describe, expect, it, vi } from 'vitest'
import type { DetectionRunRequest } from '../../types'
import { detectionApi } from './detection'

describe('detectionApi.runAsync', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('starts production inference only through the queued endpoint', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
      data: {
        id: 'job-1',
        job_type: 'detection.run',
        status: 'queued',
        project_id: 'project 1',
        parameters_json: {},
      },
    }), { status: 200, headers: { 'Content-Type': 'application/json' } }))
    vi.stubGlobal('fetch', fetchMock)
    const payload: DetectionRunRequest = {
      project_id: 'project 1',
      dataset_id: 'dataset-1',
      model_id: 'yolo-configured',
      confidence_threshold: 0.15,
      tile_manifest_path: '/tiles/manifest.json',
    }

    const response = await detectionApi.runAsync(payload)

    expect(response.status).toBe('queued')
    expect(fetchMock).toHaveBeenCalledOnce()
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/v1/detection/run-async?project_id=project%201')
    expect(init).toMatchObject({ method: 'POST', credentials: 'same-origin' })
    expect(JSON.parse(String(init.body))).toEqual(payload)
  })
})
