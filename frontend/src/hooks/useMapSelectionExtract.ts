import { useCallback, useEffect, useRef, useState } from 'react'
import { datasetsApi } from '../services/api'
import { formatError } from '../lib/formatError'
import type { DatasetCreateResponse, VectorSelectionBBox, VectorSelectionResponse } from '../types'
import { terrainSelectionToMapSelection } from '../lib/terrainSelection'
import { floodHazardSelectionToMapSelection } from '../lib/floodHazardSelection'
import { thematicRasterSelectionToMapSelection } from '../lib/thematicRaster'
import { bathymetryRasterSelectionToMapSelection } from '../lib/bathymetryRaster'

interface MapSelectionExtractOptions {
  selectedProjectId: string | null
  selectedDataset: DatasetCreateResponse | null
  isVectorDatasetType: (datasetType: string) => boolean
}

export function useMapSelectionExtract({
  selectedProjectId,
  selectedDataset,
  isVectorDatasetType,
}: MapSelectionExtractOptions) {
  const [selection, setSelection] = useState<{ bbox: VectorSelectionBBox; areaId?: string } | null>(null)
  const [mapSelectionResult, setMapSelectionResult] = useState<VectorSelectionResponse | null>(null)
  const [mapSelectionLoading, setMapSelectionLoading] = useState(false)
  const [mapSelectionError, setMapSelectionError] = useState<string | null>(null)
  const requestSequence = useRef(0)

  const invalidate = useCallback(() => {
    requestSequence.current += 1
    setMapSelectionResult(null)
    setMapSelectionError(null)
    setMapSelectionLoading(false)
  }, [])

  const setMapSelectionBbox = useCallback((bbox: VectorSelectionBBox | null, areaId?: string) => {
    invalidate()
    setSelection(bbox ? { bbox, areaId } : null)
  }, [invalidate])

  useEffect(() => { setSelection(null) }, [selectedProjectId])
  useEffect(() => {
    invalidate()
    return () => { requestSequence.current += 1 }
  }, [invalidate, selectedProjectId, selectedDataset?.id])

  const runMapSelectionExtract = async (bbox: VectorSelectionBBox, areaId?: string) => {
    setMapSelectionBbox(bbox, areaId)
    if (!selectedProjectId || !selectedDataset) {
      setMapSelectionError('Open eerst een vectorbron om een gebied uit te snijden.')
      return null
    }
    const terrainDataset = selectedDataset.dataset_type === 'raster' && ['digitaal_vlaanderen_dhmv', 'spw_terrain', 'brussels_terrain'].includes(selectedDataset.source_name ?? '')
    const floodHazardDataset = selectedDataset.dataset_type === 'raster' && selectedDataset.source_name === 'vmm_flood_hazard'
    const thematicRasterDataset = selectedDataset.dataset_type === 'raster' && ['department_omgeving_thematic_raster', 'spw_walous_land_cover', 'digitaal_vlaanderen_land_cover'].includes(selectedDataset.source_name ?? '')
    const bathymetryRasterDataset = selectedDataset.dataset_type === 'raster' && ['spw_bathymetry', 'emodnet_bathymetry'].includes(selectedDataset.source_name ?? '')
    if (!isVectorDatasetType(selectedDataset.dataset_type) && !terrainDataset && !floodHazardDataset && !thematicRasterDataset && !bathymetryRasterDataset) {
      setMapSelectionError('Gebiedsanalyse ondersteunt een vectorlaag of een beheerd thematisch raster.')
      return null
    }

    const selectThematic = selectedDataset.source_name === 'spw_walous_land_cover'
      ? datasetsApi.selectWalous
      : selectedDataset.source_name === 'digitaal_vlaanderen_land_cover'
        ? datasetsApi.selectFlandersLandCover
        : datasetsApi.selectThematicRaster
    const sequence = requestSequence.current
    setMapSelectionLoading(true)
    try {
      const response = terrainDataset
        ? terrainSelectionToMapSelection(await datasetsApi.selectTerrain(selectedProjectId, selectedDataset.id, {
            bbox: { ...bbox, crs: 'EPSG:4326' },
            area_id: areaId,
          }))
        : floodHazardDataset
          ? floodHazardSelectionToMapSelection(await datasetsApi.selectFloodHazard(selectedProjectId, selectedDataset.id, {
              bbox: { ...bbox, crs: 'EPSG:4326' },
              area_id: areaId,
            }))
          : thematicRasterDataset
            ? thematicRasterSelectionToMapSelection(await selectThematic(selectedProjectId, selectedDataset.id, {
                bbox: { ...bbox, crs: 'EPSG:4326' },
                area_id: areaId,
              }))
            : bathymetryRasterDataset
              ? bathymetryRasterSelectionToMapSelection(await datasetsApi.selectBathymetryRaster(selectedProjectId, selectedDataset.id, {
                  bbox: { ...bbox, crs: 'EPSG:4326' },
                  area_id: areaId,
                }))
        : await datasetsApi.selectVectorFeatures(selectedProjectId, selectedDataset.id, {
            bbox: { ...bbox, crs: 'EPSG:4326' },
            area_id: areaId,
            limit: 1000,
          })
      if (requestSequence.current !== sequence) {
        return null
      }
      setMapSelectionResult(response)
      return response
    } catch (error) {
      if (requestSequence.current !== sequence) {
        return null
      }
      setMapSelectionResult(null)
      setMapSelectionError(formatError(error, 'Het gebied kon niet worden uitgesneden.'))
      return null
    } finally {
      if (requestSequence.current === sequence) {
        setMapSelectionLoading(false)
      }
    }
  }

  const resetMapSelectionExtract = () => setMapSelectionBbox(null)

  return {
    mapSelectionBbox: selection?.bbox ?? null,
    mapSelectionAreaId: selection?.areaId,
    mapSelectionResult,
    mapSelectionLoading,
    mapSelectionError,
    runMapSelectionExtract,
    resetMapSelectionExtract,
    setMapSelectionBbox,
  }
}
