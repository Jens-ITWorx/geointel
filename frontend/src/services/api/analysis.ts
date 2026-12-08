import { apiPost } from './client'
import type { ChangeDetectionRequest, ChangeDetectionSummary, JobRead } from '../../types'

export const analysisApi = {
  runChangeDetection: (payload: ChangeDetectionRequest): Promise<JobRead & { result_json?: ChangeDetectionSummary | null }> =>
    apiPost<JobRead & { result_json?: ChangeDetectionSummary | null }>('/api/v1/analysis/change-detection', payload),
}
