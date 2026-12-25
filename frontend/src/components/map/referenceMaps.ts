import type { LayerSpecification, Map as GLMap, SourceSpecification } from 'maplibre-gl'

// Visual reference only. These layers never supply measurements or AI input.
export const backgroundNames: Record<string, string> = {
  auto: 'Volg weergave', light: 'Licht', dark: 'Donker', plain: 'Grijstinten',
  photo: 'Luchtfoto België', hybrid: 'Hybride', topo: 'Topografisch', satellite: 'Satellietoverzicht',
}

export const backgroundNotes: Record<string, string> = {
  photo: 'NGI en de drie gewesten · Belgische orthofotomozaïek. Opnamejaar verschilt per gebied. Buiten de dekking blijft de stratenkaart zichtbaar.',
  hybrid: 'NGI en de drie gewesten · Belgische orthofoto met plaats- en straatnamen via OpenFreeMap. Buiten de dekking blijft de stratenkaart zichtbaar.',
  topo: 'OpenStreetMap met reliëfschaduw van Mapzen. Europese hoogtedata uit EU-DEM, gefinancierd door de EU via Copernicus.',
  satellite: 'NASA GIBS · Blue Marble NG. Historisch satellietmozaïek op regionale schaal. Schakel naar luchtfoto voor straatdetail.',
}

const belgium: [number, number, number, number] = [2.50, 49.49, 6.41, 51.51]
const region: [number, number, number, number] = [1.8, 49.3, 6.6, 51.95]

export function installReferenceMap(map: GLMap, mode: string, fallback: () => void) {
  const sources: string[] = []
  const layers: string[] = []
  const before = map.getStyle().layers.find(layer => !['basemap-ground', 'osm-standard'].includes(layer.id))?.id
  function source(id: string, spec: SourceSpecification) {
    sources.push(id)
    map.addSource(id, spec)
  }
  function layer(spec: LayerSpecification) {
    layers.push(spec.id)
    map.addLayer(spec, before)
  }
  function handleError(event: { sourceId?: string; error: { message?: string } }) {
    if (sources.includes(event.sourceId ?? '') || (mode === 'hybrid' && event.error.message?.includes('tiles.openfreemap.org/fonts/'))) fallback()
  }
  map.on('error', handleError)
  if (mode === 'photo' || mode === 'hybrid') {
    source('ngi-ortho', {
      type: 'raster', tileSize: 256, minzoom: 7, maxzoom: 19, bounds: belgium,
      tiles: ['https://wmts.ngi.be/inspire/ortho/1.0.0/orthoimage_coverage/default/3857/latest/{z}/{y}/{x}.png'],
      attribution: '<a href="https://ngi.be/aanbod/digitale-geodata/orthofotos/">© NGI · Vlaanderen, Bruxelles, Wallonie</a>',
    })
    layer({ id: 'ngi-ortho', type: 'raster', source: 'ngi-ortho' })
    if (mode === 'hybrid') {
      source('ofm-labels', { type: 'vector', url: 'https://tiles.openfreemap.org/planet', bounds: belgium })
      for (const streets of [false, true]) {
        layer({
          id: streets ? 'ofm-streets' : 'ofm-places', type: 'symbol', source: 'ofm-labels',
          'source-layer': streets ? 'transportation_name' : 'place', minzoom: streets ? 12 : 6,
          layout: {
            'symbol-placement': streets ? 'line' : 'point', 'text-field': ['get', 'name'],
            'text-size': streets ? 13 : 16, 'text-font': ['Noto Sans Regular'],
          },
          paint: { 'text-color': '#fff', 'text-halo-color': '#0f2136', 'text-halo-width': 1.6 },
        })
      }
    }
  } else if (mode === 'topo') {
    source('terrain-europe', {
      type: 'raster-dem', tileSize: 256, encoding: 'terrarium', bounds: region, maxzoom: 14,
      tiles: ['https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png'],
      attribution: '<a href="https://github.com/tilezen/joerd/blob/master/docs/attribution.md">Mapzen · EU-DEM, EU-funded Copernicus · USGS · NOAA</a>',
    })
    layer({ id: 'terrain-light', type: 'hillshade', source: 'terrain-europe',
      paint: { 'hillshade-shadow-color': '#223529', 'hillshade-highlight-color': '#fffbed', 'hillshade-exaggeration': 0.85 } })
  } else if (mode === 'satellite') {
    source('nasa-blue-marble', {
      type: 'raster', tileSize: 256, maxzoom: 8,
      tiles: ['https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/BlueMarble_NextGeneration/default/GoogleMapsCompatible_Level8/{z}/{y}/{x}.jpeg'],
      attribution: '<a href="https://earthdata.nasa.gov/gibs">NASA GIBS · Blue Marble NG</a>',
    })
    layer({ id: 'nasa-blue-marble', type: 'raster', source: 'nasa-blue-marble' })
  }
  return () => {
    map.off('error', handleError)
    for (const id of layers.reverse()) if (map.getLayer(id)) map.removeLayer(id)
    for (const id of sources) if (map.getSource(id)) map.removeSource(id)
  }
}
