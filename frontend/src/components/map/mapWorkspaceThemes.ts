/**
 * The map workspace's domain layer: which themes exist, which persisted dataset
 * answers a theme, and how a dataset describes itself to an operator.
 *
 * This was ~590 lines at the top of MapWorkspace.tsx, above a 3.200-line
 * component. None of it is React, all of it is testable on its own, and both
 * render paths in that component read from it.
 */

import type {
  CoverageResolutionItem,
  CoverageStatus,
  DatasetCreateResponse,
  VectorSelectionBBox,
} from '../../types'
import type { MapThemeAcquisition } from '../../hooks/useMapThemeSelectionInsights'
import { getDatasetDisplayName, getSourceNameDisplayName } from '../../lib/datasetDisplay'
import {
  deduplicateTemporalSnapshots,
  isSelectionBoundedDataset,
  selectedAreaCoverageZones,
  selectionDimensions,
  temporalDatasetAreaMatch,
} from './mapWorkspaceUtils'

export const DEFAULT_SELECTED_FEATURE_FILENAME = 'selected-feature.geojson'
export const DEFAULT_AREA_SELECTION_FILENAME = 'area-selection.geojson'
export const EMPTY_TEMPORAL_SERIES: DatasetCreateResponse[] = []

export type DataThemeId =
  | 'administrative'
  | 'buildings'
  | 'land_cover'
  | 'space_occupation'
  | 'open_space'
  | 'population'
  | 'forest'
  | 'nature_value'
  | 'agriculture'
  | 'soil'
  | 'water'
  | 'bathymetry'
  | 'flood_hazard'
  | 'elevation'
  | 'accessibility'
  | 'services'
  | 'roads'
  | 'parcels'
  | 'maritime_planning'
  | 'marine_environment'

export interface DataTheme {
  id: DataThemeId
  label: string
  shortLabel: string
  description: string
  tokens: string[]
}

export interface TemporalSeriesGroup {
  key: string
  label: string
  items: DatasetCreateResponse[]
}

export interface OnDemandMapProduct extends MapThemeAcquisition {
  sourceName: string
  theme: DataThemeId
  availabilityLabel: string
  attribution: string
  limitationMessage: string
  coverageZones: string[]
  /** Set when the theme combines one official product per region. */
  perRegion?: boolean
}

/** Short theme-list label for a product GeoIntel fetches when the selection is analysed. */
export function onDemandAvailabilityLabel(product: OnDemandMapProduct): string {
  if (product.perRegion) return 'Opgehaald bij analyse · bron per regio'
  return `Opgehaald bij analyse · ${getSourceNameDisplayName(product.sourceName) ?? 'officiële bron'}`
}

export interface PlannedOnDemandMapProduct extends OnDemandMapProduct {
  acquisitionBboxes: VectorSelectionBBox[]
}

export function productSupportsSelection(product: OnDemandMapProduct, bbox: VectorSelectionBBox): boolean {
  if (product.productKey === 'brussels_water_atlas_cross_sections') {
    const dimensions = selectionDimensions(bbox)
    return dimensions.widthMetres <= 20_000 && dimensions.heightMetres <= 20_000
  }
  if (product.kind === 'brussels_terrain') {
    const dimensions = selectionDimensions(bbox)
    return dimensions.widthMetres <= 1900 && dimensions.heightMetres <= 1900
  }
  if (product.kind === 'emodnet_bathymetry') {
    const width = Math.ceil(bbox.max_x * 960) - Math.floor(bbox.min_x * 960)
    const height = Math.ceil(bbox.max_y * 960) - Math.floor(bbox.min_y * 960)
    return width <= 800 && height <= 800 && width * height <= 250_000
  }
  // Every other on-demand product is fetched directly for a detail selection
  // and as bounded server partitions beyond that. The raster analyses combine
  // all partitions one at a time, so no selection size is refused here.
  return true
}

