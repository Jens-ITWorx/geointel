import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
// Eén variabel lettertype met gewicht én breedte: breed voor koppen en
// meetwaarden, normaal voor tekst. De cursief is voor waternamen op de kaart.
import '@fontsource-variable/inter/opsz.css'
import './styles/base.css'
import App from './App'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
