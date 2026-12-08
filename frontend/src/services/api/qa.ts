import { apiGet, apiPost } from './client'
import type {
  DetectionReviewList,
  DetectionReviewRead,
  DetectionReviewUpsert,
  JobRead,
  QaComparisonRequest,
  QualityCheckListResponse,
  QualityEvidenceGeoJsonResponse,
} from '../../types'

export const qaApi = {
  runQa: (projectId: string, payload: QaComparisonRequest): Promise<JobRead> =>
    apiPost<JobRead>(`/api/v1/qa/detections-vs-reference?project_id=${encodeURIComponent(projectId)}`, payload),
  listQualityChecks: (projectId: string): Promise<QualityCheckListResponse> =>
    apiGet<QualityCheckListResponse>(`/api/v1/projects/${projectId}/quality-checks`),
  getQualityEvidenceGeoJson: (projectId: string, qualityCheckId: string): Promise<QualityEvidenceGeoJsonResponse> =>
    apiGet<QualityEvidenceGeoJsonResponse>(`/api/v1/projects/${projectId}/quality-checks/${qualityCheckId}/evidence/geojson`),
  listDetectionReviews: (
    projectId: string,
    qualityCheckId: string,
    options: { evidenceRole?: string; reviewed?: boolean; limit?: number; offset?: number } = {},
  ): Promise<DetectionReviewList> => {
    const query = new URLSearchParams({
      limit: String(options.limit ?? 50),
      offset: String(options.offset ?? 0),
    })
    if (options.evidenceRole) query.set('evidence_role', options.evidenceRole)
    if (typeof options.reviewed === 'boolean') query.set('reviewed', String(options.reviewed))
    return apiGet<DetectionReviewList>(`/api/v1/projects/${projectId}/quality-checks/${qualityCheckId}/reviews?${query}`)
  },
  upsertDetectionReview: (
    projectId: string,
    qualityCheckId: string,
    payload: DetectionReviewUpsert,
  ): Promise<DetectionReviewRead> =>
    apiPost<DetectionReviewRead>(`/api/v1/projects/${projectId}/quality-checks/${qualityCheckId}/reviews`, payload),
}