export const DATA_THEMES: DataTheme[] = [
  {
    id: 'administrative',
    label: 'Bestuurlijke indeling',
    shortLabel: 'Bestuursgebieden',
    description: 'Officiële lands-, gewest-, provincie- en gemeentegrenzen van het NGI.',
    tokens: ['administrative', 'adminvector', 'belgium_land_boundary', 'belgium_regions', 'belgium_provinces', 'belgium_municipalities'],
  },
  {
    id: 'buildings',
    label: 'Bebouwing',
    shortLabel: 'Gebouwen',
    description: 'Gebouwen en gebouwcontouren uit GRB of een andere persistente bron.',
    tokens: ['buildings', 'building', 'gebouwen', 'gebouw', 'bebouwing', 'gbg'],
  },
  {
    id: 'land_cover',
    label: 'Landbedekking',
    shortLabel: 'Landbedekking',
    description: 'Fysieke en biologische bodembedekking uit een officieel regionaal classificatieraster.',
    tokens: ['land_cover', 'land_cover_use', 'landbedekking', 'bodembedekking', 'walous', 'occupation du sol'],
  },
  {
    id: 'space_occupation',
    label: 'Ruimtebeslag',
    shortLabel: 'Ruimtebeslag',
    description: 'Officiële 10 m-beleidskaart van ruimte ingenomen door wonen, economie, infrastructuur en recreatie.',
    tokens: ['space_occupation', 'ruimtebeslag', 'ruibes'],
  },
  {
    id: 'open_space',
    label: 'Open ruimte',
    shortLabel: 'Open ruimte',
    description: 'Officiële 10 m-beleidskaart van open ruimte buiten kernen en ruimtebeslag.',
    tokens: ['open_space', 'open ruimte', 'openruimte'],
  },
  {
    id: 'population',
    label: 'Bevolking',
    shortLabel: 'Inwoners',
    description: 'Bevolkingscijfers of statistische raster- en vectorzones.',
    tokens: ['population', 'bevolking', 'inwoners', 'inhabitants', 'census'],
  },
  {
    id: 'forest',
    label: 'Bos & groen',
    shortLabel: 'Bos',
    description: 'Bos, natuur en groenbedekking uit een ingeladen vectorbron.',
    tokens: ['forest', 'forestry', 'woodland', 'bos', 'groen', 'vegetation'],
  },
  {
    id: 'nature_value',
    label: 'Natuurwaarde',
    shortLabel: 'BWK-oppervlakte',
    description: 'Biologische waardering, Natura 2000-habitat en regionaal belangrijke biotopen uit de BWK.',
    tokens: ['nature_value', 'nature value', 'natuurwaarde', 'bwk', 'natura2000', 'natura 2000', 'biodiversity'],
  },
  {
    id: 'agriculture',
    label: 'Landbouw',
    shortLabel: 'Landbouwgebruik',
    description: 'Jaarlijkse officiële landbouwgebruikspercelen en hoofdteeltgroepen.',
    tokens: ['agriculture', 'agricultural', 'landbouw', 'landbouwgebruik', 'agpa'],
  },
  {
    id: 'soil',
    label: 'Bodem',
    shortLabel: 'Bodemkaart',
    description: 'Officiële bodemkartering met bodemtype, textuur en drainageklasse waar de geselecteerde zone door een gekoppelde bron wordt gedekt.',
    tokens: ['soil', 'bodem', 'bodemkaart', 'bodemtype', 'dov_soil_map'],
  },
  {
    id: 'water',
    label: 'Water',
    shortLabel: 'Water',
    description: 'Waterlopen, grachten, kanalen en wateroppervlakken.',
    tokens: ['waterways', 'waterway', 'water', 'hydro', 'river', 'stream', 'canal', 'waterloop'],
  },
  {
    id: 'bathymetry',
    label: 'Waterbodem',
    shortLabel: 'Dwarsprofielen',
    description: 'Officiële regionale dwarsprofielen en waterbodemkaarten met hun bron- en meetgegevens.',
    tokens: ['bathymetry', 'bathymetry_profiles', 'dwarsprofielen', 'waterbodem'],
  },
  {
    id: 'flood_hazard',
    label: 'Overstroming',
    shortLabel: 'Overstroomd oppervlak',
    description: 'Gemodelleerde maximale waterdiepte per VMM-kans- en klimaatscenario.',
    tokens: ['flood_hazard', 'flood depth', 'flood_depth', 'overstroming', 'waterdiepte'],
  },
  {
    id: 'elevation',
    label: 'Hoogte & reliëf',
    shortLabel: 'Hoogte',
    description: 'Maaiveld- of oppervlaktehoogte, reliëf en helling uit DHMV II.',
    tokens: ['dhmv', 'elevation', 'height', 'hoogte', 'terrain', 'surface', 'dtm', 'dsm', 'reliëf'],
  },
  {
    id: 'accessibility',
    label: 'Bereikbaarheid',
    shortLabel: 'Knooppuntwaarde',
    description: 'Knooppuntwaarde van collectief vervoer per hectare voor referentiejaar 2022.',
    tokens: ['accessibility', 'bereikbaarheid', 'knooppuntwaarde', 'knptw'],
  },
  {
    id: 'services',
    label: 'Voorzieningen',
    shortLabel: 'Voorzieningenniveau',
    description: 'Genormaliseerde nabijheid van basis-, regionale en metropolitane voorzieningen in 2022.',
    tokens: ['services', 'voorzieningen', 'voorzieningenniveau', 'totvznv'],
  },
  {
    id: 'roads',
    label: 'Wegen',
    shortLabel: 'Wegen',
    description: 'Wegen en wegsegmenten uit een persistente bron.',
    tokens: ['roads', 'road', 'wegen', 'wegsegment', 'street'],
  },
  {
    id: 'parcels',
    label: 'Percelen',
    shortLabel: 'Percelen',
    description: 'Kadastrale of administratieve perceelcontouren.',
    tokens: ['parcels', 'parcel', 'percelen', 'perceel', 'cadastre', 'kadaster'],
  },
  {
    id: 'maritime_planning',
    label: 'Maritieme planning',
    shortLabel: 'Plan- en gebruikszones',
    description: 'Officiële gebruiks- en beschermingszones uit het Belgisch Marien Ruimtelijk Plan 2026-2034.',
    tokens: ['maritime_planning', 'marine_spatial_plan', 'rbins_msp', 'bmsp', 'imsp26'],
  },
  {
    id: 'marine_environment',
    label: 'Mariene rapportagezones',
    shortLabel: 'Zeegebieden',
    description: 'Officiële juridische en mariene rapportagegebieden voor het Belgische deel van de Noordzee.',
    tokens: ['marine_environment', 'marine_legal_scopes', 'marine_reporting_units', 'rbins_marine_reporting'],
  },
]

