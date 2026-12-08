import { useEffect, useRef, useState } from 'react'
import { Search } from 'lucide-react'

interface ThemeSearchFieldProps {
  waarde: string
  onChange: (waarde: string) => void
}

/**
 * Het zoekveld boven de themalijst, met zijn eigen invoertoestand.
 *
 * De filterwaarde zelf leeft in het viewmodel van de kaartwerkruimte, dat de
 * hele werkruimte voedt. Rechtstreeks doorgeven betekende dat elke toetsaanslag
 * de volledige boom hertekende, inclusief de kaart: gemeten 33 tot 58 ms per
 * letter met lege data, en dat loopt op zodra er echt bronnen in staan.
 *
 * Wat de gebruiker typt blijft nu hier. Pas als het even stil is gaat de waarde
 * naar boven. Typen voelt daardoor direct, terwijl de lijst een fractie later
 * bijtrekt — wat bij zoeken ook het gewenste gedrag is, want filteren op elke
 * losse letter levert toch geen bruikbaar tussenresultaat.
 */
const STILTE_MS = 160

export function ThemeSearchField({ waarde, onChange }: ThemeSearchFieldProps): JSX.Element {
  const [invoer, setInvoer] = useState(waarde)
  const onChangeRef = useRef(onChange)
  onChangeRef.current = onChange

  // Wordt de waarde van buitenaf gewist (bijvoorbeeld bij een andere
  // werkruimte), dan volgt het veld.
  useEffect(() => {
    setInvoer((huidig) => (huidig === waarde ? huidig : waarde))
  }, [waarde])

  useEffect(() => {
    if (invoer === waarde) return
    const teller = window.setTimeout(() => onChangeRef.current(invoer), STILTE_MS)
    return () => window.clearTimeout(teller)
    // waarde bewust niet in de lijst: die verandert door onze eigen melding.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [invoer])

  return (
    <label className="geo-theme-search">
      <span className="sr-only">Zoek een thema of gegevensbron</span>
      <Search aria-hidden="true" />
      <input
        type="search"
        value={invoer}
        onChange={(event) => setInvoer(event.target.value)}
        placeholder="Zoek thema’s"
      />
    </label>
  )
}
