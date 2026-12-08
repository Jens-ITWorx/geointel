import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { DetectionRunRead, JobRead, YoloPreflightResponse } from '../types'

const mocks = vi.hoisted(() => ({
  listModels: vi.fn(),
  listModelAssets: vi.fn(),
  getYoloPreflight: vi.fn(),
  runAsync: vi.fn(),
  listRuns: vi.fn(),
  listDetections: vi.fn(),
  getRunGeoJson: vi.fn(),
  getRun: vi.fn(),
  compareWithReference: vi.fn(),
  rasterInspect: vi.fn(),
  rasterTile: vi.fn(),
  upload: vi.fn(),
}))

vi.mock('../services/api', () => ({
  detectionApi: {
    listModels: mocks.listModels,
    listModelAssets: mocks.listModelAssets,
    getYoloPreflight: mocks.getYoloPreflight,
    runAsync: mocks.runAsync,
    listRuns: mocks.listRuns,
    listDetections: mocks.listDetections,
    getRunGeoJson: mocks.getRunGeoJson,
    getRun: mocks.getRun,
    compareWithReference: mocks.compareWithReference,
  },
  datasetsApi: {
    rasterInspect: mocks.rasterInspect,
    rasterTile: mocks.rasterTile,
    upload: mocks.upload,
  },
}))

import { useDetectionWorkflow } from './useDetectionWorkflow'

const projectId = 'project-1'
const datasetId = 'dataset-1'
const jobId = 'job-1'
const analysisRunId = 'run-1'

const completedJob: JobRead = {
  id: jobId,
  job_type: 'detection.run',
  status: 'success',
  project_id: projectId,
  dataset_id: datasetId,
  parameters_json: {},
  result_json: { detection_count: 1 },
}

const persistedRun: DetectionRunRead = {
  id: analysisRunId,
  project_id: projectId,
  dataset_id: datasetId,
  job_id: jobId,
  analysis_type: 'detection',
  status: 'success',
  model_name: 'yolo-configured',
  parameters_json: {},
  result_json: { detection_count: 1 },
}

function preflight(acceleratorReady: boolean): YoloPreflightResponse {
  return {
    model_id: 'yolo-configured',
    status: acceleratorReady ? 'ready' : 'accelerator_unavailable',
    message: acceleratorReady ? 'Gereed' : 'NVIDIA CUDA is niet beschikbaar',
    checks: {
      enabled: true,
      dependencies_available: true,
      accelerator_ready: acceleratorReady,
      model_path_set: true,
      model_file_exists: true,
      model_load_requested: false,
      manifest_path_set: true,
      manifest_valid: true,
      tile_paths_exist: true,
      tile_limit_ok: true,
    },
    runtime: { dependencies_assumed: false, cuda_available: acceleratorReady },
    tile_count: 1,
    max_tiles: 256,
    will_download_models: false,
    will_run_inference: acceleratorReady,
  }
}

function renderWorkflow() {
  const loadProjectData = vi.fn().mockResolvedValue(undefined)
  const loadQualityChecks = vi.fn().mockResolvedValue([])
  const view = renderHook(() => useDetectionWorkflow({
    selectedProjectId: projectId,
    rasterDatasets: [],
    qaIouThreshold: 0.5,
    loadProjectData,
    loadQualityChecks,
  }))
  return { ...view, loadProjectData }
}