export const COVERAGE_THEME_BY_MAP_THEME: Record<DataThemeId, string> = {
  administrative: 'admin',
  buildings: 'buildings',
  land_cover: 'land_cover_use',
  space_occupation: 'land_cover_use',
  open_space: 'land_cover_use',
  population: 'population',
  forest: 'land_cover_use',
  nature_value: 'nature',
  agriculture: 'land_cover_use',
  soil: 'soil',
  water: 'surface_water',
  bathymetry: 'bathymetry',
  flood_hazard: 'flood_climate',
  elevation: 'elevation',
  accessibility: 'roads',
  services: 'population',
  roads: 'roads',
  parcels: 'parcels',
  maritime_planning: 'maritime_planning',
  marine_environment: 'marine_environment',
}

export function coverageStatusLabel(item: Pick<CoverageResolutionItem, 'status' | 'materialized_dataset_ids'>): string {
  if (item.status === 'partial' && item.materialized_dataset_ids.length === 0) {
    return 'Bron bekend · geen dataset voor dit kader'
  }
  const labels: Record<CoverageStatus, string> = {
    operational: 'Beschikbaar',
    partial: 'Gedeeltelijk gedekt',
    not_configured: 'Niet gekoppeld',
    unsupported: 'Niet ondersteund',
  }
  return labels[item.status]
}

export function coverageZoneLabel(zone: string): string {
  const labels: Record<string, string> = {
    belgium: 'België',
    flanders: 'Vlaanderen',
    wallonia: 'Wallonië',
    brussels: 'Brussel',
    belgian_north_sea: 'Belgische Noordzee',
    territorial_sea: 'Territoriale zee',
    exclusive_economic_zone: 'EEZ',
    continental_shelf: 'Continentaal plat',
  }
  return labels[zone] ?? zone
}

export const DATA_THEME_MAP_STYLES: Record<DataThemeId, { fill: string; line: string }> = {
  administrative: { fill: '#5f6f7f', line: '#344554' },
  buildings: { fill: '#c27c0e', line: '#7d4c00' },
  land_cover: { fill: '#4f7b4f', line: '#315c39' },
  space_occupation: { fill: '#be3e33', line: '#8f2c24' },
  open_space: { fill: '#267a46', line: '#175c32' },
  population: { fill: '#7559a6', line: '#5b3f88' },
  forest: { fill: '#347950', line: '#225f3b' },
  nature_value: { fill: '#9a4f64', line: '#74364a' },
  agriculture: { fill: '#7b8f32', line: '#53671d' },
  soil: { fill: '#9a7040', line: '#6f4c27' },
  water: { fill: '#2676a8', line: '#155b85' },
  bathymetry: { fill: '#0e7490', line: '#164e63' },
  flood_hazard: { fill: '#1597c2', line: '#075985' },
  elevation: { fill: '#a57a4b', line: '#315f59' },
  accessibility: { fill: '#0f766e', line: '#115e59' },
  services: { fill: '#b66d16', line: '#854d0e' },
  roads: { fill: '#6b7280', line: '#4b5563' },
  parcels: { fill: '#a7792f', line: '#7d571f' },
  maritime_planning: { fill: '#2f7f8f', line: '#145d6a' },
  marine_environment: { fill: '#3475a3', line: '#1c557d' },
}

export function datasetSearchText(dataset: DatasetCreateResponse): string {
  return [
    dataset.name,
    dataset.original_filename,
    dataset.source,
    dataset.source_name,
    dataset.reference_layer_name,
    dataset.metadata_json?.['layer_name'],
    dataset.source_metadata?.['layer_name'],
    dataset.source_metadata?.['theme'],
    dataset.source_metadata?.['product_display_name'],
  ]
    .filter(Boolean)
    .join(' ')
    .toLowerCase()
}

