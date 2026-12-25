import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ArrowLeft, ChartLine, Database, Eye, EyeOff, Menu, SquareDashedMousePointer, X, type LucideIcon } from 'lucide-react'
import { login, loginAsGuest, type AuthSession } from '../../services/api/auth'
import { formatAuthError } from '../../lib/authError'
import '../../styles/landing.css'
import { GeoIntelMark } from '../brand/GeoIntelBrand'
import { ItWorxSignature } from '../brand/ItWorxSignature'
import { LandingProjectStory } from './LandingProjectStory'
import { DisplayControls } from '../shell/DisplayControls'

interface LandingPageProps {
  onAuthenticated: (session: AuthSession) => void
  serviceError?: string | null
  guestAccessEnabled?: boolean
  authentikEnabled?: boolean
}

const capabilities: Array<[LucideIcon, string, string]> = [
  [SquareDashedMousePointer, 'Eén kaart als werkruimte', 'Kies een gemeente of teken zelf een gebied op de kaart en werk van daaruit verder.'],
  [Database, 'Bronnen blijven herkenbaar', 'Bij elk cijfer staan de bronhouder, het meetmoment, de dekking en de beperkingen.'],
  [ChartLine, 'Toestand en evolutie', 'Meet bebouwing, landbedekking, bodem, natuur en water zoals ze nu zijn, of vergelijk twee meetmomenten.'],
]

