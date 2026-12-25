import { useEffect, useMemo, useState } from 'react'
import { externalApi } from '../services/api'
import type { CoverageResolveResponse, VectorSelectionBBox } from '../types'
import {
  COVERAGE_RESPONSE_BUDGET_MS,
  exceedsPerformanceBudget,
} from '../lib/performanceBudget'

interface CoverageResolverOptions {
  projectId: string | null
  areaId?: string
  bbox: VectorSelectionBBox | null
}

export function useCoverageResolver({ projectId, areaId, bbox }: CoverageResolverOptions) {
  const minx = bbox?.min_x
  const miny = bbox?.min_y
  const maxx = bbox?.max_x
  const maxy = bbox?.max_y
  const request = useMemo(() => (
    projectId && minx !== undefined && miny !== undefined && maxx !== undefined && maxy !== undefined
      ? { projectId, areaId, bbox: { minx, miny, maxx, maxy } }
      : null
  ), [projectId, areaId, minx, miny, maxx, maxy])
  const [settled, setSettled] = useState<{
    request: NonNullable<typeof request>
    coverage: CoverageResolveResponse | null
    error: string | null
    duration: number
  } | null>(null)

  useEffect(() => {
    if (!request) return
    let cancelled = false
    const timer = window.setTimeout(async () => {
      const startedAt = Date.now()
      let coverage: CoverageResolveResponse | null = null
      let error: string | null = null
      try {
        coverage = await externalApi.resolveCoverage(request)
      } catch (cause) {
        error = cause instanceof Error ? cause.message : 'Dekking kon niet worden bepaald'
      }
      if (!cancelled) {
        setSettled({ request, coverage, error, duration: Date.now() - startedAt })
      }
    }, 250)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [request])

  // Effects run after render. Compare the full request, not just its envelope:
  // a saved polygon and a free rectangle can have identical bounds.
  const current = settled?.request === request ? settled : null
  const coverageDurationMs = current?.duration ?? null
  return {
    coverage: current?.coverage ?? null,
    loadingCoverage: request !== null && current === null,
    coverageError: current?.error ?? null,
    coverageDurationMs,
    coverageBudgetExceeded: exceedsPerformanceBudget(
      coverageDurationMs,
      COVERAGE_RESPONSE_BUDGET_MS,
    ),
  }
}
