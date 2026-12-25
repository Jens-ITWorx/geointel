import { Contrast, Pause, Play } from 'lucide-react'
import { useLayoutEffect, useState } from 'react'

type Preference = 'motion' | 'contrast'

function useDisplayPreference(name: Preference, defaultValue: boolean) {
  const key = `geointel.atlas.${name}`
  const [enabled, setEnabled] = useState(() => {
    try {
      const saved = window.localStorage.getItem(key)
      if (saved === 'on' || saved === 'off') return saved === 'on'
    } catch { /* Private window. */ }
    return defaultValue
  })

  useLayoutEffect(() => {
    document.body.dataset[name] = enabled ? 'on' : 'off'
  }, [enabled, name])

  function toggle() {
    setEnabled(!enabled)
    try {
      window.localStorage.setItem(key, enabled ? 'off' : 'on')
    } catch { /* The preference still applies in this window. */ }
  }
  return [enabled, toggle] as const
}

export function DisplayControls() {
  const [motion, toggleMotion] = useDisplayPreference('motion', !window.matchMedia?.('(prefers-reduced-motion: reduce)').matches)
  const [contrast, toggleContrast] = useDisplayPreference('contrast', false)
  return (
    <div className="atlas-display" role="group" aria-label="Weergave">
      <button type="button" aria-label="Beweging" aria-pressed={motion} onClick={toggleMotion}
        title={motion ? 'Beweging uitschakelen' : 'Beweging inschakelen'}>
        {motion ? <Pause aria-hidden="true" /> : <Play aria-hidden="true" />}
        <span>Beweging {motion ? 'aan' : 'uit'}</span>
      </button>
      <button type="button" aria-label="Hoog contrast" title="Hoog contrast" aria-pressed={contrast} onClick={toggleContrast}>
        <Contrast aria-hidden="true" /><span>Hoog contrast {contrast ? 'aan' : 'uit'}</span>
      </button>
    </div>
  )
}
