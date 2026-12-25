import { describe, expect, it } from 'vitest'
import type { DatasetCreateResponse } from '../types'
import { datasetExportBlockReason, datasetStatusLabel } from './datasetCapabilities'

const basis = {
  id: 'd1',
  name: 'Gebouwen',
  dataset_type: 'vector',
  status: 'ready',
  source: 'grb',
  provenance_status: 'complete',
  validation_status: 'passed',
  quarantine_status: 'not_quarantined',
  lineage_status: 'complete',
} as unknown as DatasetCreateResponse

describe('datasetExportBlockReason', () => {
  it('laat een volledig herleidbare dataset toe', () => {
    expect(datasetExportBlockReason(basis)).toBeNull()
  })

  it('weigert testgegevens en onvolledige herkomst, zoals de server', () => {
    expect(datasetExportBlockReason({ ...basis, source: 'fixture' })).toBe('testgegevens zijn alleen voor de kwaliteitscontrole')
    expect(datasetExportBlockReason({ ...basis, provenance_status: 'incomplete' })).toBe('de bronherkomst is onvolledig')
    expect(datasetExportBlockReason({ ...basis, provenance_status: undefined } as unknown as DatasetCreateResponse)).toBe('de bronherkomst is onvolledig')
    expect(datasetExportBlockReason({ ...basis, validation_status: 'pending' } as unknown as DatasetCreateResponse)).toBe('de datavalidatie is niet geslaagd')
  })

  it('noemt een niet-klare dataset in het Nederlands', () => {
    expect(datasetExportBlockReason({ ...basis, status: 'processing' })).toBe('de dataset is nog niet klaar (in verwerking)')
    expect(datasetStatusLabel('failed')).toBe('mislukt')
    expect(datasetStatusLabel('onbekend')).toBe('onbekend')
  })
})
