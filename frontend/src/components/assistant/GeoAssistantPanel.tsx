import '../workspace-tools.css'
import { useState } from 'react'
import { useGeoAssistant } from '../../hooks/useGeoAssistant'
import { ModelSelector, type ModelSelectionOption } from '../models/ModelSelector'
import type { VectorSelectionBBox, VectorSelectionResponse } from '../../types'

interface GeoAssistantPanelProps {
  selectedProjectId: string | null
  selectedAreaId: string | null
  selectedAreaName: string | null
  selectionResult?: VectorSelectionResponse | null
  selectionBbox: VectorSelectionBBox | null
}


function friendlyModelName(name: string): string {
  const base = name.split(':')[0].replace(/[-_]+/g, ' ')
  return base.replace(/\b\w/g, (character) => character.toUpperCase())
}

function toAssistantModelOption(model: import('../../types').AssistantModelRead): ModelSelectionOption {
  const parameterText = model.parameter_size?.toLowerCase() ?? ''
  const parameterCount = Number.parseFloat(parameterText)
  const tone = Number.isFinite(parameterCount) && parameterCount <= 9 ? 'fast' : 'analytical'
  return {
    id: model.name,
    name: friendlyModelName(model.name),
    description: model.parameter_size ? `Lokaal taalmodel van ${model.parameter_size}.` : 'Lokaal beschikbaar taalmodel.',
    recommendation: tone === 'fast' ? 'Voor vlotte samenvattingen en gerichte gebiedsvragen.' : 'Voor uitgebreidere interpretatie van meerdere bronnen.',
    status: 'available',
    statusLabel: 'Beschikbaar',
    tone,
    provider: 'Ollama',
    environment: 'Lokale uitvoering',
    speed: tone === 'fast' ? 'Vlot' : undefined,
    capability: tone === 'analytical' ? 'Grondig' : 'Gebalanceerd',
    technicalName: model.name,
    details: [model.parameter_size ? `Omvang: ${model.parameter_size}` : '', model.quantization_level ? `Quantisatie: ${model.quantization_level}` : ''].filter(Boolean),
  }
}
const SUGGESTIONS = [
  'Vat de belangrijkste gebiedsmetingen samen.',
  'Welke metingen zijn schattingen?',
  'Welke gegevens ontbreken voor dit gebied?',
  'Welke officiële bronnen zijn voor dit gebied beschikbaar?',
]

