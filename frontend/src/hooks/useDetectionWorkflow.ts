import { useEffect, useRef, useState } from 'react'
import { datasetsApi, detectionApi } from '../services/api'
import type {
  DatasetCreateResponse,
  DetectionModelCapability,
  DetectionQaResult,
  DetectionRead,
  DetectionRunRead,
  DetectionRunResponse,
  JobRead,
  ModelAssetRead,
  QualityCheckRead,
  YoloPreflightResponse,
} from '../types'
import { formatError } from '../lib/formatError'
import { rasterTileCount } from '../lib/rasterTiling'
import {
  analysisRunIdFromJob,
  completedDetectionResponse,
  DetectionJobError,
  waitForDetectionJob,
} from '../services/detectionJob'

interface DetectionWorkflowOptions {
  selectedProjectId: string | null
  rasterDatasets: DatasetCreateResponse[]
  qaIouThreshold: number
  loadProjectData: (projectId: string) => Promise<unknown>
  loadQualityChecks: (projectId?: string | null) => Promise<QualityCheckRead[] | void>
}

interface DetectionOperatorProfileSelection {
  modelAssetId: string
  confidenceThreshold: number
}

export type DetectionWorkflowStage =
  | 'idle'
  | 'uploading'
  | 'ready'
  | 'tiling'
  | 'validating'
  | 'detecting'
  | 'loading'
  | 'complete'
  | 'failed'

export interface DetectionCalibrationRunRow {
  threshold: number
  status: 'queued' | 'running' | 'success' | 'failed'
  analysis_run_id?: string | null
  job_id?: string | null
  quality_check_id?: string | null
  detection_count?: number | null
  precision?: number | null
  recall?: number | null
  f1_score?: number | null
  false_positives?: number | null
  false_negatives?: number | null
  /** The F1-optimal cut among the requested thresholds. */
  best_f1?: boolean
  message?: string | null
}

function parseCalibrationThresholds(value: string): number[] {
  const tokens = value
    .split(/[\s,;]+/)
    .map((token) => token.trim())
    .filter(Boolean)
  const thresholds: number[] = []
  for (const token of tokens) {
    const threshold = Number(token)
    if (!Number.isFinite(threshold) || threshold < 0 || threshold > 1) {
      return []
    }
    if (!thresholds.includes(threshold)) {
      thresholds.push(threshold)
    }
  }
  return thresholds
}

function tileManifestPathFromJob(job: JobRead): string | null {
  const manifestPath = job.result_json?.manifest_path
  return typeof manifestPath === 'string' && manifestPath.trim().length > 0 ? manifestPath.trim() : null
}

function isAbortError(error: unknown): boolean {
  return error instanceof Error && error.name === 'AbortError'
}

function abortedError(): Error {
  const error = new Error('Het volgen van de detectietaak is gestopt')
  error.name = 'AbortError'
  return error
}

