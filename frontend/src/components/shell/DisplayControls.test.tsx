import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { DisplayControls } from './DisplayControls'

afterEach(() => {
  cleanup()
  localStorage.clear()
  vi.unstubAllGlobals()
  delete document.body.dataset.motion
  delete document.body.dataset.contrast
})

it('starts with the system motion preference and persists explicit choices across screens', () => {
  vi.stubGlobal('matchMedia', () => ({ matches: true }))
  const first = render(<DisplayControls />)
  expect(document.body.dataset.motion).toBe('off')
  fireEvent.click(screen.getByRole('button', { name: 'Hoog contrast' }))
  fireEvent.click(screen.getByRole('button', { name: 'Beweging' }))
  first.unmount()
  render(<DisplayControls />)
  expect(document.body.dataset.contrast).toBe('on')
  expect(document.body.dataset.motion).toBe('on')
  fireEvent.click(screen.getByRole('button', { name: 'Beweging' }))
  expect(document.body.dataset.motion).toBe('off')
})
