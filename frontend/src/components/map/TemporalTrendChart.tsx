import { useState, type KeyboardEvent, type PointerEvent } from 'react'
import type { TemporalObservation } from '../../types'
import { formatTemporalMetric } from './mapWorkspaceUtils'
import './TemporalTrendChart.css'

interface TemporalTrendChartProps {
  timeline: TemporalObservation[]
  metricKey: string
}

const dateFormat = new Intl.DateTimeFormat('nl-BE', { dateStyle: 'medium', timeZone: 'UTC' })

function buildPoints(timeline: TemporalObservation[], metricKey: string) {
  const snapshots = timeline.map(({ dataset, metrics }) => ({
    dataset,
    time: Date.parse(dataset.observed_at),
    metric: metrics.find((item) => item.metric_key === metricKey),
  })).filter((item) => Number.isFinite(item.time)).sort((a, b) => a.time - b.time)

  // Keep the original position so a missing metric interrupts the line.
  const readings = snapshots.flatMap(({ dataset, time, metric }, position) =>
    metric && Number.isFinite(metric.value) ? [{ dataset, time, metric, position }] : [],
  )
  if (readings.length < 2) return []
  const first = readings[0]
  const duration = readings[readings.length - 1].time - first.time
  if (!duration || readings.some(({ metric }) =>
    metric.unit !== first.metric.unit || metric.aggregation_method !== first.metric.aggregation_method,
  )) return []

  const values = readings.map(({ metric }) => metric.value)
  const min = Math.min(...values)
  const max = Math.max(...values)
  return readings.map((reading) => ({
    ...reading,
    x: 4 + 92 * (reading.time - first.time) / duration,
    y: max === min ? 50 : 88 - 76 * (reading.metric.value - min) / (max - min),
  }))
}

export function TemporalTrendChart({ timeline, metricKey }: TemporalTrendChartProps): JSX.Element | null {
  const [selectedId, setSelectedId] = useState<string>()
  const points = buildPoints(timeline, metricKey)
  if (!points.length) return null

  const last = points.length - 1
  const selectedIndex = points.findIndex(({ dataset }) => dataset.id === selectedId)
  const index = selectedIndex < 0 ? last : selectedIndex
  const active = points[index]
  const date = dateFormat.format(active.time)
  const value = formatTemporalMetric(active.metric.value, active.metric.unit)
  const estimate = active.metric.is_estimate ? ' · schatting' : ''

  function inspect(event: PointerEvent<HTMLDivElement>) {
    const { left, width } = event.currentTarget.getBoundingClientRect()
    if (!width) return
    const x = (event.clientX - left) * 100 / width
    const closest = points.reduce((nearest, point) =>
      Math.abs(point.x - x) < Math.abs(nearest.x - x) ? point : nearest,
    )
    setSelectedId(closest.dataset.id)
  }

  function navigate(event: KeyboardEvent<HTMLDivElement>) {
    let next = index
    switch (event.key) {
      case 'ArrowLeft':
      case 'ArrowDown': next--; break
      case 'ArrowRight':
      case 'ArrowUp': next++; break
      case 'Home': next = 0; break
      case 'End': next = last; break
      default: return
    }
    event.preventDefault()
    setSelectedId(points[Math.max(0, Math.min(last, next))].dataset.id)
  }

  return (
    <div className="atlas-trend">
      <div className="atlas-trend-heading">
        <span>{active.metric.label}</span>
        <span>{points.length} meetmomenten</span>
      </div>
      <div className="atlas-trend-reading">
        <strong>{value}</strong>
        <span>{date}{estimate}</span>
      </div>
      <div
        className="atlas-trend-plot"
        role="slider"
        tabIndex={0}
        aria-label={`Meetmoment voor ${active.metric.label}`}
        aria-valuemin={1}
        aria-valuemax={points.length}
        aria-valuenow={index + 1}
        aria-valuetext={`${date}, ${value}${estimate}, ${active.dataset.name}`}
        onKeyDown={navigate}
        onPointerMove={inspect}
        onPointerDown={inspect}
      >
        <svg width="100%" height="100%" aria-hidden="true">
          {[12, 50, 88].map((y) => (
            <line key={y} x1="4%" x2="96%" y1={`${y}%`} y2={`${y}%`} />
          ))}
          {points.map((point, i) => {
            const previous = points[i - 1]
            return previous && point.position === previous.position + 1 ? (
              <line
                className="atlas-trend-segment" key={point.dataset.id}
                x1={`${previous.x}%`} x2={`${point.x}%`} y1={`${previous.y}%`} y2={`${point.y}%`}
              />
            ) : null
          })}
          <g className="atlas-trend-guides">
            <line x1={`${active.x}%`} x2={`${active.x}%`} y1="0%" y2="100%" />
            <line x1="0%" x2="100%" y1={`${active.y}%`} y2={`${active.y}%`} />
          </g>
          {points.map((point) => (
            <circle key={point.dataset.id} cx={`${point.x}%`} cy={`${point.y}%`} r="3" />
          ))}
          <circle className="atlas-trend-active" cx={`${active.x}%`} cy={`${active.y}%`} r="5" />
        </svg>
      </div>
      <div className="atlas-trend-dates">
        <span>{dateFormat.format(points[0].time)}</span>
        <span>{dateFormat.format(points[last].time)}</span>
      </div>
      <div className="atlas-trend-source">Bron · {active.dataset.name}</div>
    </div>
  )
}