export function datasetMatchesTheme(dataset: DatasetCreateResponse, theme: DataTheme): boolean {
  // UrbIS blocks are physical land cover. Layers acquired before this was
  // corrected still carry the built-up theme in their metadata.
  if (dataset.source_name === 'urbis' && dataset.source_metadata?.['product_key'] === 'urbis_land_cover_blocks') {
    return theme.id === 'land_cover'
  }
  if (dataset.source_metadata?.['aoi_vector_layer_complete'] === true) {
    return dataset.source_metadata['theme'] === theme.id
  }
  if (dataset.source_name === 'statbel' && dataset.reference_layer_name === 'statistical_sectors') {
    return theme.id === 'population'
  }
  // Governed raster products have one unambiguous semantic theme. Matching
  // them by generic substrings (for example "water" in "waterdiepte") would
  // make a flood scenario replace the permanent surface-water layer.
  if (dataset.source_name === 'vmm_flood_hazard') {
    return theme.id === 'flood_hazard'
  }
  if (['vmm_vha_bathymetry_profiles', 'spw_bathymetry', 'emodnet_bathymetry', 'brussels_water_atlas_profiles'].includes(dataset.source_name ?? '')) {
    return theme.id === 'bathymetry'
  }
  if (['digitaal_vlaanderen_dhmv', 'spw_terrain', 'brussels_terrain'].includes(dataset.source_name ?? '')) {
    return theme.id === 'elevation'
  }
  if (dataset.source_name === 'department_omgeving_thematic_raster') {
    return dataset.source_metadata?.['theme'] === theme.id
  }
  if (['spw_walous_land_cover', 'digitaal_vlaanderen_land_cover'].includes(dataset.source_name ?? '')) {
    return theme.id === 'land_cover'
  }
  if (['dov_soil_map', 'spw_cnsw', 'brussels_soil_quality_index'].includes(dataset.source_name ?? '')) {
    return theme.id === 'soil'
  }
  if (['spw_natura2000', 'brussels_biological_value'].includes(dataset.source_name ?? '')) return theme.id === 'nature_value'
  if (dataset.source_name === 'spw_sigec_agricultural_parcels'
    || dataset.source_name === 'agentschap_landbouw_zeevisserij_agricultural_parcels') {
    return theme.id === 'agriculture'
  }
  if (dataset.source_name === 'ngi_adminvector') {
    return theme.id === 'administrative'
  }
  if (dataset.source_name === 'rbins_msp_2026') {
    return theme.id === 'maritime_planning'
  }
  if (dataset.source_name === 'rbins_marine_reporting_units') {
    return theme.id === 'marine_environment'
  }
  const searchText = datasetSearchText(dataset)
  return theme.tokens.some((token) => searchText.includes(token))
}

export const SCOPED_VECTOR_ZONES = ['flanders', 'wallonia'] as const
export type ScopedVectorZone = typeof SCOPED_VECTOR_ZONES[number]
const SCOPED_VECTOR_THEMES = ['roads', 'buildings'] as const

// Regions a stored layer describes. DHMV acquisitions do not record them,
// but the product covers Flanders and Brussels.
export function datasetCoverageZones(dataset: DatasetCreateResponse): string[] {
  const zones = dataset.source_metadata?.['coverage_zones']
  if (Array.isArray(zones)) return zones.map(String)
  if (typeof zones === 'string') return [zones]
  if (dataset.source_name === 'digitaal_vlaanderen_dhmv') return ['flanders', 'brussels']
  return []
}

export function scopedVectorZone(dataset: DatasetCreateResponse | null | undefined): ScopedVectorZone | null {
  const metadata = dataset?.source_metadata
  if (metadata?.['aoi_vector_layer_complete'] !== true) return null
  const zone = metadata['aoi_vector_coverage_zone']
  if (zone === 'flanders' && dataset?.source_name === 'grb') return zone
  if (zone === 'wallonia' && dataset?.source_name === 'spw_picc') return zone
  return null
}

export function scopedVectorLayersByTheme(
  datasets: DatasetCreateResponse[],
  areaId: string | null,
  areaZones: readonly ScopedVectorZone[],
  areaName: string | null | undefined,
): Partial<Record<DataThemeId, DatasetCreateResponse[]>> {
  if (!areaId) return {}
  const candidates = datasets.filter((dataset) => {
    const zone = scopedVectorZone(dataset)
    const zones = dataset.source_metadata?.['coverage_zones']
    return zone && Array.isArray(zones) && zones.length === 1 && zones[0] === zone
      && dataset.area_id === areaId && dataset.provenance_status === 'complete' && dataset.status === 'ready'
      && dataset.source_metadata?.['geometry_clipped_to_selection'] === true
      && !isInternalOrStaleAoiVector(dataset)
  }).sort((left, right) => (
    new Date(right.observed_at ?? 0).getTime() - new Date(left.observed_at ?? 0).getTime()
    || new Date(right.imported_at ?? 0).getTime() - new Date(left.imported_at ?? 0).getTime()
    || right.id.localeCompare(left.id)
  ))
  const result: Partial<Record<DataThemeId, DatasetCreateResponse[]>> = {}
  for (const theme of SCOPED_VECTOR_THEMES) {
    const layers = SCOPED_VECTOR_ZONES.flatMap((zone) => {
      const latest = candidates.find((item) => item.source_metadata?.['theme'] === theme && scopedVectorZone(item) === zone)
      return latest ? [latest] : []
    })
    const expectsPublication = theme === 'roads'
      ? areaZones.length > 1
      : areaName === 'RC Golden - language boundary'
    if (layers.length > 0 || expectsPublication) result[theme] = layers
  }
  return result
}

