import { describe, expect, it } from 'vitest'
import { parsePosition } from './MapTools'

describe('kaartzoekveld', () => {
  it('zet lokale GPS-invoer om naar de volgorde van MapLibre', () => {
    expect(parsePosition('51.16, 4.98')).toEqual([4.98, 51.16])
    expect(parsePosition('51.16 4.98')).toEqual([4.98, 51.16])
  })

  it('onderscheidt een adres en postcode van een GPS-positie', () => {
    expect(parsePosition('2440')).toBeNull()
    expect(parsePosition('Markt 1, Geel')).toBeNull()
    expect(() => parsePosition('2440, 5')).toThrow()
  })
})
