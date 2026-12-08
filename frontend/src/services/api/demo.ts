import { apiPost } from './client'
import type { DemoWorkflowResponse } from '../../types'

export const demoApi = {
  seedWorkflow: (): Promise<DemoWorkflowResponse> => apiPost<DemoWorkflowResponse>('/api/v1/demo/workflow'),
}
