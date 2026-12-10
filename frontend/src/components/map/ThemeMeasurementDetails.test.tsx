import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { DatasetCreateResponse, VectorSelectionResponse } from '../../types'
import { ThemeMeasurementDetails } from './ThemeMeasurementDetails'

describe('theme measurement details', () => {
  it('opens fetched provenance, measures and original feature attributes one object at a time', () => {
    const dataset: DatasetCreateResponse = {
      id: 'sigec', project_id: 'wallonia', dataset_type: 'vector', status: 'ready', name: 'SIGEC 2025',
      source: 'spw_sigec_agricultural_parcels', source_name: 'spw_sigec_agricultural_parcels',
      source_version: '2025', source_metadata: { observation_year: 2025 },
    }
    const result: VectorSelectionResponse = {
      selection_bbox: { min_x: 4, min_y: 50, max_x: 4.001, max_y: 50.001 },
      limit: 2, feature_count: 2, total_feature_count: 8, truncated: true,
      geojson: { type: 'FeatureCollection', features: ['Blé', 'Orge'].map((name) => ({
        type: 'Feature', geometry: { type: 'Point', coordinates: [4, 50] }, properties: { CULT_NOM: name },
      })) },
      summary: {
        metric_label: 'Objecten', metric_unit: 'objecten', metric_value: 8,
        aggregation_method: 'count', feature_count: 8, is_estimate: false,
        metrics: [{ metric_key: 'area', metric_label: 'Oppervlakte', metric_unit: 'ha',
          metric_value: 1.5, aggregation_method: 'sum', is_estimate: false }],
      },
    }
    render(<ThemeMeasurementDetails dataset={dataset} result={result} />)
    const toggle = screen.getByRole('button', { name: 'Meetdetails voor SIGEC 2025' })
    expect(screen.queryByText('CULT_NOM')).toBeNull()
    fireEvent.click(toggle)
    for (const label of ['SPW · SIGEC', 'waarneming 2025', '1,5 ha', '2 van 8 objecten in de voorvertoning', 'CULT_NOM', 'Blé']) {
      expect(screen.getByText(label)).toBeTruthy()
    }
    expect(screen.queryByText('Orge')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Volgende' }))
    expect(screen.getByText('Orge')).toBeTruthy()
    fireEvent.click(toggle)
    expect(screen.queryByText('CULT_NOM')).toBeNull()
  })
})
