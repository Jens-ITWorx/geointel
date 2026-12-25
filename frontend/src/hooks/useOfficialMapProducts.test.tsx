import { act, cleanup, renderHook, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { externalApi } from '../services/api'
import { useOfficialMapProducts } from './useOfficialMapProducts'

vi.mock('../services/api', () => {
  const empty = async () => ({ items: [] })
  return {
    externalApi: { resolveCoverage: vi.fn() },
    datasetsApi: {
      listThematicRasterProducts: empty, listWalousProducts: empty, listDhmvProducts: empty,
      listSpwTerrainProducts: empty, listBrusselsTerrainProducts: empty, listFloodHazardProducts: empty,
      listGrbProducts: async () => { throw new Error('offline') },
      listOfficialVectorProducts: empty,
      listBathymetrySources: async () => ({ items: [{ key: 'emodnet_mean_lat_2024' }] }),
      listFlandersLandCoverProducts: empty,
    },
  }
})

afterEach(cleanup)

it('keeps North Sea products and catalog warnings when GRB fails, ignoring stale coverage failures', async () => {
  const { result } = renderHook(() => useOfficialMapProducts('belgium'))
  await waitFor(() => expect(result.current.loading).toBe(false))
  expect(result.current.products.bathymetry[0]?.key).toBe('emodnet_mean_lat_2024')
  expect(result.current.error).toContain('GRB')
  const bbox = { minx: 2.71, miny: 51.45, maxx: 2.72, maxy: 51.46 }
  let fail!: (reason: Error) => void
  vi.mocked(externalApi.resolveCoverage)
    .mockReturnValueOnce(new Promise((_, reject) => { fail = reject }))
    .mockResolvedValueOnce({ intersected_zones: ['belgian_north_sea'] } as Awaited<ReturnType<typeof externalApi.resolveCoverage>>)
  await act(async () => {
    const old = result.current.resolveCoverage({ ...bbox, minx: 2.7 })
    await result.current.resolveCoverage(bbox)
    fail(new Error('oud gebied'))
    expect(await old).toBeNull()
    vi.mocked(externalApi.resolveCoverage).mockRejectedValueOnce(new Error('gewist gebied'))
    const cleared = result.current.resolveCoverage(bbox)
    result.current.cancelCoverage()
    expect(await cleared).toBeNull()
  })
  expect(result.current.error).toContain('GRB')
})
