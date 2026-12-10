import { useEffect, useRef, useState } from 'react'
import { formatError } from '../lib/formatError'
import { datasetsApi } from '../services/api/datasets'
import { aoiOperationsApi } from '../services/api/aoiOperations'
import type { AoiOperation, DatasetCreateResponse, JobRead, VectorSelectionBBox, VectorSelectionResponse } from '../types'
import { terrainSelectionToMapSelection } from '../lib/terrainSelection'
import { floodHazardSelectionToMapSelection } from '../lib/floodHazardSelection'
import { thematicRasterSelectionToMapSelection } from '../lib/thematicRaster'
import { bathymetryRasterSelectionToMapSelection } from '../lib/bathymetryRaster'

export type MapThemeAcquisitionKind =
  | 'thematic_raster'
  | 'walous'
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

function verifiedEmptySource(job: JobRead, productKey: string, bbox: VectorSelectionBBox, areaId?: string) {
  const proof = job.result_json
  if (job.status !== 'success' || job.output_dataset_id || !proof || proof.verified_empty !== true
    || proof.product_key !== productKey || proof.feature_count !== 0 || proof.candidate_feature_count !== 0
    || proof.area_id !== (areaId ?? null)
    || !['arcgis_object_ids', 'arcgis_count', 'wfs_hits', 'wfs_matched_count', 'gpkg_spatial_index'].includes(String(proof.evidence_kind))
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
      || proof.feature_count !== 0 || proof.candidate_feature_count !== 0
      || (proof.area_id ?? null) !== (areaId ?? null)
      || !['arcgis_object_ids', 'arcgis_count', 'wfs_hits', 'wfs_matched_count', 'ogc_feature_pages', 'gpkg_spatial_index'].includes(proof.evidence_kind)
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

export async function settleWithConcurrency<T, TResult>(
  items: T[],
  concurrency: number,
  task: (item: T, index: number) => Promise<TResult>,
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
    }
  }

  await Promise.all(Array.from({ length: workerCount }, () => runWorker()))
  return results
}