export function isPartitionedRaster(dataset: DatasetCreateResponse | null | undefined): boolean {
  return Boolean(
    dataset?.dataset_type === 'raster'
      && ['digitaal_vlaanderen_dhmv', 'spw_terrain', 'brussels_terrain', 'vmm_flood_hazard'].includes(dataset.source_name ?? ''),
  )
}

export function isPartitionedBathymetry(dataset: DatasetCreateResponse | null | undefined): boolean {
  return Boolean(
    dataset?.source_name === 'vmm_vha_bathymetry_profiles'
      && dataset.source_metadata?.['regional_partitions_complete'] === true,
  )
}

export function datasetProductKey(dataset: DatasetCreateResponse): string {
  return String(dataset.source_metadata?.['product_key'] ?? '')
}

/**
 * A governed acquisition clipped to the work area also records
 * `geometry_clipped_to_selection`. It still covers the whole area when it was
 * clipped to the selected area and its extent spans that area's extent.
 */
export function governedDatasetCoversArea(
  dataset: DatasetCreateResponse,
  selectedAreaId: string | null,
  selectedAreaBBox: VectorSelectionBBox | null | undefined,
): boolean {
  const metadata = dataset.source_metadata
  const bounds = metadata?.['bbox_epsg4326']
  if (
    metadata?.['geometry_clipped_to_area'] !== true
    || !selectedAreaId
    || dataset.area_id !== selectedAreaId
    || !selectedAreaBBox
    || !Array.isArray(bounds)
    || bounds.length !== 4
  ) {
    return false
  }
  const [minX, minY, maxX, maxY] = bounds.map(Number)
  const tolerance = 1e-6
  return minX <= selectedAreaBBox.min_x + tolerance
    && minY <= selectedAreaBBox.min_y + tolerance
    && maxX >= selectedAreaBBox.max_x - tolerance
    && maxY >= selectedAreaBBox.max_y - tolerance
}

function isInternalOrStaleAoiVector(dataset: DatasetCreateResponse): boolean {
  const metadata = dataset.source_metadata
  return metadata?.['aoi_vector_partition'] === true || metadata?.['aoi_vector_area_changed'] === true
}

/** The dataset's recorded extent in EPSG:4326, when it has one. */
export function datasetExtentEpsg4326(dataset: DatasetCreateResponse): [number, number, number, number] | null {
  const recorded = dataset.source_metadata?.['bbox_epsg4326']
  const bounds = dataset.bounds_json
  const values = Array.isArray(recorded) && recorded.length === 4
    ? recorded.map(Number)
    : bounds && String(dataset.crs ?? '').toUpperCase() === 'EPSG:4326'
      ? [bounds.min_x ?? bounds.minx, bounds.min_y ?? bounds.miny, bounds.max_x ?? bounds.maxx, bounds.max_y ?? bounds.maxy].map(Number)
      : null
  return values && values.every(Number.isFinite) ? values as [number, number, number, number] : null
}

/** Whether the dataset's recorded WGS84 extent contains the whole selection. */
export function datasetExtentCoversSelection(dataset: DatasetCreateResponse, selection: VectorSelectionBBox): boolean {
  const extent = datasetExtentEpsg4326(dataset)
  if (!extent) return false
  const [minX, minY, maxX, maxY] = extent
  const tolerance = 1e-6
  return minX <= selection.min_x + tolerance && minY <= selection.min_y + tolerance
    && maxX >= selection.max_x - tolerance && maxY >= selection.max_y - tolerance
}

