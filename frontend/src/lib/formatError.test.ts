import { describe, expect, it } from 'vitest'
import { ApiHttpError, statusMessage } from '../services/api/client'
import { errorCode, formatError } from './formatError'

describe('formatError', () => {
  it('toont de melding zonder technische foutcode', () => {
    const error = new ApiHttpError('Dataset niet gevonden.', 'DATASET_NOT_FOUND')
    expect(formatError(error, 'reserve')).toBe('Dataset niet gevonden.')
    expect(errorCode(error)).toBe('DATASET_NOT_FOUND')
  })

  it('vertaalt een browserfout zonder antwoord naar het Nederlands', () => {
    expect(formatError(new TypeError('Failed to fetch'), 'reserve')).toBe(
      'De server is niet bereikbaar. Controleer de verbinding en probeer opnieuw.',
    )
  })

  it('valt terug op de reservetekst zonder foutobject', () => {
    expect(formatError('iets', 'De analyse is mislukt.')).toBe('De analyse is mislukt.')
  })
})

describe('statusMessage', () => {
  it('geeft een Nederlandse zin per status', () => {
    expect(statusMessage(502)).toContain('tijdelijk niet beschikbaar')
    expect(statusMessage(429)).toContain('te veel verzoeken')
    expect(statusMessage(418)).toBe('Het verzoek is mislukt (status 418).')
  })
})
