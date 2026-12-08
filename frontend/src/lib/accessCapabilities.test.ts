import { describe, expect, it } from 'vitest'

import { getWorkbenchAccessCapabilities } from './accessCapabilities'

describe('workbench access capabilities', () => {
  it('keeps the complete analysis journey available to the demo', () => {
    const guest = getWorkbenchAccessCapabilities('guest')

    expect(guest).toMatchObject({
      analyzePersistedData: true,
      selectModels: true,
      runQualityChecks: true,
      exportResults: true,
      acquireSources: true,
      writeDerivedDatasets: true,
      runChangeDetection: true,
    })
  })

  it('does not advertise operator-only mutations to a demo session', () => {
    const guest = getWorkbenchAccessCapabilities('guest')

    expect(guest).toMatchObject({
      manageWorkspace: false,
      manageModels: false,
      reviewEvidence: false,
    })
  })

  it('keeps local open mode and an operator fully capable', () => {
    expect(getWorkbenchAccessCapabilities('open')).toEqual(getWorkbenchAccessCapabilities('operator'))
    expect(Object.values(getWorkbenchAccessCapabilities('operator')).every(Boolean)).toBe(true)
  })
})
