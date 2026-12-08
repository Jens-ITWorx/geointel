import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
// Elk geladen gewicht komt overeen met een stap uit de schaal in
// geointel-system.css. Gewichten die niet geladen zijn vallen terug op het
// dichtstbijzijnde gezicht, waardoor negen gedeclareerde gewichten er twee
// worden en de hiërarchie verdwijnt.
import '@fontsource/manrope/latin-600.css'
import '@fontsource/manrope/latin-700.css'
import '@fontsource/public-sans/latin-400.css'
import '@fontsource/public-sans/latin-500.css'
import '@fontsource/public-sans/latin-600.css'
import '@fontsource/public-sans/latin-700.css'
import './styles/base.css'
import App from './App'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
