import { describe, expect, it, vi } from 'vitest'
import type { JobRead, SegmentationRunRead, SegmentationRunRequest } from '../types'
import {
  completedSegmentationResponse,
  SegmentationJobError,
  waitForSegmentationJob,
} from './segmentationJob'

const projectId = 'project-1'
const datasetId = 'dataset-1'
const jobId = 'job-1'

function job(status: string, overrides: Partial<JobRead> = {}): JobRead {
  return {
    id: jobId,
    job_type: 'segmentation.run',
    status,
    project_id: projectId,
    dataset_id: datasetId,
    parameters_json: {},
    ...overrides,
  }
}

function run(overrides: Partial<SegmentationRunRead> = {}): SegmentationRunRead {
  return {
    id: 'run-1',
    project_id: projectId,
    dataset_id: datasetId,
    job_id: jobId,
    analysis_type: 'segmentation',
    status: 'success',
    model_name: 'yolo-seg-configured',
    parameters_json: {},
    result_json: { segmentation_count: 4 },
    ...overrides,
  }
}

const request: SegmentationRunRequest = {
  project_id: projectId,
  dataset_id: datasetId,
  model_id: 'yolo-seg-configured',
  confidence_threshold: 0.5,
  tile_manifest_path: '/tiles/manifest.json',
}

describe('waitForSegmentationJob', () => {
  it('polls the project-bound job until the GPU task succeeds', async () => {
    const readJob = vi.fn()
      .mockResolvedValueOnce(job('running'))
      .mockResolvedValueOnce(job('success', { result_json: { segmentation_count: 4 } }))
    const statuses: string[] = []

    const completed = await waitForSegmentationJob({
      projectId,
      initialJob: job('queued'),
      intervalMs: 0,
      readJob,
      onStatus: (value) => statuses.push(value.status),
    })

    expect(completed.status).toBe('success')
    expect(statuses).toEqual(['queued', 'running', 'success'])
    expect(readJob).toHaveBeenNthCalledWith(1, projectId, jobId)
    expect(readJob).toHaveBeenCalledTimes(2)
  })

  it('keeps server failure and timeout distinct from a valid empty result', async () => {
    await expect(waitForSegmentationJob({
      projectId,
      initialJob: job('failed', {
        error_message: 'NVIDIA CUDA is niet beschikbaar',
        result_json: { error_code: 'SEGMENTATION_ACCELERATOR_UNAVAILABLE' },
      }),
      intervalMs: 0,
    })).rejects.toMatchObject({
      name: 'SegmentationJobError',
      code: 'SEGMENTATION_ACCELERATOR_UNAVAILABLE',
      message: 'NVIDIA CUDA is niet beschikbaar',
    })

    await expect(waitForSegmentationJob({
      projectId,
      initialJob: job('running'),
      intervalMs: 0,
      timeoutMs: 0,
    })).rejects.toMatchObject({ code: 'SEGMENTATION_JOB_POLL_TIMEOUT' })
  })

  it('rejects partial, cross-project and wrong-task jobs', async () => {
    await expect(waitForSegmentationJob({
      projectId,
      initialJob: job('partial'),
      intervalMs: 0,
    })).rejects.toBeInstanceOf(SegmentationJobError)

    await expect(waitForSegmentationJob({
      projectId,
      initialJob: job('success', { project_id: 'other-project' }),
      intervalMs: 0,
    })).rejects.toMatchObject({ code: 'SEGMENTATION_JOB_IDENTITY_MISMATCH' })

    await expect(waitForSegmentationJob({
      projectId,
      initialJob: job('success', { job_type: 'detection.run' }),
      intervalMs: 0,
    })).rejects.toMatchObject({ code: 'SEGMENTATION_JOB_IDENTITY_MISMATCH' })
  })
})

describe('completedSegmentationResponse', () => {
  it('accepts a persisted zero-result run without claiming that the area is empty', () => {
    const response = completedSegmentationResponse(
      request,
      job('success', { result_json: { segmentation_count: 0 } }),
      run({ result_json: { segmentation_count: 0 } }),
    )

    expect(response.segmentation_count).toBe(0)
    expect(response.status).toBe('success')
    expect(response.message).toContain('bewijst niet')
  })

  it('fails closed for missing counts or a mismatched persisted run', () => {
    expect(() => completedSegmentationResponse(
      request,
      job('success'),
      run({ result_json: null }),
    )).toThrowError(SegmentationJobError)

    expect(() => completedSegmentationResponse(
      request,
      job('success', { result_json: { segmentation_count: 2 } }),
      run({ project_id: 'other-project' }),
    )).toThrowError(SegmentationJobError)

    expect(() => completedSegmentationResponse(
      request,
      job('success', { result_json: { segmentation_count: 2 } }),
      run({ model_name: 'sam-configured' }),
    )).toThrowError(SegmentationJobError)
  })
})
