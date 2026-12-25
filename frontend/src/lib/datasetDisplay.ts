import type { DatasetCreateResponse } from '../types'

const DATASET_LABEL_BY_LAYER: Record<string, string> = {
  buildings: 'Bebouwing',
  roads: 'Wegen',
  water: 'Water',
  bathymetry_profiles: 'Dwarsprofielen waterbodem',
  parcels: 'Percelen',
  population: 'Bevolking',
  forest: 'Bos en groen',
  nature_value: 'Natuurwaarde',
  agriculture: 'Landbouwgebruikspercelen',
  soil_quality: 'Bodemkwaliteitsindex op bemonsterde percelen',
  soil: 'Digitale bodemkaart',
  flood_hazard: 'Overstromingsgevaar',
  elevation: 'Hoogte en reliëf',
  space_occupation: 'Ruimtebeslag',
  open_space: 'Open ruimte',
  accessibility: 'Knooppuntwaarde',
  services: 'Voorzieningenniveau',
  land_cover: 'Landbedekking',
  building_registry: 'Gebouwenregister',
  regional_boundary: 'Grens vervoerregio Kempen',
  municipality_boundaries: 'Gemeentegrenzen Kempen',
}

const DATASET_SOURCE_LABELS: Record<string, string> = {
  fixture: 'Testgegevens',
  department_omgeving_land_use: 'Departement Omgeving',
  agentschap_landbouw_zeevisserij_agricultural_parcels: 'Agentschap Landbouw en Zeevisserij',
  digitaal_vlaanderen_orthophoto: 'Digitaal Vlaanderen',
  spw_orthophoto: 'SPW Orthofoto',
  urbis_orthophoto: 'Paradigm UrbIS',
  digitaal_vlaanderen_buildings_addresses_register: 'Digitaal Vlaanderen',
  digitaal_vlaanderen_dhmv: 'Digitaal Vlaanderen',
  spw_terrain: 'Service public de Wallonie',
  brussels_terrain: 'Paradigm · Brussels UrbIS',
  spw_picc: 'SPW PICC',
  spw_cnsw: 'SPW · Carte numérique des sols de Wallonie',
  spw_natura2000: 'SPW · Natura 2000',
  spw_sigec_agricultural_parcels: 'SPW · SIGEC',
  aapd_cadastral_parcels: 'FOD Financiën · AAPD',
  brussels_soil_quality_index: 'Leefmilieu Brussel · Bodemkwaliteitsindex',
  brussels_biological_value: 'Leefmilieu Brussel · Biologische waarderingskaart',
  brussels_water_atlas_profiles: 'Leefmilieu Brussel · Hydrografische atlas',
  grb: 'GRB',
  historical_landuse: 'Digitaal Vlaanderen',
  inbo_bwk_natura2000: 'INBO',
  statbel: 'Statbel',
  rbins_msp_2026: 'KBIN · Marien ruimtelijk plan 2026',
  rbins_marine_reporting_units: 'KBIN · Mariene rapportagezones',
  ngi_adminvector: 'NGI · Administratieve grenzen',
  spw_natura_habitats: 'SPW · Geïnventariseerde Natura 2000-habitats',
  ngi_top10vector: 'Nationaal Geografisch Instituut · Top10Vector',
  vrbg: 'Digitaal Vlaanderen',
  waterinfo: 'Waterinfo Vlaanderen',
  vmm_flood_hazard: 'Vlaamse Milieumaatschappij',
  vmm_vha_bathymetry_profiles: 'VMM / Vlaamse Hydrografische Atlas',
  spw_bathymetry: 'Service public de Wallonie',
  spw_walous_land_cover: 'Service public de Wallonie',
  digitaal_vlaanderen_land_cover: 'Digitaal Vlaanderen',
  spw_flood_hazard: 'Service public de Wallonie',
  department_omgeving_thematic_raster: 'Departement Omgeving',
  dov_soil_map: 'Databank Ondergrond Vlaanderen',
}

/** Display name of a registered source, or null when the source is unknown. */
export function getSourceNameDisplayName(sourceName: string | null | undefined): string | null {
  return sourceName ? DATASET_SOURCE_LABELS[sourceName.toLowerCase()] ?? null : null
}

