import { describe, expect, it } from 'vitest'
import type { DatasetCreateResponse } from '../types'
import { datasetInferenceBlockReason, isDetectionImageryDataset, isMapRasterDataset, isProductionInferenceRasterDataset } from './datasetCapabilities'

function raster(sourceName: string, status = 'ready'): DatasetCreateResponse {
  return {
    id: sourceName,
    name: sourceName,
    dataset_type: 'raster',
    source: sourceName,
    source_name: sourceName,
    project_id: 'project-id',
    status,
  }
}

describe('dataset capabilities', () => {
  it('keeps every governed map raster, including WALOUS snapshots, available to the map', () => {
    expect(isMapRasterDataset(raster('spw_walous_land_cover'))).toBe(true)
    expect(isMapRasterDataset(raster('spw_terrain'))).toBe(true)
    expect(isMapRasterDataset(raster('unclassified_uploaded_imagery'))).toBe(false)
    expect(isMapRasterDataset(raster('spw_walous_land_cover', 'processing'))).toBe(false)
  })

  it('does not offer governed thematic rasters as AI detection imagery', () => {
    expect(isDetectionImageryDataset(raster('spw_walous_land_cover'))).toBe(false)
    expect(isDetectionImageryDataset(raster('unclassified_uploaded_imagery'))).toBe(true)
  })

  it('never offers the synthetic demo fixture to configured inference', () => {
    const fixture = raster('fixture')
    fixture.source_metadata = { fixture: true }

    expect(isProductionInferenceRasterDataset(fixture)).toBe(false)
    expect(isDetectionImageryDataset(fixture)).toBe(false)
  })

  it.each([
    [{ quarantine_status: 'quarantined' }, 'dataset staat in quarantaine'],
    [{ validation_status: 'failed' }, 'datavalidatie is niet geslaagd'],
    [{ provenance_status: 'incomplete' }, 'bronherkomst is onvolledig'],
    [{ lineage_status: 'incomplete' }, 'afleidingslijn is onvolledig'],
  ])('blocks explicit backend governance failures before inference', (fields, reason) => {
    const dataset = { ...raster('digitaal_vlaanderen_orthophoto'), ...fields }

    expect(datasetInferenceBlockReason(dataset)).toBe(reason)
    expect(isProductionInferenceRasterDataset(dataset)).toBe(false)
  })

  it('does not claim full eligibility when classification and freshness are absent from the list response', () => {
    const dataset = raster('digitaal_vlaanderen_orthophoto')

    expect(datasetInferenceBlockReason(dataset)).toBeNull()
    expect(isProductionInferenceRasterDataset(dataset)).toBe(true)
  })
})
