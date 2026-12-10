import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { StatusNotice } from './StatusNotice'

afterEach(cleanup)

describe('StatusNotice', () => {
  it('announces errors assertively with role="alert"', () => {
    render(<StatusNotice kind="error" title="Laden mislukt." message="De server antwoordde niet." />)
    const alert = screen.getByRole('alert')
    expect(alert.textContent).toContain('Laden mislukt.')
    expect(alert.textContent).toContain('De server antwoordde niet.')
    expect(alert.className).toContain('result-state-error')
    expect(alert.getAttribute('aria-live')).toBeNull()
  })

  it('announces loading politely', () => {
    render(<StatusNotice kind="loading" title="Resultaten laden." />)
    const status = screen.getByRole('status')
    expect(status.getAttribute('aria-live')).toBe('polite')
    expect(status.className).toContain('result-state-loading')
    expect(status.getAttribute('data-status-kind')).toBe('loading')
  })

  it('renders empty states without a live region', () => {
    const { container } = render(<StatusNotice kind="empty" title="Nog niets." message="Start een analyse." />)
    const notice = container.firstElementChild as HTMLElement
    expect(notice.getAttribute('role')).toBeNull()
    expect(notice.getAttribute('aria-live')).toBeNull()
    expect(notice.className).toContain('result-state-empty')
    expect(notice.querySelector('strong')?.textContent).toBe('Nog niets.')
    expect(notice.querySelector('p')?.textContent).toBe('Start een analyse.')
  })

  it('renders not_configured as an honest, polite status (never a fake result)', () => {
    render(<StatusNotice kind="not_configured" title="Model niet geconfigureerd." />)
    const status = screen.getByRole('status')
    expect(status.className).toContain('status-notice-not-configured')
    expect(status.className).toContain('result-state-warning')
    expect(status.getAttribute('data-status-kind')).toBe('not_configured')
  })

  it('supports a compact inline variant and extra content', () => {
    render(
      <StatusNotice kind="error" variant="inline" className="extra">
        Code: E42
      </StatusNotice>,
    )
    const alert = screen.getByRole('alert')
    expect(alert.tagName).toBe('P')
    expect(alert.className).toBe('status-notice status-notice-error extra')
    expect(alert.textContent).toBe('Code: E42')
  })

  it('gives inline notices a default tone class when no className is passed', () => {
    render(<StatusNotice kind="error" variant="inline" message="Mislukt" />)
    const alert = screen.getByRole('alert')
    expect(alert.className).toBe('status-notice status-notice-error error')
    expect(alert.className).not.toContain('result-state')
  })

  it('keeps contextual styling with the plain variant', () => {
    const { container } = render(
      <StatusNotice kind="empty" variant="plain" className="feature-extract-empty" title="Geen object geselecteerd" />,
    )
    const notice = container.firstElementChild as HTMLElement
    expect(notice.className).toBe('status-notice status-notice-empty feature-extract-empty')
    expect(notice.querySelector('strong')?.textContent).toBe('Geen object geselecteerd')
  })
})
