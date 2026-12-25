import { useEffect, useMemo, useRef, useState } from 'react'
import {
  VECTOR_VIEWPORT_DEBOUNCE_MS,
  VECTOR_VIEWPORT_FEATURE_LIMIT,
  VECTOR_VIEWPORT_FEATURE_THRESHOLD,
  VECTOR_VIEWPORT_MIN_ZOOM,
} from '../config/vectorDelivery'
import { formatError } from '../lib/formatError'
import { getDatasetDisplayName } from '../lib/datasetDisplay'
import { datasetsApi } from '../services/api/datasets'
import type { DatasetCreateResponse, MapViewportState } from '../types'

interface ViewportVectorLayerOptions {
  paused?: boolean
  selectedProjectId: string | null
  selectedDataset: DatasetCreateResponse | null
  featureCount: number | null
  isVectorDatasetType: (datasetType: string) => boolean
}

export function useViewportVectorLayer({
  paused = false,
  selectedProjectId,
  selectedDataset,
  featureCount,
  isVectorDatasetType,
}: ViewportVectorLayerOptions) {
  const [viewport, setViewport] = useState<MapViewportState | null>(null)
  const [data, setData] = useState<GeoJSON.FeatureCollection | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [truncated, setTruncated] = useState(false)
  const [loadedFeatureCount, setLoadedFeatureCount] = useState(0)
  const requestSequence = useRef(0)

  const enabled = Boolean(
    selectedProjectId &&
      selectedDataset &&
      isVectorDatasetType(selectedDataset.dataset_type) &&
      (featureCount ?? 0) > VECTOR_VIEWPORT_FEATURE_THRESHOLD,
  )
  const zoom = viewport?.zoom ?? null
  const zoomRequired = enabled && (zoom === null || zoom < VECTOR_VIEWPORT_MIN_ZOOM)
  const layerLabel = selectedDataset ? getDatasetDisplayName(selectedDataset) : 'de kaartlaag'

  useEffect(() => {
    requestSequence.current += 1
    setData(null)
    setLoading(false)
    setError(null)
    setTruncated(false)
    setLoadedFeatureCount(0)
  }, [enabled, selectedDataset?.id, selectedProjectId])

  useEffect(() => {
    if (paused) {
      requestSequence.current += 1
      setData(null)
      setLoading(false)
      setError(null)
      setTruncated(false)
      setLoadedFeatureCount(0)
      return
    }
    if (!enabled || !selectedProjectId || !selectedDataset || !viewport) {
      return
    }
    if (viewport.zoom < VECTOR_VIEWPORT_MIN_ZOOM) {
      requestSequence.current += 1
      setData(null)
      setLoading(false)
      setError(null)
      setTruncated(false)
      setLoadedFeatureCount(0)
      return
    }

    const sequence = requestSequence.current + 1
    requestSequence.current = sequence
    const timer = window.setTimeout(async () => {
      setLoading(true)
      setError(null)
      try {
        const response = await datasetsApi.selectVectorFeatures(selectedProjectId, selectedDataset.id, {
          bbox: viewport.bbox,
          limit: VECTOR_VIEWPORT_FEATURE_LIMIT,
        })
        if (requestSequence.current !== sequence) {
          return
        }
        setData(response.geojson)
        setLoadedFeatureCount(response.feature_count)
        setTruncated(response.truncated)
      } catch (requestError) {
        if (requestSequence.current !== sequence) {
          return
        }
        setData(null)
        setLoadedFeatureCount(0)
        setTruncated(false)
        setError(formatError(requestError, 'De zichtbare kaartobjecten konden niet worden geladen'))
      } finally {
        if (requestSequence.current === sequence) {
          setLoading(false)
        }
      }
    }, VECTOR_VIEWPORT_DEBOUNCE_MS)

    return () => {
      window.clearTimeout(timer)
    }
  }, [enabled, paused, selectedDataset, selectedProjectId, viewport])

  const statusMessage = useMemo(() => {
    if (!enabled || paused) {
      return null
    }
    if (zoomRequired) {
      return `Zoom verder in (tot niveau ${VECTOR_VIEWPORT_MIN_ZOOM}) om ${layerLabel} op de kaart te tonen.`
    }
    if (loading) {
      return 'Zichtbare kaartobjecten laden...'
    }
    if (error) {
      return error
    }
    if (truncated) {
      return `${loadedFeatureCount.toLocaleString('nl-BE')} kaartobjecten getoond. Zoom verder in om meer detail te zien.`
    }
    return `${loadedFeatureCount.toLocaleString('nl-BE')} van ${(featureCount ?? 0).toLocaleString('nl-BE')} kaartobjecten zichtbaar.`
  }, [paused, enabled, error, featureCount, layerLabel, loadedFeatureCount, loading, truncated, zoomRequired])

  return {
    enabled,
    data,
    loading,
    error,
    truncated,
    loadedFeatureCount,
    featureLimit: VECTOR_VIEWPORT_FEATURE_LIMIT,
    minZoom: VECTOR_VIEWPORT_MIN_ZOOM,
    zoom,
    zoomRequired,
    statusMessage,
    setViewport,
  }
}
