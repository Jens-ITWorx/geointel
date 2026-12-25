import { useEffect, useRef, useState } from 'react'
import { cancelRectangleWaits } from '../services/api/rectangleBudget'
import { isTransientServerError } from '../services/api/client'
import { formatError } from '../lib/formatError'
import { datasetsApi } from '../services/api/datasets'
import { aoiOperationsApi } from '../services/api/aoiOperations'
import { jobsApi } from '../services/api/jobs'
import type { AoiOperation, DatasetCreateResponse, FloodHazardSelectionResponse, JobRead, TerrainSelectionResponse, VectorSelectionBBox, VectorSelectionResponse } from '../types'
import { terrainSelectionToMapSelection } from '../lib/terrainSelection'
import { floodHazardSelectionToMapSelection } from '../lib/floodHazardSelection'
import { thematicRasterSelectionToMapSelection } from '../lib/thematicRaster'
import { bathymetryRasterSelectionToMapSelection } from '../lib/bathymetryRaster'

export type MapThemeAcquisitionKind =
  | 'thematic_raster'
  | 'walous'
  | 'flanders_land_cover'
  | 'dhmv'
  | 'spw_terrain'
  | 'brussels_terrain'
  | 'flood_hazard'
  | 'grb'
  | 'official_vector'
  | 'bathymetry_profiles'
  | 'emodnet_bathymetry'

export interface MapThemeAcquisition {
  kind: MapThemeAcquisitionKind
  productKey: string
  displayName: string
  historyProductKeys?: string[]
  coverageZone?: string
  serverOrchestrated?: boolean
}

export interface MapThemeQuery<TThemeId extends string> {
  themeId: TThemeId
  queryKey?: string
  dataset?: DatasetCreateResponse
  datasetIds?: string[]
  partitioned?: boolean
  acquisition?: MapThemeAcquisition
  acquisitionBboxes?: VectorSelectionBBox[]
  featureLimit?: number
}

export interface MapThemeInsight<TThemeId extends string> {
  themeId: TThemeId
  queryKey?: string
  dataset: DatasetCreateResponse
  partitioned?: boolean
  acquisition?: MapThemeAcquisition
  result: VectorSelectionResponse
}

// Every candidate the service returned lies outside the exact selection.
const OUTSIDE_SELECTION_EVIDENCE = 'candidates_outside_selection'

function hasZeroCandidates(proof: Record<string, unknown>): boolean {
  return proof.candidate_feature_count === 0
    || (proof.evidence_kind === OUTSIDE_SELECTION_EVIDENCE
      && Number.isInteger(proof.candidate_feature_count) && Number(proof.candidate_feature_count) >= 0)
}

function verifiedEmptySource(kind: string, job: JobRead, productKey: string, bbox: VectorSelectionBBox, areaId?: string) {
  const proof = job.result_json
  const exactGrb = kind === 'grb' && proof?.source_name === 'grb' && proof.evidence_kind === 'grb_exact_intersection'
    && Number.isInteger(proof.candidate_feature_count) && Number(proof.candidate_feature_count) >= 0
  if (job.status !== 'success' || job.output_dataset_id || !proof || proof.verified_empty !== true
    || proof.product_key !== productKey || proof.feature_count !== 0 || (!exactGrb && (kind !== 'official_vector' || !hasZeroCandidates(proof)))
    || proof.area_id !== (areaId ?? null)
    || !exactGrb && !['arcgis_object_ids', 'arcgis_count', 'wfs_hits', 'wfs_matched_count', 'gpkg_spatial_index', OUTSIDE_SELECTION_EVIDENCE].includes(String(proof.evidence_kind))
    || !Array.isArray(proof.response_sha256) || !/^[a-f0-9]{64}$/.test(String(proof.response_sha256[0]))
    || !Array.isArray(proof.bbox_epsg4326) || proof.bbox_epsg4326.length !== 4
    || ![bbox.min_x, bbox.min_y, bbox.max_x, bbox.max_y].every((n, i) => n === (proof.bbox_epsg4326 as number[])[i])) return null
  return {
    name: String(proof.display_name), source: String(proof.source_name), version: String(proof.source_version),
    digest: String(proof.response_sha256[0]), jobId: String(proof.evidence_job_id ?? job.id),
    acquiredAt: String(proof.acquired_at), reused: proof.reused === true,
  }
}

