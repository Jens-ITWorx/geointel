import { useCallback, useEffect, useRef, useState } from 'react'

/**
 * Houdt de actieve werkruimte gelijk met `location.hash` (`#/kaart` niet,
 * gewoon `#map`, `#data`, ...). Daardoor werken diepe links, de terugknop en
 * vernieuwen zonder een router als afhankelijkheid.
 *
 * Onbekende of niet-toegelaten sleutels in de hash worden genegeerd: dan
 * blijft de huidige (of de standaard) werkruimte staan.
 */
export function readWorkspaceFromHash<K extends string>(
  hash: string,
  isKnown: (value: string) => value is K,
): K | null {
  const value = decodeURIComponent(hash.replace(/^#\/?/, '')).trim()
  return value && isKnown(value) ? value : null
}

export function useHashWorkspace<K extends string>(
  fallback: K,
  isKnown: (value: string) => value is K,
): [K, (next: K) => void] {
  const [workspace, setWorkspaceState] = useState<K>(() => {
    if (typeof window === 'undefined') return fallback
    return readWorkspaceFromHash(window.location.hash, isKnown) ?? fallback
  })

  const currentRef = useRef(workspace)
  useEffect(() => {
    currentRef.current = workspace
  }, [workspace])

  useEffect(() => {
    const onHashChange = () => {
      const next = readWorkspaceFromHash(window.location.hash, isKnown)
      if (next) {
        setWorkspaceState(next)
        return
      }
      // Onbekende sleutel: negeren en de adresbalk terugzetten.
      const url = `${window.location.pathname}${window.location.search}#${currentRef.current}`
      window.history.replaceState(window.history.state, '', url)
    }
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [isKnown])

  // Staat -> hash. Een nieuwe historie-ingang alleen als de hash echt
  // verandert, zodat de terugknop per werkruimte één stap teruggaat.
  useEffect(() => {
    if (readWorkspaceFromHash(window.location.hash, isKnown) === workspace) return
    const url = `${window.location.pathname}${window.location.search}#${workspace}`
    if (readWorkspaceFromHash(window.location.hash, isKnown) === null) {
      // Geen of onbekende hash: de standaard niet als extra stap in de
      // historie zetten, alleen de adresbalk rechtzetten.
      window.history.replaceState(window.history.state, '', url)
    } else {
      window.history.pushState(window.history.state, '', url)
    }
  }, [workspace, isKnown])

  const setWorkspace = useCallback((next: K) => setWorkspaceState(next), [])
  return [workspace, setWorkspace]
}