export function useMapThemeSelectionInsights<TThemeId extends string>(
  selectedProjectId: string | null,
  onDatasetsChanged?: () => Promise<unknown>,
) {
  const [themeInsights, setThemeInsights] = useState<Array<MapThemeInsight<TThemeId>>>([])
  const [themeInsightsLoading, setThemeInsightsLoading] = useState(false)
  const [themeInsightsError, setThemeInsightsError] = useState<string | null>(null)
  const [themeFailures, setThemeFailures] = useState<Array<{ themeId: TThemeId; dataset: string; reason: string }>>([])
  const [themeEmptyResults, setThemeEmptyResults] = useState<Array<{
    themeId: TThemeId; proofs: Array<NonNullable<ReturnType<typeof verifiedEmptySource>>>
  }>>([])
  const requestSequence = useRef(0)

  useEffect(() => {
    requestSequence.current += 1
    setThemeInsights([])
    setThemeFailures([])
    setThemeEmptyResults([])
    setThemeInsightsError(null)
    setThemeInsightsLoading(false)
  }, [selectedProjectId])

  const clearThemeInsights = () => {
    requestSequence.current += 1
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

    const sequence = requestSequence.current + 1
    requestSequence.current = sequence
    setThemeInsightsLoading(true)
    setThemeInsightsError(null)
    setThemeInsights([])
    setThemeFailures([])
    setThemeEmptyResults([])
    try {
      const queryOrder = new Map(queries.map((query, index) => [query.queryKey ?? query.themeId, index]))
      // Multiple thematic labels may describe the same persisted input. Read each
      // identical selection once, then retain an outcome for every requested label.
      const uniqueQueries: Array<MapThemeQuery<TThemeId>> = []
      const datasetRequests = new Map<string, number>()
      const queryIndexes = queries.map((query) => {
        const key = query.dataset && !query.acquisition
          ? JSON.stringify([query.dataset.id, query.datasetIds, Boolean(query.partitioned), query.featureLimit ?? 1000])
          : null
        const existing = key && datasetRequests.get(key)
        if (typeof existing === 'number') return existing
        const index = uniqueQueries.push(query) - 1
        if (key) datasetRequests.set(key, index)
        return index
      })
      const uniqueResults = await settleWithConcurrency(
        uniqueQueries,
        3,
        async ({ themeId, queryKey, dataset: existingDataset, datasetIds, partitioned, acquisition, acquisitionBboxes, featureLimit }) => {
          if (requestSequence.current !== sequence) throw new Error('Selectie gewijzigd.')
          let dataset = existingDataset
          let acquiredDatasets: DatasetCreateResponse[] = []
          const resultLimit = featureLimit ?? 1000
          if (acquisition) {
            const emptyProofs: Array<NonNullable<ReturnType<typeof verifiedEmptySource>>> = []
            const requestedBboxes = acquisitionBboxes?.length ? acquisitionBboxes : [bbox]
            if (acquisition.serverOrchestrated) {
              let operation = await aoiOperationsApi.create(selectedProjectId, {
                ...(areaId ? { area_id: areaId } : { bbox }),
                operation_type: 'acquire',
                provider_key: acquisition.kind,
                product_key: acquisition.productKey,
                coverage_zone: acquisition.coverageZone,
                max_attempts: 3,
                parameters_json: { force_refresh: false },
              })
              const deadline = Date.now() + 20 * 60 * 1000
              while (['queued', 'running'].includes(operation.status) && Date.now() < deadline) {
                await new Promise((resolve) => window.setTimeout(resolve, 1500))
                operation = await aoiOperationsApi.get(selectedProjectId, operation.id)
              }
              if (operation.status !== 'success') {
                throw new Error(operation.error_message || `De gebiedsverwerking eindigde als ${operation.status}.`)
              }
              const outputIds = Array.isArray(operation.result_json?.['output_dataset_ids'])
                ? operation.result_json['output_dataset_ids'].map(String)
                : []
              if (!outputIds.length) emptyProofs.push(...verifiedEmptyOperation(operation, acquisition, bbox, areaId))
              acquiredDatasets = await Promise.all(outputIds.map((datasetId) => datasetsApi.get(selectedProjectId, datasetId)))
              dataset = acquiredDatasets[0]
            }
            const acquireProduct = async (acquisitionBbox: VectorSelectionBBox, productKey: string) => {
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
              const empty = acquisition.kind === 'official_vector'
                ? verifiedEmptySource(acquisitionJob, productKey, acquisitionBbox, areaId) : null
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
              if (requestSequence.current === sequence) setThemeEmptyResults((rows) => [...rows, { themeId, proofs: emptyProofs }])
              return null
            }
            dataset = acquiredDatasets[0]
            const historyProductKeys = acquisition.kind === 'walous'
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
          if (!dataset) {
            throw new Error(`Geen persistente databron beschikbaar voor thema ${themeId}.`)
          }
          const acquiredDatasetIds = acquiredDatasets.map((item) => item.id)
          const selectedDatasetIds = acquiredDatasetIds.length > 0 ? acquiredDatasetIds : datasetIds ?? []
          const acquiredAsPartitions = acquiredDatasetIds.length > 1
          const result = dataset.dataset_type === 'raster' && ['digitaal_vlaanderen_dhmv', 'spw_terrain', 'brussels_terrain'].includes(dataset.source_name ?? '')
            ? terrainSelectionToMapSelection(
                dataset.source_name === 'digitaal_vlaanderen_dhmv' && (partitioned || acquiredAsPartitions)
                  ? await datasetsApi.selectTerrainPartitions(selectedProjectId, {
                      bbox,
                      area_id: areaId,
                      product_key: String(dataset.source_metadata?.['product_key'] ?? 'dtm_1m'),
                      ...(selectedDatasetIds.length > 0 ? { dataset_ids: selectedDatasetIds } : {}),
                    })
                  : await datasetsApi.selectTerrain(selectedProjectId, dataset.id, {
                      bbox,
                      area_id: areaId,
                    }),
              )
            : dataset.dataset_type === 'raster' && dataset.source_name === 'vmm_flood_hazard'
              ? floodHazardSelectionToMapSelection(
                  partitioned || acquiredAsPartitions
                    ? await datasetsApi.selectFloodHazardPartitions(selectedProjectId, {
                        bbox,
                        area_id: areaId,
                        product_key: String(dataset.source_metadata?.['product_key'] ?? 'pluviaal_current_t100'),
                        ...(selectedDatasetIds.length > 0 ? { dataset_ids: selectedDatasetIds } : {}),
                      })
                    : await datasetsApi.selectFloodHazard(selectedProjectId, dataset.id, {
                        bbox,
                        area_id: areaId,
                      }),
                )
              : dataset.dataset_type === 'raster' && dataset.source_name === 'department_omgeving_thematic_raster'
                ? thematicRasterSelectionToMapSelection(await datasetsApi.selectThematicRaster(selectedProjectId, dataset.id, {
                    bbox,
                  area_id: areaId,
                }))
                : dataset.dataset_type === 'raster' && dataset.source_name === 'spw_walous_land_cover'
                  ? thematicRasterSelectionToMapSelection(await datasetsApi.selectWalous(selectedProjectId, dataset.id, {
                      bbox,
                      area_id: areaId,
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
          const insight: MapThemeInsight<TThemeId> = {
            themeId,
            queryKey,
            dataset,
            partitioned,
            acquisition,
            result,
          }
          if (requestSequence.current === sequence) {
            setThemeInsights((current) => (
              [...current.filter((item) => (item.queryKey ?? item.themeId) !== (queryKey ?? themeId)), insight]
                .sort(
                  (left, right) => (queryOrder.get(left.queryKey ?? left.themeId) ?? 0) - (queryOrder.get(right.queryKey ?? right.themeId) ?? 0),
                )
            ))
          }
          return insight
        },
      )
      const settled = queryIndexes.map((index) => uniqueResults[index])
      const successful = settled.flatMap((item, index) => item.status === 'fulfilled' && item.value
        ? [{ ...item.value, themeId: queries[index].themeId, queryKey: queries[index].queryKey }]
        : [])
      const failures = settled.flatMap((item, index) => (
        item.status === 'rejected'
          ? [{
              themeId: queries[index].themeId,
              dataset:
                queries[index]?.dataset?.name
                ?? queries[index]?.acquisition?.displayName
                ?? queries[index]?.themeId
                ?? 'Onbekende bron',
              reason: formatError(item.reason, 'Bron kon niet worden bevraagd.'),
            }]
          : []
      ))
      const failureCount = failures.length
      if (requestSequence.current !== sequence) {
        return []
      }
      setThemeInsights(successful)
      setThemeFailures(failures)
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
        const details = failures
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