function verifiedEmptyOperation(
  operation: AoiOperation, acquisition: MapThemeAcquisition, bbox: VectorSelectionBBox, areaId?: string,
): Array<NonNullable<ReturnType<typeof verifiedEmptySource>>> {
  const result = operation.result_json
  const receipts = result?.verified_empty_partitions
  if (operation.status !== 'success' || result?.complete_coverage !== true
    || (operation.area_id ?? null) !== (areaId ?? null)
    || !Array.isArray(result.output_dataset_ids) || result.output_dataset_ids.length
    || !Array.isArray(receipts) || !receipts.length) return []
  const keys = new Set<string>()
  const proofs: Array<NonNullable<ReturnType<typeof verifiedEmptySource>>> = []
  for (const proof of receipts) {
    if (!proof || typeof proof !== 'object' || typeof proof.partition_key !== 'string'
      || !proof.partition_key || keys.has(proof.partition_key)
      || proof.verified_empty !== true || proof.product_key !== acquisition.productKey
      || proof.feature_count !== 0 || !hasZeroCandidates(proof)
      || (proof.area_id ?? null) !== (areaId ?? null)
      || !['arcgis_object_ids', 'arcgis_count', 'wfs_hits', 'wfs_matched_count', 'ogc_feature_pages', 'gpkg_spatial_index', OUTSIDE_SELECTION_EVIDENCE].includes(proof.evidence_kind)
      || !Array.isArray(proof.response_sha256) || !proof.response_sha256.length
      || !proof.response_sha256.every((value: unknown) => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value))
      || typeof proof.request_hash !== 'string' || !/^[a-f0-9]{64}$/.test(proof.request_hash)
      || typeof proof.source_name !== 'string' || !proof.source_name
      || typeof proof.source_version !== 'string' || !proof.source_version
      || !Array.isArray(proof.scope_bbox_epsg4326) || proof.scope_bbox_epsg4326.length !== 4
      || !proof.scope_bbox_epsg4326.every(Number.isFinite)) return []
    const [west, south, east, north] = proof.scope_bbox_epsg4326
    if (west >= east || south >= north
      || west < bbox.min_x - 1e-8 || south < bbox.min_y - 1e-8
      || east > bbox.max_x + 1e-8 || north > bbox.max_y + 1e-8) return []
    const acquiredAt = proof.acquired_at ?? operation.finished_at
    if (typeof acquiredAt !== 'string' || !Number.isFinite(Date.parse(acquiredAt))) return []
    keys.add(proof.partition_key)
    proofs.push({
      name: proof.display_name || acquisition.displayName,
      source: proof.source_name,
      version: proof.source_version,
      digest: proof.response_sha256[0],
      jobId: `${operation.id}:${proof.partition_key}`,
      acquiredAt,
      reused: proof.reused === true,
    })
  }
  return proofs
}

const SERVER_ACQUISITION_WAIT_MS = 60 * 60 * 1000
const SERVER_ACQUISITION_POLL_MS = 1500
const SERVER_ACQUISITION_RETRY_MS = 5000
// Partitioned statistics run as a background job on the server; a
// province-sized selection takes minutes, a municipality a few seconds.
const STATISTICS_JOB_POLL_MS = 1000

/** Run at most ``limit`` tasks at once; later calls wait for a free slot. */
export function createConcurrencyLimit(limit: number) {
  const slots = Math.max(1, Math.floor(limit))
  let active = 0
  const waiting: Array<() => void> = []
  return async <T>(task: () => Promise<T>): Promise<T> => {
    if (active >= slots) await new Promise<void>((resolve) => waiting.push(resolve))
    else active += 1
    try {
      return await task()
    } finally {
      const next = waiting.shift()
      if (next) next()
      else active -= 1
    }
  }
}

