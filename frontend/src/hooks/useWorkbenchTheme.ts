import { useCallback, useEffect, useState } from 'react'

export type WorkbenchTheme = 'dark' | 'light'

const OPSLAGSLEUTEL = 'geointel.workbench-theme.v1'

/**
 * De werkstand van de werkbank.
 *
 * Donker is de standaard: de werkbank staat tegen luchtbeelden en
 * satellietdata aan, en een lichte schil daarnaast laat de kaart altijd
 * verliezen. Maar donker-alleen is geen antwoord voor wie op een fel verlichte
 * locatie werkt of een scherm deelt met een beamer, dus de keuze blijft.
 *
 * De keuze wordt per browser bewaard. Wie niets kiest krijgt donker. Het
 * voorkeurssignaal van het besturingssysteem telt bewust niet mee: browsers
 * melden standaard 'light', ook als de gebruiker nooit iets ingesteld heeft,
 * en dan zou vrijwel iedereen in de lichte werkstand landen terwijl donker de
 * gekozen richting van dit product is. Licht is een bewuste keuze, geen
 * gevolg van een standaardwaarde elders.
 */
function beginwaarde(): WorkbenchTheme {
  if (typeof window === 'undefined') return 'dark'
  try {
    const bewaard = window.localStorage.getItem(OPSLAGSLEUTEL)
    if (bewaard === 'light' || bewaard === 'dark') return bewaard
  } catch {
    // Privémodus of geblokkeerde opslag: dan geldt gewoon de standaard.
  }
  return 'dark'
}

export function useWorkbenchTheme(): { theme: WorkbenchTheme; toggleTheme: () => void } {
  const [theme, setTheme] = useState<WorkbenchTheme>(beginwaarde)

  useEffect(() => {
    document.body.dataset.theme = theme
    return () => {
      delete document.body.dataset.theme
    }
  }, [theme])

  const toggleTheme = useCallback(() => {
    setTheme((huidig) => {
      const volgend: WorkbenchTheme = huidig === 'dark' ? 'light' : 'dark'
      try {
        window.localStorage.setItem(OPSLAGSLEUTEL, volgend)
      } catch {
        // Niet kunnen bewaren mag het omschakelen niet blokkeren.
      }
      return volgend
    })
  }, [])

  return { theme, toggleTheme }
}
