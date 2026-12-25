import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { usePanelPreference } from './usePanelPreference'

describe('usePanelPreference', () => {
  afterEach(() => window.localStorage.clear())

  it('uses the default until a choice is stored', () => {
    const { result } = renderHook(() => usePanelPreference('themaPaneelIngeklapt', false))
    expect(result.current[0]).toBe(false)
  })

  it('keeps a collapsed panel collapsed after a reload', () => {
    const first = renderHook(() => usePanelPreference('themaPaneelIngeklapt', false))
    act(() => first.result.current[1](true))
    expect(first.result.current[0]).toBe(true)
    first.unmount()

    const second = renderHook(() => usePanelPreference('themaPaneelIngeklapt', false))
    expect(second.result.current[0]).toBe(true)
  })

  it('ignores an unreadable stored value', () => {
    window.localStorage.setItem('geointel.werkbank.themaPaneelIngeklapt', 'misschien')
    const { result } = renderHook(() => usePanelPreference('themaPaneelIngeklapt', false))
    expect(result.current[0]).toBe(false)
  })
})
