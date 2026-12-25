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
  'digitaal_vlaanderen_land_cover',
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
  'digitaal_vlaanderen_land_cover',
])

export function isProductionInferenceRasterDataset(dataset: DatasetCreateResponse): boolean {
  // This is only a UI shortlist. Source classification and snapshot freshness
  // are not part of DatasetCreateResponse, so the backend consumption gate
  // remains the sole authority for positive eligibility.
  return datasetInferenceBlockReason(dataset) === null
}

export function datasetInferenceBlockReason(dataset: DatasetCreateResponse): string | null {
  if (dataset.dataset_type !== 'raster') return 'geen rasterdataset'
  if (dataset.status !== 'ready') return `datasetstatus ${datasetStatusLabel(dataset.status)}`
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

/**
 * Waarom een dataset niet als kaartlaag geëxporteerd kan worden, of null.
 *
 * Volgt de exportpoort op de server (DatasetConsumptionGate, doel "export"):
 * testgegevens, datasets zonder volledige bronherkomst of geslaagde
 * validatie en datasets in quarantaine worden daar geweigerd. De knop gaat
 * dan vooraf uit met de reden, in plaats van na een klik te falen. De server
 * blijft de enige autoriteit: null betekent niet dat de export zeker lukt.
 */
export function datasetExportBlockReason(dataset: DatasetCreateResponse): string | null {
  if (dataset.status !== 'ready') return `de dataset is nog niet klaar (${datasetStatusLabel(dataset.status)})`
  const source = dataset.source.trim().toLowerCase()
  const sourceName = dataset.source_name?.trim().toLowerCase() ?? ''
  if (
    source === 'fixture'
    || sourceName === 'fixture'
    || dataset.source_metadata?.['fixture'] === true
    || dataset.metadata_json?.['fixture'] === true
  ) return 'testgegevens zijn alleen voor de kwaliteitscontrole'
  if (dataset.quarantine_status && dataset.quarantine_status !== 'not_quarantined') return 'de dataset staat in quarantaine'
  if (dataset.provenance_status !== 'complete') return 'de bronherkomst is onvolledig'
  if (dataset.validation_status !== 'passed') return 'de datavalidatie is niet geslaagd'
  if (dataset.lineage_status && !['complete', 'not_applicable'].includes(dataset.lineage_status)) {
    return 'de afleidingslijn is onvolledig'
  }
  return null
}

/** Een Nederlands label voor een dataset-, taak- of controlestatus. */
export function datasetStatusLabel(status: string): string {
  const labels: Record<string, string> = {
    ready: 'klaar',
    processing: 'in verwerking',
    pending: 'wacht',
    queued: 'in de wachtrij',
    failed: 'mislukt',
    quarantined: 'in quarantaine',
    uploaded: 'opgeladen',
    running: 'bezig',
    success: 'geslaagd',
    succeeded: 'geslaagd',
    completed: 'afgerond',
    complete: 'volledig',
    cancelled: 'geannuleerd',
    passed: 'geslaagd',
    warning: 'met waarschuwing',
    ok: 'in orde',
  }
  return labels[status] ?? status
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