export function useDetectionWorkflow({
  selectedProjectId,
  qaIouThreshold,
  loadProjectData,
  loadQualityChecks,
}: DetectionWorkflowOptions) {
  const [detectionModels, setDetectionModels] = useState<DetectionModelCapability[]>([])
  const [modelAssets, setModelAssets] = useState<ModelAssetRead[]>([])
  const [loadingDetectionModels, setLoadingDetectionModels] = useState(false)
  const [detectionModelError, setDetectionModelError] = useState<string | null>(null)
  const [modelAssetError, setModelAssetError] = useState<string | null>(null)
  const [selectedDetectionDatasetId, setSelectedDetectionDatasetId] = useState('')
  const [selectedDetectionModelId, setSelectedDetectionModelId] = useState('yolo-configured')
  const [selectedModelAssetId, setSelectedModelAssetId] = useState('')
  const [detectionTileManifestPath, setDetectionTileManifestPath] = useState('')
  const [detectionConfidenceThreshold, setDetectionConfidenceThreshold] = useState(0.15)
  const [runningDetection, setRunningDetection] = useState(false)
  const [detectionJob, setDetectionJob] = useState<JobRead | null>(null)
  const [detectionRunResult, setDetectionRunResult] = useState<DetectionRunResponse | null>(null)
  const [detectionRunError, setDetectionRunError] = useState<string | null>(null)
  const [detectionRuns, setDetectionRuns] = useState<DetectionRunRead[]>([])
  const [selectedDetectionRunId, setSelectedDetectionRunId] = useState('')
  const [detectionItems, setDetectionItems] = useState<DetectionRead[]>([])
  // The server returns one page; a regional run holds far more than it draws.
  const [detectionTotal, setDetectionTotal] = useState(0)
  const [detectionTruncated, setDetectionTruncated] = useState(false)
  const [detectionGeoJson, setDetectionGeoJson] = useState<GeoJSON.FeatureCollection | null>(null)
  const [detectionClassFilter, setDetectionClassFilter] = useState('')
  const [detectionMinConfidenceFilter, setDetectionMinConfidenceFilter] = useState(0)
  const [loadingDetectionResults, setLoadingDetectionResults] = useState(false)
  const [detectionReferenceDatasetId, setDetectionReferenceDatasetId] = useState('')
  const [detectionQaResult, setDetectionQaResult] = useState<DetectionQaResult | null>(null)
  const [detectionQaError, setDetectionQaError] = useState<string | null>(null)
  const [runningDetectionQa, setRunningDetectionQa] = useState(false)
  const [yoloPreflight, setYoloPreflight] = useState<YoloPreflightResponse | null>(null)
  const [loadingYoloPreflight, setLoadingYoloPreflight] = useState(false)
  const [yoloPreflightError, setYoloPreflightError] = useState<string | null>(null)
  const [calibrationThresholdText, setCalibrationThresholdText] = useState('0.50 0.25 0.15')
  const [runningDetectionCalibration, setRunningDetectionCalibration] = useState(false)
  const [detectionCalibrationRows, setDetectionCalibrationRows] = useState<DetectionCalibrationRunRow[]>([])
  const [detectionCalibrationError, setDetectionCalibrationError] = useState<string | null>(null)
  const [detectionWorkflowStage, setDetectionWorkflowStage] = useState<DetectionWorkflowStage>('idle')
  const activeDetectionControllerRef = useRef<AbortController | null>(null)
  const selectedProjectIdRef = useRef(selectedProjectId)
  const detectionExecutionSequence = useRef(0)
  const detectionRunsRequestSequence = useRef(0)
  const detectionResultsRequestSequence = useRef(0)
  const detectionQaRequestSequence = useRef(0)
  const detectionCalibrationSequence = useRef(0)
  selectedProjectIdRef.current = selectedProjectId

  useEffect(() => {
    activeDetectionControllerRef.current?.abort()
    activeDetectionControllerRef.current = null
    detectionExecutionSequence.current += 1
    detectionQaRequestSequence.current += 1
    detectionCalibrationSequence.current += 1
    setDetectionJob(null)
    setRunningDetection(false)
    setDetectionRunResult(null)
    setDetectionRunError(null)
    setDetectionWorkflowStage('idle')
    setDetectionQaResult(null)
    setDetectionQaError(null)
    setRunningDetectionQa(false)
    setDetectionCalibrationRows([])
    setDetectionCalibrationError(null)
    setRunningDetectionCalibration(false)
    return () => {
      activeDetectionControllerRef.current?.abort()
    }
  }, [selectedProjectId])

  const loadDetectionModels = async () => {
    setLoadingDetectionModels(true)
    setDetectionModelError(null)
    setModelAssetError(null)
    try {
      const response = await detectionApi.listModels()
      setDetectionModels(response.models)
      const selectedModelStillAvailable = response.models.some((model) => model.model_id === selectedDetectionModelId)
      if (!selectedModelStillAvailable && response.models.length > 0) {
        const configuredModel = response.models.find(
          (model) => model.configured && model.model_id !== 'manual-fixture-detector',
        )
        setSelectedDetectionModelId(configuredModel?.model_id ?? response.models[0].model_id)
      }
    } catch (error) {
      setDetectionModelError(formatError(error, 'De detectiemodellen konden niet worden geladen'))
    }
    try {
      const assetResponse = await detectionApi.listModelAssets()
      setModelAssets(assetResponse.items)
      const activeAsset = assetResponse.items.find((asset) => asset.active) ?? null
      const selectedAssetStillAvailable = assetResponse.items.some((asset) => asset.model_asset_id === selectedModelAssetId)
      const nextAssetId = selectedAssetStillAvailable ? selectedModelAssetId : activeAsset?.model_asset_id ?? ''
      setSelectedModelAssetId(nextAssetId)
      try {
        const preflight = await detectionApi.getYoloPreflight({ model_asset_id: nextAssetId || null })
        setYoloPreflight(preflight)
        setYoloPreflightError(null)
      } catch (error) {
        setYoloPreflightError(formatError(error, 'De modelcontrole kon niet worden opgehaald'))
      }
    } catch (error) {
      setModelAssets([])
      setModelAssetError(formatError(error, 'De lokale modelbestanden konden niet worden geladen'))
    } finally {
      setLoadingDetectionModels(false)
    }
  }

  const loadYoloPreflight = async (tileManifestPath = detectionTileManifestPath) => {
    setLoadingYoloPreflight(true)
    setYoloPreflightError(null)
    try {
      const response = await detectionApi.getYoloPreflight({
        tile_manifest_path: tileManifestPath.trim() || null,
        model_asset_id: selectedModelAssetId || null,
      })
      setYoloPreflight(response)
    } catch (error) {
      setYoloPreflightError(formatError(error, 'De modelcontrole kon niet worden opgehaald'))
    } finally {
      setLoadingYoloPreflight(false)
    }
  }

  const loadDetectionRuns = async (projectId = selectedProjectId) => {
    const sequence = detectionRunsRequestSequence.current + 1
    detectionRunsRequestSequence.current = sequence
    if (!projectId) {
      setDetectionRuns([])
      return
    }
    try {
      const response = await detectionApi.listRuns({ project_id: projectId })
      if (
        detectionRunsRequestSequence.current !== sequence
        || selectedProjectIdRef.current !== projectId
      ) return
      setDetectionRuns(response.items)
      setSelectedDetectionRunId((current) => current || response.items[0]?.id || '')
    } catch (error) {
      if (
        detectionRunsRequestSequence.current === sequence
        && selectedProjectIdRef.current === projectId
      ) {
        setDetectionRunError(formatError(error, 'De detectieruns konden niet worden geladen'))
      }
    }
  }

  const loadDetectionResults = async (analysisRunId = selectedDetectionRunId) => {
    const sequence = detectionResultsRequestSequence.current + 1
    detectionResultsRequestSequence.current = sequence
    const requestProjectId = selectedProjectIdRef.current
    if (!analysisRunId || !requestProjectId) {
      setDetectionItems([])
      setDetectionTotal(0)
      setDetectionTruncated(false)
      setDetectionGeoJson(null)
      return
    }
    setLoadingDetectionResults(true)
    setDetectionRunError(null)
    try {
      const params = {
        project_id: requestProjectId,
        class_name: detectionClassFilter || null,
        min_confidence: detectionMinConfidenceFilter > 0 ? detectionMinConfidenceFilter : null,
      }
      const [detectionsResponse, geoJsonResponse] = await Promise.all([
        detectionApi.listDetections(analysisRunId, params),
        detectionApi.getRunGeoJson(analysisRunId, params),
      ])
      if (
        detectionResultsRequestSequence.current !== sequence
        || selectedProjectIdRef.current !== requestProjectId
      ) return
      setDetectionItems(detectionsResponse.items)
      setDetectionTotal(detectionsResponse.total)
      setDetectionTruncated(Boolean(detectionsResponse.truncated))
      setDetectionGeoJson(geoJsonResponse)
    } catch (error) {
      if (
        detectionResultsRequestSequence.current === sequence
        && selectedProjectIdRef.current === requestProjectId
      ) {
        setDetectionRunError(formatError(error, 'De detectieresultaten konden niet worden geladen'))
      }
    } finally {
      if (
        detectionResultsRequestSequence.current === sequence
        && selectedProjectIdRef.current === requestProjectId
      ) {
        setLoadingDetectionResults(false)
      }
    }
  }

  const executeDetection = async (
    projectId: string,
    datasetId: string,
    manifestPath: string | null,
    modelId = selectedDetectionModelId,
    modelAssetId = selectedModelAssetId,
    confidenceThreshold = detectionConfidenceThreshold,
    parametersJson: Record<string, unknown> = {},
  ) => {
    if (
      (activeDetectionControllerRef.current && !activeDetectionControllerRef.current.signal.aborted)
      || detectionJob?.status === 'queued'
      || detectionJob?.status === 'running'
    ) {
      throw new DetectionJobError(
        'Er wordt al een GPU-detectietaak gevolgd. Wacht tot die taak klaar is voordat u een nieuwe start.',
        'DETECTION_JOB_ALREADY_ACTIVE',
        detectionJob?.id ?? 'unknown',
      )
    }

    const request = {
      project_id: projectId,
      dataset_id: datasetId,
      model_id: modelId,
      model_asset_id: modelAssetId || null,
      confidence_threshold: confidenceThreshold,
      tile_manifest_path: manifestPath,
      parameters_json: parametersJson,
    }
    const controller = new AbortController()
    const executionSequence = detectionExecutionSequence.current + 1
    detectionExecutionSequence.current = executionSequence
    activeDetectionControllerRef.current = controller
    const assertExecutionCurrent = () => {
      if (
        controller.signal.aborted
        || detectionExecutionSequence.current !== executionSequence
        || selectedProjectIdRef.current !== projectId
      ) {
        throw abortedError()
      }
    }
    try {
      setDetectionJob(null)
      const queuedJob = await detectionApi.runAsync(request)
      assertExecutionCurrent()
      setDetectionJob(queuedJob)
      const completedJob = await waitForDetectionJob({
        projectId,
        initialJob: queuedJob,
        signal: controller.signal,
        onStatus: (job) => {
          if (
            detectionExecutionSequence.current === executionSequence
            && selectedProjectIdRef.current === projectId
          ) {
            setDetectionJob(job)
          }
        },
      })
      assertExecutionCurrent()
      const explicitAnalysisRunId = analysisRunIdFromJob(completedJob)
      const run = explicitAnalysisRunId
        ? await detectionApi.getRun(explicitAnalysisRunId, projectId)
        : (await detectionApi.listRuns({ project_id: projectId, dataset_id: datasetId })).items
            .find((candidate) => candidate.job_id === completedJob.id)
      assertExecutionCurrent()
      if (!run) {
        throw new DetectionJobError(
          'De GPU-taak is voltooid, maar de bijbehorende bewaarde detectierun ontbreekt.',
          'DETECTION_RUN_RESULT_NOT_FOUND',
          completedJob.id,
        )
      }
      const result = completedDetectionResponse(request, completedJob, run)
      setDetectionRunResult(result)
      setSelectedDetectionRunId(result.analysis_run_id)
      setDetectionWorkflowStage('loading')
      await loadDetectionRuns(projectId)
      assertExecutionCurrent()
      await loadDetectionResults(result.analysis_run_id)
      assertExecutionCurrent()
      await loadProjectData(projectId)
      assertExecutionCurrent()
      return result
    } finally {
      if (activeDetectionControllerRef.current === controller) {
        activeDetectionControllerRef.current = null
      }
    }
  }

  const runDetection = async () => {
    if (!selectedProjectId) {
      setDetectionRunError('Kies eerst een werkruimte')
      return
    }
    const projectId = selectedProjectId
    const datasetId = selectedDetectionDatasetId
    if (!datasetId) {
      setDetectionRunError('Kies eerst een rasterbron')
      return
    }
    setDetectionRunError(null)
    setDetectionRunResult(null)
    setRunningDetection(true)
    setDetectionWorkflowStage('detecting')
    try {
      await executeDetection(projectId, datasetId, detectionTileManifestPath.trim() || null)
      if (selectedProjectIdRef.current === projectId) {
        setDetectionWorkflowStage('complete')
      }
    } catch (error) {
      if (!isAbortError(error) && selectedProjectIdRef.current === projectId) {
        setDetectionRunError(formatError(error, 'De gebouwherkenning is mislukt.'))
        setDetectionWorkflowStage('failed')
      }
    } finally {
      if (selectedProjectIdRef.current === projectId) {
        setRunningDetection(false)
      }
    }
  }

  const uploadDetectionRaster = async (file: File): Promise<boolean> => {
    if (!selectedProjectId) {
      setDetectionRunError('De regionale werkruimte is nog niet geladen')
      return false
    }
    const projectId = selectedProjectId
    setDetectionRunError(null)
    setDetectionWorkflowStage('uploading')
    try {
      const dataset = await datasetsApi.upload(projectId, {
        file,
        datasetType: 'raster',
        source: 'user_upload',
        datasetRole: 'source',
        sourceName: 'manual',
        sourceMetadataJson: JSON.stringify({ purpose: 'building_detection' }),
        provenanceMetadataJson: JSON.stringify({ original_filename: file.name, acquisition: 'explicit_user_upload' }),
      })
      if (selectedProjectIdRef.current !== projectId) throw abortedError()
      setSelectedDetectionDatasetId(dataset.id)
      setDetectionTileManifestPath('')
      setDetectionRunResult(null)
      setDetectionWorkflowStage('ready')
      await loadProjectData(projectId)
      if (selectedProjectIdRef.current !== projectId) throw abortedError()
      return true
    } catch (error) {
      if (!isAbortError(error) && selectedProjectIdRef.current === projectId) {
        setDetectionRunError(formatError(error, 'Het luchtbeeld kon niet worden toegevoegd'))
        setDetectionWorkflowStage('failed')
      }
      return false
    }
  }

  const prepareAndRunDetection = async (
    datasetIdOverride?: string,
    modelIdOverride?: string,
  ): Promise<DetectionRunResponse | null> => {
    if (!selectedProjectId) {
      setDetectionRunError('De regionale werkruimte is nog niet geladen')
      return null
    }
    const projectId = selectedProjectId
    const assertProjectCurrent = () => {
      if (selectedProjectIdRef.current !== projectId) throw abortedError()
    }
    const datasetId = datasetIdOverride || selectedDetectionDatasetId
    if (!datasetId) {
      setDetectionRunError('Kies of voeg eerst een gegeorefereerd luchtbeeld toe')
      return null
    }
    const effectiveModelId = modelIdOverride || selectedDetectionModelId
    const effectiveModelAssetId = effectiveModelId === 'yolo-configured'
      ? modelAssets.find((asset) => asset.active)?.model_asset_id ?? selectedModelAssetId
      : selectedModelAssetId
    const selectedModel = detectionModels.find((model) => model.model_id === effectiveModelId)
    if (!selectedModel?.configured || effectiveModelId === 'manual-fixture-detector') {
      setDetectionRunError('Het gekozen productie-analysemodel is niet beschikbaar; vernieuw de modelstatus en controleer de serverconfiguratie')
      return null
    }
    if (effectiveModelId === 'yolo-configured' && modelAssets.length > 0 && !effectiveModelAssetId) {
      setDetectionRunError('Kies eerst een lokaal modelbestand')
      return null
    }

    setDetectionRunError(null)
    setDetectionRunResult(null)
    setRunningDetection(true)
    try {
      let manifestPath = detectionTileManifestPath.trim()
      if (!manifestPath) {
        setDetectionWorkflowStage('tiling')
        const inspection = await datasetsApi.rasterInspect(projectId, datasetId)
        assertProjectCurrent()
        const expectedTileCount = rasterTileCount(inspection.metadata, 512, 64)
        const maxTiles = yoloPreflight?.max_tiles
        if (expectedTileCount === null) {
          throw new Error('De afmetingen van het luchtbeeld konden niet veilig worden bepaald')
        }
        if (!Number.isInteger(maxTiles) || (maxTiles ?? 0) <= 0) {
          throw new Error('De serverlimiet voor beeldtegels kon niet betrouwbaar worden opgehaald; vernieuw eerst de modelstatus')
        }
        if (expectedTileCount > maxTiles!) {
          throw new Error(
            `Dit luchtbeeld zou ${expectedTileCount} beeldtegels maken; het veilige maximum is ${maxTiles}. Knip het beeld eerst tot het gewenste werkgebied.`,
          )
        }
        const tileJob = await datasetsApi.rasterTile(projectId, datasetId, {
          tile_size: 512,
          overlap: 64,
        })
        assertProjectCurrent()
        manifestPath = tileManifestPathFromJob(tileJob) ?? ''
        if (!manifestPath) {
          throw new Error(tileJob.error_message || 'De tegelvoorbereiding leverde geen geldig manifest op')
        }
        setDetectionTileManifestPath(manifestPath)
      }

      setDetectionWorkflowStage('validating')
      const preflight = await detectionApi.getYoloPreflight({
        tile_manifest_path: manifestPath,
        model_asset_id: effectiveModelAssetId || null,
      })
      assertProjectCurrent()
      setYoloPreflight(preflight)
      setYoloPreflightError(null)
      if (
        !preflight.checks.manifest_valid ||
        !preflight.checks.tile_paths_exist ||
        !preflight.checks.tile_limit_ok ||
        !preflight.checks.dependencies_available ||
        preflight.checks.accelerator_ready !== true ||
        !preflight.checks.model_file_exists
      ) {
        throw new Error(preflight.message || 'De beeldtegels of modelruntime zijn niet startklaar')
      }

      setDetectionWorkflowStage('detecting')
      const result = await executeDetection(
        projectId,
        datasetId,
        manifestPath,
        effectiveModelId,
        effectiveModelAssetId,
      )
      assertProjectCurrent()
      setDetectionWorkflowStage('complete')
      return result
    } catch (error) {
      if (!isAbortError(error) && selectedProjectIdRef.current === projectId) {
        setDetectionRunError(formatError(error, 'De beeldanalyse is mislukt'))
        setDetectionWorkflowStage('failed')
      }
      return null
    } finally {
      if (selectedProjectIdRef.current === projectId) {
        setRunningDetection(false)
      }
    }
  }

  const compareDetectionRunWithReference = async (
    analysisRunId: string,
    referenceDatasetId: string,
    useCurrentFilters = true,
    iouThresholdOverride?: number,
  ): Promise<DetectionQaResult | null> => {
    if (!analysisRunId) {
      setDetectionQaError('Kies eerst een detectierun')
      return null
    }
    if (!referenceDatasetId) {
      setDetectionQaError('Kies eerst een referentiebron')
      return null
    }
    const projectId = selectedProjectIdRef.current
    if (!projectId) {
      setDetectionQaError('Kies eerst een werkruimte')
      return null
    }
    const sequence = detectionQaRequestSequence.current + 1
    detectionQaRequestSequence.current = sequence
    setSelectedDetectionRunId(analysisRunId)
    setDetectionReferenceDatasetId(referenceDatasetId)
    setDetectionQaError(null)
    setDetectionQaResult(null)
    setRunningDetectionQa(true)
    try {
      const result = await detectionApi.compareWithReference(analysisRunId, projectId, {
        reference_dataset_id: referenceDatasetId,
        iou_threshold: iouThresholdOverride ?? qaIouThreshold,
        class_name: useCurrentFilters ? detectionClassFilter || null : null,
        min_confidence: useCurrentFilters && detectionMinConfidenceFilter > 0 ? detectionMinConfidenceFilter : null,
      })
      if (
        detectionQaRequestSequence.current !== sequence
        || selectedProjectIdRef.current !== projectId
      ) return null
      setDetectionQaResult(result)
      await loadQualityChecks(projectId)
      if (
        detectionQaRequestSequence.current !== sequence
        || selectedProjectIdRef.current !== projectId
      ) return null
      return result
    } catch (error) {
      if (
        detectionQaRequestSequence.current === sequence
        && selectedProjectIdRef.current === projectId
      ) {
        setDetectionQaError(formatError(error, 'De kwaliteitscontrole van de gebouwherkenning is mislukt.'))
      }
      return null
    } finally {
      if (
        detectionQaRequestSequence.current === sequence
        && selectedProjectIdRef.current === projectId
      ) {
        setRunningDetectionQa(false)
      }
    }
  }

  const runDetectionQa = async (): Promise<DetectionQaResult | null> =>
    compareDetectionRunWithReference(selectedDetectionRunId, detectionReferenceDatasetId)

  const runDetectionCalibration = async () => {
    if (!selectedProjectId) {
      setDetectionCalibrationError('Kies eerst een werkruimte om te kalibreren')
      return
    }
    const projectId = selectedProjectId
    const datasetId = selectedDetectionDatasetId
    if (!datasetId) {
      setDetectionCalibrationError('Kies eerst een rasterbron om te kalibreren')
      return
    }
    if (!detectionReferenceDatasetId) {
      setDetectionCalibrationError('Kies eerst een referentiebron om te kalibreren')
      return
    }
    const referenceDatasetId = detectionReferenceDatasetId
    const selectedModel = detectionModels.find((model) => model.model_id === selectedDetectionModelId)
    if (!selectedModel?.configured || selectedDetectionModelId === 'manual-fixture-detector') {
      setDetectionCalibrationError('Kies eerst een geconfigureerd detectiemodel; testgegevens kunnen niet gekalibreerd worden')
      return
    }
    if (selectedDetectionModelId === 'yolo-configured' && !detectionTileManifestPath.trim()) {
      setDetectionCalibrationError('Kalibratie met YOLO vereist een beeldtegelmanifest')
      return
    }
    if (selectedDetectionModelId === 'yolo-configured' && modelAssets.length > 0 && !selectedModelAssetId) {
      setDetectionCalibrationError('Kies eerst een lokaal modelbestand om te kalibreren')
      return
    }
    const thresholds = parseCalibrationThresholds(calibrationThresholdText)
    if (thresholds.length === 0) {
      setDetectionCalibrationError('Geef minstens één geldige drempel tussen 0 en 1 op')
      return
    }
    const sequence = detectionCalibrationSequence.current + 1
    detectionCalibrationSequence.current = sequence
    const assertCalibrationCurrent = () => {
      if (
        detectionCalibrationSequence.current !== sequence
        || selectedProjectIdRef.current !== projectId
      ) throw abortedError()
    }
    setDetectionCalibrationError(null)
    setDetectionCalibrationRows(thresholds.map((threshold) => ({ threshold, status: 'queued' })))
    setRunningDetectionCalibration(true)
    try {
      // One inference pass answers every threshold. Detections above a higher
      // cut are a subset of a lower-cut run, and suppression walks candidates
      // in descending confidence, so the kept set above a cut does not depend
      // on the threshold the run used. Running the model per threshold spent N
      // GPU passes to reproduce identical numbers.
      const lowestThreshold = Math.min(...thresholds)
      setDetectionCalibrationRows((rows) =>
        rows.map((row) => ({ ...row, status: 'running', message: 'Eén inferentie voor alle drempels' })),
      )
      setDetectionWorkflowStage('detecting')
      const result = await executeDetection(
        projectId,
        datasetId,
        detectionTileManifestPath.trim() || null,
        selectedDetectionModelId,
        selectedModelAssetId,
        lowestThreshold,
        { calibration: true, calibration_thresholds: thresholds },
      )
      assertCalibrationCurrent()
      setDetectionWorkflowStage('complete')
      setSelectedDetectionRunId(result.analysis_run_id)

      const qa = await detectionApi.compareWithReference(result.analysis_run_id, projectId, {
        reference_dataset_id: referenceDatasetId,
        iou_threshold: qaIouThreshold,
        class_name: detectionClassFilter || null,
        min_confidence: null,
        calibration_thresholds: thresholds,
      })
      assertCalibrationCurrent()

      const sweep = new Map((qa.calibration_sweep ?? []).map((point) => [point.min_confidence, point]))
      setDetectionCalibrationRows((rows) =>
        rows.map((row) => {
          const point = sweep.get(row.threshold)
          if (!point) {
            return { ...row, status: 'failed', message: 'Geen meetpunt voor deze drempel' }
          }
          return {
            ...row,
            status: 'success',
            analysis_run_id: result.analysis_run_id,
            job_id: result.job_id,
            quality_check_id: qa.quality_check_id,
            detection_count: point.candidate_count,
            precision: point.precision,
            recall: point.recall,
            f1_score: point.f1_score,
            false_positives: point.false_positives,
            false_negatives: point.false_negatives,
            best_f1: point.best_f1_in_sweep,
            message: point.best_f1_in_sweep ? 'Beste F1 in deze reeks' : null,
          }
        }),
      )

      await loadDetectionRuns(projectId)
      assertCalibrationCurrent()
      await loadQualityChecks(projectId)
      assertCalibrationCurrent()
      await loadProjectData(projectId)
      assertCalibrationCurrent()
    } catch (error) {
      if (
        !isAbortError(error)
        && detectionCalibrationSequence.current === sequence
        && selectedProjectIdRef.current === projectId
      ) {
        const message = formatError(error, 'Kalibratie mislukt')
        setDetectionCalibrationRows((rows) =>
          rows.map((row) => (row.status === 'success' ? row : { ...row, status: 'failed', message })),
        )
        setDetectionCalibrationError(message)
      }
    } finally {
      if (
        detectionCalibrationSequence.current === sequence
        && selectedProjectIdRef.current === projectId
      ) {
        setRunningDetectionCalibration(false)
      }
    }
  }

  const applyDetectionOperatorProfile = (profile: DetectionOperatorProfileSelection) => {
    setSelectedDetectionModelId('yolo-configured')
    setSelectedModelAssetId(profile.modelAssetId)
    setDetectionConfidenceThreshold(profile.confidenceThreshold)
  }

  const resetDetectionForProject = () => {
    detectionExecutionSequence.current += 1
    detectionRunsRequestSequence.current += 1
    detectionResultsRequestSequence.current += 1
    detectionQaRequestSequence.current += 1
    detectionCalibrationSequence.current += 1
    activeDetectionControllerRef.current?.abort()
    activeDetectionControllerRef.current = null
    setSelectedDetectionDatasetId('')
    setDetectionRuns([])
    setSelectedDetectionRunId('')
    setDetectionItems([])
    setDetectionTotal(0)
    setDetectionTruncated(false)
    setDetectionGeoJson(null)
    setDetectionRunResult(null)
    setDetectionJob(null)
    setDetectionReferenceDatasetId('')
    setDetectionQaResult(null)
    setDetectionQaError(null)
    setRunningDetectionQa(false)
    setDetectionCalibrationRows([])
    setDetectionCalibrationError(null)
    setRunningDetectionCalibration(false)
    setDetectionRunError(null)
    setLoadingDetectionResults(false)
    setRunningDetection(false)
    setDetectionWorkflowStage('idle')
  }

  return {
    detectionModels,
    modelAssets,
    loadingDetectionModels,
    detectionModelError,
    modelAssetError,
    selectedDetectionDatasetId,
    selectedDetectionModelId,
    selectedModelAssetId,
    detectionTileManifestPath,
    detectionConfidenceThreshold,
    runningDetection,
    detectionJob,
    detectionRunResult,
    detectionRunError,
    detectionRuns,
    selectedDetectionRunId,
    detectionItems,
    detectionTotal,
    detectionTruncated,
    detectionGeoJson,
    detectionClassFilter,
    detectionMinConfidenceFilter,
    loadingDetectionResults,
    detectionReferenceDatasetId,
    detectionQaResult,
    detectionQaError,
    runningDetectionQa,
    yoloPreflight,
    loadingYoloPreflight,
    yoloPreflightError,
    calibrationThresholdText,
    runningDetectionCalibration,
    detectionCalibrationRows,
    detectionCalibrationError,
    detectionWorkflowStage,
    loadDetectionModels,
    loadYoloPreflight,
    loadDetectionRuns,
    loadDetectionResults,
    runDetection,
    uploadDetectionRaster,
    prepareAndRunDetection,
    compareDetectionRunWithReference,
    runDetectionQa,
    runDetectionCalibration,
    applyDetectionOperatorProfile,
    resetDetectionForProject,
    setSelectedDetectionDatasetId,
    setSelectedDetectionModelId,
    setSelectedModelAssetId,
    setDetectionTileManifestPath,
    setDetectionConfidenceThreshold,
    setSelectedDetectionRunId,
    setDetectionClassFilter,
    setDetectionMinConfidenceFilter,
    setDetectionReferenceDatasetId,
    setCalibrationThresholdText,
  }
}