export function LandingPage({
  onAuthenticated,
  serviceError = null,
  guestAccessEnabled = false,
  authentikEnabled = false,
}: LandingPageProps): JSX.Element {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [pendingAction, setPendingAction] = useState<'operator' | 'guest' | null>(null)
  const [authError, setAuthError] = useState<string | null>(null)
  const [showPassword, setShowPassword] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const [loginOpen, setLoginOpen] = useState(false)
  const usernameRef = useRef<HTMLInputElement | null>(null)
  const loginButtonRef = useRef<HTMLButtonElement | null>(null)
  const busy = pendingAction !== null

  useEffect(() => {
    document.body.classList.add('landing-body')
    return () => document.body.classList.remove('landing-body')
  }, [])

  useEffect(() => {
    const query = new URLSearchParams(window.location.search)
    if (query.get('authentik') !== 'error') return
    setLoginOpen(true)
    setAuthError('Aanmelden via Authentik is niet gelukt. Probeer opnieuw of gebruik de lokale operatorlogin.')
    query.delete('authentik')
    const suffix = query.toString()
    window.history.replaceState(null, '', `${window.location.pathname}${suffix ? `?${suffix}` : ''}${window.location.hash}`)
  }, [])

  const submitLogin = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setPendingAction('operator')
    setAuthError(null)
    try {
      onAuthenticated(await login(username.trim(), password))
    } catch (error) {
      setAuthError(formatAuthError(error, 'Aanmelden is momenteel niet gelukt. Controleer de verbinding en probeer opnieuw.'))
    } finally {
      setPendingAction(null)
    }
  }

  const submitGuestLogin = async () => {
    setPendingAction('guest')
    setAuthError(null)
    try {
      onAuthenticated(await loginAsGuest())
    } catch (error) {
      setAuthError(formatAuthError(error, 'De gastdemo kon niet worden voorbereid. Probeer het over enkele ogenblikken opnieuw.'))
    } finally {
      setPendingAction(null)
    }
  }

  const openLogin = () => {
    setMenuOpen(false)
    setAuthError(null)
    setLoginOpen(true)
    window.requestAnimationFrame(() => usernameRef.current?.focus())
  }

  const closeLogin = () => {
    setAuthError(null)
    setLoginOpen(false)
    window.requestAnimationFrame(() => loginButtonRef.current?.focus())
  }

  useEffect(() => {
    if (!menuOpen) return
    const dismissMenu = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return
      setMenuOpen(false)
      document.querySelector<HTMLButtonElement>('.landing-menu-toggle')?.focus()
    }
    document.addEventListener('keydown', dismissMenu)
    return () => document.removeEventListener('keydown', dismissMenu)
  }, [menuOpen])

  const message = authError ? (
    <p className="landing-login-error" role="alert">{authError}</p>
  ) : serviceError ? (
    // Zolang de bezoeker niets geprobeerd heeft, is dit een mededeling en geen fout.
    <p className="landing-login-note">{serviceError}</p>
  ) : null

  return (
    <div className="landing-page">
      <a className="landing-skip-link" href="#login-panel" onClick={openLogin}>Ga naar toegang</a>

      <main id="top">
        <section className="landing-hero" aria-labelledby="landing-title">
          <header className="landing-header">
            <a className="landing-brand" href="#top" aria-label="GeoIntel startpagina">
              <GeoIntelMark className="landing-brand-mark" />
              <strong>GeoIntel</strong>
            </a>

            <button
              className="landing-menu-toggle"
              type="button"
              aria-label={menuOpen ? 'Navigatie sluiten' : 'Navigatie openen'}
              aria-expanded={menuOpen}
              aria-controls="landing-navigation"
              onClick={() => setMenuOpen((current) => !current)}
            >
              {menuOpen ? <X aria-hidden="true" /> : <Menu aria-hidden="true" />}
            </button>

            <div className={menuOpen ? 'landing-header-actions landing-nav-open' : 'landing-header-actions'}>
              <nav id="landing-navigation" className="landing-nav" aria-label="Landingspagina">
                <a href="#mogelijkheden" onClick={() => setMenuOpen(false)}>Mogelijkheden</a>
                <a href="#werkproces" onClick={() => setMenuOpen(false)}>Werkproces</a>
                <a href="#kwaliteit" onClick={() => setMenuOpen(false)}>Kwaliteit</a>
              </nav>
              <DisplayControls />
            </div>
            <button ref={loginButtonRef} className="landing-header-login" type="button" onClick={openLogin} disabled={busy}>
              Inloggen
            </button>
          </header>

          <div className="landing-hero-body">
          <div className={loginOpen ? 'landing-sheet landing-sheet-login' : 'landing-sheet'} id="login-panel">
            <h1 id="landing-title">{loginOpen ? 'Inloggen bij GeoIntel' : 'Gebiedsanalyse met officiële bronnen'}</h1>

            {loginOpen ? (
              <form onSubmit={submitLogin} aria-label="Inloggen" aria-busy={pendingAction === 'operator'}>
                {authentikEnabled ? (
                  <>
                    <a className="landing-secondary-action landing-authentik-submit" href="/api/v1/auth/authentik/start">Aanmelden met Authentik</a>
                    <p className="landing-access-divider">Of met een lokaal operatoraccount</p>
                  </>
                ) : null}
                <label htmlFor="login-username">Gebruikersnaam</label>
                <input
                  ref={usernameRef}
                  id="login-username"
                  name="username"
                  type="text"
                  autoComplete="username"
                  value={username}
                  onChange={(event) => setUsername(event.target.value)}
                  disabled={busy}
                  required
                />

                <label htmlFor="login-password">Wachtwoord</label>
                <div className="landing-password-field">
                  <input
                    id="login-password"
                    name="password"
                    type={showPassword ? 'text' : 'password'}
                    autoComplete="current-password"
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    disabled={busy}
                    required
                  />
                  <button
                    type="button"
                    aria-label={showPassword ? 'Wachtwoord verbergen' : 'Wachtwoord tonen'}
                    aria-pressed={showPassword}
                    onClick={() => setShowPassword((current) => !current)}
                    disabled={busy}
                  >
                    {showPassword ? <EyeOff aria-hidden="true" /> : <Eye aria-hidden="true" />}
                  </button>
                </div>

                {message}

                <div className="landing-form-actions">
                  <button className="landing-primary-action" type="submit" disabled={busy || !username.trim() || !password}>
                    {pendingAction === 'operator' ? 'Bezig met inloggen…' : 'Inloggen'}
                  </button>
                  <button className="landing-text-action" type="button" onClick={closeLogin} disabled={busy}>
                    <ArrowLeft aria-hidden="true" /> Terug
                  </button>
                </div>
              </form>
            ) : (
              <>
                <p className="landing-lead">
                  Kies een gebied in België en GeoIntel meet bebouwing, bodem, natuur en water, met de officiële bron en het meetmoment bij elk cijfer.
                </p>
                {message}
                <div className="landing-actions">
                  {guestAccessEnabled ? (
                    <button className="landing-primary-action" type="button" onClick={submitGuestLogin} disabled={busy}>
                      {pendingAction === 'guest' ? 'Demo wordt voorbereid…' : 'Verken als gast'}
                    </button>
                  ) : (
                    <button className="landing-primary-action" type="button" onClick={openLogin}>Open de workbench</button>
                  )}
                  <a className="landing-secondary-action" href="#mogelijkheden">Bekijk de mogelijkheden</a>
                </div>
                {guestAccessEnabled ? <p className="landing-hint">De gastdemo is een tijdelijke sessie zonder account.</p> : null}
              </>
            )}
          </div>

          <figure className="landing-product">
            <img
              src="/portfolio/geointel-werkbank.webp"
              width={1440}
              height={900}
              alt="De werkbank van GeoIntel: een getekende rechthoek in Geel, met rechts de bebouwde grondoppervlakte, het aandeel van de selectie en de bron."
            />
          </figure>
          </div>
        </section>

        <section className="landing-capabilities" id="mogelijkheden" aria-labelledby="capabilities-title">
          <h2 id="capabilities-title">Wat u ermee meet</h2>
          <div className="landing-capability-grid">
            {capabilities.map(([Icon, title, description]) => (
              <div key={title} className="landing-capability">
                <span className="landing-capability-icon"><Icon aria-hidden="true" /></span>
                <h3>{title}</h3>
                <p>{description}</p>
              </div>
            ))}
          </div>
        </section>

        <LandingProjectStory />

        <section className="landing-quality" id="kwaliteit" aria-labelledby="quality-title">
          <div className="landing-quality-inner">
            <h2 id="quality-title">AI-resultaten blijven kandidaten tot ze gecontroleerd zijn</h2>
            <p>
              Modelversie, betrouwbaarheid en referentiedata blijven zichtbaar. Ontbreekt een model of een bron,
              dan zegt GeoIntel dat, in plaats van een resultaat te tonen waarop u niet kunt bouwen.
            </p>
          </div>
        </section>
      </main>

      <footer className="landing-footer">
        <div className="landing-brand">
          <GeoIntelMark className="landing-brand-mark" />
          <strong>GeoIntel</strong>
        </div>
        <ItWorxSignature />
        <p>© {new Date().getFullYear()} GeoIntel. Kaartgegevens © OpenStreetMap-bijdragers.</p>
      </footer>
    </div>
  )
}
