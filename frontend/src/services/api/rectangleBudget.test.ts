import { afterEach, expect, it, vi } from 'vitest'
import { apiPost } from './client'
import { cancelRectangleWaits } from './rectangleBudget'

const path = '/api/v1/projects/demo/datasets/grb/acquire'
function limited(code = 'GUEST_COMPUTE_RATE_LIMITED') {
  return Response.json({ error: code }, { status: 429, headers: { 'Retry-After': '5' } })
}
afterEach(() => {
  cancelRectangleWaits()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

it('respects the server wait, then repeats the same bounded request', async () => {
  vi.useFakeTimers()
  const send = vi.fn().mockResolvedValueOnce(limited()).mockResolvedValueOnce(Response.json({ data: 17 }))
  vi.stubGlobal('fetch', send)
  const result = apiPost(path, { area: 'first' })
  await vi.advanceTimersByTimeAsync(4999)
  expect(send).toHaveBeenCalledTimes(1)
  await vi.advanceTimersByTimeAsync(400)
  expect(await result).toBe(17)
  expect(send.mock.calls[0]).toEqual(send.mock.calls[1])
})

it('cancels the queued attempt when the rectangle changes', async () => {
  vi.useFakeTimers()
  const send = vi.fn().mockResolvedValueOnce(limited('GUEST_COMPUTE_BUSY'))
  vi.stubGlobal('fetch', send)
  const result = apiPost(path)
  await vi.advanceTimersByTimeAsync(1)
  cancelRectangleWaits()
  await expect(result).rejects.toMatchObject({ name: 'AbortError' })
  expect(send).toHaveBeenCalledTimes(1)
})

it('never replays other operations or ambiguous failures', async () => {
  const send = vi.fn().mockResolvedValueOnce(limited()).mockResolvedValueOnce(limited('OTHER'))
  vi.stubGlobal('fetch', send)
  await expect(apiPost('/api/v1/auth/guest')).rejects.toMatchObject({ code: 'GUEST_COMPUTE_RATE_LIMITED' })
  await expect(apiPost(path)).rejects.toMatchObject({ code: 'OTHER' })
  expect(send).toHaveBeenCalledTimes(2)
})
