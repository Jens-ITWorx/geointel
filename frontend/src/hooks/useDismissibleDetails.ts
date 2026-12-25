import { useEffect, useRef } from 'react'

/** Een uitklapmenu dat sluit bij Escape of een klik ernaast. */
export function useDismissibleDetails(): React.RefObject<HTMLDetailsElement> {
  const ref = useRef<HTMLDetailsElement>(null)

  useEffect(() => {
    const closeOnEscape = (event: KeyboardEvent) => {
      const menu = ref.current
      if (event.key !== 'Escape' || event.defaultPrevented || !menu?.open) return
      event.preventDefault()
      menu.open = false
      menu.querySelector('summary')?.focus()
    }
    const closeOutside = (event: PointerEvent) => {
      const menu = ref.current
      if (menu?.open && event.target instanceof Node && !menu.contains(event.target)) menu.open = false
    }
    // Capture: een open menu krijgt Escape vóór de panelen eronder.
    document.addEventListener('keydown', closeOnEscape, true)
    document.addEventListener('pointerdown', closeOutside)
    return () => {
      document.removeEventListener('keydown', closeOnEscape, true)
      document.removeEventListener('pointerdown', closeOutside)
    }
  }, [])

  return ref
}
