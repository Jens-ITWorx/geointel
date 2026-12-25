import { useCallback, useState } from 'react'

const PREFIX = 'geointel.werkbank.'

function readPreference(key: string, defaultValue: boolean): boolean {
  try {
    const saved = window.localStorage.getItem(PREFIX + key)
    if (saved === 'on' || saved === 'off') return saved === 'on'
  } catch { /* Privévenster: de standaard geldt. */ }
  return defaultValue
}

/**
 * Een aan/uit-voorkeur voor de indeling van de werkbank, zoals een
 * ingeklapt paneel, die bewaard blijft tussen bezoeken.
 */
export function usePanelPreference(key: string, defaultValue: boolean) {
  const [enabled, setEnabledState] = useState(() => readPreference(key, defaultValue))
  const setEnabled = useCallback((next: boolean) => {
    setEnabledState(next)
    try {
      window.localStorage.setItem(PREFIX + key, next ? 'on' : 'off')
    } catch { /* De keuze geldt dan alleen in dit venster. */ }
  }, [key])
  return [enabled, setEnabled] as const
}