export function datasetCoversSelectedArea(
  dataset: DatasetCreateResponse,
  selectedAreaId: string | null,
  selectedAreaName: string | null | undefined,
  regionalScope = false,
  selectedAreaBBox: VectorSelectionBBox | null = null,
): boolean {
  const metadata = dataset.source_metadata
  if (isInternalOrStaleAoiVector(dataset)) {
    return false
  }
  const publishedAoiLayer = metadata?.['aoi_vector_layer_complete'] === true
  if (publishedAoiLayer && dataset.provenance_status !== 'complete') {
    return false
  }
  if (
    (publishedAoiLayer || isSelectionBoundedDataset(metadata))
    && !governedDatasetCoversArea(dataset, selectedAreaId, selectedAreaBBox)
  ) {
    return false
  }
  const selectedZones = selectedAreaCoverageZones(selectedAreaName)
  const configuredZones = dataset.source_metadata?.['coverage_zones']
  if (selectedZones && Array.isArray(configuredZones) && configuredZones.length > 0) {
    const datasetZones = configuredZones.map((zone) => String(zone))
    if (!selectedZones.some((zone) => datasetZones.includes(zone))) {
      return false
    }
  }
  // A stored layer that lies wholly outside the work area is no source for
  // it, whatever its theme: a Walloon land-cover window left in the project
  // must not be offered as local land cover for a Flemish town.
  const extent = datasetExtentEpsg4326(dataset)
  if (selectedAreaBBox && extent) {
    const [minX, minY, maxX, maxY] = extent
    if (
      maxX < selectedAreaBBox.min_x || minX > selectedAreaBBox.max_x
      || maxY < selectedAreaBBox.min_y || minY > selectedAreaBBox.max_y
    ) {
      return false
    }
  }
  const coverageScope = String(dataset.source_metadata?.['coverage_scope'] ?? '')
  if (isPartitionedBathymetry(dataset)) {
    return regionalScope
      ? true
      : Boolean(selectedAreaId) && dataset.area_id === selectedAreaId
  }
  if (coverageScope !== 'municipality' || !dataset.area_id) {
    return true
  }
  if (regionalScope) {
    return true
  }
  return Boolean(selectedAreaId) && dataset.area_id === selectedAreaId
}

export function rasterPartitionsForDataset(
  datasets: DatasetCreateResponse[],
  representative: DatasetCreateResponse | null,
  selectedAreaId: string | null,
  selectedAreaName: string | null | undefined,
  regionalScope: boolean,
): DatasetCreateResponse[] {
  if (!representative) {
    return []
  }
  if (!regionalScope || (!isPartitionedRaster(representative) && !isPartitionedBathymetry(representative))) {
    return [representative]
  }
  const productKey = datasetProductKey(representative)
  const manifestSha256 = String(representative.source_metadata?.['partition_manifest_sha256'] ?? '')
  return datasets
    .filter(
      (dataset) =>
        dataset.source_name === representative.source_name
        && (
          isPartitionedBathymetry(representative)
            ? String(dataset.source_metadata?.['partition_manifest_sha256'] ?? '') === manifestSha256
            : datasetProductKey(dataset) === productKey
        )
        && datasetCoversSelectedArea(dataset, selectedAreaId, selectedAreaName, true),
    )
    .sort((left, right) => String(left.area_id ?? '').localeCompare(String(right.area_id ?? '')))
}

export function pickThemeDataset(
  datasets: DatasetCreateResponse[],
  theme: DataTheme,
  selectedAreaId: string | null,
  selectedAreaName: string | null | undefined,
  regionalScope = false,
  selectedAreaBBox: VectorSelectionBBox | null = null,
): DatasetCreateResponse | null {
  const candidates = datasets.filter(
    (dataset) =>
      datasetMatchesTheme(dataset, theme)
      && datasetCoversSelectedArea(dataset, selectedAreaId, selectedAreaName, regionalScope, selectedAreaBBox),
  )
  candidates.sort((left, right) => {
    // The published full Area layer is the current result of an explicit AOI
    // acquisition. It must win over similarly themed imported layers.
    const publishedAoiDifference = Number(right.source_metadata?.['aoi_vector_layer_complete'] === true)
      - Number(left.source_metadata?.['aoi_vector_layer_complete'] === true)
    if (publishedAoiDifference !== 0) return publishedAoiDifference

    const priorityScore = (dataset: DatasetCreateResponse) =>
      (dataset.area_id && dataset.area_id === selectedAreaId ? 10_000_000 : 0) +
      (dataset.reference_layer_name && theme.tokens.includes(dataset.reference_layer_name.toLowerCase()) ? 1_000_000 : 0) +
      (dataset.source_name === 'grb' ? 100_000 : 0) +
      (dataset.source_name === 'department_omgeving_land_use' ? 90_000 : 0) +
      (dataset.source_name === 'inbo_bwk_natura2000' ? 95_000 : 0) +
      (dataset.source_name === 'agentschap_landbouw_zeevisserij_agricultural_parcels' ? 98_000 : 0) +
      (dataset.source_name === 'department_omgeving_thematic_raster' ? 5_000_000 : 0) +
      (['spw_walous_land_cover', 'digitaal_vlaanderen_land_cover'].includes(dataset.source_name ?? '') ? 5_000_000 : 0) +
      (dataset.source_name === 'digitaal_vlaanderen_buildings_addresses_register' ? 5_000_000 : 0) +
      (dataset.source_name === 'digitaal_vlaanderen_dhmv' ? 5_000_000 : 0) +
      (['spw_terrain', 'brussels_terrain'].includes(dataset.source_name ?? '') ? 5_000_000 : 0) +
      (dataset.source_name === 'vmm_flood_hazard' ? 5_000_000 : 0) +
      (dataset.source_name === 'vmm_vha_bathymetry_profiles' ? 5_000_000 : 0) +
      (dataset.source_name === 'spw_bathymetry' ? 5_100_000 : 0) +
      (dataset.source_metadata?.['product_key'] === 'dtm_1m' ? 1_000_000 : 0) +
      (dataset.source_metadata?.['product_key'] === 'pluviaal_current_t100' ? 1_000_000 : 0) +
      // A governed re-acquisition (source snapshot, complete provenance) wins
      // over a legacy copy of the same layer; it never outranks an area match
      // or a better-matching source.
      (dataset.provenance_status === 'complete' ? 50_000 : 0) +
      (dataset.dataset_role === 'reference' ? 10_000 : 0)
    const priorityDifference = priorityScore(right) - priorityScore(left)
    if (priorityDifference !== 0) return priorityDifference

    const observedAtDifference = new Date(right.observed_at ?? 0).getTime() - new Date(left.observed_at ?? 0).getTime()
    if (observedAtDifference !== 0) return observedAtDifference

    const importedAtDifference = new Date(right.imported_at ?? 0).getTime() - new Date(left.imported_at ?? 0).getTime()
    if (importedAtDifference !== 0) return importedAtDifference

    return (right.feature_count ?? right.vector_summary?.feature_count ?? 0)
      - (left.feature_count ?? left.vector_summary?.feature_count ?? 0)
  })
  return candidates[0] ?? null
}