export function getDatasetSourceDisplayName(dataset: DatasetCreateResponse): string {
  if (dataset.source_name === 'brussels_flood_hazard') {
    const productKey = dataset.source_metadata?.['product_key']
    if (productKey === 'brussels_flood_hazard_pluvial_2025') return 'Leefmilieu Brussel · Hevige neerslag'
    if (productKey === 'brussels_flood_hazard_fluvial_2025') return 'Leefmilieu Brussel · Waterlopen'
    return 'Leefmilieu Brussel'
  }
  if (dataset.source_name === 'emodnet_bathymetry') return 'EMODnet Bathymetry Consortium'
  const source = (dataset.source_name ?? dataset.source).toLowerCase()
  return DATASET_SOURCE_LABELS[source] ?? dataset.source_name ?? dataset.source
}

export function getDatasetDisplayName(dataset: DatasetCreateResponse): string {
  if (dataset.source_name === 'digitaal_vlaanderen_dhmv') {
    const productName = dataset.source_metadata?.['product_display_name']
    return typeof productName === 'string' && productName.trim() ? productName : 'DHMV II hoogtemodel'
  }
  if (dataset.source_name === 'spw_terrain') {
    const productName = dataset.source_metadata?.['product_display_name']
    return typeof productName === 'string' && productName.trim() ? productName : 'SPW terreinmodel 2021-2022'
  }
  if (dataset.source_name === 'vmm_flood_hazard') {
    const productName = dataset.source_metadata?.['product_display_name']
    return typeof productName === 'string' && productName.trim() ? productName : 'VMM-overstromingsscenario'
  }
  if (dataset.source_name === 'vmm_vha_bathymetry_profiles') {
    return 'VHA-dwarsprofielen waterbodem'
  }
  if (dataset.source_name === 'spw_bathymetry') {
    return 'SPW waterbodemhoogte 0,5 m'
  }
  if (dataset.source_name === 'department_omgeving_thematic_raster') {
    const productName = dataset.source_metadata?.['product_display_name']
    return typeof productName === 'string' && productName.trim() ? productName : 'Officieel Vlaams themaraster'
  }
  if (dataset.source_name === 'spw_walous_land_cover') {
    const productName = dataset.source_metadata?.['product_display_name']
    return typeof productName === 'string' && productName.trim() ? productName : 'WALOUS landbedekking'
  }
  if (dataset.source_name === 'digitaal_vlaanderen_land_cover') {
    const productName = dataset.source_metadata?.['product_display_name']
    return typeof productName === 'string' && productName.trim() ? productName : 'Bodembedekkingskaart Vlaanderen'
  }
  const layer = (dataset.reference_layer_name ?? dataset.source_metadata?.layer_name ?? dataset.source_metadata?.layer_type ?? '')
    .toString()
    .toLowerCase()
  const coverageScope = String(dataset.source_metadata?.coverage_scope ?? '').toLowerCase()
  const label = coverageScope === 'flanders' && layer === 'regional_boundary'
    ? 'Grens Vlaanderen'
    : coverageScope === 'flanders' && layer === 'municipality_boundaries'
      ? 'Gemeentegrenzen Vlaanderen'
      : DATASET_LABEL_BY_LAYER[layer]
  if (!label) {
    return dataset.name
  }
  const source = getDatasetSourceDisplayName(dataset)
  return `${label} · ${source}`
}

function firstNonEmptyString(...values: unknown[]): string | null {
  for (const value of values) {
    if (typeof value === 'string' && value.trim()) return value.trim()
  }
  return null
}

export function formatDatasetDate(dataset: DatasetCreateResponse): string | null {
  const observationYear = Number(dataset.source_metadata?.['observation_year'])
  if (Number.isInteger(observationYear) && observationYear >= 1800 && observationYear <= 2200) {
    return `waarneming ${observationYear}`
  }

  const period = firstNonEmptyString(
    dataset.source_metadata?.['acquisition_period'],
    dataset.source_metadata?.['survey_period'],
  )
  if (period) return `opname ${period}`
  if (dataset.temporal_granularity === 'year' || dataset.source_metadata?.['observation_date_precision'] === 'year') {
    const year = [dataset.source_version, dataset.observed_at?.slice(0, 4)]
      .find(value => value && /^\d{4}$/.test(value))
    return year ? `jaargang ${year}` : null
  }

  const timestamp = dataset.observed_at ?? dataset.valid_from ?? dataset.imported_at ?? dataset.created_at
  if (!timestamp) return null
  const date = new Date(timestamp)
  if (Number.isNaN(date.getTime())) return null
  const formatted = new Intl.DateTimeFormat('nl-BE', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  }).format(date)
  if (dataset.source_metadata?.['observed_at_basis'] === 'acquisition_timestamp') return 'opgehaald ' + formatted
  if (dataset.observed_at) return `waarneming ${formatted}`
  if (dataset.valid_from) return `geldig vanaf ${formatted}`
  return `ingeladen ${formatted}`
}

