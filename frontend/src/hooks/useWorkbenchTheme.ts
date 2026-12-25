import { useCallback, useEffect, useState } from 'react'

export type WorkbenchTheme = 'dark' | 'light'

const OPSLAGSLEUTEL = 'geointel.workbench-theme.v1'

/**
 * De werkstand van de werkbank.
 *
 * Licht is de standaard: de werkbank is opgezet als een kaartblad, met de kaart
 * als kleurrijkste vlak. Donker blijft een bewuste keuze voor wie 's avonds of
 * in een donkere ruimte werkt.
 *
 * De keuze wordt per browser bewaard. Het voorkeurssignaal van het
 * besturingssysteem telt niet mee, zodat iedereen hetzelfde vertrekpunt krijgt.
 */
function beginwaarde(): WorkbenchTheme {
  if (typeof window === 'undefined') return 'light'
  try {
    const bewaard = window.localStorage.getItem(OPSLAGSLEUTEL)
    if (bewaard === 'light' || bewaard === 'dark') return bewaard
  } catch {
    // Privémodus of geblokkeerde opslag: dan geldt gewoon de standaard.
  }
  return 'light'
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
