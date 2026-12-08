/**
 * Kaartsymbologie.
 *
 * De kleuren van de kaartlagen stonden als losse hexwaarden door GeoMap.tsx
 * heen. Het waren framework-standaardkleuren die bij geen enkel token uit het
 * designsysteem hoorden, en op de donkere operationele ondergrond vielen de
 * donkere varianten volledig weg.
 *
 * Deze waarden horen bij de donkere werkstand en zijn afgestemd op de tokens
 * in geointel-system.css, sectie "Operationeel donker". Ze staan hier als
 * letterlijke waarden omdat MapLibre paint-eigenschappen geen CSS-variabelen
 * kunnen lezen; wijzigt een token, dan wijzigt zijn tegenhanger hier mee.
 */

export const mapSymbology = {
  /** Officiële grenzen. Komt overeen met --gi-brand-500. */
  boundary: '#45cfb4',
  boundaryStrong: '#38c0a5',

  /** Verandering tussen twee meetmomenten. */
  added: '#4cc48d',
  removed: '#ec7d76',
  modified: '#dda45e',
  unchanged: '#6fb0dd',

  /** Eigen ingeladen data. Oranje blijft de tegenkleur van het teal-merk. */
  dataFill: '#fb923c',
  dataLine: '#f97316',

  /** Actieve selectie. Geel leest op elke ondergrond. */
  selectionFill: '#fde047',
  selectionLine: '#fbbf24',

  /** Water en bathymetrie. */
  waterFill: '#38bdf8',
  waterLine: '#7dd3fc',

  /** Modelresultaten uit beeldanalyse. */
  detectionFill: '#a78bfa',
  detectionLine: '#c4b5fd',

  /** Randen van puntsymbolen, tegen elke vulkleur. */
  pointStroke: '#ffffff',

  /** Terugvalkleur wanneer een feature geen bekende klasse heeft. */
  fallback: '#94a3b8',
} as const

export type KaartWerkstand = 'dark' | 'light'

/**
 * De verf van de ondergrond.
 *
 * De tegels zijn consumentenkaarten: rode snelwegen, groene bossen,
 * POI-drukte. In beide werkstanden worden ze ontkleurd zodat alleen de eigen
 * data nog kleur draagt; het verschil zit in hoe ver ze gedempt worden.
 *
 * De featurekleuren hierboven blijven in beide werkstanden gelijk. Het zijn
 * middentonen die op een lichte én een donkere ondergrond leesbaar zijn, en
 * één set houdt de betekenis van een kleur constant wanneer een gebruiker
 * tussen de twee wisselt.
 */
export function basemapPaint(werkstand: KaartWerkstand): Record<string, number> {
  if (werkstand === 'light') {
    return {
      'raster-saturation': -0.62,
      'raster-brightness-min': 0.32,
      'raster-brightness-max': 1,
      'raster-contrast': -0.14,
      'raster-hue-rotate': 140,
      'raster-opacity': 0.92,
    }
  }
  return {
    'raster-saturation': -0.78,
    'raster-brightness-min': 0.03,
    'raster-brightness-max': 0.44,
    'raster-contrast': -0.08,
    'raster-hue-rotate': 140,
    'raster-opacity': 0.9,
  }
}

export function basemapGround(werkstand: KaartWerkstand): string {
  return werkstand === 'light' ? '#eef2f0' : '#0a100e'
}

export function huidigeWerkstand(): KaartWerkstand {
  if (typeof document === 'undefined') return 'dark'
  return document.body.dataset.theme === 'light' ? 'light' : 'dark'
}
