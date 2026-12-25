import { datasetStatusLabel } from '../../lib/datasetCapabilities'
import type { CoverageResolveResponse } from '../../types'
import { SelectionCoverageBadge } from './SelectionCoverageBadge'
import type { MapWorkspaceProps } from './mapWorkspaceProps'
import { COVERAGE_THEME_BY_MAP_THEME, coverageStatusLabel, coverageZoneLabel, type DataTheme } from './mapWorkspaceThemes'

interface CoverageLensProps {
  coverage: CoverageResolveResponse | null
  hasSelection: boolean
  loading: boolean
  error: string | null
  themes: DataTheme[]
}

export function CoverageLens({ coverage, hasSelection, loading, error, themes }: CoverageLensProps) {
  if (!hasSelection) return <p>Teken een gebied om de brondekking te controleren.</p>
  if (loading) return <p role="status">Bronnen per zone controleren…</p>
  if (error) return <p role="alert" className="error">{error}</p>
  if (!coverage) return <p>De dekking is nog niet bekend.</p>
  // Several map themes share a single coverage contract. Count each contract once per zone.
  const categories = new Map<string, string[]>()
  for (const theme of themes) {
    const key = COVERAGE_THEME_BY_MAP_THEME[theme.id]
    categories.set(key, [...(categories.get(key) ?? []), theme.label])
  }
  return <div className="atlas-lens">
    {categories.size > 0 && <section aria-label="Brondekking van de volledige selectie">
      <h4>Volledige selectie</h4>
      {[...categories].map(([key, labels]) => (
        <div key={key}>
          <p>{labels.join(' · ')}</p>
          <SelectionCoverageBadge coverage={coverage} theme={key} loading={false} />
        </div>
      ))}
    </section>}
    {coverage.outside_supported_scope && <p className="error">De selectie valt buiten de bronbegrenzing.</p>}
    {!coverage.intersected_zones.length && <p>Geen Belgische land- of zeezone in deze selectie.</p>}
    {coverage.intersected_zones.map(zone => (
      <section key={zone}>
        <h4>{coverageZoneLabel(zone)}</h4>
        {[...categories].map(([key, labels]) => {
          const item = coverage.items.find(row => row.theme === key && row.zone === zone)
          return item ? (
            <details key={key}>
              <summary>
                {labels.join(' · ')}
                <small data-coverage={item.status}>{coverageStatusLabel(item)}</small>
              </summary>
              <p>{item.source_names.join(' · ') || 'Geen bron gekoppeld'}</p>
              {item.limitation_message && <p>{item.limitation_message}</p>}
              {item.evidence.map(source => (
                <dl key={source.dataset_id}>
                  <dt>Dataset</dt><dd>{source.source_name} · {source.dataset_id}</dd>
                  <dt>Versie</dt><dd>{source.source_version ?? 'Onbekend'}</dd>
                  <dt>Waarneming</dt><dd>{source.observed_at ?? 'Onbekend'}</dd>
                  <dt>CRS</dt><dd>{source.crs ?? 'Onbekend'}</dd>
                  <dt>Dekt de zone</dt><dd>{source.covers_selection == null ? 'Onbewezen' : source.covers_selection ? 'Ja' : 'Gedeeltelijk'}</dd>
                  {source.license_note && <><dt>Licentie</dt><dd>{source.license_note}</dd></>}
                </dl>
              ))}
            </details>
          ) : <p key={key}>{labels.join(' · ')} · Dekking onbekend</p>
        })}
      </section>
    ))}
    {coverage.warnings.map(warning => <p key={warning}>{warning}</p>)}
  </div>
}

export function ReviewLens({ workspace: w }: {workspace: MapWorkspaceProps}) {
  const qa = w.mapSelectionQaResult
  const image = w.orthophotoAnalysisQuality
  return <div className="atlas-lens">
    <h4>Selectie vergelijken</h4>
    {w.latestSelectionDataset ? (
      <>
        <p>{w.latestSelectionDataset.name}</p>
        {!w.readOnly && <>
          <label>Referentielaag
            <select value={w.selectedMapQaReferenceDatasetId} disabled={w.mapSelectionQaRunning || !w.mapQaReferenceDatasets.length}
              onChange={event => w.onSelectMapQaReferenceDataset(event.target.value)}>
              <option value="">{w.mapQaReferenceDatasets.length ? 'Kies een referentie' : 'Geen referentie beschikbaar'}</option>
              {w.mapQaReferenceDatasets.map(dataset => <option key={dataset.id} value={dataset.id}>{dataset.name}</option>)}
            </select>
          </label>
          <button type="button" className="primary-action" disabled={w.mapSelectionQaRunning || !w.mapQaReferenceDatasets.some(d => d.id === w.selectedMapQaReferenceDatasetId)}
            onClick={() => void w.onRunMapSelectionQa()}>{w.mapSelectionQaRunning ? 'Controleren…' : 'Kwaliteit controleren'}</button>
        </>}
      </>
    ) : w.readOnly ? <p>Voor dit gebied is geen bewaarde selectielaag beschikbaar.</p> : <p>Bewaar een selectielaag via de geavanceerde werkbank om die met een referentie te vergelijken.</p>}
    {w.mapSelectionQaError && <p role="alert" className="error">{w.mapSelectionQaError}</p>}
    {qa && <>
      <h4>Laatste controle</h4>
      <p>{datasetStatusLabel(qa.status)}{qa.generated_at ? `, ${new Date(qa.generated_at).toLocaleString('nl-BE', { dateStyle: 'medium', timeStyle: 'short' })}` : ''}</p>
      <dl>
        <dt>Overeenkomsten</dt><dd>{qa.matches}</dd>
        <dt>Onterecht gevonden</dt><dd>{qa.false_positives}</dd>
        <dt>Gemist</dt><dd>{qa.false_negatives}</dd>
        <dt>F1</dt><dd>{qa.f1_score?.toLocaleString('nl-BE') ?? 'Niet berekend'}</dd>
      </dl>
      {qa.warnings.map(warning => <p key={warning}>{warning}</p>)}
      {w.latestMapSelectionQualityCheckId && <button type="button" onClick={w.onOpenMapSelectionQualityEvidence}>Toon kaartbewijs</button>}
    </>}
    {image && <>
      <h4>AI-kandidaten en GRB</h4>
      <dl>
        <dt>GRB-bevestigd</dt><dd>{image.matches}</dd>
        <dt>Onbevestigd</dt><dd>{image.false_positives}</dd>
        <dt>Gemist</dt><dd>{image.false_negatives}</dd>
      </dl>
    </>}
    {w.qualityEvidenceLoading && <p role="status">Kaartbewijs laden…</p>}
    {w.qualityEvidenceError && <p role="alert" className="error">{w.qualityEvidenceError}</p>}
    {w.qualityEvidenceGeoJson && <>
      <p>{w.qualityEvidenceGeoJson.features.length.toLocaleString('nl-BE')} bewijsobjecten op de kaart</p>
      {w.onClearQualityEvidence && <button type="button" onClick={w.onClearQualityEvidence}>Bewijslaag sluiten</button>}
    </>}
    {w.qualityEvidenceWarnings?.map(warning => <p key={warning}>{warning}</p>)}
  </div>
}
