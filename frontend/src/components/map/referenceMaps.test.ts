import { expect, it, vi } from 'vitest'
import type { Map as GLMap } from 'maplibre-gl'
import { installReferenceMap } from './referenceMaps'

it.each([
  ['photo', ['ngi-ortho']],
  ['hybrid', ['ngi-ortho', 'ofm-labels']],
  ['satellite', ['nasa-blue-marble']],
  ['topo', ['terrain-europe']],
] as const)('isoleert referentielagen en foutafhandeling voor %s', (mode, sources) => {
  const map = {
    getStyle: () => ({ layers: [{ id: 'osm-standard' }, { id: 'area-fill' }] }),
    on: vi.fn(), off: vi.fn(), addSource: vi.fn(), addLayer: vi.fn(),
    getLayer: () => true, getSource: () => true, removeLayer: vi.fn(), removeSource: vi.fn(),
  }
  const fallback = vi.fn()
  const cleanup = installReferenceMap(map as unknown as GLMap, mode, fallback)
  expect(map.addSource.mock.calls.map(([id]) => id)).toEqual(sources)
  for (const [, before] of map.addLayer.mock.calls) expect(before).toBe('area-fill')
  const onError = map.on.mock.calls[0][1]
  onError({ sourceId: 'dataset', error: {} })
  expect(fallback).not.toHaveBeenCalled()
  onError({ sourceId: sources[0], error: {} })
  expect(fallback).toHaveBeenCalledOnce()
  cleanup()
  expect(map.off).toHaveBeenCalledWith('error', onError)
  expect(map.removeSource.mock.calls.map(([id]) => id)).toEqual(sources)
  expect(map.removeLayer).toHaveBeenCalledTimes(map.addLayer.mock.calls.length)
})
