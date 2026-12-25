import { describe, expect, it } from 'vitest'
import type { SourceStockProductStatus, SourceStockStatus } from '../../types'
import { sourceStockStateLabel, sourceStockTileLabel, sourceStockZones } from './SourceStockPanel'

function status(overrides: Partial<SourceStockStatus> = {}): SourceStockStatus {
  return {
    enabled: true,
    fill_enabled: true,
    cell_size_m: 5000,
    window: { start_hour: 1, end_hour: 6, timezone: 'Europe/Brussels', open: false },
    products: [],
    disk_free_gb: 170,
    min_free_gb: 150,
    active: false,
    paused_reason: null,
    last_tile: null,
    last_tile_at: null,
    last_error: null,
    ...overrides,
  }
}

function product(provider: string, productKey: string, zone: string): SourceStockProductStatus {
  return {
    provider,
    product_key: productKey,
    zone,
    enabled: true,
    max_age_days: 7,
    cell_count: 10,
    ready: 5,
    stale: 0,
    failed: 0,
    missing: 5,
    feature_count: 100,
    stored_bytes: 1000,
    oldest_fetched_at: null,
    newest_fetched_at: null,
  }
}

describe('sourceStockStateLabel', () => {
  it('names the disk guard and the night window', () => {
    expect(sourceStockStateLabel(status({ paused_reason: 'disk_guard' }))).toContain('schijfruimte')
    expect(sourceStockStateLabel(status({ paused_reason: 'outside_window' }))).toBe('wacht op het nachtvenster')
    expect(sourceStockStateLabel(status({ enabled: false }))).toBe('uitgeschakeld')
  })

  it('shows a running fill, also one started outside the night window', () => {
    const running = status({ active: true, paused_reason: 'outside_window', last_tile: 'grb/buildings/e40n41' })
    expect(sourceStockStateLabel(running)).toBe('bezig: Gebouwen (GRB), vak e40n41')
  })

  it('does not call an old tile a running fill', () => {
    expect(sourceStockStateLabel(status({ last_tile: 'grb/buildings/e40n41' }))).toBe('wacht op het nachtvenster')
  })
})

describe('sourceStockTileLabel', () => {
  it('keeps an unknown product readable', () => {
    expect(sourceStockTileLabel('other/product/e1n2')).toBe('other/product, vak e1n2')
  })
})

describe('sourceStockZones', () => {
  it('groups the products per region in the given order', () => {
    const zones = sourceStockZones([
      product('grb', 'buildings', 'flanders'),
      product('official_vector', 'spw_picc_buildings', 'wallonia'),
      product('grb', 'roads', 'flanders'),
    ])
    expect(zones.map((group) => [group.label, group.products.length])).toEqual([['Vlaanderen', 2], ['Wallonië', 1]])
  })
})
