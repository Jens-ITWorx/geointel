import type { FormEvent } from 'react'
import type { ProjectCreate, ProjectRead } from '../../types'

const TECHNICAL_PROJECT_PATTERN = /^(GeoIntel Detection Quality Matrix|GeoIntel hard-negative|GeoIntel training|Mol Building QA)/i
const NATIONAL_PROJECT_NAME = 'Belgium and North Sea Workbench'
const REGIONAL_PROJECT_NAME = 'Kempen Regional Workbench'
const LEGACY_MOL_PROJECT_NAME = 'Mol Municipality Workbench'
const PROTECTED_PROJECT_NAMES = new Set([NATIONAL_PROJECT_NAME, REGIONAL_PROJECT_NAME, LEGACY_MOL_PROJECT_NAME])

function isTechnicalProject(project: ProjectRead): boolean {
  return TECHNICAL_PROJECT_PATTERN.test(project.name)
}

function isAdvancedProject(project: ProjectRead): boolean {
  return isTechnicalProject(project) || project.name === LEGACY_MOL_PROJECT_NAME || project.name === REGIONAL_PROJECT_NAME
}

function projectDisplayName(project: ProjectRead): string {
  if (project.name === NATIONAL_PROJECT_NAME) {
    return 'België en Belgische Noordzee'
  }
  if (project.name === REGIONAL_PROJECT_NAME) {
    return 'Kempen · volledige regionale werkruimte'
  }
  if (project.name === LEGACY_MOL_PROJECT_NAME) {
    return 'Mol · lokale historische werkruimte'
  }
  return project.name
}

interface ProjectPanelProps {
  projects: ProjectRead[]
  selectedProjectId: string | null
  loadingProjects: boolean
  archivingProjectId: string | null
  projectForm: ProjectCreate
  loadingDemoWorkflow: boolean
  demoWorkflowMessage: string | null
  onCreateProject: (event: FormEvent<HTMLFormElement>) => void
  onUpdateProjectForm: (projectForm: ProjectCreate) => void
  onSelectProject: (projectId: string) => void
  onArchiveProject: (projectId: string) => Promise<void>
  onLoadDemoWorkflow: () => void
}

export function ProjectPanel({
  projects,
  selectedProjectId,
  loadingProjects,
  archivingProjectId,
  projectForm,
  loadingDemoWorkflow,
  demoWorkflowMessage,
  onCreateProject,
  onUpdateProjectForm,
  onSelectProject,
  onArchiveProject,
  onLoadDemoWorkflow,
}: ProjectPanelProps): JSX.Element {
  const selectedProject = projects.find((project) => project.id === selectedProjectId)
  const regularProjects = projects.filter((project) => !isAdvancedProject(project))
  const advancedProjects = projects.filter(isAdvancedProject)
  const visibleProjects = selectedProject && isAdvancedProject(selectedProject)
    ? [selectedProject, ...regularProjects]
    : regularProjects

  return (
    <section className="workspace-panel" data-testid="project-panel">
      <div className="panel-title-row">
        <div>
          <p className="eyebrow">Gegevenscontext</p>
          <h2>Werkruimtes</h2>
        </div>
        <span className="count-pill">{regularProjects.length} beschikbaar</span>
      </div>
      {loadingProjects ? <p>Werkruimtes laden...</p> : null}

      <div className="data-selection-summary data-selection-summary-project">
        <span>Actieve werkruimte</span>
        <strong>{selectedProject ? projectDisplayName(selectedProject) : 'Geen werkruimte actief'}</strong>
        <small>{selectedProject?.region ?? 'De regionale werkruimte wordt automatisch gekozen.'}</small>
      </div>

      <div className="data-panel-list-block">
        <p className="data-section-label">Beschikbare werkruimtes</p>
        <ul className="entity-list">
          {visibleProjects.map((project) => (
            <li key={project.id}>
              <button
                className={project.id === selectedProjectId ? 'entity-card entity-card-active' : 'entity-card'}
                type="button"
                onClick={() => onSelectProject(project.id)}
                aria-pressed={project.id === selectedProjectId}
                data-testid={`project-select-${project.id}`}
              >
                <strong>{projectDisplayName(project)}</strong>
                <span>{project.region || 'Regio niet opgegeven'}</span>
              </button>
            </li>
          ))}
          {regularProjects.length === 0 ? (
            <li className="empty-state">
              <strong>Nog geen werkruimte beschikbaar</strong>
              <p>Maak een werkruimte aan of laad de demonstratiegegevens.</p>
            </li>
          ) : null}
        </ul>
      </div>

      <details className="data-panel-form-block technical-management-block">
        <summary>Geavanceerd projectbeheer</summary>
        <div className="technical-management-body">
          <form className="compact-form" onSubmit={onCreateProject}>
            <label>
              Naam
              <input
                value={projectForm.name}
                onChange={(event) => onUpdateProjectForm({ ...projectForm, name: event.target.value })}
                placeholder="Naam van de werkruimte"
              />
            </label>
            <label>
              Beschrijving
              <input
                value={projectForm.description ?? ''}
                onChange={(event) => onUpdateProjectForm({ ...projectForm, description: event.target.value })}
                placeholder="Korte beschrijving"
              />
            </label>
            <label>
              Regio
              <input
                value={projectForm.region ?? 'België en Belgische Noordzee'}
                onChange={(event) => onUpdateProjectForm({ ...projectForm, region: event.target.value })}
                placeholder="Regio"
              />
            </label>
            <button className="primary-action" type="submit">Nieuwe werkruimte</button>
          </form>
          <div className="demo-actions">
            <button className="secondary-action" type="button" onClick={onLoadDemoWorkflow} disabled={loadingDemoWorkflow} data-testid="load-demo-workflow">
              {loadingDemoWorkflow ? 'Demo laden...' : 'Demonstratiegegevens laden'}
            </button>
            {demoWorkflowMessage ? <p>{demoWorkflowMessage}</p> : null}
          </div>
          {selectedProject && !PROTECTED_PROJECT_NAMES.has(selectedProject.name) ? (
            <div className="project-lifecycle-actions">
              <div>
                <strong>Actieve werkruimte opruimen</strong>
                <p className="muted">
                  Archiveren verbergt deze werkruimte uit de standaardlijst. Databronnen en analyseresultaten blijven bewaard.
                </p>
              </div>
              <button
                className="secondary-action"
                type="button"
                disabled={archivingProjectId === selectedProject.id}
                onClick={() => {
                  if (window.confirm(`Werkruimte "${projectDisplayName(selectedProject)}" archiveren?`)) {
                    void onArchiveProject(selectedProject.id)
                  }
                }}
              >
                {archivingProjectId === selectedProject.id ? 'Archiveren...' : 'Werkruimte archiveren'}
              </button>
            </div>
          ) : null}
          {advancedProjects.length > 0 ? (
            <details className="technical-run-list">
              <summary>{advancedProjects.length} alternatieve en technische werkruimtes</summary>
              <ul className="entity-list">
                {advancedProjects.map((project) => (
                  <li key={project.id}>
                    <button
                      className={project.id === selectedProjectId ? 'entity-card entity-card-active' : 'entity-card'}
                      type="button"
                      onClick={() => onSelectProject(project.id)}
                      aria-pressed={project.id === selectedProjectId}
                      data-testid={`project-select-${project.id}`}
                    >
                      <strong>{projectDisplayName(project)}</strong>
                      <span>{project.region || 'Technische run'}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </details>
          ) : null}
        </div>
      </details>
    </section>
  )
}