describe('useDetectionWorkflow GPU execution', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.listRuns.mockResolvedValue({ items: [persistedRun], total: 1 })
    mocks.listDetections.mockResolvedValue({ items: [], total: 1, truncated: false })
    mocks.getRunGeoJson.mockResolvedValue({ type: 'FeatureCollection', features: [] })
    mocks.listModels.mockResolvedValue({
      models: [{
        model_id: 'yolo-configured',
        display_name: 'YOLO',
        framework: 'ultralytics/pytorch',
        task_type: 'object_detection',
        supported_classes: ['building'],
        configured: true,
        status: 'configured',
        limitation_message: '',
        operator_review_required: true,
      }],
    })
    mocks.listModelAssets.mockResolvedValue({ items: [], total: 0, model_directory: '/models' })
  })

  it('queues, follows and loads a persisted result without a synchronous inference fallback', async () => {
    mocks.runAsync.mockResolvedValue(completedJob)
    const { result, loadProjectData } = renderWorkflow()

    act(() => {
      result.current.setSelectedDetectionDatasetId(datasetId)
      result.current.setDetectionTileManifestPath('/tiles/manifest.json')
    })
    await act(async () => {
      await result.current.runDetection()
    })

    expect(mocks.runAsync).toHaveBeenCalledWith(expect.objectContaining({
      project_id: projectId,
      dataset_id: datasetId,
      model_id: 'yolo-configured',
      tile_manifest_path: '/tiles/manifest.json',
    }))
    expect(result.current.detectionJob?.status).toBe('success')
    expect(result.current.detectionRunResult).toMatchObject({
      analysis_run_id: analysisRunId,
      job_id: jobId,
      detection_count: 1,
      status: 'success',
    })
    expect(result.current.detectionWorkflowStage).toBe('complete')
    expect(result.current.detectionRunError).toBeNull()
    expect(loadProjectData).toHaveBeenCalledWith(projectId)
  })

  it('blocks the queue when preflight says the NVIDIA accelerator is unavailable', async () => {
    mocks.getYoloPreflight.mockResolvedValue(preflight(false))
    const { result } = renderWorkflow()

    await act(async () => {
      await result.current.loadDetectionModels()
    })
    act(() => {
      result.current.setSelectedDetectionDatasetId(datasetId)
      result.current.setDetectionTileManifestPath('/tiles/manifest.json')
    })
    await act(async () => {
      await result.current.prepareAndRunDetection()
    })

    expect(mocks.runAsync).not.toHaveBeenCalled()
    expect(result.current.detectionWorkflowStage).toBe('failed')
    expect(result.current.detectionRunError).toContain('NVIDIA CUDA')
  })

  it('does not let a late run list from another project overwrite the active project', async () => {
    let resolveOlder!: (value: { items: DetectionRunRead[]; total: number }) => void
    let resolveNewer!: (value: { items: DetectionRunRead[]; total: number }) => void
    mocks.listRuns
      .mockReturnValueOnce(new Promise((resolve) => { resolveOlder = resolve }))
      .mockReturnValueOnce(new Promise((resolve) => { resolveNewer = resolve }))
    const loadProjectData = vi.fn().mockResolvedValue(undefined)
    const loadQualityChecks = vi.fn().mockResolvedValue([])
    const { result, rerender } = renderHook(
      ({ selectedProjectId }) => useDetectionWorkflow({
        selectedProjectId,
        rasterDatasets: [],
        qaIouThreshold: 0.5,
        loadProjectData,
        loadQualityChecks,
      }),
      { initialProps: { selectedProjectId: 'project-1' } },
    )

    let olderRequest!: Promise<void>
    let newerRequest!: Promise<void>
    act(() => { olderRequest = result.current.loadDetectionRuns('project-1') })
    rerender({ selectedProjectId: 'project-2' })
    act(() => { newerRequest = result.current.loadDetectionRuns('project-2') })

    const projectTwoRun = { ...persistedRun, id: 'run-2', project_id: 'project-2' }
    await act(async () => {
      resolveNewer({ items: [projectTwoRun], total: 1 })
      await newerRequest
    })
    await act(async () => {
      resolveOlder({ items: [persistedRun], total: 1 })
      await olderRequest
    })

    expect(result.current.detectionRuns).toEqual([projectTwoRun])
    expect(result.current.selectedDetectionRunId).toBe('run-2')
  })

  it('does not let late detection results from another project overwrite the active project', async () => {
    type DetectionList = { items: Array<{ id: string }>; total: number; truncated: boolean }
    type DetectionGeoJson = { type: 'FeatureCollection'; features: Array<{ id: string }> }
    let resolveOlderList!: (value: DetectionList) => void
    let resolveNewerList!: (value: DetectionList) => void
    let resolveOlderGeoJson!: (value: DetectionGeoJson) => void
    let resolveNewerGeoJson!: (value: DetectionGeoJson) => void
    mocks.listDetections
      .mockReturnValueOnce(new Promise((resolve) => { resolveOlderList = resolve }))
      .mockReturnValueOnce(new Promise((resolve) => { resolveNewerList = resolve }))
    mocks.getRunGeoJson
      .mockReturnValueOnce(new Promise((resolve) => { resolveOlderGeoJson = resolve }))
      .mockReturnValueOnce(new Promise((resolve) => { resolveNewerGeoJson = resolve }))
    const loadProjectData = vi.fn().mockResolvedValue(undefined)
    const loadQualityChecks = vi.fn().mockResolvedValue([])
    const { result, rerender } = renderHook(
      ({ selectedProjectId }) => useDetectionWorkflow({
        selectedProjectId,
        rasterDatasets: [],
        qaIouThreshold: 0.5,
        loadProjectData,
        loadQualityChecks,
      }),
      { initialProps: { selectedProjectId: 'project-1' } },
    )

    let olderRequest!: Promise<void>
    let newerRequest!: Promise<void>
    act(() => { olderRequest = result.current.loadDetectionResults('run-1') })
    rerender({ selectedProjectId: 'project-2' })
    act(() => { newerRequest = result.current.loadDetectionResults('run-2') })

    await act(async () => {
      resolveNewerList({ items: [{ id: 'result-2' }], total: 1, truncated: false })
      resolveNewerGeoJson({ type: 'FeatureCollection', features: [{ id: 'feature-2' }] })
      await newerRequest
    })
    await act(async () => {
      resolveOlderList({ items: [{ id: 'result-1' }], total: 1, truncated: false })
      resolveOlderGeoJson({ type: 'FeatureCollection', features: [{ id: 'feature-1' }] })
      await olderRequest
    })

    expect(result.current.detectionItems).toEqual([{ id: 'result-2' }])
    expect(result.current.detectionGeoJson).toEqual({
      type: 'FeatureCollection',
      features: [{ id: 'feature-2' }],
    })
    expect(result.current.loadingDetectionResults).toBe(false)
  })

  it('drops a late queue response when the user has already changed project', async () => {
    let resolveQueuedJob!: (value: JobRead) => void
    mocks.runAsync.mockReturnValue(new Promise((resolve) => { resolveQueuedJob = resolve }))
    const loadProjectData = vi.fn().mockResolvedValue(undefined)
    const loadQualityChecks = vi.fn().mockResolvedValue([])
    const { result, rerender } = renderHook(
      ({ selectedProjectId }) => useDetectionWorkflow({
        selectedProjectId,
        rasterDatasets: [],
        qaIouThreshold: 0.5,
        loadProjectData,
        loadQualityChecks,
      }),
      { initialProps: { selectedProjectId: 'project-1' } },
    )
    act(() => {
      result.current.setSelectedDetectionDatasetId(datasetId)
      result.current.setDetectionTileManifestPath('/tiles/manifest.json')
    })

    let request!: Promise<void>
    act(() => { request = result.current.runDetection() })
    rerender({ selectedProjectId: 'project-2' })
    await act(async () => {
      resolveQueuedJob(completedJob)
      await request
    })

    expect(result.current.detectionJob).toBeNull()
    expect(result.current.detectionRunResult).toBeNull()
    expect(result.current.runningDetection).toBe(false)
    expect(mocks.getRun).not.toHaveBeenCalled()
  })
})
