import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import type { Map as GeoMap } from 'maplibre-gl'
import { areasApi } from '../../services/api/areas'
import { MapTools } from './MapTools'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

it('announces location counts and restores focus after Escape', async () => {
  vi.spyOn(areasApi, 'searchLocations').mockResolvedValue([{ label: 'Geel', center: [4.99, 51.16], zoom: 14 }])
  render(<MapTools projectId="demo" map={{} as GeoMap} layers={[]} styles={{ auto: 'Standaard' }}
    active="auto" onStyle={vi.fn()} onReset={vi.fn()} />)
  const field = screen.getByLabelText('Adres, gemeente of coördinaten')
  fireEvent.focus(field)
  fireEvent.change(field, { target: { value: 'Geel' } })
  fireEvent.click(screen.getByText('Zoeken'))
  const hit = await screen.findByText('Geel')
  expect(screen.getByText('1 locatie gevonden.').getAttribute('role')).toBe('status')
  hit.focus()
  fireEvent.keyDown(hit, { key: 'Escape' })
  expect(document.activeElement).toBe(screen.getByLabelText('Locatie zoeken'))
  expect(screen.queryByText('Geel')).toBeNull()
  const layers = screen.getByLabelText('Kaartstijlen')
  fireEvent.click(layers)
  fireEvent.keyDown(screen.getByText('Standaard'), { key: 'Escape' })
  expect(document.activeElement).toBe(layers)
})
