import type { DetectionModelCapability } from '../../types'
import type { ModelSelectionOption } from './ModelSelector'

export function analysisModelDisplayName(model: DetectionModelCapability): string {
  const knownNames: Record<string, string> = {
    'yolo-configured': 'Lokaal gebouwmodel',
    'manual-fixture-detector': 'Testdetectie (geen productie)',
    'yolo-placeholder': 'Gebouwmodel nog niet geconfigureerd',
    'segmentation-placeholder': 'Segmentatiemodel nog niet geconfigureerd',
    'fixture-segmenter': 'Testsegmentatie (geen productie)',
    'yolo-seg-configured': 'Lokaal YOLO-segmentatiemodel',
    'sam-configured': 'Lokaal SAM-segmentatiemodel',
    'yolo-seg-placeholder': 'YOLO-segmentatie nog niet geconfigureerd',
    'sam-placeholder': 'SAM-segmentatie nog niet geconfigureerd',
  }
  return knownNames[model.model_id] ?? model.display_name
}

function supportedClassLabel(value: string): string {
  const labels: Record<string, string> = {
    building: 'gebouwen',
    vegetation: 'vegetatie',
    water: 'water',
    landuse: 'landgebruik',
    segment: 'algemene vlakken',
  }
  return labels[value.toLowerCase()] ?? value
}

export function analysisModelAvailabilityMessage(model: DetectionModelCapability): string {
  const task = model.task_type === 'segmentation' ? 'segmentatiemodel' : 'detectiemodel'
  if (model.model_id === 'manual-fixture-detector' || model.model_id === 'fixture-segmenter') {
    return 'Alleen beschikbaar voor expliciete geautomatiseerde tests; dit is geen productie-inferentie.'
  }
  if (model.configured) {
    return `Dit lokale ${task} is op de server geconfigureerd. Resultaten blijven operatorcontrole vereisen.`
  }
  if (model.status === 'accelerator_unavailable') {
    return 'De vereiste NVIDIA CUDA-runtime is momenteel niet beschikbaar op de server.'
  }
  if (model.status === 'dependency_unavailable') {
    return 'De vereiste PyTorch- of modelsoftware is nog niet beschikbaar op de server.'
  }
  if (model.status === 'contract_incomplete') {
    return 'Het modelbestand is aanwezig, maar de versieerbare provenancecontrole is nog niet volledig.'
  }
  if (model.model_id.includes('placeholder')) {
    return `Er is nog geen productiegeschikt ${task} aan deze registratie gekoppeld.`
  }
  return `Dit ${task} is nog niet volledig geconfigureerd op de server.`
}

export function toAnalysisModelOption(model: DetectionModelCapability): ModelSelectionOption {
  const task = model.task_type === 'segmentation' ? 'segmentatie' : 'objectdetectie'
  const configured = model.configured && model.status !== 'not_configured'
  const supportedClasses = model.supported_classes.map(supportedClassLabel)
  return {
    id: model.model_id,
    name: analysisModelDisplayName(model),
    description: configured
      ? `Beschikbaar voor lokale ${task}${supportedClasses.length ? ` van ${supportedClasses.join(', ')}` : ''}.`
      : analysisModelAvailabilityMessage(model),
    recommendation: model.validation_scope ? `Gevalideerd voor ${model.validation_scope}.` : undefined,
    status: configured ? 'available' : 'unavailable',
    statusLabel: configured ? 'Beschikbaar' : 'Niet geconfigureerd',
    tone: model.nationally_validated ? 'recommended' : model.operator_review_required ? 'specialized' : 'analytical',
    provider: model.framework,
    environment: 'Servermodel',
    capability: model.training_scope ?? task,
    technicalName: model.model_id,
    details: [
      model.version ? `Versie: ${model.version}` : '',
      model.validated_regions.length ? `Gevalideerde regio’s: ${model.validated_regions.join(', ')}` : '',
      model.operator_review_required ? 'Operatorcontrole vereist' : '',
    ].filter(Boolean),
  }
}
