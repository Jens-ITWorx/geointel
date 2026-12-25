// A guest may select more sources than fit in one compute window. Only
// middleware refusals happen before the request can create a job.
let generation = new AbortController()
const waits = new Map<symbol, number>()
const listeners = new Set<() => void>()
function notify() { for (const listener of listeners) listener() }
export function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}
export function nextRetry() { return waits.size ? Math.min(...waits.values()) : null }
export function cancelRectangleWaits() {
  generation.abort()
  generation = new AbortController()
}

function waitForBudget(ms: number, signal: AbortSignal) {
  signal.throwIfAborted()
  return new Promise<void>((resolve, reject) => {
    const key = Symbol()
    function done() {
      clearTimeout(timer)
      signal.removeEventListener('abort', done)
      waits.delete(key)
      notify()
      if (signal.aborted) reject(signal.reason)
      else resolve()
    }
    const timer = setTimeout(done, ms)
    signal.addEventListener('abort', done, { once: true })
    waits.set(key, Date.now() + ms)
    notify()
  })
}

export async function rectangleRequest<T>(path: string, send: () => Promise<Response>, parse: (response: Response) => Promise<T>): Promise<T> {
  const signal = generation.signal
  const bounded = /^\/api\/v1\/projects\/[^/]+\/datasets\//.test(path) && /\/(select|acquire)$/.test(path)
  for (let attempt = 0; ; attempt++) {
    const response = await send()
    try {
      return await parse(response)
    } catch (error) {
      if (!bounded || response.status !== 429 || attempt >= 5 ||
        !(error instanceof Error && 'code' in error &&
        (error.code === 'GUEST_COMPUTE_RATE_LIMITED' || error.code === 'GUEST_COMPUTE_BUSY'))) throw error
      const seconds = Number(response.headers.get('retry-after'))
      if (!Number.isFinite(seconds) || seconds < 1 || seconds > 120) throw error
      await waitForBudget(seconds * 1000 + 300, signal)
      signal.throwIfAborted()
    }
  }
}
