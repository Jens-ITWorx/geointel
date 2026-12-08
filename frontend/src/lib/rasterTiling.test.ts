import { describe, expect, it } from 'vitest'

import { rasterTileCount, rasterTileOffsets } from './rasterTiling'

describe('raster tiling geometry', () => {
  it('does not create overlap-only edge slivers for an exact tile', () => {
    expect(rasterTileOffsets(512, 512, 64)).toEqual([0])
    expect(rasterTileCount({ width: 512, height: 512 }, 512, 64)).toBe(1)
  })

  it('uses two full tiles for a 960 pixel axis', () => {
    expect(rasterTileOffsets(960, 512, 64)).toEqual([0, 448])
    expect(rasterTileCount({ width: 960, height: 512 }, 512, 64)).toBe(2)
  })

  it('adds one unique edge-aligned tile when the step does not reach the edge', () => {
    expect(rasterTileOffsets(513, 512, 64)).toEqual([0, 1])
    expect(rasterTileOffsets(961, 512, 64)).toEqual([0, 448, 449])
  })
})
