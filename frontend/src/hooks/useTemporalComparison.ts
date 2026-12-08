import { useEffect, useRef, useState } from 'react'
import { formatError } from '../lib/formatError'
import { temporalApi } from '../services/api/temporal'
import type { TemporalComparisonResponse, VectorSelectionBBox } from '../types'

export function useTemporalComparison(selectedProjectId: string | null) {
  const [temporalComparison, setTemporalComparison] = useState<TemporalComparisonResponse | null>(null)
  const [temporalComparisonLoading, setTemporalComparisonLoading] = useState(false)
  const [temporalComparisonError, setTemporalComparisonError] = useState<string | null>(null)
  const requestSequence = useRef(0)

  useEffect(() => {
    requestSequence.current += 1
    setTemporalComparison(null)
    setTemporalComparisonError(null)
    setTemporalComparisonLoading(false)
  }, [selectedProjectId])

  const clearTemporalComparison = () => {
    requestSequence.current += 1
    setTemporalComparison(null)
    setTemporalComparisonError(null)
    setTemporalComparisonLoading(false)
  }

  const compareTemporalSnapshots = async (
    earlierDatasetId: string,
    laterDatasetId: string,
    bbox: VectorSelectionBBox,
    areaId?: string,
  ): Promise<TemporalComparisonResponse | null> => {
    const sequence = requestSequence.current + 1
    requestSequence.current = sequence
    if (!selectedProjectId) {
      setTemporalComparisonError('Open eerst een project om evoluties te vergelijken.')
      return null
    }
    if (!earlierDatasetId || !laterDatasetId) {
      setTemporalComparisonError('Kies twee meetmomenten uit dezelfde tijdreeks.')
      return null
    }

    setTemporalComparisonLoading(true)
    setTemporalComparisonError(null)
    try {
      const result = await temporalApi.compare(selectedProjectId, {
        earlier_dataset_id: earlierDatasetId,
        later_dataset_id: laterDatasetId,
        bbox,
        area_id: areaId || null,
        preview_limit: 500,
      })
      if (requestSequence.current === sequence) {
        setTemporalComparison(result)
      }
      return result
    } catch (error) {
      if (requestSequence.current === sequence) {
        setTemporalComparison(null)
        setTemporalComparisonError(formatError(error, 'De evolutieanalyse is mislukt.'))
      }
      return null
    } finally {
      if (requestSequence.current === sequence) {
        setTemporalComparisonLoading(false)
      }
    }
  }

  return {
    temporalComparison,
    temporalComparisonLoading,
    temporalComparisonError,
    compareTemporalSnapshots,
    clearTemporalComparison,
  }
}
