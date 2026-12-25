import { act, cleanup, renderHook } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { datasetsApi } from '../services/api'
import type { DatasetCreateResponse, VectorSelectionResponse } from '../types'
import { useMapSelectionExtract } from './useMapSelectionExtract'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

const bbox = { min_x: 4, min_y: 50, max_x: 4.1, max_y: 50.1 }
const selectedDataset: DatasetCreateResponse = {
  id: 'layer', project_id: 'p', status: 'ready', dataset_type: 'vector', source: 'grb', name: 'Gebouwen',
}

it('discards late extraction results after new coordinates are drawn', async () => {
  let finish!: (response: VectorSelectionResponse) => void
  vi.spyOn(datasetsApi, 'selectVectorFeatures').mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  const { result } = renderHook(() => useMapSelectionExtract({
    selectedDataset, selectedProjectId: 'p', isVectorDatasetType: () => true,
  }))
  let pending!: Promise<VectorSelectionResponse | null>
  act(() => { pending = result.current.runMapSelectionExtract(bbox) })
  expect(result.current.mapSelectionLoading).toBe(true)
  act(() => result.current.setMapSelectionBbox({ ...bbox, min_x: 4.05 }))
  expect(result.current.mapSelectionLoading).toBe(false)
  await act(async () => {
    finish({ selection_bbox: bbox, feature_count: 0, limit: 1, truncated: false, geojson: { type: 'FeatureCollection', features: [] } })
    expect(await pending).toBeNull()
  })
  expect(result.current.mapSelectionResult).toBeNull()
})

it('dispatches Walloon land cover to its own raster endpoint', async () => {
  const request = vi.spyOn(datasetsApi, 'selectWalous').mockRejectedValueOnce(new Error('offline'))
  const { result } = renderHook(() => useMapSelectionExtract({
    selectedDataset: { ...selectedDataset, dataset_type: 'raster', source_name: 'spw_walous_land_cover' },
    selectedProjectId: 'p', isVectorDatasetType: () => false,
  }))
  await act(async () => { await result.current.runMapSelectionExtract(bbox, 'area') })
  expect(request).toHaveBeenCalledWith('p', 'layer', { bbox: { ...bbox, crs: 'EPSG:4326' }, area_id: 'area' })
})
