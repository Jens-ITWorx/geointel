import { useEffect, useState } from 'react'
import { datasetsApi } from '../services/api'
import type {
  DatasetCreateResponse,
  DetectionQaResult,
  DetectionRunResponse,
  OrthophotoAcquisitionResult,
  OrthophotoProductRead,
  VectorSelectionBBox,
} from '../types'
import { formatError } from '../lib/formatError'

export type MapOrthophotoAnalysisStage =
  | 'idle'
  | 'acquiring'
  | 'detecting'
  | 'validating'
  | 'complete'
  | 'failed'

export const MAP_BUILDING_QA_IOU_THRESHOLD = 0.25

interface MapOrthophotoAnalysisOptions {
  selectedProjectId: string | null
  selectedAreaId: string
  selectionBbox: VectorSelectionBBox | null
  datasets: DatasetCreateResponse[]
  loadProjectData: (projectId: string) => Promise<unknown>
  prepareAndRunDetection: (datasetId?: string) => Promise<DetectionRunResponse | null>
  compareDetectionRunWithReference: (
    analysisRunId: string,
    referenceDatasetId: string,
    iouThreshold: number,
  ) => Promise<DetectionQaResult | null>
  loadQualityEvidence: (qualityCheckId: string) => Promise<unknown>
  onAnalysisReady: () => void
}

function findBuildingReference(datasets: DatasetCreateResponse[]): DatasetCreateResponse | null {
  return datasets.find(
    (dataset) =>
      dataset.status === 'ready' &&
      dataset.dataset_role === 'reference' &&
      dataset.source_name === 'grb' &&
      dataset.reference_layer_name === 'buildings',
  ) ?? null
}

function formatOrthophotoError(caught: unknown): string {
  const code = caught instanceof Error ? (caught as Error & { code?: string }).code : undefined
  if (code === 'ORTHOPHOTO_SELECTION_TOO_SMALL') {
    return 'Maak de rechthoek minstens 128 bij 128 meter groot.'
  }
  if (code === 'ORTHOPHOTO_SELECTION_TOO_LARGE') {
    return 'Maak de rechthoek maximaal 1.024 bij 1.024 meter groot.'
  }
  if (code === 'ORTHOPHOTO_SELECTION_OUTSIDE_AREA') {
    return 'Teken de rechthoek binnen het ingeladen Belgische land- of zeegebied.'
  }
  if (code === 'ORTHOPHOTO_PROVIDER_UNAVAILABLE' || code === 'ORTHOPHOTO_PROVIDER_INVALID_RESPONSE') {
    return 'De officiële luchtbeeldbron is tijdelijk niet bereikbaar. Probeer later opnieuw.'
  }
  if (code === 'ORTHOPHOTO_NOT_CONFIGURED') {
    return 'Luchtbeelden ophalen is uitgeschakeld door de beheerder.'
  }
  return formatError(caught, 'De kaartgestuurde beeldanalyse is mislukt')
}

function formatQualityPercentage(value: number | null | undefined): string {
  return typeof value === 'number' && Number.isFinite(value)
    ? `${(value * 100).toLocaleString('nl-BE', { maximumFractionDigits: 1 })}%`
    : 'n.v.t.'
}