export async function settleWithConcurrency<T, TResult>(
  items: T[],
  concurrency: number,
  task: (item: T, index: number) => Promise<TResult>,
  onSettled?: (result: PromiseSettledResult<TResult>, index: number) => void,
): Promise<Array<PromiseSettledResult<TResult>>> {
  const results = new Array<PromiseSettledResult<TResult>>(items.length)
  const workerCount = Math.min(items.length, Math.max(1, Math.floor(concurrency)))
  let nextIndex = 0

  const runWorker = async () => {
    while (nextIndex < items.length) {
      const index = nextIndex
      nextIndex += 1
      try {
        results[index] = { status: 'fulfilled', value: await task(items[index], index) }
      } catch (reason) {
        results[index] = { status: 'rejected', reason }
      }
      onSettled?.(results[index], index)
    }
  }

  await Promise.all(Array.from({ length: workerCount }, () => runWorker()))
  return results
}

/** A source that refuses a selection below its minimum size did not fail. */
function isSelectionTooSmall(reason: unknown): boolean {
  const code = (reason as { code?: unknown } | null)?.code
  return typeof code === 'string' && code.endsWith('_SELECTION_TOO_SMALL')
}

/**
 * The source answered, but holds no valid cells for this selection, for
 * example a land raster over the sea along the coast. That is a coverage gap,
 * not a failing source.
 */
export function isNoSourceData(reason: unknown): boolean {
  const code = (reason as { code?: unknown } | null)?.code
  return typeof code === 'string' && /_NO_VALID_(DATA|CELLS)$/.test(code)
}

/** Expected outcomes (no profiles, selection too small, no source data) are not source failures. */
export function isSourceFailure(row: { noProfiles?: boolean; tooSmall?: boolean; noData?: boolean }): boolean {
  return !row.noProfiles && !row.tooSmall && !row.noData
}

