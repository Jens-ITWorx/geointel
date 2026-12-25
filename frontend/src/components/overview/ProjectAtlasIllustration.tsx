import { BadgeCheck, Download, Layers3, Map, ScanSearch } from 'lucide-react'
import type { WorkspaceKey } from './OverviewWorkspace'

interface ProjectAtlasIllustrationProps {
  projectName: string
  areaCount: number
  datasetCount: number
  featureCount: number
  hasAnalysisOutput: boolean
  readiness?: boolean[]
  exportCount: number
  onOpenWorkspace: (target: WorkspaceKey) => void
}

const stages = [
  { key: 'data', label: 'Werkruimte', icon: Map },
  { key: 'data', label: 'Bronnen', icon: Layers3 },
  { key: 'map', label: 'Kaart', icon: ScanSearch },
  { key: 'analysis', label: 'Analyse', icon: BadgeCheck },
  { key: 'exports', label: 'Export', icon: Download },
] as const

export function ProjectAtlasIllustration({
  projectName,
  areaCount,
  datasetCount,
  featureCount,
  hasAnalysisOutput,
  exportCount,
  onOpenWorkspace,
  readiness: projectSteps,
}: ProjectAtlasIllustrationProps): JSX.Element {
  const readiness = projectSteps ?? [areaCount > 0, datasetCount > 0, featureCount > 0, hasAnalysisOutput, exportCount > 0]
  const activeIndex = readiness.findIndex((ready) => !ready)
  const currentIndex = activeIndex === -1 ? readiness.length - 1 : activeIndex

  return (
    <section className="project-atlas" aria-labelledby="project-atlas-title">
      <div className="project-atlas-copy">
        <h2 id="project-atlas-title">{projectName}</h2>
        <div className="project-atlas-metrics" aria-label="Projectkerncijfers">
          <span><strong>{areaCount}</strong> gebieden</span>
          <span><strong>{datasetCount}</strong> datasets</span>
          <span><strong>{featureCount.toLocaleString('nl-BE')}</strong> objecten op de kaart</span>
        </div>
      </div>

      <div className="project-atlas-stages" aria-label="Open een projectfase">
        {stages.map((stage, index) => {
          const Icon = stage.icon
          const state = readiness[index] ? 'ready' : index === currentIndex ? 'active' : 'waiting'
          return (
            <button
              key={`${stage.label}-${index}`}
              type="button"
              className={`project-atlas-stage project-atlas-stage-${state}`}
              onClick={() => onOpenWorkspace(stage.key)}
              aria-label={`Open ${stage.label.toLowerCase()}`}
            >
              <span><Icon aria-hidden="true" /></span>
              <strong>{stage.label}</strong>
              <small>{state === 'ready' ? 'gereed' : state === 'active' ? 'volgende' : 'wacht'}</small>
            </button>
          )
        })}
      </div>
    </section>
  )
}
