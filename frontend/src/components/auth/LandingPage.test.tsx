import { cleanup, render } from '@testing-library/react'
import { fireEvent, screen, waitFor, within } from '@testing-library/dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { LandingPage } from './LandingPage'
import { login, loginAsGuest } from '../../services/api/auth'

vi.mock('../../services/api/auth', () => ({
  login: vi.fn(),
  loginAsGuest: vi.fn(),
}))

const operatorSession = {
  authentication_required: true,
  authenticated: true,
  username: 'operator',
  expires_at: '2026-07-27T20:00:00Z',
  role: 'operator' as const,
  guest_access_enabled: true,
  authentik_enabled: false,
  guest_project_id: null,
}

const guestSession = {
  authentication_required: true,
  authenticated: true,
  username: 'Gast',
  expires_at: '2026-07-27T20:00:00Z',
  role: 'guest' as const,
  guest_access_enabled: true,
  authentik_enabled: false,
  guest_project_id: '00000000-0000-0000-0000-000000000123',
}

// De knop in de kop verdwijnt niet wanneer het formulier opengaat; binnen het
// formulier is 'Inloggen' de verzendknop.
function openLogin() {
  fireEvent.click(screen.getByRole('button', { name: 'Inloggen' }))
}

function submitLogin() {
  fireEvent.click(within(screen.getByRole('form', { name: 'Inloggen' })).getByRole('button', { name: 'Inloggen' }))
}

describe('LandingPage', () => {
  beforeEach(() => {
    vi.mocked(login).mockReset()
    vi.mocked(loginAsGuest).mockReset()
  })

  afterEach(() => cleanup())

  it('presents the professionalised landing page and submits the operator login', async () => {
    const onAuthenticated = vi.fn()
    vi.mocked(login).mockResolvedValue(operatorSession)
    render(<LandingPage onAuthenticated={onAuthenticated} guestAccessEnabled />)

    expect(screen.getByRole('heading', { level: 1, name: 'Gebiedsanalyse met officiële bronnen' })).toBeTruthy()
    expect(screen.getByRole('img', { name: /werkbank van GeoIntel/ })).toBeTruthy()
    expect(screen.getByRole('img', { name: 'ITWorx.tech' })).toBeTruthy()
    expect(screen.queryByLabelText('Gebruikersnaam')).toBeNull()
    openLogin()
    fireEvent.change(screen.getByLabelText('Gebruikersnaam'), { target: { value: ' operator ' } })
    fireEvent.change(screen.getByLabelText('Wachtwoord'), { target: { value: 'correct' } })
    submitLogin()

    await waitFor(() => expect(login).toHaveBeenCalledWith('operator', 'correct'))
    expect(onAuthenticated).toHaveBeenCalledWith(operatorSession)
  })

  it('opens a guest session without asking for credentials', async () => {
    const onAuthenticated = vi.fn()
    vi.mocked(loginAsGuest).mockResolvedValue(guestSession)
    render(<LandingPage onAuthenticated={onAuthenticated} guestAccessEnabled />)

    fireEvent.click(screen.getByRole('button', { name: 'Verken als gast' }))

    await waitFor(() => expect(loginAsGuest).toHaveBeenCalledOnce())
    expect(login).not.toHaveBeenCalled()
    expect(onAuthenticated).toHaveBeenCalledWith(guestSession)
  })

  it('does not advertise guest access when the runtime has it disabled', () => {
    render(<LandingPage onAuthenticated={vi.fn()} guestAccessEnabled={false} />)

    expect(screen.queryByRole('button', { name: /gast/i })).toBeNull()
    expect(screen.getByRole('button', { name: 'Open de workbench' })).toBeTruthy()
  })

  it('offers Authentik without removing the local operator recovery login', () => {
    render(<LandingPage onAuthenticated={vi.fn()} authentikEnabled />)
    openLogin()

    const authentik = screen.getByRole('link', { name: 'Aanmelden met Authentik' })
    expect(authentik.getAttribute('href')).toBe('/api/v1/auth/authentik/start')
    expect(screen.getByLabelText('Gebruikersnaam')).toBeTruthy()
    expect(screen.getByLabelText('Wachtwoord')).toBeTruthy()
  })

  it('surfaces a useful authentication error without entering the workbench', async () => {
    vi.mocked(login).mockRejectedValue(new Error('Gebruikersnaam of wachtwoord is onjuist.'))
    render(<LandingPage onAuthenticated={vi.fn()} />)
    openLogin()

    fireEvent.change(screen.getByLabelText('Gebruikersnaam'), { target: { value: 'operator' } })
    fireEvent.change(screen.getByLabelText('Wachtwoord'), { target: { value: 'wrong' } })
    submitLogin()

    expect((await screen.findByRole('alert')).textContent).toContain('Gebruikersnaam of wachtwoord is onjuist.')
  })

  it('returns from the login form to the introduction', () => {
    render(<LandingPage onAuthenticated={vi.fn()} guestAccessEnabled />)
    openLogin()
    fireEvent.click(screen.getByRole('button', { name: 'Terug' }))

    expect(screen.queryByLabelText('Gebruikersnaam')).toBeNull()
    expect(screen.getByRole('heading', { level: 1, name: 'Gebiedsanalyse met officiële bronnen' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Verken als gast' })).toBeTruthy()
  })

})
