import { describe, expect, it, vi } from 'vitest'
import type { OrthophotoProductRead } from '../../types'
import { datasetsApi } from '../../services/api/datasets'
import { analyzeRegionalOrthophotos } from './regionalOrthophotos'

const bbox = { min_x: 4.35, min_y: 50.84, max_x: 4.355, max_y: 50.845 }
const products = [
  { key: 'most_recent', coverage_zone: 'flanders' },
  { key: 'brussels_latest', coverage_zone: 'brussels' },
  { key: 'wallonia_latest', coverage_zone: 'wallonia' },
  { key: 'historic', coverage_zone: 'brussels' },
] as OrthophotoProductRead[]
const scope = (zones: string[], outside = false) => ({ intersected_zones: zones, outside_supported_scope: outside })

describe('regional orthophotos', () => {
  it('selects the current product for the resolved zone and retains the source on failure', async () => {
    const acquire = vi.spyOn(datasetsApi, 'acquireOrthophoto').mockRejectedValue(new Error('Bron tijdelijk offline'))
    const rows = await analyzeRegionalOrthophotos('p', bbox, undefined, scope(['belgium', 'brussels']), products, true)
    expect(acquire).toHaveBeenCalledOnce()
    expect(acquire).toHaveBeenCalledWith('p', { area_id: undefined, bbox, product_key: 'brussels_latest' })
    expect(rows).toEqual([{ product: products[1], note: expect.stringContaining('Bron tijdelijk offline') }])
  })

  it('requests one clipped image from each current source and keeps partial failures visible', async () => {
    const acquire = vi.spyOn(datasetsApi, 'acquireOrthophoto')
      .mockResolvedValueOnce({ status: 'success', output_dataset_id: 'flanders-image' } as Awaited<ReturnType<typeof datasetsApi.acquireOrthophoto>>)
      .mockRejectedValueOnce(new Error('Waalse bron offline'))
    const rows = await analyzeRegionalOrthophotos('p', bbox, 'area', scope(['flanders', 'wallonia']), products, true)
    expect(acquire.mock.calls).toEqual(['most_recent', 'wallonia_latest'].map((key) =>
      ['p', { area_id: 'area', bbox, product_key: key, clip_to_coverage_zone: true }]))
    expect(rows[0]).toEqual({ product: products[0], imageUrl: datasetsApi.orthophotoImageUrl('p', 'flanders-image') })
    expect(rows[1]).toEqual({ product: products[2], note: expect.stringContaining('Waalse bron offline') })
  })

  it('retains catalogue sources without acquiring imagery for read-only sessions or broad rectangles', async () => {
    const acquire = vi.spyOn(datasetsApi, 'acquireOrthophoto')
    const guest = await analyzeRegionalOrthophotos('p', bbox, undefined, scope(['brussels']), products, false)
    expect(guest[0]?.note).toContain('broncatalogus')
    const broad = await analyzeRegionalOrthophotos('p', { ...bbox, max_x: 5, max_y: 51 }, undefined, scope(['flanders', 'wallonia']), products, true)
    expect(broad.map((row) => row.product.key)).toEqual(['most_recent', 'wallonia_latest'])
    expect(broad.every((row) => row.note?.includes('detailselectie'))).toBe(true)
    expect(acquire).not.toHaveBeenCalled()
  })

  it('clips the single Flemish image to land when the selection also covers the sea', async () => {
    const acquire = vi.spyOn(datasetsApi, 'acquireOrthophoto').mockRejectedValue(new Error('Bron offline'))
    const rows = await analyzeRegionalOrthophotos('p', bbox, undefined, scope(['belgium', 'flanders', 'territorial_sea']), products, true)
    expect(rows.map(({ product }) => product.key)).toEqual(['most_recent'])
    expect(acquire.mock.calls).toEqual([['p', { area_id: undefined, bbox, product_key: 'most_recent', clip_to_coverage_zone: true }]])
  })

  it('clips a border-crossing image and skips all products when the rectangle is entirely abroad', async () => {
    const acquire = vi.spyOn(datasetsApi, 'acquireOrthophoto').mockRejectedValue(new Error('Bron offline'))
    const border = await analyzeRegionalOrthophotos('p', bbox, undefined, scope(['wallonia'], true), products, true)
    expect(border.map(({ product }) => product.key)).toEqual(['wallonia_latest'])
    expect(acquire.mock.calls).toEqual([['p', { area_id: undefined, bbox, product_key: 'wallonia_latest', clip_to_coverage_zone: true }]])
    acquire.mockClear()
    const abroad = await analyzeRegionalOrthophotos('p', bbox, undefined, scope([], true), products, true)
    expect(abroad).toEqual([])
    expect(acquire).not.toHaveBeenCalled()
  })
})
