import type { DatasetCreateResponse } from '../types'

const NON_IMAGERY_RASTER_SOURCES = new Set([
  'department_omgeving_thematic_raster',
  'digitaal_vlaanderen_dhmv',
  'spw_terrain',
  'brussels_terrain',
  'vmm_flood_hazard',
  'spw_bathymetry',
  'emodnet_bathymetry',
  'spw_walous_land_cover',
])

const MAP_RASTER_SOURCES = new Set([
  'department_omgeving_thematic_raster',
  'digitaal_vlaanderen_dhmv',
  'spw_terrain',
  'brussels_terrain',
  'vmm_flood_hazard',
  'spw_bathymetry',
  'emodnet_bathymetry',
  'spw_walous_land_cover',
])

export function isProductionInferenceRasterDataset(dataset: DatasetCreateResponse): boolean {
  // This is only a UI shortlist. Source classification and snapshot freshness
  // are not part of DatasetCreateResponse, so the backend consumption gate
  // remains the sole authority for positive eligibility.
  return datasetInferenceBlockReason(dataset) === null
}

export function datasetInferenceBlockReason(dataset: DatasetCreateResponse): string | null {
  if (dataset.dataset_type !== 'raster') return 'geen rasterdataset'
  if (dataset.status !== 'ready') return `datasetstatus ${dataset.status}`
  const source = dataset.source.trim().toLowerCase()
  const sourceName = dataset.source_name?.trim().toLowerCase() ?? ''
  if (
    source === 'fixture'
    || sourceName === 'fixture'
    || dataset.source_metadata?.['fixture'] === true
    || dataset.metadata_json?.['fixture'] === true
  ) return 'test- of demofixture'
  if (dataset.quarantine_status && dataset.quarantine_status !== 'not_quarantined') return 'dataset staat in quarantaine'
  if (dataset.validation_status && dataset.validation_status !== 'passed') return 'datavalidatie is niet geslaagd'
  if (dataset.provenance_status && dataset.provenance_status !== 'complete') return 'bronherkomst is onvolledig'
  if (dataset.lineage_status && !['complete', 'not_applicable'].includes(dataset.lineage_status)) {
    return 'afleidingslijn is onvolledig'
  }
  if (dataset.data_contract_key || dataset.data_contract_version) {
    if (!dataset.data_contract_key || !dataset.data_contract_version) return 'datacontract is onvolledig'
  }
  if (dataset.checksum_sha256 && !/^[a-f0-9]{64}$/i.test(dataset.checksum_sha256)) return 'datasetchecksum is ongeldig'
  if (dataset.source_registry_id || dataset.source_snapshot_id) {
    if (!dataset.source_registry_id || !dataset.source_snapshot_id) return 'bronregistratie is onvolledig'
  }
  return null
}

export function isMapRasterDataset(dataset: DatasetCreateResponse): boolean {
  return dataset.dataset_type === 'raster'
    && dataset.status === 'ready'
    && MAP_RASTER_SOURCES.has(dataset.source_name ?? '')
}

export function isDetectionImageryDataset(dataset: DatasetCreateResponse): boolean {
  if (!isProductionInferenceRasterDataset(dataset)) {
    return false
  }
  if (NON_IMAGERY_RASTER_SOURCES.has(dataset.source_name ?? '')) {
    return false
  }
  return true
}
