import { describe, expect, it } from 'vitest'
import {
  COVERAGE_RESPONSE_BUDGET_MS,
  MAP_ANALYSIS_BUDGET_MS,
  exceedsPerformanceBudget,
  formatPerformanceDuration,
} from './performanceBudget'

describe('release performance budgets', () => {
  it('keeps coverage stricter than complete map analysis', () => {
    expect(COVERAGE_RESPONSE_BUDGET_MS).toBe(4_000)
    expect(MAP_ANALYSIS_BUDGET_MS).toBe(15_000)
  })

  it('only marks completed work above its budget as slow', () => {
    expect(exceedsPerformanceBudget(null, 4_000)).toBe(false)
    expect(exceedsPerformanceBudget(4_000, 4_000)).toBe(false)
    expect(exceedsPerformanceBudget(4_001, 4_000)).toBe(true)
  })

  it('formats timings for compact operator feedback', () => {
    expect(formatPerformanceDuration(null)).toBeNull()
    expect(formatPerformanceDuration(238)).toBe('238 ms')
    expect(formatPerformanceDuration(1_250)).toBe('1,3 s')
  })
})
