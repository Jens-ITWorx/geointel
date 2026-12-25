import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { TemporalObservation } from '../../types'
import { TemporalTrendChart } from './TemporalTrendChart'

function observation(day: number, value?: number, unit = 'ha'): TemporalObservation {
  return {
    dataset: { id: String(day), name: `Bron ${day}`, observed_at: `2025-01-0${day}T00:00:00Z` },
    metrics: value === undefined ? [] : [{
      metric_key: 'area', value, unit, label: 'Oppervlakte', aggregation_method: 'sum', is_estimate: day === 2,
    }],
  }
}

afterEach(() => cleanup())

describe('TemporalTrendChart', () => {
  const timeline = [observation(5, 24), observation(1, 0), observation(2, 8.5)]

  it('orders measurements by date, spaces actual intervals proportionally and inspects the nearest measurement', () => {
    render(<TemporalTrendChart timeline={timeline} metricKey="area" />)
    const slider = screen.getByRole('slider', { name: 'Meetmoment voor Oppervlakte' })
    expect(slider.getAttribute('aria-valuetext')).toContain('24 ha, Bron 5')
    expect(slider.querySelector('circle:nth-of-type(2)')?.getAttribute('cx')).toBe('27%')
    vi.spyOn(slider, 'getBoundingClientRect').mockReturnValue(new DOMRect(100, 0, 200, 125))
    fireEvent(slider, new MouseEvent('pointermove', { bubbles: true, clientX: 153 }))
    expect(slider.getAttribute('aria-valuetext')).toContain('8,5 ha · schatting, Bron 2')
    expect(slider.querySelector('.atlas-trend-guides line')?.getAttribute('x1')).toBe('27%')
    fireEvent(slider, new MouseEvent('pointerdown', { bubbles: true, clientX: 100 }))
    expect(slider.getAttribute('aria-valuetext')).toContain('0 ha, Bron 1')
  })

  it('supports arrow and endpoint navigation and never reads outside the series', () => {
    render(<TemporalTrendChart timeline={timeline} metricKey="area" />)
    const slider = screen.getByRole('slider')
    slider.focus()
    for (const [key, index] of [['ArrowLeft', 2], ['Home', 1], ['ArrowDown', 1], ['ArrowRight', 2], ['End', 3], ['ArrowUp', 3]]) {
      fireEvent.keyDown(slider, { key })
      expect(slider.getAttribute('aria-valuenow')).toBe(String(index))
    }
    expect(document.activeElement).toBe(slider)
  })

  it('preserves gaps and plots a constant series at its midline', () => {
    const data = [observation(1, 0), observation(2), observation(3, 0), observation(4, 0)]
    render(<TemporalTrendChart timeline={data} metricKey="area" />)
    const slider = screen.getByRole('slider')
    expect(slider.getAttribute('aria-valuemax')).toBe('3')
    expect(slider.querySelectorAll('.atlas-trend-segment')).toHaveLength(1)
    expect(slider.querySelector('circle')?.getAttribute('cy')).toBe('50%')
  })

  it('omits a trend without two comparable, dated readings', () => {
    const { rerender } = render(<TemporalTrendChart timeline={[]} metricKey="area" />)
    for (const invalid of [observation(2), observation(2, NaN), observation(2, 33, 'km²'), observation(1, 42)]) {
      rerender(<TemporalTrendChart timeline={[observation(1, 0), invalid]} metricKey="area" />)
      expect(screen.queryByRole('slider')).toBeNull()
    }
  })
})
