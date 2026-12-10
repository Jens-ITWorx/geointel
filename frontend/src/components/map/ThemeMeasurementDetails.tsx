import { Fragment, useId, useState } from 'react'
import { formatDatasetDate, getDatasetSourceDisplayName } from '../../lib/datasetDisplay'
import type { DatasetCreateResponse, VectorSelectionResponse } from '../../types'
import { selectionMetricLabel } from './mapWorkspaceUtils'

interface MeasurementProps {
  dataset: DatasetCreateResponse
  result: VectorSelectionResponse
}

function MeasurementContent({ dataset, result }: MeasurementProps) {
  const [index, setIndex] = useState(0)
  const features = result.geojson.features
  const feature = features[Math.min(index, features.length - 1)]
  const total = result.total_feature_count ?? (result.truncated ? null : result.feature_count)
  const date = formatDatasetDate(dataset)

  return (
    <>
      <dl>
        <dt>Bron</dt><dd>{getDatasetSourceDisplayName(dataset)}</dd>
        <dt>Dataset</dt><dd>{dataset.name}</dd>
        <dt>Periode</dt><dd>{date ?? 'Onbekend'}</dd>
        {dataset.source_version && <><dt>Bronversie</dt><dd>{dataset.source_version}</dd></>}
        {result.summary?.metrics?.map((metric) => (
          <Fragment key={metric.metric_key}>
            <dt>{metric.metric_label}</dt>
            <dd>{selectionMetricLabel(metric)}{metric.is_estimate ? ' (schatting)' : ''}{metric.warning && <small>{metric.warning}</small>}</dd>
          </Fragment>
        ))}
      </dl>
      {result.summary?.warning && <p>{result.summary.warning}</p>}
      {result.summary?.selection_edge_warning && <p>{result.summary.selection_edge_warning}</p>}
      <p>{features.length.toLocaleString('nl-BE')}{total !== null ? ' van ' + total.toLocaleString('nl-BE') : ''} objecten in de voorvertoning{total === null ? ' · totaal onbekend' : ''}</p>
      {feature && (
        <>
          <div className="geo-measurement-pager">
            <button type="button" disabled={index === 0} onClick={() => setIndex(index - 1)}>Vorige</button>
            <span aria-live="polite">Object {index + 1} van {features.length}</span>
            <button type="button" disabled={index >= features.length - 1} onClick={() => setIndex(index + 1)}>Volgende</button>
          </div>
          <dl>
            {feature.id != null && <><dt>GeoJSON-ID</dt><dd>{feature.id}</dd></>}
            {Object.entries(feature.properties ?? {}).map(([key, value]) => (
              <Fragment key={key}>
                <dt>{key}</dt>
                <dd>{value === null ? '—' : typeof value === 'object' ? JSON.stringify(value) : String(value)}</dd>
              </Fragment>
            ))}
          </dl>
        </>
      )}
    </>
  )
}

export function ThemeMeasurementDetails(props: MeasurementProps) {
  const [open, setOpen] = useState(false)
  const id = useId()
  return (
    <div className="geo-measurement-details">
      <button type="button" aria-expanded={open} aria-controls={open ? id : undefined}
        aria-label={'Meetdetails voor ' + props.dataset.name} onClick={() => setOpen(!open)}>
        Meetdetails
      </button>
      {open && <div className="geo-measurement-content" id={id}><MeasurementContent {...props} /></div>}
    </div>
  )
}
