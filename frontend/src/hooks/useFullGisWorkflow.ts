import { useCallback, useState } from 'react'

import type { DatasetCreateResponse, VectorSelectionBBox } from '../types'

/**
 * The four-step GIS workflow: select, derive, export, check quality.
 *
 * Extracted for its error paths. Every step can fail or return nothing, and
 * each outcome has to leave the operator with a status that says where the
 * chain stopped — a workflow that silently reports "done" after a failed step
 * is the one mistake this panel must not make. Inline in a 3.300-line
 * component none of that was exercised.
 */

export type FullWorkflowMode = 'new' | 'reuse'

export const IDLE_STATUS = 'Klaar om de volledige GIS-werkstroom uit te voeren.'
const STOPPED_STATUS = 'De werkstroom is gestopt.'
const GENERIC_FAILURE = 'De volledige GIS-werkstroom is mislukt.'

interface FullGisWorkflowOptions {
  selectedDataset: DatasetCreateResponse | null | undefined
  latestSelectionDataset: DatasetCreateResponse | null | undefined
  qaReferenceDatasetId: string | null | undefined
  resolveBbox: () => VectorSelectionBBox | null
  resolveAreaId: (bbox: VectorSelectionBBox) => string | undefined
  setSelectionBbox: (bbox: VectorSelectionBBox, areaId?: string) => void
  onRunSelectionExtract: (bbox: VectorSelectionBBox, areaId?: string) => Promise<unknown>
  onDeriveDataset: (bbox: VectorSelectionBBox, areaId?: string) => Promise<DatasetCreateResponse | null>
  onExportSelection: (bbox: VectorSelectionBBox, areaId?: string) => Promise<unknown>
  onRunQa: (dataset: DatasetCreateResponse) => Promise<unknown>
}

export interface FullGisWorkflow {
  running: boolean
  status: string
  error: string | null
  mode: FullWorkflowMode
  setMode: (mode: FullWorkflowMode) => void
  run: () => Promise<void>
}

export function useFullGisWorkflow(options: FullGisWorkflowOptions): FullGisWorkflow {
  const [running, setRunning] = useState(false)
  const [status, setStatus] = useState(IDLE_STATUS)
  const [error, setError] = useState<string | null>(null)
  const [mode, setMode] = useState<FullWorkflowMode>('new')

  const {
    selectedDataset,
    latestSelectionDataset,
    qaReferenceDatasetId,
    resolveBbox,
    resolveAreaId,
    setSelectionBbox,
    onRunSelectionExtract,
    onDeriveDataset,
    onExportSelection,
    onRunQa,
  } = options

  const runReuse = useCallback(async () => {
    if (!latestSelectionDataset) {
      setError('Bewaar eerst een kaartselectie voordat je het laatste resultaat opnieuw gebruikt.')
      return
    }
    if (!qaReferenceDatasetId) {
      setError('Kies eerst een referentielaag voor de kwaliteitscontrole.')
      return
    }
    setRunning(true)
    setError(null)
    try {
      setStatus('Laatste bewaarde resultaatlaag opnieuw controleren...')
      const qaResult = await onRunQa(latestSelectionDataset)
      setStatus(
        qaResult
          ? 'Het laatste bewaarde resultaat is opnieuw gebruikt en gecontroleerd.'
          : 'Het laatste resultaat is gebruikt, maar de kwaliteitscontrole is niet afgerond.',
      )
    } catch (thrown) {
      setError(thrown instanceof Error ? thrown.message : GENERIC_FAILURE)
      setStatus(STOPPED_STATUS)
    } finally {
      setRunning(false)
    }
  }, [latestSelectionDataset, onRunQa, qaReferenceDatasetId])

  const runNew = useCallback(async () => {
    const bbox = resolveBbox()
    if (!selectedDataset || !bbox) {
      setError('Kies een kaartlaag en een werkgebied of laagbegrenzing.')
      return
    }

    setRunning(true)
    setError(null)
    try {
      setStatus('1/4 Bewaarde kaartobjecten selecteren...')
      const areaId = resolveAreaId(bbox)
      setSelectionBbox(bbox, areaId)

      // Each step reports where the chain stopped. A step that returns nothing
      // is a failure, not a reason to continue to the next one.
      const selection = await onRunSelectionExtract(bbox, areaId)
      if (!selection) {
        setError('De ruimtelijke selectie kon niet worden afgerond.')
        setStatus('Stopped at query.')
        return
      }

      setStatus('2/4 Saving derived result dataset...')
      const derived = await onDeriveDataset(bbox, areaId)
      if (!derived) {
        setError('De afgeleide resultaatlaag kon niet worden aangemaakt.')
        setStatus('Stopped at dataset save.')
        return
      }

      setStatus('3/4 Saving GeoJSON export artifact...')
      await onExportSelection(bbox, areaId)

      if (!qaReferenceDatasetId) {
        setStatus('Resultaat en download zijn gereed. Kies een referentielaag om de kwaliteit te controleren.')
        return
      }
      setStatus('4/4 Kwaliteit vergelijken met de gekozen referentielaag...')
      const qaResult = await onRunQa(derived)
      setStatus(
        qaResult
          ? 'De volledige GIS-werkstroom en kwaliteitscontrole zijn afgerond.'
          : 'Resultaat en download zijn gereed; de kwaliteitscontrole is niet afgerond.',
      )
    } catch (thrown) {
      setError(thrown instanceof Error ? thrown.message : GENERIC_FAILURE)
      setStatus(STOPPED_STATUS)
    } finally {
      setRunning(false)
    }
  }, [
    onDeriveDataset,
    onExportSelection,
    onRunQa,
    onRunSelectionExtract,
    qaReferenceDatasetId,
    resolveAreaId,
    resolveBbox,
    selectedDataset,
    setSelectionBbox,
  ])

  const run = useCallback(
    () => (mode === 'reuse' ? runReuse() : runNew()),
    [mode, runNew, runReuse],
  )

  return { running, status, error, mode, setMode, run }
}
