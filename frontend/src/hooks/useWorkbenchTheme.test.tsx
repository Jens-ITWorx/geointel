import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { useWorkbenchTheme } from './useWorkbenchTheme'

const SLEUTEL = 'geointel.workbench-theme.v1'

describe('useWorkbenchTheme', () => {
  beforeEach(() => {
    window.localStorage.clear()
    delete document.body.dataset.theme
  })

  afterEach(() => {
    window.localStorage.clear()
  })

  it('begint donker, ook wanneer het besturingssysteem licht meldt', () => {
    // Browsers melden standaard 'light', ook als de gebruiker nooit iets
    // instelde. Daarop afgaan zou vrijwel iedereen in de lichte werkstand
    // zetten terwijl donker de gekozen richting is.
    const { result } = renderHook(() => useWorkbenchTheme())
    expect(result.current.theme).toBe('dark')
    expect(document.body.dataset.theme).toBe('dark')
  })

  it('schakelt om en zet het attribuut op body', () => {
    const { result } = renderHook(() => useWorkbenchTheme())
    act(() => result.current.toggleTheme())
    expect(result.current.theme).toBe('light')
    expect(document.body.dataset.theme).toBe('light')

    act(() => result.current.toggleTheme())
    expect(result.current.theme).toBe('dark')
    expect(document.body.dataset.theme).toBe('dark')
  })

  it('onthoudt de keuze voor een volgende sessie', () => {
    const eerste = renderHook(() => useWorkbenchTheme())
    act(() => eerste.result.current.toggleTheme())
    eerste.unmount()

    expect(window.localStorage.getItem(SLEUTEL)).toBe('light')

    const tweede = renderHook(() => useWorkbenchTheme())
    expect(tweede.result.current.theme).toBe('light')
  })

  it('blijft werken wanneer opslag geblokkeerd is', () => {
    const origineel = window.localStorage.setItem
    window.localStorage.setItem = () => {
      throw new Error('opslag geweigerd')
    }
    try {
      const { result } = renderHook(() => useWorkbenchTheme())
      act(() => result.current.toggleTheme())
      // Niet kunnen bewaren mag het omschakelen niet blokkeren.
      expect(result.current.theme).toBe('light')
    } finally {
      window.localStorage.setItem = origineel
    }
  })
})
