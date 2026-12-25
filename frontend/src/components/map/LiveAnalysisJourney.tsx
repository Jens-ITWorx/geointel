import { BadgeCheck, Database, MapPinned, ScanSearch, ShieldAlert } from 'lucide-react'
import type { CoverageResolutionItem, CoverageResolveResponse } from '../../types'

export type LiveAnalysisStepStatus = 'waiting' | 'active' | 'complete' | 'error'

export interface LiveAnalysisJourneyState {
  selectionMode: boolean
  hasSelection: boolean
  sourceLoading: boolean
  sourceReady: boolean
  sourceFailed?: boolean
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

interface JourneySourceInput {
  coverage: (Pick<CoverageResolveResponse, 'intersected_zones' | 'outside_supported_scope'> & {
    items: Pick<CoverageResolutionItem, 'zone' | 'theme' | 'status'>[]
  }) | null
  themes: string[]
  loading: boolean
  coverageFailed: boolean
  acquisitionFailed: boolean
}

/** Availability must be proven for every requested theme in every zone. */
export function resolveJourneySources({ coverage, themes, loading, coverageFailed, acquisitionFailed }: JourneySourceInput) {
  const sourceFailed = coverageFailed || acquisitionFailed
  const sourceReady = Boolean(!loading && !sourceFailed && themes.length && coverage
    && !coverage.outside_supported_scope && coverage.intersected_zones.length
    && coverage.intersected_zones.every((zone) => themes.every((theme) =>
      coverage.items.some((item) => item.zone === zone && item.theme === theme && item.status === 'operational'),
    )))
  let sourceLabel = 'Dekking niet bevestigd'
  if (coverageFailed) sourceLabel = 'Dekkingscontrole mislukt'
  else if (acquisitionFailed) sourceLabel = 'Bronfout bij ophalen'
  else if (loading) sourceLabel = 'Bronnen controleren…'
  else if (!themes.length) sourceLabel = 'Kies thema’s'
  else if (coverage?.outside_supported_scope) sourceLabel = 'Buiten de dekking'
  else if (sourceReady) sourceLabel = 'Dekking bevestigd'
  else if (coverage?.items.some((item) => themes.includes(item.theme) && item.status !== 'operational')) {
    sourceLabel = 'Onvolledige brondekking'
  }
  return { sourceFailed, sourceLoading: loading, sourceReady, sourceLabel }
}

export function resolveLiveAnalysisJourney(state: LiveAnalysisJourneyState): LiveAnalysisJourneyView {
  const sourcesReady = state.hasSelection && state.sourceReady && !state.sourceLoading && !state.sourceFailed
  const hasResult = state.hasSelection && state.hasResult && (!state.processing || state.validating)
  const complete = sourcesReady && hasResult && state.verified && !state.validating && !state.processing && !state.error
  let currentIndex = 0
  if (state.hasSelection) {
    if (state.sourceLoading || (state.sourceFailed && state.error)) currentIndex = 1
    else if (state.validating || hasResult) currentIndex = 3
    else if (state.processing || sourcesReady) currentIndex = 2
    else currentIndex = 1
  }

  const status: LiveAnalysisJourneyView['status'] = state.error
    ? 'error'
    : complete
      ? 'complete'
      : state.sourceLoading || state.processing || state.validating
        ? 'running'
        : 'idle'

  const steps: LiveAnalysisStepStatus[] = [
    state.hasSelection ? 'complete' : 'active',
    state.hasSelection && state.sourceFailed ? 'error' : sourcesReady ? 'complete' : currentIndex === 1 ? 'active' : 'waiting',
    hasResult ? 'complete' : currentIndex === 2 ? 'active' : 'waiting',
    complete ? 'complete' : currentIndex === 3 ? 'active' : 'waiting',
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
  const verified = view.status === 'complete'
  const limitedResult = view.currentIndex === 3 && !state.sourceReady && !state.validating
  const detail = view.currentIndex === 0
    ? state.selectionMode ? 'Teken nu op de kaart' : selectionLabel
    : view.currentIndex === 1 || limitedResult
      ? sourceLabel
      : verified
        ? resultLabel
        : view.currentIndex === 3 && !state.validating ? 'Resultaat beschikbaar' : statusMessage

  return (
    <div className={`live-analysis-journey live-analysis-journey-${view.status}`} data-testid="live-analysis-journey" data-stage={view.currentLabel.toLocaleLowerCase('nl-BE')} aria-live="polite">
      <div className="live-analysis-status-card">
        <span className="live-analysis-kicker"><i aria-hidden="true" /> Live analyse</span>
        <strong>{state.error ? 'Analyse onderbroken' : view.currentLabel}</strong>
        <small>{state.error ?? detail}</small>
      </div>
      <ol className="live-analysis-steps" aria-label="Voortgang van de gebiedsanalyse">
        {steps.map(({ label, icon: Icon }, index) => (
          <li className={`live-analysis-step live-analysis-step-${view.steps[index]}`} key={label}
            aria-current={index === view.currentIndex && !verified ? 'step' : undefined}>
            <span><Icon aria-hidden="true" /></span>
            <small>{label}</small>
          </li>
        ))}
      </ol>
      <div className={`live-analysis-proof live-analysis-proof-${verified ? 'ready' : 'pending'}`}>
        {state.error || state.sourceFailed ? <ShieldAlert aria-hidden="true" /> : <BadgeCheck aria-hidden="true" />}
        <span>{verified ? resultLabel : state.validating ? 'Controle loopt' : limitedResult && state.verified
          ? 'Kwaliteitsbewijs voor deelresultaat'
          : view.steps[2] === 'complete' ? 'Resultaat wacht op controle' : 'Nog geen controle'}</span>
      </div>
    </div>
  )
}
