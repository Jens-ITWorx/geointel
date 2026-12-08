import { cleanup, render } from '@testing-library/react'
import { fireEvent, screen } from '@testing-library/dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ProjectAtlasIllustration } from './ProjectAtlasIllustration'

afterEach(cleanup)

describe('ProjectAtlasIllustration', () => {
  it('derives the active project phase from real readiness and opens its workspace', () => {
    const onOpenWorkspace = vi.fn()

    render(
      <ProjectAtlasIllustration
        projectName="Belgium and North Sea Workbench"
        areaCount={2}
        datasetCount={7}
        featureCount={0}
        hasAnalysisOutput={false}
        exportCount={0}
        onOpenWorkspace={onOpenWorkspace}
      />,
    )

    expect(screen.getByText('2', { selector: '.project-atlas-metrics strong' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Open kaart' }).className).toContain('project-atlas-stage-active')

    fireEvent.click(screen.getByRole('button', { name: 'Open kaart' }))
    expect(onOpenWorkspace).toHaveBeenCalledWith('map')
  })

  it('marks the complete chain ready without inventing additional data', () => {
    render(
      <ProjectAtlasIllustration
        projectName="Mol Municipality Workbench"
        areaCount={1}
        datasetCount={3}
        featureCount={14}
        hasAnalysisOutput
        exportCount={1}
        onOpenWorkspace={() => undefined}
      />,
    )

    expect(document.querySelectorAll('.project-atlas-stage-ready')).toHaveLength(5)
    expect(screen.getByText('14', { selector: '.project-atlas-metrics strong' })).toBeTruthy()
  })
})
