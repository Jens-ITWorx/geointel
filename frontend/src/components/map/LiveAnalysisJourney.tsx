import { BadgeCheck, Database, MapPinned, ScanSearch, ShieldAlert } from 'lucide-react'

export type LiveAnalysisStepStatus = 'waiting' | 'active' | 'complete' | 'error'

export interface LiveAnalysisJourneyState {
  selectionMode: boolean
  hasSelection: boolean
  sourceLoading: boolean
  sourceReady: boolean
  processing: boolean
  validating: boolean
  hasResult: boolean
  verified: boolean
  error: string | null
}

export interface LiveAnalysisJourneyView {
  currentIndex: number
  currentLabel: string
  status: 'idle' | 'running' | 'complete' | 'error'
  steps: LiveAnalysisStepStatus[]
}

const STEP_LABELS = ['Selecteer', 'Bronnen', 'Verwerk', 'Controleer'] as const

export function resolveLiveAnalysisJourney(state: LiveAnalysisJourneyState): LiveAnalysisJourneyView {
  let currentIndex = 0
  if (state.validating || state.verified || state.hasResult) currentIndex = 3
  else if (state.processing) currentIndex = 2
  else if (state.hasSelection) currentIndex = state.sourceLoading || !state.sourceReady ? 1 : 2

  const status: LiveAnalysisJourneyView['status'] = state.error
    ? 'error'
    : state.verified
      ? 'complete'
      : state.sourceLoading || state.processing || state.validating
        ? 'running'
        : 'idle'

  const steps: LiveAnalysisStepStatus[] = [
    state.hasSelection ? 'complete' : 'active',
    state.hasSelection && state.sourceReady ? 'complete' : state.hasSelection ? 'active' : 'waiting',
    state.hasResult ? 'complete' : state.processing || (state.hasSelection && state.sourceReady) ? 'active' : 'waiting',
    state.verified ? 'complete' : state.validating || state.hasResult ? 'active' : 'waiting',
  ]

  if (state.error) steps[currentIndex] = 'error'

  return { currentIndex, currentLabel: STEP_LABELS[currentIndex], status, steps }
}

interface LiveAnalysisJourneyProps extends LiveAnalysisJourneyState {
  selectionLabel: string
  sourceLabel: string
  statusMessage: string
  resultLabel: string
}

const steps = [
  { label: 'Selecteer', icon: MapPinned },
  { label: 'Bronnen', icon: Database },
  { label: 'Verwerk', icon: ScanSearch },
  { label: 'Controleer', icon: BadgeCheck },
] as const

export function LiveAnalysisJourney({ selectionLabel, sourceLabel, statusMessage, resultLabel, ...state }: LiveAnalysisJourneyProps): JSX.Element {
  const view = resolveLiveAnalysisJourney(state)
  const detail = view.currentIndex === 0
    ? state.selectionMode ? 'Teken nu op de kaart' : selectionLabel
    : view.currentIndex === 1
      ? sourceLabel
      : view.currentIndex === 3 && state.verified
        ? resultLabel
        : statusMessage

  return (
    <div className={`live-analysis-journey live-analysis-journey-${view.status}`} data-testid="live-analysis-journey" data-stage={view.currentLabel.toLocaleLowerCase('nl-BE')} aria-live="polite">
      <div className="live-analysis-status-card">
        <span className="live-analysis-kicker"><i aria-hidden="true" /> Live analyse</span>
        <strong>{state.error ? 'Analyse onderbroken' : view.currentLabel}</strong>
        <small>{state.error ?? detail}</small>
      </div>
      <ol className="live-analysis-steps" aria-label="Voortgang van de gebiedsanalyse">
        {steps.map(({ label, icon: Icon }, index) => (
          <li className={`live-analysis-step live-analysis-step-${view.steps[index]}`} key={label}>
            <span><Icon aria-hidden="true" /></span>
            <small>{label}</small>
          </li>
        ))}
      </ol>
      <div className={`live-analysis-proof live-analysis-proof-${state.verified ? 'ready' : 'pending'}`}>
        {state.error ? <ShieldAlert aria-hidden="true" /> : <BadgeCheck aria-hidden="true" />}
        <span>{state.verified ? resultLabel : state.hasResult ? 'Resultaat wacht op controle' : 'Controleerbaar resultaat'}</span>
      </div>
    </div>
  )
}
