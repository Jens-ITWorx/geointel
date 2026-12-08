import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { Bot, Check, ChevronDown, Cpu, Gauge, RefreshCw, ShieldCheck, Sparkles, X } from 'lucide-react'

export type ModelSelectionTone = 'recommended' | 'fast' | 'analytical' | 'specialized'

export interface ModelSelectionOption {
  id: string
  name: string
  description?: string
  recommendation?: string
  status: 'available' | 'unavailable' | 'loading'
  statusLabel?: string
  tone?: ModelSelectionTone
  provider?: string
  environment?: string
  speed?: string
  capability?: string
  context?: string
  technicalName?: string
  details?: string[]
}

interface ModelSelectorProps {
  label: string
  value: string
  options: ModelSelectionOption[]
  onChange: (value: string) => void
  loading?: boolean
  error?: string | null
  disabled?: boolean
  onRefresh?: () => void
  automaticOption?: ModelSelectionOption
  advancedLabel?: string
}

const toneLabels: Record<ModelSelectionTone, string> = {
  recommended: 'Aanbevolen',
  fast: 'Snel',
  analytical: 'Analytisch',
  specialized: 'Gespecialiseerd',
}

export function ModelSelector({
  label,
  value,
  options,
  onChange,
  loading = false,
  error = null,
  disabled = false,
  onRefresh,
  automaticOption,
  advancedLabel = 'Concrete modellen',
}: ModelSelectorProps): JSX.Element {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const closeButtonRef = useRef<HTMLButtonElement>(null)
  const titleId = useId()
  const dialogId = useId()
  const [isOpen, setIsOpen] = useState(false)
  const [showAdvanced, setShowAdvanced] = useState(false)
  const allOptions = useMemo(
    () => automaticOption ? [automaticOption, ...options] : options,
    [automaticOption, options],
  )
  const selected = allOptions.find((option) => option.id === value)
    ?? allOptions.find((option) => option.status === 'available')
    ?? null

  useEffect(() => {
    if (!isOpen || !dialogRef.current?.open) return
    const selectedButton = dialogRef.current.querySelector<HTMLButtonElement>('[role="radio"][aria-checked="true"]:not(:disabled)')
    const firstAvailableButton = dialogRef.current.querySelector<HTMLButtonElement>('[role="radio"]:not(:disabled)')
    ;(selectedButton ?? firstAvailableButton ?? closeButtonRef.current)?.focus()
  }, [isOpen, showAdvanced, value])

  const openDialog = () => {
    const dialog = dialogRef.current
    if (!dialog || dialog.open) return
    setShowAdvanced(options.some((option) => option.id === value))
    dialog.showModal()
    setIsOpen(true)
  }

  const closeDialog = () => {
    if (dialogRef.current?.open) dialogRef.current.close()
    setIsOpen(false)
    triggerRef.current?.focus()
  }

  const select = (option: ModelSelectionOption) => {
    if (option.status !== 'available') return
    onChange(option.id)
    closeDialog()
  }

  return (
    <div className="model-selector">
      <span className="model-selector-label">{label}</span>
      <button
        ref={triggerRef}
        type="button"
        className="model-selector-trigger"
        aria-haspopup="dialog"
        aria-expanded={isOpen}
        aria-controls={dialogId}
        disabled={disabled || loading || allOptions.length === 0}
        onClick={openDialog}
      >
        <span className="model-selector-trigger-icon"><Bot aria-hidden="true" /></span>
        <span>
          <strong>{loading ? 'Modellen controleren…' : selected?.name ?? 'Geen model beschikbaar'}</strong>
          <small>{selected?.description ?? (error ? 'Modelinformatie kon niet worden geladen' : 'Kies een beschikbaar model')}</small>
        </span>
        <ChevronDown aria-hidden="true" />
      </button>

      <dialog
        id={dialogId}
        ref={dialogRef}
        className="model-selector-dialog"
        aria-labelledby={titleId}
        onCancel={(event) => {
          event.preventDefault()
          closeDialog()
        }}
        onClose={() => {
          setIsOpen(false)
          triggerRef.current?.focus()
        }}
      >
        <div className="model-selector-dialog-header">
          <div>
            <span className="section-kicker">Taakgerichte modelkeuze</span>
            <h2 id={titleId}>Kies hoe GeoIntel analyseert</h2>
            <p>GeoIntel toont alleen modellen die door de huidige omgeving worden gerapporteerd.</p>
          </div>
          <button ref={closeButtonRef} type="button" className="icon-action" aria-label="Modelkeuze sluiten" onClick={closeDialog}>
            <X aria-hidden="true" />
          </button>
        </div>

        {error ? <div className="result-state result-state-error" role="alert"><strong>Modellen niet beschikbaar</strong><p>{error}</p></div> : null}
        {loading ? <div className="model-selector-loading" role="status"><RefreshCw aria-hidden="true" /><span>Beschikbaarheid wordt gecontroleerd…</span></div> : null}
        {!loading && !error && allOptions.length === 0 ? <div className="result-state result-state-empty"><strong>Geen bruikbaar model gevonden</strong><p>Controleer de lokale modelomgeving en probeer opnieuw.</p></div> : null}

        <div className="model-selector-options" role="radiogroup" aria-label={label}>
          {automaticOption ? <ModelOptionCard option={automaticOption} checked={value === automaticOption.id} onSelect={select} /> : null}
          {options.length > 0 ? (
            <details className="model-selector-advanced" open={showAdvanced} onToggle={(event) => setShowAdvanced(event.currentTarget.open)}>
              <summary><span>{advancedLabel}</span><small>{options.filter((option) => option.status === 'available').length} beschikbaar</small></summary>
              <div className="model-selector-advanced-grid">
                {options.map((option) => <ModelOptionCard key={option.id} option={option} checked={value === option.id} onSelect={select} />)}
              </div>
            </details>
          ) : null}
        </div>

        <div className="model-selector-dialog-footer">
          <span><ShieldCheck aria-hidden="true" /> Beschikbaarheid komt rechtstreeks uit de GeoIntel-runtime.</span>
          {onRefresh ? <button type="button" className="secondary-action" onClick={onRefresh} disabled={loading}><RefreshCw aria-hidden="true" /> Opnieuw controleren</button> : null}
        </div>
      </dialog>
    </div>
  )
}

