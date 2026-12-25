import { afterEach, expect, it, vi } from 'vitest'
import { assistantApi } from './assistant'

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

it('recovers the scoped reply without replaying the question', async () => {
  vi.useFakeTimers()
  const send = vi.fn()
    .mockRejectedValueOnce(new TypeError())
    .mockResolvedValueOnce({ ok: false, status: 409, json: async () => ({ error: 'REPLY_PENDING' }) })
    .mockResolvedValueOnce({ ok: true, json: async () => ({ data: { answer: 'Mol' } }) })
  vi.stubGlobal('fetch', send)
  const pending = assistantApi.query('area', { question: 'Mijn vraag' })
  await vi.advanceTimersByTimeAsync(6100)
  expect((await pending).answer).toBe('Mol')
  const [submitted, lookup, secondLookup] = send.mock.calls.map(args => JSON.parse(args[1].body))
  expect(submitted.reply_handle).toMatch(/^[a-f0-9]{48}$/)
  expect(lookup).toEqual({ question: 'resume', reply_handle: submitted.reply_handle, resume: true })
  expect(secondLookup).toEqual(lookup)
})
