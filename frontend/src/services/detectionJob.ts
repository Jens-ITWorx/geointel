import type { DetectionRunRead, DetectionRunRequest, DetectionRunResponse, JobRead } from '../types'
import { jobsApi } from './api/jobs'

const ACTIVE_JOB_STATUSES = new Set(['queued', 'running'])
const TERMINAL_FAILURE_STATUSES = new Set(['failed', 'cancelled', 'partial'])

export const DETECTION_JOB_POLL_INTERVAL_MS = 1_500
export const DETECTION_JOB_TIMEOUT_MS = 30 * 60 * 1_000

export class DetectionJobError extends Error {
  readonly code: string
  readonly jobId: string

  constructor(message: string, code: string, jobId: string) {
    super(message)
    this.name = 'DetectionJobError'
    this.code = code
    this.jobId = jobId
  }
}

interface WaitForDetectionJobOptions {
  projectId: string
  initialJob: JobRead
  signal?: AbortSignal
  intervalMs?: number
  timeoutMs?: number
  maxConsecutiveReadErrors?: number
  readJob?: (projectId: string, jobId: string) => Promise<JobRead>
  onStatus?: (job: JobRead) => void
}

function abortedError(): Error {
  const error = new Error('Het volgen van de detectietaak is gestopt')
  error.name = 'AbortError'
  return error
}

function wait(milliseconds: number, signal?: AbortSignal): Promise<void> {
  if (signal?.aborted) {
    return Promise.reject(abortedError())
  }
  if (milliseconds <= 0) {
    return Promise.resolve()
  }
  return new Promise((resolve, reject) => {
    const timer = window.setTimeout(() => {
      signal?.removeEventListener('abort', onAbort)
      resolve()
    }, milliseconds)
    const onAbort = () => {
      window.clearTimeout(timer)
      signal?.removeEventListener('abort', onAbort)
      reject(abortedError())
    }
    signal?.addEventListener('abort', onAbort, { once: true })
  })
}

function stringValue(record: Record<string, unknown> | null | undefined, key: string): string | null {
  const value = record?.[key]
  return typeof value === 'string' && value.trim() ? value.trim() : null
}

function numberValue(record: Record<string, unknown> | null | undefined, key: string): number | null {
  const value = record?.[key]
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function assertDetectionJobIdentity(projectId: string, job: JobRead): void {
  if (job.project_id !== projectId || job.job_type !== 'detection.run') {
    throw new DetectionJobError(
      'De server koppelde een onverwachte taak aan deze beeldanalyse',
      'DETECTION_JOB_IDENTITY_MISMATCH',
      job.id,
    )
  }
}

/**
 * Follow one queued GPU run until the backend marks it terminal.
 *
 * A transient polling failure is retried, but an unknown or partial terminal
 * state is never interpreted as a completed inference. The backend remains
 * the only authority for the outcome and persisted detection count.
 */
export async function waitForDetectionJob({
  projectId,
  initialJob,
  signal,
  intervalMs = DETECTION_JOB_POLL_INTERVAL_MS,
  timeoutMs = DETECTION_JOB_TIMEOUT_MS,
  maxConsecutiveReadErrors = 3,
  readJob = jobsApi.get,
  onStatus,
}: WaitForDetectionJobOptions): Promise<JobRead> {
  const startedAt = Date.now()
  let job = initialJob
  let consecutiveReadErrors = 0

  while (true) {
    if (signal?.aborted) {
      throw abortedError()
    }
    assertDetectionJobIdentity(projectId, job)
    onStatus?.(job)

    if (job.status === 'success') {
      return job
    }
    if (TERMINAL_FAILURE_STATUSES.has(job.status)) {
      const code = stringValue(job.result_json, 'error_code') ?? `DETECTION_JOB_${job.status.toUpperCase()}`
      const message = job.error_message
        ?? stringValue(job.result_json, 'message')
        ?? 'De GPU-taak is niet volledig uitgevoerd'
      throw new DetectionJobError(message, code, job.id)
    }
    if (!ACTIVE_JOB_STATUSES.has(job.status)) {
      throw new DetectionJobError(
        `De detectietaak heeft een onbekende status: ${job.status}`,
        'DETECTION_JOB_STATUS_INVALID',
        job.id,
      )
    }
    if (Date.now() - startedAt >= timeoutMs) {
      throw new DetectionJobError(
        'De detectietaak loopt nog op de server, maar de wachttijd in dit scherm is verstreken. Herlaad de bewaarde detectieruns om het resultaat later te bekijken.',
        'DETECTION_JOB_POLL_TIMEOUT',
        job.id,
      )
    }

    await wait(intervalMs, signal)
    try {
      job = await readJob(projectId, job.id)
      consecutiveReadErrors = 0
    } catch (error) {
      if (signal?.aborted) {
        throw abortedError()
      }
      consecutiveReadErrors += 1
      if (consecutiveReadErrors >= maxConsecutiveReadErrors) {
        throw error
      }
    }
  }
}

/** Convert persisted server evidence into the existing UI summary contract. */
export function completedDetectionResponse(
  request: DetectionRunRequest,
  job: JobRead,
  run: DetectionRunRead,
): DetectionRunResponse {
  assertDetectionJobIdentity(request.project_id, job)
  if (
    job.status !== 'success'
    || run.status !== 'success'
    || run.project_id !== request.project_id
    || run.dataset_id !== request.dataset_id
    || run.job_id !== job.id
  ) {
    throw new DetectionJobError(
      'De bewaarde detectierun komt niet overeen met de voltooide GPU-taak',
      'DETECTION_RUN_RESULT_MISMATCH',
      job.id,
    )
  }

  const detectionCount = numberValue(job.result_json, 'detection_count')
    ?? numberValue(run.result_json, 'detection_count')
  if (detectionCount === null || !Number.isInteger(detectionCount) || detectionCount < 0) {
    throw new DetectionJobError(
      'De voltooide detectietaak bevat geen geldige, herleidbare objecttelling',
      'DETECTION_RUN_RESULT_INCOMPLETE',
      job.id,
    )
  }

  return {
    analysis_run_id: run.id,
    job_id: job.id,
    project_id: request.project_id,
    dataset_id: request.dataset_id,
    model_id: run.model_name ?? request.model_id,
    status: 'success',
    detection_count: detectionCount,
    error_code: null,
    message: detectionCount === 0
      ? 'Analyse voltooid zonder objecten boven de gekozen zekerheidsdrempel. Dit bewijst niet dat het gebied objectvrij is.'
      : 'GPU-analyse voltooid; de bewaarde objecten zijn geladen.',
  }
}

export function analysisRunIdFromJob(job: JobRead): string | null {
  return stringValue(job.result_json, 'analysis_run_id')
}