export function useMapOrthophotoAnalysis({
  selectedProjectId,
  selectedAreaId,
  selectionBbox,
  datasets,
  loadProjectData,
  prepareAndRunDetection,
  compareDetectionRunWithReference,
  loadQualityEvidence,
  onAnalysisReady,
}: MapOrthophotoAnalysisOptions) {
  const [stage, setStage] = useState<MapOrthophotoAnalysisStage>('idle')
  const [status, setStatus] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [lastResult, setLastResult] = useState<OrthophotoAcquisitionResult | null>(null)
  const [lastQuality, setLastQuality] = useState<DetectionQaResult | null>(null)
  const [lastDetectionCount, setLastDetectionCount] = useState<number | null>(null)
  const [lastAnalysisRunId, setLastAnalysisRunId] = useState<string | null>(null)
  const [products, setProducts] = useState<OrthophotoProductRead[]>([])
  const [selectedProductKey, setSelectedProductKey] = useState('most_recent')

  useEffect(() => {
    if (!selectedProjectId) {
      setProducts([])
      return
    }
    let cancelled = false
    void datasetsApi.listOrthophotoProducts(selectedProjectId)
      .then((response) => {
        if (!cancelled) {
          setProducts(response.items)
          setSelectedProductKey((current) =>
            response.items.some((item) => item.key === current) ? current : response.items[0]?.key ?? 'most_recent',
          )
        }
      })
      .catch((caught) => {
        if (!cancelled) {
          setError(formatError(caught, 'De luchtbeeldcatalogus kon niet worden geladen'))
        }
      })
    return () => {
      cancelled = true
    }
  }, [selectedProjectId])

  useEffect(() => {
    setStage('idle')
    setStatus('')
    setError(null)
    setLastResult(null)
    setLastQuality(null)
    setLastDetectionCount(null)
    setLastAnalysisRunId(null)
  }, [selectedAreaId, selectionBbox?.min_x, selectionBbox?.min_y, selectionBbox?.max_x, selectionBbox?.max_y, selectedProductKey])

  const run = async (bbox: VectorSelectionBBox): Promise<boolean> => {
    if (!selectedProjectId) {
      setError('De regionale werkruimte is nog niet geladen.')
      setStage('failed')
      return false
    }
    setError(null)
    setLastResult(null)
    setLastQuality(null)
    setLastDetectionCount(null)
    setLastAnalysisRunId(null)
    setStage('acquiring')
    setStatus('1/3 Officieel luchtbeeld voor de rechthoek ophalen...')
    try {
      const job = await datasetsApi.acquireOrthophoto(selectedProjectId, {
        bbox,
        area_id: selectedAreaId || undefined,
        product_key: selectedProductKey,
      })
      const acquisition = job.result_json as unknown as OrthophotoAcquisitionResult | null
      const datasetId = job.output_dataset_id || acquisition?.output_dataset_id
      if (job.status !== 'success' || !datasetId || !acquisition) {
        throw new Error(job.error_message || 'Het officiële luchtbeeld werd niet als dataset bewaard.')
      }
      setLastResult(acquisition)
      await loadProjectData(selectedProjectId)

      if (!acquisition.supports_detection) {
        setStatus(
          `${acquisition.display_name} is ingeladen en op de kaart geplaatst. ${acquisition.limitation_message}`,
        )
        setStage('complete')
        return true
      }

      setStage('detecting')
      setStatus('2/3 Lokaal AI-model herkent gebouwen...')
      const detection = await prepareAndRunDetection(datasetId)
      if (!detection) {
        throw new Error('De beeldanalyse stopte. Open Beeldanalyse voor de technische oorzaak.')
      }
      setLastDetectionCount(detection.detection_count)
      setLastAnalysisRunId(detection.analysis_run_id)

      const reference = findBuildingReference(datasets)
      if (reference) {
        setStage('validating')
        setStatus('3/3 Resultaat vergelijken met officiële GRB-gebouwen...')
        const quality = await compareDetectionRunWithReference(
          detection.analysis_run_id,
          reference.id,
          MAP_BUILDING_QA_IOU_THRESHOLD,
        )
        setLastQuality(quality)
        if (quality) {
          await loadQualityEvidence(quality.quality_check_id)
        }
        setStatus(
          quality
            ? `Controle klaar: ${quality.matches.toLocaleString('nl-BE')} door GRB bevestigde AI-kandidaten, ${quality.false_positives.toLocaleString('nl-BE')} onbevestigde AI-kandidaten en ${quality.false_negatives.toLocaleString('nl-BE')} officiële GRB-gebouwen gemist door AI. AI-precision ${formatQualityPercentage(quality.precision)}, herkenningsgraad ${formatQualityPercentage(quality.recall)}.`
            : `Analyse klaar: ${detection.detection_count.toLocaleString('nl-BE')} kandidaten; kwaliteitscontrole kon niet afronden.`,
        )
      } else {
        setStatus(
          `Analyse klaar: ${detection.detection_count.toLocaleString('nl-BE')} kandidaatvormen. De GRB-referentielaag ontbreekt voor automatische controle.`,
        )
      }
      setStage('complete')
      onAnalysisReady()
      return true
    } catch (caught) {
      setError(formatOrthophotoError(caught))
      setStatus('Analyse gestopt.')
      setStage('failed')
      return false
    }
  }

  return {
    stage,
    status,
    error,
    lastResult,
    imageUrl: lastResult && selectedProjectId
      ? datasetsApi.orthophotoImageUrl(selectedProjectId, lastResult.output_dataset_id)
      : null,
    lastQuality,
    lastDetectionCount,
    lastAnalysisRunId,
    products,
    selectedProductKey,
    setSelectedProductKey,
    running: stage === 'acquiring' || stage === 'detecting' || stage === 'validating',
    run,
  }
}