function ModelOptionCard({ option, checked, onSelect }: { option: ModelSelectionOption; checked: boolean; onSelect: (option: ModelSelectionOption) => void }): JSX.Element {
  const unavailable = option.status !== 'available'
  const tone = option.tone ?? 'specialized'
  const hasTechnicalDetails = Boolean(option.technicalName || option.provider || option.details?.length)
  return (
    <div className={`model-option-card model-option-${tone}${checked ? ' model-option-selected' : ''}`}>
      <button
        type="button"
        className="model-option-select"
        role="radio"
        aria-checked={checked}
        disabled={unavailable}
        onClick={() => onSelect(option)}
      >
        <span className="model-option-icon">{tone === 'recommended' ? <Sparkles aria-hidden="true" /> : tone === 'fast' ? <Gauge aria-hidden="true" /> : <Cpu aria-hidden="true" />}</span>
        <span className="model-option-copy">
          <span className="model-option-heading"><strong>{option.name}</strong><em>{option.statusLabel ?? (unavailable ? 'Niet beschikbaar' : toneLabels[tone])}</em></span>
          {option.description ? <span>{option.description}</span> : null}
          {option.recommendation ? <small>{option.recommendation}</small> : null}
          <span className="model-option-facts">
            {option.speed ? <small>Snelheid: {option.speed}</small> : null}
            {option.capability ? <small>Analyse: {option.capability}</small> : null}
            {option.context ? <small>Context: {option.context}</small> : null}
            {option.environment ? <small>{option.environment}</small> : null}
          </span>
        </span>
        <span className="model-option-check">{checked ? <Check aria-hidden="true" /> : null}</span>
      </button>
      {hasTechnicalDetails ? (
        <details className="model-option-technical">
          <summary>Technische informatie</summary>
          {option.technicalName ? <small>Model: {option.technicalName}</small> : null}
          {option.provider ? <small>Runtime: {option.provider}</small> : null}
          {option.details?.map((detail) => <small key={detail}>{detail}</small>)}
        </details>
      ) : null}
    </div>
  )
}
