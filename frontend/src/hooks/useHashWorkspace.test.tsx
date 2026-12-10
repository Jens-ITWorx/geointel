import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { readWorkspaceFromHash, useHashWorkspace } from './useHashWorkspace'

type Key = 'map' | 'data' | 'exports'
const keys = new Set<string>(['map', 'data', 'exports'])
const isKey = (value: string): value is Key => keys.has(value)
const onlyMap = (value: string): value is Key => value === 'map'

function setHash(hash: string) {
  window.history.replaceState(null, '', `/${hash}`)
}

function navigateHash(hash: string) {
  act(() => {
    window.history.pushState(null, '', `/${hash}`)
    window.dispatchEvent(new HashChangeEvent('hashchange'))
  })
}

describe('readWorkspaceFromHash', () => {
  it('accepts #key and #/key, rejects unknown and empty', () => {
    expect(readWorkspaceFromHash('#data', isKey)).toBe('data')
    expect(readWorkspaceFromHash('#/exports', isKey)).toBe('exports')
    expect(readWorkspaceFromHash('#nope', isKey)).toBeNull()
    expect(readWorkspaceFromHash('', isKey)).toBeNull()
    expect(readWorkspaceFromHash('#', isKey)).toBeNull()
  })
})

describe('useHashWorkspace', () => {
  beforeEach(() => setHash(''))
  afterEach(() => setHash(''))

  it('starts from the fallback and writes it to the hash without a history entry', () => {
    const before = window.history.length
    const { result } = renderHook(() => useHashWorkspace<Key>('map', isKey))
    expect(result.current[0]).toBe('map')
    expect(window.location.hash).toBe('#map')
    expect(window.history.length).toBe(before)
  })

  it('opens a deep link from the initial hash', () => {
    setHash('#exports')
    const { result } = renderHook(() => useHashWorkspace<Key>('map', isKey))
    expect(result.current[0]).toBe('exports')
  })

  it('ignores an unknown key in the initial hash and replaces it with the fallback', () => {
    setHash('#bogus')
    const { result } = renderHook(() => useHashWorkspace<Key>('map', isKey))
    expect(result.current[0]).toBe('map')
    expect(window.location.hash).toBe('#map')
  })

  it('pushes a history entry when the workspace changes', () => {
    const { result } = renderHook(() => useHashWorkspace<Key>('map', isKey))
    const before = window.history.length
    act(() => result.current[1]('data'))
    expect(result.current[0]).toBe('data')
    expect(window.location.hash).toBe('#data')
    expect(window.history.length).toBe(before + 1)
  })

  it('follows hashchange (back/forward, typed URLs) and ignores unknown keys', () => {
    const { result } = renderHook(() => useHashWorkspace<Key>('map', isKey))
    navigateHash('#exports')
    expect(result.current[0]).toBe('exports')
    navigateHash('#unknown')
    expect(result.current[0]).toBe('exports')
    expect(window.location.hash).toBe('#exports')
  })

  it('respects a narrower allow-list (guest mode)', () => {
    setHash('#data')
    const { result } = renderHook(() => useHashWorkspace<Key>('map', onlyMap))
    expect(result.current[0]).toBe('map')
    navigateHash('#exports')
    expect(result.current[0]).toBe('map')
  })

  it('removes its hashchange listener on unmount', () => {
    const { result, unmount } = renderHook(() => useHashWorkspace<Key>('map', isKey))
    unmount()
    navigateHash('#data')
    expect(result.current[0]).toBe('map')
  })
})
