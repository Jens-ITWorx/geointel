import { useEffect, useMemo, useState } from 'react'
import type { AreaRead, DatasetCreateResponse } from '../types'

interface MapWorkspaceStateOptions {
  areas: AreaRead[]
  changeDetectionGeoJson: GeoJSON.FeatureCollection | null
  segmentationGeoJson: GeoJSON.FeatureCollection | null
  detectionGeoJson: GeoJSON.FeatureCollection | null
  datasetContent: GeoJSON.FeatureCollection | null
  selectedDataset: DatasetCreateResponse | null
  datasetLayerActive?: boolean
}

export function useMapWorkspaceState({
  areas,
  changeDetectionGeoJson,
  segmentationGeoJson,
  detectionGeoJson,
  datasetContent,
  selectedDataset,
  datasetLayerActive = Boolean(datasetContent),
}: MapWorkspaceStateOptions) {
  const [mapLayerVisible, setMapLayerVisible] = useState(true)
  const [mapLayerOpacity, setMapLayerOpacity] = useState(0.4)
  const [selectedMapAreaId, setSelectedMapAreaId] = useState('')
  const [areaLayerVisible, setAreaLayerVisible] = useState(true)
  const [areaLayerOpacity, setAreaLayerOpacity] = useState(0.18)
  const [selectedMapFeature, setSelectedMapFeature] = useState<GeoJSON.Feature | null>(null)

  useEffect(() => {
    if (areas.length === 0) {
      setSelectedMapAreaId('')
    } else if (!selectedMapAreaId || !areas.some((area) => area.id === selectedMapAreaId)) {
      const operationalScopeArea = areas.find((area) => /vervoerregio|operationele grens/i.test(area.name))
      if (operationalScopeArea) {
        setSelectedMapAreaId(operationalScopeArea.id)
      } else {
        const largestArea = [...areas].sort((left, right) => (right.area_m2 ?? 0) - (left.area_m2 ?? 0))[0]
        if (largestArea?.area_m2) {
          setSelectedMapAreaId(largestArea.id)
        } else {
          setSelectedMapAreaId(areas[0].id)
        }
      }
    }
  }, [areas, selectedMapAreaId])

  const selectedMapArea = useMemo(
    () => areas.find((area) => area.id === selectedMapAreaId) ?? null,
    [areas, selectedMapAreaId],
  )
  const areaFeatureCollection = useMemo<GeoJSON.FeatureCollection | null>(() => {
    if (!selectedMapArea?.geometry) {
      return null
    }
    return {
      type: 'FeatureCollection',
      features: [
        {
          type: 'Feature',
          geometry: selectedMapArea.geometry,
          properties: {
            layer_type: 'project_area',
            area_id: selectedMapArea.id,
            name: selectedMapArea.name,
            area_m2: selectedMapArea.area_m2 ?? null,
            original_crs: selectedMapArea.original_crs ?? null,
          },
        },
      ],
    }
  }, [selectedMapArea])
  const mapFeatureCollection = useMemo(
    () => changeDetectionGeoJson ?? segmentationGeoJson ?? detectionGeoJson ?? datasetContent,
    [changeDetectionGeoJson, segmentationGeoJson, detectionGeoJson, datasetContent],
  )
  const mapLayerLabel = useMemo(() => {
    if (changeDetectionGeoJson) {
      return 'Veranderingsanalyse'
    }
    if (segmentationGeoJson) {
      return 'AI-segmentaties'
    }
    if (detectionGeoJson) {
      return 'AI-detecties'
    }
    if (datasetLayerActive && selectedDataset) {
      return selectedDataset.name
    }
    return 'Geen actieve kaartlaag'
  }, [changeDetectionGeoJson, datasetLayerActive, detectionGeoJson, segmentationGeoJson, selectedDataset])
  const mapFeatureCount = mapFeatureCollection?.features?.length ?? 0
  const areaFeatureCount = areaFeatureCollection?.features?.length ?? 0

  useEffect(() => {
    setSelectedMapFeature(null)
  }, [mapFeatureCollection, areaFeatureCollection])

  return {
    mapLayerVisible,
    mapLayerOpacity,
    selectedMapAreaId,
    areaLayerVisible,
    areaLayerOpacity,
    selectedMapFeature,
    areaFeatureCollection,
    mapFeatureCollection,
    mapLayerLabel,
    mapFeatureCount,
    areaFeatureCount,
    setMapLayerVisible,
    setMapLayerOpacity,
    setSelectedMapAreaId,
    setAreaLayerVisible,
    setAreaLayerOpacity,
    setSelectedMapFeature,
  }
}
