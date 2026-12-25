import { useCallback, useEffect, useRef, useState } from 'react'
import { formatError } from '../lib/formatError'
import { temporalEvidenceMatches, type TemporalRequestContext } from '../lib/temporalEvidence'
import { temporalApi } from '../services/api/temporal'
import type { TemporalComparisonResponse, VectorSelectionBBox } from '../types'

type ComparisonState = {
  projectId: string | null
  result?: TemporalComparisonResponse
  error?: string
  loading?: boolean
  request?: TemporalRequestContext
}

export function useTemporalComparison(selectedProjectId: string | null) {
  const [state, setState] = useState<ComparisonState | null>(null)
  const requestSequence = useRef(0)

  useEffect(() => {
    setState(null)
    return () => { requestSequence.current += 1 }
  }, [selectedProjectId])
  const clearTemporalComparison = useCallback(() => {
    requestSequence.current += 1
    setState(null)
  }, [])

  const compareTemporalSnapshots = async (
    earlierDatasetId: string,
    laterDatasetId: string,
    bbox: VectorSelectionBBox,
    areaId?: string,
  ): Promise<TemporalComparisonResponse | null> => {
    const sequence = ++requestSequence.current
    const projectId = selectedProjectId
    if (!projectId) {
      setState({ projectId, error: 'Open eerst een project om evoluties te vergelijken.' })
      return null
    }
    if (!earlierDatasetId || !laterDatasetId || earlierDatasetId === laterDatasetId) {
      setState({ projectId, error: 'Kies twee meetmomenten uit dezelfde tijdreeks.' })
      return null
    }

    // Replacing the result at request start also disables copying or exporting
    // old evidence while the new selection is pending.
    const request = { earlier: earlierDatasetId, later: laterDatasetId, bbox, areaId: areaId || null }
    setState({ projectId, request, loading: true })
    try {
      const result = await temporalApi.compare(projectId, {
        earlier_dataset_id: earlierDatasetId,
        later_dataset_id: laterDatasetId,
        bbox,
        area_id: areaId || null,
        preview_limit: 500,
      })
      if (requestSequence.current !== sequence) return null
      if (!temporalEvidenceMatches(result, earlierDatasetId, laterDatasetId, bbox, areaId)) {
        setState({ projectId, request, error: 'De vergelijking komt niet overeen met de aangevraagde selectie of meetmomenten.' })
        return null
      }
      setState({ projectId, request, result })
      return result
    } catch (error) {
      if (requestSequence.current === sequence) {
        setState({ projectId, request, error: formatError(error, 'De evolutieanalyse is mislukt.') })
      }
      return null
    }
  }

  // Effects run after rendering; do not show evidence from another project
  // even in the first render after changing it.
  const current = state?.projectId === selectedProjectId ? state : null
  return {
    temporalComparison: current?.result ?? null,
    temporalRequest: current?.request ?? null,
    temporalComparisonLoading: current?.loading ?? false,
    temporalComparisonError: current?.error ?? null,
    compareTemporalSnapshots,
    clearTemporalComparison,
  }
}
