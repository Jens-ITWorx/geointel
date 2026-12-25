import { useState } from 'react'
import '../../styles/landing-project-story.css'

const stages = [
  {
    key: 'select',
    number: '01',
    label: 'Selecteer',
    title: 'Teken één ruimtelijke vraag',
    description: 'Een rechthoek of een officiële grens wordt het vaste gebied voor elke volgende stap.',
  },
  {
    key: 'source',
    number: '02',
    label: 'Bronnen',
    title: 'Hou herkomst en dekking zichtbaar',
    description: 'De bronhouder, het meetmoment en de lokale dekking blijven aan elk resultaat gekoppeld.',
  },
  {
    key: 'analyse',
    number: '03',
    label: 'Analyseer',
    title: 'Laat GIS en PyTorch samenwerken',
    description: 'Ruimtelijke metingen en beeldanalyse komen samen. Een ontbrekende AI-configuratie wordt gemeld, niet verborgen.',
  },
  {
    key: 'prove',
    number: '04',
    label: 'Onderbouw',
    title: 'Controleer bewijs vóór export',
    description: 'De vergelijking met referentiedata, de afwijkingen en de herkomst maken het resultaat navolgbaar.',
  },
] as const

const buildings = [
  'M196 118l62-14 12 50-62 15z',
  'M284 98l70-15 10 44-70 16z',
  'M214 190l46-11 19 78-46 12z',
  'M300 168l58-13 9 38-58 14z',
  'M312 224l40-9 22 92-40 10z',
  'M404 120l88 24-13 46-87-24z',
  'M396 214l70 19-12 42-70-19z',
  'M388 296l50 14-14 52-50-14z',
]

/** Een tekening, geen meting: daarom staat er geen enkel cijfer op. */
export function LandingProjectStory(): JSX.Element {
  const [activeIndex, setActiveIndex] = useState(0)
  const activeStage = stages[activeIndex]

  return (
    <section className="landing-project-story" id="werkproces" aria-labelledby="project-story-title">
      <div className="landing-project-story-copy">
        <h2 id="project-story-title">Van gebied naar onderbouwd resultaat</h2>

        <div className="landing-story-tabs" role="tablist" aria-label="GeoIntel-projectketen">
          {stages.map(({ key, number, label }, index) => (
            <button
              key={key}
              id={`story-tab-${key}`}
              type="button"
              role="tab"
              aria-label={`${number} ${label}`}
              aria-selected={activeIndex === index}
              aria-controls="story-stage-panel"
              tabIndex={activeIndex === index ? 0 : -1}
              className={index < activeIndex ? 'is-done' : undefined}
              onClick={() => setActiveIndex(index)}
              onKeyDown={(event) => {
                if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
                event.preventDefault()
                const direction = event.key === 'ArrowRight' ? 1 : -1
                const next = (index + direction + stages.length) % stages.length
                setActiveIndex(next)
                document.getElementById('story-tab-' + stages[next].key)?.focus()
              }}
            >
              {label}
            </button>
          ))}
        </div>

        <div
          className="landing-story-detail"
          id="story-stage-panel"
          role="tabpanel"
          aria-live="polite"
          aria-labelledby={`story-tab-${activeStage.key}`}
        >
          <h3>{activeStage.title}</h3>
          <p>{activeStage.description}</p>
        </div>
      </div>

      <figure className={`landing-story-visual is-stage-${activeIndex + 1}`}>
        <svg viewBox="0 0 640 440" aria-hidden="true">
          <rect className="story-ground" width="640" height="440" />
          <path className="story-water" d="M0 372C90 340 150 400 250 392S420 420 640 366V440H0Z" />
          <path className="story-green" d="M478 214l162 44v92c-70 18-120 10-196 20z" />
          <path className="story-road" d="M-20 300C120 262 190 300 290 330s190 10 370-64M372-10c10 120 2 190-18 340M-20 70c140-34 250-40 400-20s180 60 280 80" />
          <g className="story-buildings">{buildings.map((shape) => <path key={shape} d={shape} />)}</g>
          <g className="story-candidates">
            {buildings.slice(0, 6).map((shape) => <path key={shape} d={shape} transform="translate(5 4)" />)}
          </g>
          <path className="story-missed" d={buildings[6]} />
          <path className="story-missed" d={buildings[7]} />
          <rect className="story-aoi" x="176" y="70" width="334" height="304" />
        </svg>
        <figcaption>
          <span className="story-key story-key-area">Gekozen gebied</span>
          {activeIndex >= 1 ? <span className="story-key story-key-building">Gebouwen uit de bron</span> : null}
          {activeIndex >= 2 ? <span className="story-key story-key-candidate">Herkend op luchtbeeld</span> : null}
          {activeIndex >= 3 ? <span className="story-key story-key-missed">Gemist door het model</span> : null}
          <span className="story-note">Getekend voorbeeld</span>
        </figcaption>
      </figure>
    </section>
  )
}
