import { useEffect, useRef, useState } from 'react'
import { formatError } from '../lib/formatError'
import { datasetsApi } from '../services/api/datasets'
import { aoiOperationsApi } from '../services/api/aoiOperations'
import type { DatasetCreateResponse, VectorSelectionBBox, VectorSelectionResponse } from '../types'
import { terrainSelectionToMapSelection } from '../lib/terrainSelection'
import { floodHazardSelectionToMapSelection } from '../lib/floodHazardSelection'
import { thematicRasterSelectionToMapSelection } from '../lib/thematicRaster'
import { bathymetryRasterSelectionToMapSelection } from '../lib/bathymetryRaster'

export type MapThemeAcquisitionKind =
  | 'thematic_raster'
  | 'walous'
  | 'dhmv'
  | 'spw_terrain'
  | 'flood_hazard'
  | 'grb'
  | 'official_vector'
  | 'bathymetry_profiles'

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
  dataset?: DatasetCreateResponse
  datasetIds?: string[]
  partitioned?: boolean
  acquisition?: MapThemeAcquisition
  acquisitionBboxes?: VectorSelectionBBox[]
  featureLimit?: number
}

export interface MapThemeInsight<TThemeId extends string> {
  themeId: TThemeId
  dataset: DatasetCreateResponse
  partitioned?: boolean
  acquisition?: MapThemeAcquisition
  result: VectorSelectionResponse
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
  const requestSequence = useRef(0)

  useEffect(() => {
    requestSequence.current += 1
    setThemeInsights([])
    setThemeInsightsError(null)
    setThemeInsightsLoading(false)
  }, [selectedProjectId])

  const clearThemeInsights = () => {
    requestSequence.current += 1
    setThemeInsights([])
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
    try {
      const queryOrder = new Map(queries.map((query, index) => [query.themeId, index]))
      const settled = await settleWithConcurrency(
        queries,
        3,
        async ({ themeId, dataset: existingDataset, datasetIds, partitioned, acquisition, acquisitionBboxes, featureLimit }) => {
          let dataset = existingDataset
          let acquiredDatasets: DatasetCreateResponse[] = []
          const resultLimit = featureLimit ?? 1000
          if (acquisition) {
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
              acquiredDatasets = await Promise.all(outputIds.map((datasetId) => datasetsApi.get(selectedProjectId, datasetId)))
              dataset = acquiredDatasets[0]
            }
            const acquireProduct = async (acquisitionBbox: VectorSelectionBBox, productKey: string) => {
              const commonPayload = {
                bbox: acquisitionBbox,
                area_id: areaId,
                force_refresh: false,
              }
              const acquisitionJob = acquisition.kind === 'thematic_raster'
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
                        : await datasetsApi.acquireOfficialVector(selectedProjectId, {
                            ...commonPayload,
                            product_key: acquisition.productKey,
                          })
              if (acquisitionJob.status !== 'success' || !acquisitionJob.output_dataset_id) {
                throw new Error(
                  acquisitionJob.error_message
                    || `De officiële kaartbron ${acquisition.displayName} kon niet worden ingeladen.`,
                )
              }
              return datasetsApi.get(selectedProjectId, acquisitionJob.output_dataset_id)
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
            if (!acquisition.serverOrchestrated) acquiredDatasets = acquisitionResults.flatMap((item) => item.status === 'fulfilled' ? [item.value] : [])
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
                ...historyResults.flatMap((item) => item.status === 'fulfilled' ? [item.value] : []),
              )
            }
          }
          if (!dataset) {
            throw new Error(`Geen persistente databron beschikbaar voor thema ${themeId}.`)
          }
          const acquiredDatasetIds = acquiredDatasets.map((item) => item.id)
          const selectedDatasetIds = acquiredDatasetIds.length > 0 ? acquiredDatasetIds : datasetIds ?? []
          const acquiredAsPartitions = acquiredDatasetIds.length > 1
          const result = dataset.dataset_type === 'raster' && ['digitaal_vlaanderen_dhmv', 'spw_terrain'].includes(dataset.source_name ?? '')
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
                : dataset.dataset_type === 'raster' && dataset.source_name === 'spw_bathymetry'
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
            dataset,
            partitioned,
            acquisition,
            result,
          }
          if (requestSequence.current === sequence) {
            setThemeInsights((current) => (
              [...current.filter((item) => item.themeId !== themeId), insight]
                .sort(
                  (left, right) => (queryOrder.get(left.themeId) ?? 0) - (queryOrder.get(right.themeId) ?? 0),
                )
            ))
          }
          return insight
        },
      )
      const successful = settled.flatMap((item) => (item.status === 'fulfilled' ? [item.value] : []))
      const failures = settled.flatMap((item, index) => (
        item.status === 'rejected'
          ? [{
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
      let refreshFailure: string | null = null
      if (successful.some((item) => item.acquisition) && onDatasetsChanged) {
        try {
          await onDatasetsChanged()
        } catch (error) {
          refreshFailure = formatError(error, 'De datasetlijst kon na de analyse niet worden vernieuwd.')
        }
      }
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
    themeInsightsLoading,
    themeInsightsError,
    loadThemeInsights,
    clearThemeInsights,
  }
}