export function GeoAssistantPanel({
  selectedProjectId,
  selectedAreaId,
  selectedAreaName,
  selectionBbox,
  selectionResult,
}: GeoAssistantPanelProps): JSX.Element {
  const [question, setQuestion] = useState('')
  const {
    status,
    models,
    selectedModel,
    selectedModelChoice,
    defaultModel,
    messages,
    loading,
    loadingModels,
    error,
    loadModels,
    ask,
    clear,
    setSelectedModel,
  } = useGeoAssistant({ selectedProjectId, selectedAreaId, selectionBbox })

  const submitQuestion = async (value: string) => {
    if (await ask(value)) setQuestion('')
  }
  const scopeLabel = selectedAreaId
    ? selectedAreaName ?? 'Volledig geselecteerd gebied'
    : selectionBbox
      ? 'Getekende kaartselectie'
      : selectedAreaName ?? 'Volledig werkgebied'
  const ready = Boolean(selectedProjectId && status?.reachable && selectedModel)

  return (
    <section className="workspace-panel geo-assistant-panel" data-testid="geo-assistant-panel">
      <div className="panel-title-row">
        <div>
          <span className="section-kicker">{defaultModel === 'local.text@1' ? 'ModelForge · AI Gateway' : 'Lokale AI · Ollama'}</span>
          <h2>Vraag GeoIntel</h2>
          <p className="muted">Stel vragen over de gemeten kaartgegevens en officiële tijdreeksen van het actieve gebied.</p>
        </div>
        <span className={status?.reachable ? 'status-badge status-badge-ready' : 'status-badge'}>
          {status?.reachable ? 'Lokaal verbonden' : loadingModels ? 'Verbinden…' : 'Niet bereikbaar'}
        </span>
      </div>

      <div className="assistant-context-strip">
        <div>
          <span>Context</span>
          <strong>{scopeLabel}</strong>
        </div>
        {selectionBbox && selectionResult && <SelectionPreview result={selectionResult} bbox={selectionBbox} />}
        <a href="#map">Gebied bekijken op de kaart</a>
        <details>
          <summary>Modelinstellingen</summary>
          <ModelSelector
            label="AI-model"
            value={selectedModelChoice}
            options={models.map(toAssistantModelOption)}
            automaticOption={defaultModel ? {
              id: 'automatic',
              name: 'Automatisch aanbevolen',
              description: `GeoIntel gebruikt ${friendlyModelName(defaultModel)}, de beschikbare serverstandaard.`,
              recommendation: 'Geschikt wanneer u geen technische modelkeuze wilt maken.',
              status: 'available',
              statusLabel: 'Aanbevolen',
              tone: 'recommended',
              environment: 'Lokale server',
            } : undefined}
            onChange={setSelectedModel}
            loading={loadingModels}
            error={error}
            disabled={!status?.reachable}
            onRefresh={() => void loadModels()}
            advancedLabel="Geavanceerde modelkeuze"
          />
        </details>
      </div>

      {!selectedProjectId ? (
        <div className="result-state result-state-empty">
          <strong>Geen werkgebied actief.</strong>
          <p>Open eerst de regionale werkruimte of een project.</p>
        </div>
      ) : null}
      {status && !status.reachable ? (
        <div className="result-state result-state-error">
          <strong>Ollama is niet bereikbaar.</strong>
          <p>{status.limitation_message}</p>
        </div>
      ) : null}

      {defaultModel === 'local.text@1' && selectedModelChoice === 'automatic' && (
        <p className="muted">Bij de eerste twee voorbeeldvragen kan MoreUnix alleen meetthema’s en schattingskenmerken ontvangen. Kies local.text@1 voor uitsluitend lokale verwerking.</p>
      )}
      <div className="assistant-suggestions" aria-label="Voorbeeldvragen">
        {SUGGESTIONS.map((suggestion) => (
          <button type="button" key={suggestion} onClick={() => void submitQuestion(suggestion)} disabled={!ready || loading}>
            {suggestion}
          </button>
        ))}
      </div>

      <div className="assistant-conversation" aria-live="polite">
        {messages.length === 0 ? (
          <div className="assistant-empty-state">
            <strong>Wat wil je weten over {scopeLabel}?</strong>
            <p>Het lokale model krijgt samengevatte kaartmetingen en broninformatie. Controleer de interpretatie bij de gebruikte gegevens.</p>
          </div>
        ) : null}
        {messages.map((message) => (
          <article className={`assistant-message assistant-message-${message.role}`} key={message.id}>
            <span>{message.role === 'user' ? 'Jij' : 'GeoIntel'}</span>
            <p>{message.content}</p>
            {message.response ? (
              <details>
                <summary>Gebruikte gegevens</summary>
                {message.response.context_metrics.map((metric, index) => (
                  <p key={index}><strong>{metric.label} · {metric.value.toLocaleString('nl-BE', {maximumSignificantDigits: 12})} {metric.unit}</strong>
                    {metric.is_estimate && ' (schatting)'} · {metric.source} · {metric.observed_at?.slice(0,10) ?? 'Meetdatum onbekend'}
                  </p>
                ))}
                {message.response.temporal_series.map(series => <p key={series.temporal_series_key}>{series.label} · {series.first_year}–{series.last_year} · {series.source}</p>)}
                <a href="#data">Bronnen controleren</a>
                <div className="assistant-evidence-grid">
                  <span>{message.response.context_metrics.length} metriek</span>
                  <span>{message.response.temporal_series.length} tijdreeksen</span>
                  <span>{message.response.source_dataset_ids.length} brondatasets</span>
                  <span>{message.response.scope_label}</span>
                </div>
                {message.response.warnings.map((warning) => <p className="geo-data-notice" key={warning}>{warning}</p>)}
              </details>
            ) : null}
          </article>
        ))}
        {loading ? (
          <div className="assistant-thinking" role="status">
            <span />
            <strong>Lokale gegevens worden samengevat en beantwoord…</strong>
          </div>
        ) : null}
      </div>

      {error ? <p className="error">{error}</p> : null}
      <form
        className="assistant-composer"
        onSubmit={(event) => {
          event.preventDefault()
          void submitQuestion(question)
        }}
      >
        <label htmlFor="geo-assistant-question">Vraag over het actieve gebied</label>
        <textarea
          id="geo-assistant-question"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          placeholder="Welke metingen zijn beschikbaar voor dit gebied?"
          maxLength={2000}
          rows={3}
          disabled={!ready || loading}
        />
        <div>
          <p>Antwoorden zijn lokaal gegenereerd. Controleer beslissingen altijd tegen de vermelde brondata.</p>
          <button type="button" className="secondary-action" onClick={clear} disabled={messages.length === 0 || loading}>Wis gesprek</button>
          <button type="submit" className="primary-action" disabled={!ready || loading || question.trim().length < 2}>Stel vraag</button>
        </div>
      </form>
    </section>
  )
}

function SelectionPreview({result, bbox}: {result: VectorSelectionResponse, bbox: VectorSelectionBBox}) {
  const {min_x, max_x, min_y, max_y} = bbox
  const area = result.selection_bbox
  if (area.min_x !== min_x || area.max_x !== max_x || area.min_y !== min_y || area.max_y !== max_y) return null
  const longitudeScale = Math.cos((min_y + max_y) * Math.PI / 360)
  const width = (max_x - min_x) * longitudeScale
  const height = max_y - min_y
  if (!(width > 0 && height > 0)) return null
  const polygons = result.geojson.features.flatMap(({geometry}) =>
    geometry?.type === 'Polygon' ? [geometry.coordinates] : geometry?.type === 'MultiPolygon' ? geometry.coordinates : [])
  if (!polygons.length) return null
  return <figure className="selection-preview">
    <svg role="img" aria-label="Contouren binnen de kaartselectie" viewBox={`0 0 ${width} ${height}`} width="100%" height="130">
      {polygons.map((polygon, index) => <path key={index} fillRule="evenodd" vectorEffect="non-scaling-stroke"
        d={polygon.map(ring => 'M' + ring.map(([x, y]) => `${(x - min_x) * longitudeScale},${max_y - y}`).join('L') + 'Z').join(' ')} />)}
    </svg>
    <figcaption>{result.truncated ? 'Deel van de contouren' : 'Contouren van de selectie'}</figcaption>
  </figure>
}
