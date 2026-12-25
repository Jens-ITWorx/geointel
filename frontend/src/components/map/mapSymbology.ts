/**
 * Kaartsymbologie.
 *
 * De kleuren van de kaartlagen stonden als losse hexwaarden door GeoMap.tsx
 * heen. Het waren framework-standaardkleuren die bij geen enkel token uit het
 * designsysteem hoorden, en op de donkere operationele ondergrond vielen de
 * donkere varianten volledig weg.
 *
 * Deze waarden zijn middentonen die op de lichte en de donkere kaart leesbaar
 * blijven en horen bij de tokens in geointel-system.css. Ze staan hier als
 * letterlijke waarden omdat MapLibre paint-eigenschappen geen CSS-variabelen
 * kunnen lezen; wijzigt een token, dan wijzigt zijn tegenhanger hier mee.
 */

export const mapSymbology = {
  /** Officiële grenzen. Leisteen, zodat het petrol accent voor de selectie blijft. */
  boundary: '#5b6b84',
  boundaryStrong: '#334155',

  /** Verandering tussen twee meetmomenten. */
  added: '#2f9464',
  removed: '#d64533',
  modified: '#d08a1d',
  unchanged: '#4a93c4',

  /** Eigen ingeladen data. Oker onderscheidt de gegevens van het selectiekader. */
  dataFill: '#c27c0e',
  dataLine: '#7d4c00',

  /** Actieve selectie, in het petrol accent van de werkbank (--gi-mark). */
  selectionFill: '#1f8a98',
  selectionLine: '#0e6b7a',

  /** Water en bathymetrie. */
  waterFill: '#38bdf8',
  waterLine: '#7dd3fc',

  /** Modelresultaten uit beeldanalyse. */
  detectionFill: '#c27c0e',
  detectionLine: '#7d4c00',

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
      'raster-saturation': -0.42,
      'raster-brightness-min': 0.045,
      'raster-brightness-max': 1,
      'raster-contrast': 0.04,
      'raster-hue-rotate': 0,
      'raster-opacity': 0.92,
    }
  }
  return {
    // Keer alleen de ondergrond om voor lichte plaatsnamen op donker terrein.
    'raster-saturation': -0.84,
    'raster-brightness-min': 1,
    'raster-brightness-max': 0.055,
    'raster-contrast': -0.07,
    'raster-hue-rotate': 0,
    'raster-opacity': 0.96,
  }
}

export function basemapGround(werkstand: KaartWerkstand): string {
  return werkstand === 'light' ? '#f2f7fa' : '#232a52'
}

export function huidigeWerkstand(): KaartWerkstand {
  if (typeof document === 'undefined') return 'light'
  return document.body.dataset.theme === 'dark' ? 'dark' : 'light'
}