export function useMapThemeSelectionInsights<TThemeId extends string>(
  selectedProjectId: string | null,
  onDatasetsChanged?: () => Promise<unknown>,
  queryConcurrency = 3,
) {
  const [themeInsights, setThemeInsights] = useState<Array<MapThemeInsight<TThemeId>>>([])
  const [themeInsightsLoading, setThemeInsightsLoading] = useState(false)
  const [themeInsightsError, setThemeInsightsError] = useState<string | null>(null)
  const [themeFailures, setThemeFailures] = useState<Array<{
    themeId: TThemeId; dataset: string; reason: string; noProfiles?: boolean; tooSmall?: boolean; noData?: boolean
  }>>([])
  const [themeEmptyResults, setThemeEmptyResults] = useState<Array<{
    themeId: TThemeId; proofs: Array<NonNullable<ReturnType<typeof verifiedEmptySource>>>
  }>>([])
  const requestSequence = useRef(0)
  const invalidateRequest = () => {
    requestSequence.current += 1
    cancelRectangleWaits()
    return requestSequence.current
  }

  useEffect(() => {
    invalidateRequest()
    setThemeInsights([])
    setThemeFailures([])
    setThemeEmptyResults([])
    setThemeInsightsError(null)
    setThemeInsightsLoading(false)
    return () => { invalidateRequest() }
  }, [selectedProjectId])

  const clearThemeInsights = () => {
    invalidateRequest()
    setThemeInsights([])
    setThemeFailures([])
    setThemeEmptyResults([])
    setThemeInsightsError(null)
    setThemeInsightsLoading(false)
  }

  const loadThemeInsights = async (
    bbox: VectorSelectionBBox,
    queries: Array<MapThemeQuery<TThemeId>>,
    areaId?: string,
  ): Promise<Array<MapThemeInsight<TThemeId>>> => {
    if (!selectedProjectId) {
      setThemeInsights([])
      setThemeInsightsError('Open eerst een project om de selectie te analyseren.')
      return []
    }

    const sequence = invalidateRequest()
    // A submitted server job may finish independently. Stop this obsolete
    // client flow from polling it or starting more work.
    const requireCurrentSelection = () => {
      if (requestSequence.current !== sequence) throw new Error('Selectie gewijzigd.')
    }
    // Waits for a queued statistics job; a deploy restart answers 502/503
    // for a while, after which the server queues the interrupted job again.
    const awaitStatisticsJob = async <T,>(queued: JobRead): Promise<T> => {
      let job = queued
      const deadline = Date.now() + SERVER_ACQUISITION_WAIT_MS
      let pollDelay = STATISTICS_JOB_POLL_MS
      while (['queued', 'running'].includes(job.status) && Date.now() < deadline) {
        await new Promise((resolve) => window.setTimeout(resolve, pollDelay))
        requireCurrentSelection()
        try {
          job = await jobsApi.get(selectedProjectId, job.id)
          pollDelay = STATISTICS_JOB_POLL_MS
        } catch (error) {
          if (!isTransientServerError(error)) throw error
          pollDelay = SERVER_ACQUISITION_RETRY_MS
        }
        requireCurrentSelection()
      }
      if (['queued', 'running'].includes(job.status)) {
        throw new Error('De statistiek wordt nog berekend. Lees het thema later opnieuw uit.')
      }
      if (job.status !== 'success' || !job.result_json) {
        throw new Error(job.error_message || 'De statistiek kon niet worden berekend.')
      }
      return job.result_json as unknown as T
    }
    setThemeInsightsLoading(true)
    setThemeInsightsError(null)
    setThemeInsights([])
    setThemeFailures([])
    setThemeEmptyResults([])
    try {
      // Multiple thematic labels may describe the same persisted input. Read each
      // identical selection once, then retain an outcome for every requested label.
      const uniqueQueries: Array<MapThemeQuery<TThemeId>> = []
      const datasetRequests = new Map<string, number>()
      const queryIndexes = queries.map((query) => {
        const acquisition = query.acquisition
        const key = JSON.stringify([
          query.dataset?.id, query.datasetIds, Boolean(query.partitioned), query.featureLimit ?? 1000,
          acquisition?.kind, acquisition?.productKey, acquisition?.historyProductKeys,
          acquisition?.serverOrchestrated, acquisition?.serverOrchestrated ? acquisition.coverageZone : null,
          query.acquisitionBboxes,
        ])
        const existing = datasetRequests.get(key)
        if (typeof existing === 'number') return existing
        const index = uniqueQueries.push(query) - 1
        datasetRequests.set(key, index)
        return index
      })
      type Outcome = PromiseSettledResult<MapThemeInsight<TThemeId> | null>
      const completed = new Map<number, Outcome>()
      const snapshot = () => {
        const successful: Array<MapThemeInsight<TThemeId>> = []
        const failures: typeof themeFailures = []
        queries.forEach(({ themeId, queryKey, dataset, acquisition }, index) => {
          const outcome = completed.get(queryIndexes[index])
          if (outcome?.status === 'fulfilled' && outcome.value) {
            successful.push({ ...outcome.value, themeId, queryKey })
          } else if (outcome?.status === 'rejected') {
            failures.push({
              themeId,
              dataset: dataset?.name ?? acquisition?.displayName ?? themeId,
              ...(outcome.reason?.code === 'BATHYMETRY_NO_PROFILES'
                ? { noProfiles: true, reason: 'Geen VHA-dwarsprofielen in het getekende gebied.' }
                : isSelectionTooSmall(outcome.reason)
                  ? { tooSmall: true, reason: formatError(outcome.reason, 'Kies een groter gebied voor deze bron.') }
                  : isNoSourceData(outcome.reason)
                    ? { noData: true, reason: 'De bron heeft geen geldige waarden in deze selectie, bijvoorbeeld boven zee of buiten haar gebied.' }
                    : { reason: formatError(outcome.reason, 'Bron kon niet worden bevraagd.') }),
            })
          }
        })
        return { successful, failures }
      }
      const readQuery = async (
        { themeId, queryKey, dataset: existingDataset, datasetIds, partitioned, acquisition, acquisitionBboxes, featureLimit }: MapThemeQuery<TThemeId>,
        requestIndex: number,
        serverOperation: AoiOperation | null,
      ): Promise<MapThemeInsight<TThemeId> | null> => {
          requireCurrentSelection()
          let dataset = existingDataset
          let acquiredDatasets: DatasetCreateResponse[] = []
          const resultLimit = featureLimit ?? 1000
          if (acquisition) {
            const emptyProofs: Array<NonNullable<ReturnType<typeof verifiedEmptySource>>> = []
            const requestedBboxes = acquisitionBboxes?.length ? acquisitionBboxes : [bbox]
            if (acquisition.serverOrchestrated) {
              const operation = serverOperation
              if (!operation) throw new Error('De gebiedsverwerking is niet gestart.')
              const outputIds = Array.isArray(operation.result_json?.['output_dataset_ids'])
                ? operation.result_json['output_dataset_ids'].map(String)
                : []
              if (!outputIds.length) emptyProofs.push(...verifiedEmptyOperation(operation, acquisition, bbox, areaId))
              acquiredDatasets = await Promise.all(outputIds.map((datasetId) => datasetsApi.get(selectedProjectId, datasetId)))
              dataset = acquiredDatasets[0]
            }
            const acquireProduct = async (acquisitionBbox: VectorSelectionBBox, productKey: string) => {
              requireCurrentSelection()
              const commonPayload = {
                bbox: acquisitionBbox,
                area_id: areaId,
                force_refresh: false,
              }
              const acquisitionJob = acquisition.kind === 'brussels_terrain'
                ? await datasetsApi.acquireBrusselsTerrain(selectedProjectId, commonPayload)
                : acquisition.kind === 'thematic_raster'
                ? await datasetsApi.acquireThematicRaster(selectedProjectId, {
                    ...commonPayload,
                    product_key: acquisition.productKey,
                  })
                : acquisition.kind === 'flanders_land_cover'
                  ? await datasetsApi.acquireFlandersLandCover(selectedProjectId, {
                      ...commonPayload,
                      product_key: productKey,
                    })
                : acquisition.kind === 'walous'
                  ? await datasetsApi.acquireWalous(selectedProjectId, {
                      ...commonPayload,
                      product_key: productKey,
                    })
                : acquisition.kind === 'dhmv'
                  ? await datasetsApi.acquireDhmv(selectedProjectId, {
                      ...commonPayload,
                      product_key: acquisition.productKey as 'dtm_1m' | 'dsm_1m',
                    })
                  : acquisition.kind === 'spw_terrain'
                    ? await datasetsApi.acquireSpwTerrain(selectedProjectId, {
                        ...commonPayload,
                        product_key: 'spw_mnt_1m_2021_2022',
                      })
                  : acquisition.kind === 'flood_hazard'
                    ? await datasetsApi.acquireFloodHazard(selectedProjectId, {
                        ...commonPayload,
                        product_key: acquisition.productKey,
                      })
                    : acquisition.kind === 'grb'
                      ? await datasetsApi.acquireGrb(selectedProjectId, {
                          ...commonPayload,
                          product_key: acquisition.productKey as 'buildings' | 'roads' | 'water' | 'parcels',
                        })
                      : acquisition.kind === 'bathymetry_profiles'
                        ? await datasetsApi.acquireBathymetryProfiles(selectedProjectId, commonPayload)
                        : acquisition.kind === 'emodnet_bathymetry'
                          ? await datasetsApi.acquireEmodnetBathymetry(selectedProjectId, commonPayload)
                        : await datasetsApi.acquireOfficialVector(selectedProjectId, {
                            ...commonPayload,
                            product_key: acquisition.productKey,
                          })
              requireCurrentSelection()
              const empty = acquisition.kind === 'official_vector' || acquisition.kind === 'grb'
                ? verifiedEmptySource(acquisition.kind, acquisitionJob, productKey, acquisitionBbox, areaId) : null
              if (empty) {
                emptyProofs.push(empty)
                return null
              }
              if (acquisitionJob.status !== 'success' || !acquisitionJob.output_dataset_id) {
                throw new Error(
                  acquisitionJob.error_message
                    || `De officiële kaartbron ${acquisition.displayName} kon niet worden ingeladen.`,
                )
              }
              const acquired = await datasetsApi.get(selectedProjectId, acquisitionJob.output_dataset_id)
              if (acquisition.kind === 'official_vector' && acquired.status !== 'ready') {
                throw new Error(`Bronbestand is niet beschikbaar voor analyse (${acquired.status}).`)
              }
              return acquired
            }
            const acquisitionResults = acquisition.serverOrchestrated ? [] : await settleWithConcurrency(
              requestedBboxes,
              1,
              (acquisitionBbox) => acquireProduct(acquisitionBbox, acquisition.productKey),
            )
            const failedAcquisition = acquisitionResults.find((item) => item.status === 'rejected')
            if (failedAcquisition?.status === 'rejected') {
              throw failedAcquisition.reason
            }
            if (!acquisition.serverOrchestrated) acquiredDatasets = acquisitionResults.flatMap((item) => item.status === 'fulfilled' && item.value ? [item.value] : [])
            if (emptyProofs.length && !acquiredDatasets.length) {
              if (requestSequence.current === sequence) {
                const empty = queries.flatMap((query, index) => queryIndexes[index] === requestIndex
                  ? [{ themeId: query.themeId, proofs: emptyProofs }] : [])
                setThemeEmptyResults(rows => [...rows, ...empty])
              }
              return null
            }
            dataset = acquiredDatasets[0]
            requireCurrentSelection()
            // Earlier editions feed the evolution view of a directly fetched
            // selection. A server-partitioned selection is larger than one
            // direct request, so fetching them whole would fail the theme.
            const historyProductKeys = acquisition.kind === 'walous' && !acquisition.serverOrchestrated
              ? [...new Set(acquisition.historyProductKeys ?? [])].filter((key) => key !== acquisition.productKey)
              : []
            if (historyProductKeys.length > 0) {
              const historyRequests = historyProductKeys.flatMap((productKey) =>
                requestedBboxes.map((acquisitionBbox) => ({ acquisitionBbox, productKey })),
              )
              const historyResults = await settleWithConcurrency(
                historyRequests,
                1,
                ({ acquisitionBbox, productKey }) => acquireProduct(acquisitionBbox, productKey),
              )
              const failedHistory = historyResults.find((item) => item.status === 'rejected')
              if (failedHistory?.status === 'rejected') {
                throw failedHistory.reason
              }
              acquiredDatasets.push(
                ...historyResults.flatMap((item) => item.status === 'fulfilled' && item.value ? [item.value] : []),
              )
            }
          }
          requireCurrentSelection()
          if (!dataset) {
            throw new Error(`Geen persistente databron beschikbaar voor thema ${themeId}.`)
          }
          if ([dataset, ...acquiredDatasets].some(item =>
            (item.project_id && item.project_id !== selectedProjectId) || (item.status && item.status !== 'ready'))) {
            throw new Error('De bron is niet beschikbaar in de actieve werkruimte.')
          }
          const acquiredDatasetIds = [...new Set(acquiredDatasets.map(item => item.id))]
          const selectedDatasetIds = acquiredDatasetIds.length > 0 ? acquiredDatasetIds : datasetIds ?? []
          const acquiredAsPartitions = acquiredDatasetIds.length > 1
          // A large selection arrives as several partitions of one product.
          // Raster analyses must name them all, or the first partition would
          // answer for the whole selection. History editions stay out.
          const productKey = dataset.source_metadata?.['product_key']
          const rasterPartitionIds = [...new Set(acquiredDatasets
            .filter(item => item.source_name === dataset?.source_name && item.source_metadata?.['product_key'] === productKey)
            .map(item => item.id))]
          const rasterPartitions = rasterPartitionIds.length > 1 ? { dataset_ids: rasterPartitionIds } : {}
          const result = dataset.dataset_type === 'raster' && ['digitaal_vlaanderen_dhmv', 'spw_terrain', 'brussels_terrain'].includes(dataset.source_name ?? '')
            ? terrainSelectionToMapSelection(
                ['digitaal_vlaanderen_dhmv', 'spw_terrain'].includes(dataset.source_name ?? '') && (partitioned || acquiredAsPartitions)
                  ? await awaitStatisticsJob<TerrainSelectionResponse>(await datasetsApi.queueTerrainPartitions(selectedProjectId, {
                      bbox,
                      area_id: areaId,
                      product_key: String(productKey ?? 'dtm_1m'),
                      ...(selectedDatasetIds.length > 0 ? { dataset_ids: selectedDatasetIds } : {}),
                    }))
                  : await datasetsApi.selectTerrain(selectedProjectId, dataset.id, {
                      bbox,
                      area_id: areaId,
                    }),
              )
            : dataset.dataset_type === 'raster' && dataset.source_name === 'vmm_flood_hazard'
              ? floodHazardSelectionToMapSelection(
                  partitioned || acquiredAsPartitions
                    ? await awaitStatisticsJob<FloodHazardSelectionResponse>(await datasetsApi.queueFloodHazardPartitions(selectedProjectId, {
                        bbox,
                        area_id: areaId,
                        product_key: String(dataset.source_metadata?.['product_key'] ?? 'pluviaal_current_t100'),
                        ...(selectedDatasetIds.length > 0 ? { dataset_ids: selectedDatasetIds } : {}),
                      }))
                    : await datasetsApi.selectFloodHazard(selectedProjectId, dataset.id, {
                        bbox,
                        area_id: areaId,
                      }),
                )
              : dataset.dataset_type === 'raster' && dataset.source_name === 'department_omgeving_thematic_raster'
                ? thematicRasterSelectionToMapSelection(await datasetsApi.selectThematicRaster(selectedProjectId, dataset.id, {
                    bbox,
                    area_id: areaId,
                    ...rasterPartitions,
                  }))
                : dataset.dataset_type === 'raster' && dataset.source_name === 'spw_walous_land_cover'
                  ? thematicRasterSelectionToMapSelection(await datasetsApi.selectWalous(selectedProjectId, dataset.id, {
                      bbox,
                      area_id: areaId,
                      ...rasterPartitions,
                    }))
                : dataset.dataset_type === 'raster' && dataset.source_name === 'digitaal_vlaanderen_land_cover'
                  ? thematicRasterSelectionToMapSelection(await datasetsApi.selectFlandersLandCover(selectedProjectId, dataset.id, {
                      bbox,
                      area_id: areaId,
                      ...rasterPartitions,
                    }))
                : dataset.dataset_type === 'raster' && ['spw_bathymetry', 'emodnet_bathymetry'].includes(dataset.source_name ?? '')
                  ? bathymetryRasterSelectionToMapSelection(await datasetsApi.selectBathymetryRaster(selectedProjectId, dataset.id, {
                      bbox,
                      area_id: areaId,
                    }))
                  : selectedDatasetIds.length > 1 && dataset.dataset_type !== 'raster'
                    ? await datasetsApi.selectVectorFeaturePartitions(selectedProjectId, {
                        dataset_ids: selectedDatasetIds,
                        bbox,
                        area_id: areaId,
                        limit: resultLimit,
                      })
                    : dataset.source_name === 'vmm_vha_bathymetry_profiles' && partitioned
                      ? await datasetsApi.selectBathymetryProfilePartitions(selectedProjectId, {
                          bbox,
                          area_id: areaId,
                          limit: resultLimit,
                        })
                      : await datasetsApi.selectVectorFeatures(selectedProjectId, dataset.id, {
                          bbox,
                          area_id: areaId,
                          limit: resultLimit,
                        })
          const bounds = result.selection_bbox
          if (!bounds || bounds.min_x !== bbox.min_x || bounds.min_y !== bbox.min_y
            || bounds.max_x !== bbox.max_x || bounds.max_y !== bbox.max_y
            || (result.selection_area_id != null && result.selection_area_id !== areaId)) {
            throw new Error('De bron leverde resultaten voor een ander gebied.')
          }
          const insight: MapThemeInsight<TThemeId> = {
            themeId,
            queryKey,
            dataset,
            partitioned,
            acquisition,
            result,
          }
          return insight
      }
      // A server-orchestrated acquisition can wait for minutes on the AOI
      // worker. Waiting does not hold one of the read slots, so stored sources
      // and direct requests of the other themes are read meanwhile.
      const readSlot = createConcurrencyLimit(queryConcurrency)
      const awaitServerAcquisition = async (acquisition: MapThemeAcquisition) => {
        let operation = await aoiOperationsApi.create(selectedProjectId, {
          ...(areaId ? { area_id: areaId } : { bbox }),
          operation_type: 'acquire',
          provider_key: acquisition.kind,
          product_key: acquisition.productKey,
          coverage_zone: acquisition.coverageZone,
          max_attempts: 3,
          parameters_json: { force_refresh: false },
        })
        requireCurrentSelection()
        const deadline = Date.now() + SERVER_ACQUISITION_WAIT_MS
        let pollDelay = SERVER_ACQUISITION_POLL_MS
        while (['queued', 'running'].includes(operation.status) && Date.now() < deadline) {
          await new Promise((resolve) => window.setTimeout(resolve, pollDelay))
          requireCurrentSelection()
          try {
            operation = await aoiOperationsApi.get(selectedProjectId, operation.id)
            pollDelay = SERVER_ACQUISITION_POLL_MS
          } catch (error) {
            // A backend restart (deploy) answers 502/503 for a few minutes;
            // the operation itself keeps running and resumes on the server.
            if (!isTransientServerError(error)) throw error
            pollDelay = SERVER_ACQUISITION_RETRY_MS
          }
          requireCurrentSelection()
        }
        if (['queued', 'running'].includes(operation.status)) {
          throw new Error(`${acquisition.displayName} wordt nog opgehaald (${Math.round(operation.progress * 100)}%). Lees het thema later opnieuw uit; het reeds opgehaalde deel wordt hergebruikt.`)
        }
        if (operation.status !== 'success') {
          throw new Error(operation.error_message || `De gebiedsverwerking eindigde als ${operation.status}.`)
        }
        return operation
      }
      await settleWithConcurrency(
        uniqueQueries,
        uniqueQueries.length,
        async (query, requestIndex) => {
          requireCurrentSelection()
          const serverOperation = query.acquisition?.serverOrchestrated
            ? await awaitServerAcquisition(query.acquisition)
            : null
          return readSlot(() => readQuery(query, requestIndex, serverOperation))
        },
        (outcome, index) => {
          if (requestSequence.current !== sequence) return
          completed.set(index, outcome)
          const { successful, failures } = snapshot()
          setThemeInsights(successful)
          setThemeFailures(failures)
        },
      )
      if (requestSequence.current !== sequence) return []
      const { successful, failures } = snapshot()
      const failureCount = failures.filter(isSourceFailure).length
      let refreshFailure: string | null = null
      if (successful.some((item) => item.acquisition) && onDatasetsChanged) {
        try {
          await onDatasetsChanged()
        } catch (error) {
          refreshFailure = formatError(error, 'De datasetlijst kon na de analyse niet worden vernieuwd.')
        }
      }
      if (requestSequence.current !== sequence) return []
      if (failureCount > 0) {
        const details = failures.filter(isSourceFailure)
          .slice(0, 4)
          .map((failure) => `${failure.dataset}: ${failure.reason}`)
          .join(' · ')
        const remainder = failureCount > 4 ? ` · en ${failureCount - 4} andere` : ''
        setThemeInsightsError(
          `${failureCount} beschikbare databron${failureCount === 1 ? '' : 'nen'} kon niet worden bevraagd. ${details}${remainder}`,
        )
      } else if (refreshFailure) {
        setThemeInsightsError(refreshFailure)
      }
      return successful
    } catch (error) {
      if (requestSequence.current !== sequence) {
        return []
      }
      setThemeInsights([])
      setThemeInsightsError(formatError(error, 'De gebiedsanalyse is mislukt.'))
      return []
    } finally {
      if (requestSequence.current === sequence) {
        setThemeInsightsLoading(false)
      }
    }
  }

  return {
    themeInsights,
    themeEmptyResults,
    themeFailures,
    themeInsightsLoading,
    themeInsightsError,
    loadThemeInsights,
    clearThemeInsights,
  }
}
