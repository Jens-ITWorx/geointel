import { describe, expect, it } from 'vitest'
import { bboxesEqual, getAreaBBox } from './mapWorkspaceUtils'

const outline: GeoJSON.Polygon = {
  type: 'Polygon',
  coordinates: [[[4.1, 50.1], [4.9, 50.1], [4.9, 50.9], [4.1, 50.9], [4.1, 50.1]]],
}

describe('getAreaBBox', () => {
  it('uses the exact bounds the server reports, not those of a simplified outline', () => {
    const exact: [number, number, number, number] = [4.09999991234567, 50.0999998, 4.9000001234, 50.9000002]
    const bbox = getAreaBBox({ bbox: exact, geometry: outline })
    expect(bbox).toEqual({ min_x: exact[0], min_y: exact[1], max_x: exact[2], max_y: exact[3], crs: 'EPSG:4326' })
    expect(bboxesEqual(bbox, getAreaBBox({ geometry: outline }))).toBe(false)
  })

  it('falls back to the geometry when no bounds are reported', () => {
    expect(getAreaBBox({ bbox: null, geometry: outline })).toEqual({
      min_x: 4.1, min_y: 50.1, max_x: 4.9, max_y: 50.9, crs: 'EPSG:4326',
    })
    expect(getAreaBBox({ geometry: null })).toBeNull()
    expect(getAreaBBox(null)).toBeNull()
  })

  it('ignores malformed bounds', () => {
    expect(getAreaBBox({ bbox: [4.1, 50.1, Number.NaN, 50.9], geometry: outline })?.max_x).toBe(4.9)
  })
})
