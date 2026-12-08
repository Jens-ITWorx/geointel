export const COVERAGE_RESPONSE_BUDGET_MS = 4_000
export const MAP_ANALYSIS_BUDGET_MS = 15_000

export function exceedsPerformanceBudget(
  durationMs: number | null,
  budgetMs: number,
): boolean {
  return durationMs !== null && durationMs > budgetMs
}

export function formatPerformanceDuration(durationMs: number | null): string | null {
  if (durationMs === null) return null
  if (durationMs < 1_000) return `${Math.max(1, Math.round(durationMs))} ms`
  return `${(durationMs / 1_000).toLocaleString('nl-BE', {
    maximumFractionDigits: 1,
    minimumFractionDigits: 1,
  })} s`
}
