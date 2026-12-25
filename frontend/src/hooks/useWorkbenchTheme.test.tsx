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

  it('begint licht, zoals een gedrukt kaartblad', () => {
    const { result } = renderHook(() => useWorkbenchTheme())
    expect(result.current.theme).toBe('light')
    expect(document.body.dataset.theme).toBe('light')
  })

  it('schakelt om en zet het attribuut op body', () => {
    const { result } = renderHook(() => useWorkbenchTheme())
    act(() => result.current.toggleTheme())
    expect(result.current.theme).toBe('dark')
    expect(document.body.dataset.theme).toBe('dark')

    act(() => result.current.toggleTheme())
    expect(result.current.theme).toBe('light')
    expect(document.body.dataset.theme).toBe('light')
  })

  it('onthoudt de keuze voor een volgende sessie', () => {
    const eerste = renderHook(() => useWorkbenchTheme())
    act(() => eerste.result.current.toggleTheme())
    eerste.unmount()

    expect(window.localStorage.getItem(SLEUTEL)).toBe('dark')

    const tweede = renderHook(() => useWorkbenchTheme())
    expect(tweede.result.current.theme).toBe('dark')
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
      expect(result.current.theme).toBe('dark')
    } finally {
      window.localStorage.setItem = origineel
    }
  })
})