function formatResolutionValue(value: unknown, unit: string): string | null {
  const numeric = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(numeric) || numeric <= 0) return null
  return `resolutie ${numeric.toLocaleString('nl-BE', { maximumSignificantDigits: 4 })} ${unit}`
}

function resolutionUnit(dataset: DatasetCreateResponse, explicitUnit: unknown): string {
  if (typeof explicitUnit === 'string' && explicitUnit.trim()) {
    const normalized = explicitUnit.trim().toLowerCase()
    if (normalized === 'degree' || normalized === 'degrees' || normalized === 'deg') return '°'
    if (normalized === 'meter' || normalized === 'metre' || normalized === 'meters' || normalized === 'metres') return 'm'
    return explicitUnit.trim()
  }
  const crs = dataset.crs?.trim().toUpperCase() ?? ''
  if (/EPSG:(4326|4258|4313)$/.test(crs) || crs.includes('CRS84')) return '°'
  if (/EPSG:(31370|3812|25831|32631)$/.test(crs)) return 'm'
  return crs ? `CRS-eenheden (${crs})` : 'eenheden'
}

function formatDatasetResolution(dataset: DatasetCreateResponse): string | null {
  const direct = formatResolutionValue(
    dataset.source_metadata?.['analysis_resolution_m']
      ?? dataset.source_metadata?.['resolution_m']
      ?? dataset.source_metadata?.['native_resolution_m'],
    'm',
  )
  if (direct) return direct

  const metadataResolution = dataset.metadata_json?.['resolution']
  const explicitUnit = dataset.source_metadata?.['resolution_unit']
    ?? dataset.metadata_json?.['resolution_unit']
  if (Array.isArray(metadataResolution)) {
    return formatResolutionValue(metadataResolution[0], resolutionUnit(dataset, explicitUnit))
  }
  if (metadataResolution && typeof metadataResolution === 'object') {
    const resolution = metadataResolution as Record<string, unknown>
    return formatResolutionValue(
      resolution['x'],
      resolutionUnit(dataset, resolution['unit'] ?? explicitUnit),
    )
  }
  return null
}

function formatDatasetArea(dataset: DatasetCreateResponse, areaName?: string | null): string | null {
  const configured = firstNonEmptyString(
    areaName,
    dataset.source_metadata?.['area_name'],
    dataset.source_metadata?.['selection_area_name'],
    dataset.source_metadata?.['municipality'],
    dataset.source_metadata?.['coverage_scope'],
  )
  if (configured) return configured.replaceAll('_', ' ')
  return dataset.area_id ? `gebied ${dataset.area_id.slice(0, 8)}` : null
}

/**
 * A compact, disambiguating label for native select controls.
 *
 * Operational rasters often share the same generated filename. Source, time,
 * area and resolution are therefore part of the option label whenever that
 * evidence is present; no missing metadata is invented.
 */
export function getDatasetSelectionLabel(
  dataset: DatasetCreateResponse,
  areaName?: string | null,
): string {
  const details = [
    getDatasetSourceDisplayName(dataset),
    formatDatasetDate(dataset),
    formatDatasetArea(dataset, areaName),
    formatDatasetResolution(dataset),
  ].filter((value, index, values): value is string => Boolean(value) && values.indexOf(value) === index)

  const product = firstNonEmptyString(dataset.source_metadata?.['product_display_name'])
  const title = product && /^orthofoto_\d{4}_[a-f0-9]+\.tif$/i.test(dataset.name) ? product : dataset.name
  return [title, ...details.filter(detail => !detail.startsWith('jaargang ') || !title.endsWith(detail.slice(-4)))].join(' · ')
}
