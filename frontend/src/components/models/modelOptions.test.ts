import { describe, expect, it } from 'vitest'
import type { DetectionModelCapability } from '../../types'
import {
  analysisModelAvailabilityMessage,
  analysisModelDisplayName,
  toAnalysisModelOption,
} from './modelOptions'

function model(overrides: Partial<DetectionModelCapability> = {}): DetectionModelCapability {
  return {
    model_id: 'segmentation-placeholder',
    display_name: 'Segmentation placeholder',
    framework: 'none',
    task_type: 'segmentation',
    supported_classes: [],
    configured: false,
    status: 'not_configured',
    limitation_message: 'Segmentation inference is not configured for this placeholder.',
    validated_regions: [],
    nationally_validated: false,
    operator_review_required: true,
    ...overrides,
  }
}

describe('analysis model availability copy', () => {
  it('does not expose raw English backend placeholder copy in the Dutch UI', () => {
    const capability = model()

    expect(analysisModelAvailabilityMessage(capability)).toContain('nog geen productiegeschikt segmentatiemodel')
    expect(analysisModelDisplayName(capability)).toBe('Segmentatiemodel nog niet geconfigureerd')
    expect(toAnalysisModelOption(capability).description).not.toContain('Segmentation inference')
  })

  it('explains an unavailable NVIDIA runtime explicitly', () => {
    const capability = model({
      model_id: 'yolo-configured',
      task_type: 'object_detection',
      status: 'accelerator_unavailable',
    })

    expect(analysisModelAvailabilityMessage(capability)).toContain('NVIDIA CUDA')
  })
})
