import type { ReactNode } from 'react'

export type StatusNoticeKind = 'loading' | 'empty' | 'error' | 'not_configured'

interface StatusNoticeProps {
  kind: StatusNoticeKind
  /** Korte kop, vet weergegeven. */
  title?: ReactNode
  /** Uitleg onder de kop. Een string wordt een alinea. */
  message?: ReactNode
  /** Extra inhoud, bijvoorbeeld een actieknop. */
  children?: ReactNode
  className?: string
  /**
   * - `panel` (standaard): kader met kop en uitleg (result-state-opmaak).
   * - `inline`: één regel tekst (`<p>`) zonder kader, voor meldingen binnen
   *   een formulier of een kaartpaneel. Zonder `className` krijgt ze de
   *   standaardopmaak `error` of `muted`; met `className` die opmaak.
   * - `plain`: zelfde structuur als `panel`, maar zonder de result-state-
   *   opmaak; voor plaatsen met een eigen, contextuele vormgeving via
   *   `className`.
   */
  variant?: 'panel' | 'inline' | 'plain'
}

// De bestaande opmaak (result-state-*) blijft de visuele basis, zodat de
// migratie niets aan het uiterlijk verandert.
const toneClass: Record<StatusNoticeKind, string> = {
  loading: 'result-state-loading',
  empty: 'result-state-empty',
  error: 'result-state-error',
  not_configured: 'result-state-warning',
}

/**
 * Eén gedeelde weergave voor laad-, leeg-, fout- en niet-geconfigureerd-
 * toestanden.
 *
 * - Fouten krijgen role="alert", zodat schermlezers ze meteen melden.
 * - Laden en niet-geconfigureerd zijn beleefd (role="status",
 *   aria-live="polite").
 * - Leeg is gewone inhoud: geen live-regio, anders wordt elk leeg paneel
 *   voorgelezen.
 *
 * `not_configured` is de eerlijke toestand voor een AI-model of bron dat op
 * deze installatie niet gekoppeld is. Er wordt dan nooit een resultaat
 * gesimuleerd.
 */
export function StatusNotice({ kind, title, message, children, className, variant = 'panel' }: StatusNoticeProps): JSX.Element {
  const liveProps =
    kind === 'error'
      ? { role: 'alert' as const }
      : kind === 'loading' || kind === 'not_configured'
        ? { role: 'status' as const, 'aria-live': 'polite' as const }
        : {}
  const classes = [
    'status-notice',
    `status-notice-${kind.replace('_', '-')}`,
    variant === 'inline' && !className ? (kind === 'error' ? 'error' : 'muted') : null,
    variant === 'panel' ? `result-state ${toneClass[kind]}` : null,
    className,
  ].filter(Boolean).join(' ')

  if (variant === 'inline') {
    return (
      <p className={classes} data-status-kind={kind} {...liveProps}>
        {title}
        {message}
        {children}
      </p>
    )
  }

  return (
    <div className={classes} data-status-kind={kind} {...liveProps}>
      {title ? <strong>{title}</strong> : null}
      {typeof message === 'string' ? <p>{message}</p> : message}
      {children}
    </div>
  )
}
