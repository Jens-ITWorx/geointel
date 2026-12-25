import type { CoverageResolveResponse, SelectionCoverageStatus } from '../../types'

const labels = {
  full: ['Volledige brondekking', 'De bevestigde bronzones bestrijken de selectie. Ze kunnen verschillende bronnen of meetdatums hebben.'],
  partial: ['Gedeeltelijke brondekking', 'Een deel van de selectie heeft bevestigde brondekking. Leid uit de overige delen geen afwezigheid van objecten af.'],
  unknown: ['Brondekking niet bevestigd', 'Beschikbare bronvermeldingen bewijzen geen dekking van deze selectie.'],
  pending: ['Brondekking controleren…', 'De gekozen selectie wordt aan de bewaarde bronzones getoetst.'],
} satisfies Record<SelectionCoverageStatus | 'pending', [string, string]>

export function SelectionCoverageBadge({
  coverage,
  theme,
  loading,
}: {
  coverage: CoverageResolveResponse | null
  theme: string
  loading: boolean
}) {
  const status = loading ? 'pending' : coverage?.selection_coverage?.[theme] ?? 'unknown'
  const [label, explanation] = labels[status]
  return (
    <div className={`selection-coverage selection-coverage--${status}`} role="status">
      <strong>{label}</strong>
      <small>{explanation}</small>
    </div>
  )
}
