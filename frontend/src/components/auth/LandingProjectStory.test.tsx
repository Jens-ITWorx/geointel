import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { LandingProjectStory } from './LandingProjectStory'

afterEach(cleanup)

describe('LandingProjectStory', () => {
  it('moves through the evidence-first project chain', () => {
    render(<LandingProjectStory />)

    expect(screen.getByRole('tabpanel').textContent).toContain('Teken één ruimtelijke vraag')

    fireEvent.click(screen.getByRole('tab', { name: '03 Analyseer' }))

    expect(screen.getByRole('tab', { name: '03 Analyseer' }).getAttribute('aria-selected')).toBe('true')
    expect(screen.getByRole('tabpanel').textContent).toContain('Laat GIS en PyTorch samenwerken')
    expect(screen.getByRole('tabpanel').textContent).toContain('ontbrekende AI-configuratie')
    expect(screen.getByRole('tabpanel').textContent).not.toMatch(/186|objecten gevonden/)
    for (const stage of screen.getAllByRole('tab')) {
      fireEvent.click(stage)
      expect(screen.getByRole('tabpanel').textContent).not.toMatch(/\d+(?:[,.]\d+)?\s*(?:km²|objecten|bronnen|%)/)
    }
  })

  it('supports arrow-key navigation between stages', () => {
    render(<LandingProjectStory />)

    fireEvent.keyDown(screen.getByRole('tab', { name: '01 Selecteer' }), { key: 'ArrowRight' })

    expect(screen.getByRole('tab', { name: '02 Bronnen' }).getAttribute('aria-selected')).toBe('true')
    expect(document.activeElement).toBe(screen.getByRole('tab', { name: '02 Bronnen' }))
    expect(screen.getByRole('tabpanel').textContent).toContain('Hou herkomst en dekking zichtbaar')
  })
})