export interface LegendClass {
  code: string
  label: string
  color: string
}

/**
 * The official class legend of a categorical raster, limited to the classes in
 * the stored selection. Null when the dataset does not carry its colour table.
 */
export function categoricalLegendClasses(dataset: DatasetCreateResponse | null): LegendClass[] | null {
  const metadata = dataset?.source_metadata
  if (metadata?.['metric_kind'] !== 'categorical_area') return null
  const labels = metadata['class_labels']
  const colors = metadata['class_colors']
  if (!labels || typeof labels !== 'object' || !colors || typeof colors !== 'object') return null
  const labelMap = labels as Record<string, unknown>
  const colorMap = colors as Record<string, unknown>
  const present = metadata['classes_present']
  const codes = Array.isArray(present) ? present.map(String) : Object.keys(colorMap)
  const classes = codes.flatMap((code) => {
    const label = labelMap[code]
    const color = colorMap[code]
    return typeof label === 'string' && typeof color === 'string' && /^#[0-9a-f]{6}$/i.test(color)
      ? [{ code, label, color }]
      : []
  })
  return classes.length ? classes : null
}

/** Class maps have no lower or higher value, so a value ramp would mislead. */
export function isCategoricalRaster(dataset: DatasetCreateResponse | null): boolean {
  return dataset?.source_metadata?.['metric_kind'] === 'categorical_area'
}

export function themeIdForDataset(dataset: DatasetCreateResponse | null): DataThemeId | null {
  return dataset
    ? DATA_THEMES.find((theme) => datasetMatchesTheme(dataset, theme))?.id ?? null
    : null
}

export function temporalSeriesLabel(items: DatasetCreateResponse[]): string {
  const configuredLabel = items.find((item) => typeof item.source_metadata?.['temporal_series_label'] === 'string')
    ?.source_metadata?.['temporal_series_label']
  if (typeof configuredLabel === 'string' && configuredLabel.trim()) {
    return configuredLabel
  }
  const first = items[0]
  const source = first ? getDatasetDisplayName(first) : 'Tijdreeks'
  const range = temporalRangeLabel(items)
  return range ? `${source} (${range})` : source
}

export function listThemeTemporalSeries(
  datasets: DatasetCreateResponse[],
  theme: DataTheme,
  selectedAreaId: string | null,
): TemporalSeriesGroup[] {
  const groups = new Map<string, DatasetCreateResponse[]>()
  for (const dataset of datasets) {
    if (
      isInternalOrStaleAoiVector(dataset) || !datasetMatchesTheme(dataset, theme) || !dataset.temporal_series_key || !dataset.observed_at
      || dataset.source_metadata?.['observed_at_basis'] === 'acquisition_timestamp'
    ) {
      continue
    }
    if (temporalDatasetAreaMatch(dataset, selectedAreaId) === 'other') {
      continue
    }
    const items = groups.get(dataset.temporal_series_key) ?? []
    items.push(dataset)
    groups.set(dataset.temporal_series_key, items)
  }
  const series = Array.from(groups.entries())
    .map(([key, items]) => {
      const ordered = deduplicateTemporalSnapshots(items)
      return { key, label: temporalSeriesLabel(ordered), items: ordered }
    })
    .filter((group) => group.items.length >= 2)

  const sourcesWithExactAreaSeries = new Set(
    series
      .filter((group) => group.items.some((item) => temporalDatasetAreaMatch(item, selectedAreaId) === 'exact'))
      .map((group) => group.items[0]?.source_name)
      .filter(Boolean),
  )

  return series
    .filter((group) => {
      const sourceName = group.items[0]?.source_name
      if (!sourceName || !sourcesWithExactAreaSeries.has(sourceName)) return true
      return group.items.some((item) => temporalDatasetAreaMatch(item, selectedAreaId) === 'exact')
    })
    .sort((left, right) => {
      if (right.items.length !== left.items.length) {
        return right.items.length - left.items.length
      }
      const latest = (group: TemporalSeriesGroup) => Math.max(...group.items.map((item) => new Date(item.observed_at ?? 0).getTime()))
      return latest(right) - latest(left)
    })
}

