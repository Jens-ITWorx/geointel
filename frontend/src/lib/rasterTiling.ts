export function rasterTileOffsets(
  dimension: number,
  tileSize: number,
  overlap: number,
): number[] | null {
  if (
    !Number.isInteger(dimension)
    || !Number.isInteger(tileSize)
    || !Number.isInteger(overlap)
    || dimension <= 0
    || tileSize <= 0
    || overlap < 0
    || overlap >= tileSize
  ) return null
  if (dimension <= tileSize) return [0]

  const step = tileSize - overlap
  const finalStart = dimension - tileSize
  const offsets: number[] = []
  for (let start = 0; start <= finalStart; start += step) offsets.push(start)
  if (offsets[offsets.length - 1] !== finalStart) offsets.push(finalStart)
  return offsets
}

export function rasterTileCount(
  metadata: Record<string, unknown>,
  tileSize: number,
  overlap: number,
): number | null {
  const width = metadata.width
  const height = metadata.height
  if (typeof width !== 'number' || typeof height !== 'number') return null
  const xOffsets = rasterTileOffsets(width, tileSize, overlap)
  const yOffsets = rasterTileOffsets(height, tileSize, overlap)
  return xOffsets && yOffsets ? xOffsets.length * yOffsets.length : null
}
