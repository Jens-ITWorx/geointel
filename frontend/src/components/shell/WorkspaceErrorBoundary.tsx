import { Component, type ErrorInfo, type ReactNode } from 'react'
import { CircleAlert, RotateCcw } from 'lucide-react'

interface WorkspaceErrorBoundaryProps {
  /** Verandert deze sleutel, dan probeert de grens het opnieuw. Zet hier de
      actieve werkruimte in, zodat wegnavigeren de fout wist. */
  resetKey: string
  /** Naam van het werkblad, voor de melding. */
  label: string
  children: ReactNode
}

interface WorkspaceErrorBoundaryState {
  error: Error | null
  resetKey: string
}

/**
 * Vangt een fout in één werkblad op.
 *
 * Zonder deze grens nam een enkele component die gooit de hele werkbank mee:
 * React ontkoppelt dan de volledige boom en de operator houdt een leeg scherm
 * over, inclusief de kaart en de navigatie. Dat is voor een operationeel
 * gereedschap de verkeerde verhouding tussen oorzaak en gevolg.
 *
 * Nu blijft de schil staan. De gebruiker ziet welk werkblad het liet afweten,
 * kan naar een ander werkblad, en kan dit werkblad opnieuw proberen.
 */
export class WorkspaceErrorBoundary extends Component<WorkspaceErrorBoundaryProps, WorkspaceErrorBoundaryState> {
  constructor(props: WorkspaceErrorBoundaryProps) {
    super(props)
    this.state = { error: null, resetKey: props.resetKey }
  }

  static getDerivedStateFromError(error: Error): Partial<WorkspaceErrorBoundaryState> {
    return { error }
  }

  static getDerivedStateFromProps(
    props: WorkspaceErrorBoundaryProps,
    state: WorkspaceErrorBoundaryState,
  ): Partial<WorkspaceErrorBoundaryState> | null {
    if (props.resetKey !== state.resetKey) {
      return { error: null, resetKey: props.resetKey }
    }
    return null
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    // De stack blijft in de console beschikbaar voor wie meekijkt; er gaat
    // niets naar buiten.
    console.error(`Werkblad "${this.props.label}" is gestopt:`, error, info.componentStack)
  }

  private retry = (): void => {
    this.setState({ error: null })
  }

  render(): ReactNode {
    const { error } = this.state
    if (!error) {
      return this.props.children
    }

    return (
      <section className="workspace-error" role="alert" data-testid="workspace-error">
        <CircleAlert aria-hidden="true" />
        <div>
          <strong>{this.props.label} kon niet worden getoond</strong>
          <p>
            De rest van de werkbank blijft bruikbaar. Ga naar een ander werkblad, of probeer dit werkblad
            opnieuw te openen.
          </p>
          <p className="workspace-error-detail">{error.message}</p>
        </div>
        <button type="button" className="secondary-action" onClick={this.retry}>
          <RotateCcw aria-hidden="true" />
          <span>Opnieuw proberen</span>
        </button>
      </section>
    )
  }
}
