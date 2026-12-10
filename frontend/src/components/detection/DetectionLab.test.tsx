import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import type { ComponentProps } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { DatasetCreateResponse, DetectionModelCapability } from '../../types'
import { DetectionLab } from './DetectionLab'

afterEach(cleanup)

type Props = ComponentProps<typeof DetectionLab>

function model(overrides: Partial<DetectionModelCapability> = {}): DetectionModelCapability {
  return {
    model_id: 'yolo-configured',
    display_name: 'Lokaal gebouwmodel',
    framework: 'ultralytics',
    task_type: 'detection',
    supported_classes: ['building'],
    configured: true,
    status: 'configured',
    limitation_message: '',
    validated_regions: [],
    nationally_validated: false,
    operator_review_required: true,
    ...overrides,
  }
}

const raster: DatasetCreateResponse = {
  id: 'ds-ortho',
  name: 'Orthofoto Mol',
  dataset_type: 'raster',
  source: 'upload',
  project_id: 'p1',
  status: 'ready',
} as DatasetCreateResponse

function makeProps(overrides: Partial<Props> = {}): Props {
  return {
    managementLocked: true,
    detectionModels: [model()],
    modelAssets: [],
    loadingDetectionModels: false,
    detectionModelError: null,
    modelAssetError: null,
    selectedDetectionDatasetId: '',
    selectedDetectionModelId: 'yolo-configured',
    selectedModelAssetId: '',
    detectionTileManifestPath: '',
    detectionConfidenceThreshold: 0.25,
    runningDetection: false,
    detectionJob: null,
    detectionRunResult: null,
    detectionRunError: null,
    detectionRuns: [],
    qualityChecks: [],
    calibrationThresholdText: '',
    runningDetectionCalibration: false,
    detectionCalibrationRows: [],
    detectionCalibrationError: null,
    detectionWorkflowStage: 'idle',
    selectedDetectionRunId: '',
    detectionItems: [],
    detectionClassFilter: '',
    detectionMinConfidenceFilter: 0,
    loadingDetectionResults: false,
    detectionReferenceDatasetId: '',
    detectionQaResult: null,
    detectionQaError: null,
    runningDetectionQa: false,
    yoloPreflight: null,
    loadingYoloPreflight: false,
    yoloPreflightError: null,
    selectedProjectId: 'p1',
    rasterDatasets: [raster],
    referenceDatasets: [],
    onLoadModels: vi.fn(),
    onRefreshYoloPreflight: vi.fn(),
    onSelectDataset: vi.fn(),
    onSelectModel: vi.fn(),
    onSelectModelAsset: vi.fn(),
    onSetConfidenceThreshold: vi.fn(),
    onSetTileManifestPath: vi.fn(),
    onRunDetection: vi.fn(),
    onUploadRaster: vi.fn(async () => true),
    onPrepareAndRunDetection: vi.fn(async () => undefined),
    onOpenResultsOnMap: vi.fn(),
    onLoadRuns: vi.fn(),
    onSelectRun: vi.fn(),
    onSetClassFilter: vi.fn(),
    onSetMinConfidenceFilter: vi.fn(),
    onLoadResults: vi.fn(),
    onSelectReferenceDataset: vi.fn(),
    onRunQa: vi.fn(),
    onSetCalibrationThresholdText: vi.fn(),
    onRunCalibration: vi.fn(),
    onOpenCalibrationEvidence: vi.fn(),
    onApplyOperatorProfile: vi.fn(),
    ...overrides,
  }
}

const startButton = () => screen.getByRole('button', { name: 'Gebouwen zoeken en op kaart tonen' })

describe('DetectionLab flow', () => {
  it('asks for imagery first and keeps the run disabled', () => {
    render(<DetectionLab {...makeProps()} />)
    expect(screen.getByText('Kies of voeg een gegeorefereerd luchtbeeld toe')).toBeTruthy()
    expect((startButton() as HTMLButtonElement).disabled).toBe(true)
  })

  it('selecting imagery reports the dataset and resets the tile manifest', () => {
    const props = makeProps()
    render(<DetectionLab {...props} />)
    fireEvent.change(screen.getByLabelText('Luchtbeeld'), { target: { value: 'ds-ortho' } })
    expect(props.onSelectDataset).toHaveBeenCalledWith('ds-ortho')
    expect(props.onSetTileManifestPath).toHaveBeenCalledWith('')
  })

  it('starts the guided run once imagery and a configured model are chosen', () => {
    const props = makeProps({ selectedDetectionDatasetId: 'ds-ortho' })
    render(<DetectionLab {...props} />)
    expect(screen.getByText('Klaar om gebouwen te zoeken')).toBeTruthy()
    fireEvent.click(startButton())
    expect(props.onPrepareAndRunDetection).toHaveBeenCalledOnce()
  })

  it('never offers a run when the model is not_configured', () => {
    const props = makeProps({
      selectedDetectionDatasetId: 'ds-ortho',
      detectionModels: [model({ configured: false, status: 'dependency_unavailable' })],
    })
    render(<DetectionLab {...props} />)
    expect((startButton() as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByText('Model niet beschikbaar')).toBeTruthy()
    expect(screen.getAllByText(/PyTorch- of modelsoftware/).length).toBeGreaterThan(0)
    expect(props.onPrepareAndRunDetection).not.toHaveBeenCalled()
  })

  it('refuses the fixture model for guided runs', () => {
    render(
      <DetectionLab
        {...makeProps({
          selectedDetectionDatasetId: 'ds-ortho',
          selectedDetectionModelId: 'manual-fixture-detector',
          detectionModels: [model({ model_id: 'manual-fixture-detector' })],
        })}
      />,
    )
    expect((startButton() as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByText("Het fixturemodel is alleen bedoeld voor expliciete tests en demo's")).toBeTruthy()
  })

  it('shows an empty state when the workspace has no imagery', () => {
    render(<DetectionLab {...makeProps({ rasterDatasets: [] })} />)
    expect(screen.getByText('Geen luchtbeeld beschikbaar in deze werkruimte.')).toBeTruthy()
  })

  it('announces a failed run as an alert', () => {
    render(<DetectionLab {...makeProps({ detectionRunError: 'GPU niet bereikbaar' })} />)
    const alerts = screen.getAllByRole('alert')
    const runAlert = alerts.find((alert) => alert.textContent?.includes('GPU niet bereikbaar'))
    expect(runAlert?.textContent).toContain('De beeldanalyse is mislukt.')
  })

  it('announces loading results politely', () => {
    render(<DetectionLab {...makeProps({ loadingDetectionResults: true })} />)
    const loading = screen.getAllByRole('status').find((node) => node.textContent?.includes('Resultaten laden.'))
    expect(loading).toBeTruthy()
    expect(loading?.getAttribute('aria-live')).toBe('polite')
  })

  it('shows the running step label while a job is active', () => {
    render(
      <DetectionLab
        {...makeProps({
          selectedDetectionDatasetId: 'ds-ortho',
          detectionWorkflowStage: 'detecting',
          runningDetection: true,
          detectionJob: { id: 'job-1', status: 'queued' } as Props['detectionJob'],
        })}
      />,
    )
    const button = screen.getByRole('button', { name: 'Wachten op NVIDIA GPU...' }) as HTMLButtonElement
    expect(button.disabled).toBe(true)
    expect(screen.getByText('GPU-taak staat in de wachtrij.')).toBeTruthy()
  })
})
