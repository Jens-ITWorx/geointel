import { apiGet, apiPost, apiPut } from './client'
import type { AoiOperation, AoiOperationListResponse, AoiOperationPartition } from '../../types'

export const aoiOperationsApi = {
  list: (projectId: string): Promise<AoiOperationListResponse> =>
    apiGet(`/api/v1/projects/${projectId}/aoi-operations`),
  get: (projectId: string, operationId: string): Promise<AoiOperation> =>
    apiGet(`/api/v1/projects/${projectId}/aoi-operations/${operationId}`),
  create: (projectId: string, payload: Record<string, unknown>): Promise<AoiOperation> =>
    apiPost(`/api/v1/projects/${projectId}/aoi-operations`, payload),
  executeNext: (projectId: string, operationId: string): Promise<AoiOperation> =>
    apiPost(`/api/v1/projects/${projectId}/aoi-operations/${operationId}/execute-next`, {}),
  checkpoint: (projectId: string, operationId: string, partitionId: string, checkpoint: Record<string, unknown>): Promise<AoiOperationPartition> =>
    apiPut(`/api/v1/projects/${projectId}/aoi-operations/${operationId}/partitions/${partitionId}/checkpoint`, { checkpoint_json: checkpoint }),
}