export function formatObservationDate(value: string | null | undefined): string {
  if (!value) {
    return 'Geen peildatum'
  }
  return new Intl.DateTimeFormat('nl-BE', { year: 'numeric', month: 'short', day: 'numeric' }).format(new Date(value))
}

export function temporalRangeLabel(items: DatasetCreateResponse[]): string | null {
  const firstValue = items[0]?.observed_at
  const lastValue = items[items.length - 1]?.observed_at
  if (!firstValue || !lastValue) {
    return null
  }
  const first = new Date(firstValue)
  const last = new Date(lastValue)
  if (first.getTime() === last.getTime()) {
    return formatObservationDate(firstValue)
  }
  if (first.getUTCFullYear() !== last.getUTCFullYear()) {
    return `${first.getUTCFullYear()}-${last.getUTCFullYear()}`
  }
  if (first.getUTCMonth() === last.getUTCMonth()) {
    const monthAndYear = new Intl.DateTimeFormat('nl-BE', { year: 'numeric', month: 'short' }).format(last)
    return `${first.getUTCDate()}-${last.getUTCDate()} ${monthAndYear}`
  }
  return `${formatObservationDate(firstValue)} - ${formatObservationDate(lastValue)}`
}

export function formatDatasetObservation(dataset: DatasetCreateResponse): string {
  if (dataset.source_metadata?.['observed_at_basis'] === 'acquisition_timestamp') {
    return dataset.observed_at ? 'Opgehaald ' + formatObservationDate(dataset.observed_at) : 'Geen acquisitiedatum'
  }
  if (dataset.source_name === 'vmm_flood_hazard') {
    return `scenario ${String(dataset.source_metadata?.['climate_context'] ?? '')} · ${String(dataset.source_metadata?.['probability_class'] ?? '')}`
  }
  if (dataset.source_name === 'vmm_vha_bathymetry_profiles') {
    const firstMeasurement = String(dataset.source_metadata?.['measurement_date_min'] ?? '').slice(0, 4)
    const lastMeasurement = String(dataset.source_metadata?.['measurement_date_max'] ?? '').slice(0, 4)
    return firstMeasurement && lastMeasurement
      ? `historische profielen ${firstMeasurement}-${lastMeasurement}`
      : 'historische profielmetingen'
  }
  if (dataset.source_name === 'spw_bathymetry') {
    return `samengestelde waterbodemmeting ${String(dataset.source_metadata?.['survey_period'] ?? '2019-2022')} · mDNG`
  }
  if (dataset.source_name === 'department_omgeving_thematic_raster') {
    const observationYear = Number(dataset.source_metadata?.['observation_year'])
    if (Number.isFinite(observationYear)) {
      return `referentiejaar ${observationYear}`
    }
  }
  if (dataset.source_name === 'spw_walous_land_cover') {
    const observationYear = Number(dataset.source_metadata?.['observation_year'])
    return Number.isFinite(observationYear) ? `WALOUS referentiejaar ${observationYear}` : 'WALOUS landbedekking'
  }
  if (dataset.source_name === 'digitaal_vlaanderen_land_cover') {
    const observationYear = Number(dataset.source_metadata?.['observation_year'])
    return Number.isFinite(observationYear) ? `opname ${observationYear}` : 'Bodembedekkingskaart'
  }
  const period = dataset.source_metadata?.['acquisition_period']
  if (typeof period === 'string' && period.trim()) {
    return `opnameperiode ${period}`
  }
  return formatObservationDate(dataset.observed_at)
}

export function floodScenarioLabel(dataset: DatasetCreateResponse): string {
  const configured = dataset.source_metadata?.['product_display_name']
  return typeof configured === 'string' && configured.trim() ? configured : getDatasetDisplayName(dataset)
}

/**
 * Share of the selection that a measured area covers. Cell-based estimates
 * count whole edge cells, so they can slightly exceed the selection itself;
 * a share of the selection is never more than all of it.
 */
export function selectionShareLabel(areaHa: number, selectionSquareMetres: number): string {
  const share = Math.min(100, Math.max(0, (areaHa * 10_000) / selectionSquareMetres * 100))
  return `${share.toLocaleString('nl-BE', { maximumFractionDigits: 1 })}% dekking`
}
