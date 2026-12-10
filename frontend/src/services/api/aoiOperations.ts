import { apiGet, apiPost, apiPut } from './client'
import type { AoiOperation, AoiOperationListResponse, AoiOperationPartition, VectorSelectionBBox } from '../../types'

export interface AoiOperationCreateRequest {
  area_id?: string | null
  bbox?: VectorSelectionBBox | null
  operation_type: string
  provider_key: string
  product_key: string
  coverage_zone?: string | null
  max_partition_side_m?: number | null
  max_attempts?: number
  parameters_json?: Record<string, unknown>
  publish_vector_layer?: boolean
}

export const aoiOperationsApi = {
  list: (projectId: string): Promise<AoiOperationListResponse> =>
    apiGet(`/api/v1/projects/${projectId}/aoi-operations`),
  get: (projectId: string, operationId: string): Promise<AoiOperation> =>
    apiGet(`/api/v1/projects/${projectId}/aoi-operations/${operationId}`),
  create: (projectId: string, payload: AoiOperationCreateRequest): Promise<AoiOperation> =>
    apiPost(`/api/v1/projects/${projectId}/aoi-operations`, payload),
  executeNext: (projectId: string, operationId: string): Promise<AoiOperation> =>
    apiPost(`/api/v1/projects/${projectId}/aoi-operations/${operationId}/execute-next`, {}),
  checkpoint: (projectId: string, operationId: string, partitionId: string, checkpoint: Record<string, unknown>): Promise<AoiOperationPartition> =>
    apiPut(`/api/v1/projects/${projectId}/aoi-operations/${operationId}/partitions/${partitionId}/checkpoint`, { checkpoint_json: checkpoint }),
}
