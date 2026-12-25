import { cleanup, render } from '@testing-library/react'
import { fireEvent, screen, waitFor } from '@testing-library/dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { areasApi } from '../../services/api/areas'
import { MunicipalitySearch } from './MunicipalitySearch'
import type { AreaRead } from '../../types'

vi.mock('../../services/api/areas', () => ({
  areasApi: { searchAdminUnits: vi.fn() },
}))

describe('MunicipalitySearch', () => {
  beforeEach(() => {
    vi.mocked(areasApi.searchAdminUnits).mockResolvedValue({
      items: [{ niscode: '13025', name: 'Mol', name_nl: 'Mol', name_fr: 'Mol', name_de: 'Mol', kind: 'municipality' }],
      total: 1,
    })
  })
  afterEach(() => cleanup())

  it('searches the official municipality catalog and activates a result', async () => {
    const activated = { id: 'mol', project_id: 'project', name: 'Gemeente Mol - NIS 13025' } as AreaRead
    const onActivate = vi.fn().mockResolvedValue(activated)
    render(<MunicipalitySearch projectId="project" activeArea={null} onActivate={onActivate} />)

    fireEvent.change(screen.getByTestId('municipality-search-input'), { target: { value: 'Mol' } })
    await waitFor(() => expect(areasApi.searchAdminUnits).toHaveBeenCalledWith('project', 'Mol'))
    fireEvent.click(await screen.findByRole('button', { name: /Mol/ }))
    await waitFor(() => expect(onActivate).toHaveBeenCalledWith('13025', 'municipality'))
  })

  it('offers a province boundary and activates it by kind and NIS code', async () => {
    vi.mocked(areasApi.searchAdminUnits).mockResolvedValue({
      items: [
        { niscode: '90000', name: 'Provincie Namen', name_nl: 'Provincie Namen', name_fr: 'Province de Namur', name_de: 'Provinz Namur', kind: 'province' },
        { niscode: '92094', name: 'Namen', name_nl: 'Namen', name_fr: 'Namur', name_de: 'Namur', kind: 'municipality' },
      ],
      total: 2,
    })
    const activated = { id: 'namur', project_id: 'project', name: 'Provincie Namen - NIS 90000' } as AreaRead
    const onActivate = vi.fn().mockResolvedValue(activated)
    render(<MunicipalitySearch projectId="project" activeArea={null} onActivate={onActivate} />)

    fireEvent.change(screen.getByTestId('municipality-search-input'), { target: { value: 'Namur' } })
    const province = await screen.findByRole('button', { name: /Provincie Namen/ })
    expect(province.textContent).toContain('Provincie · NIS 90000')
    fireEvent.click(province)
    await waitFor(() => expect(onActivate).toHaveBeenCalledWith('90000', 'province'))
  })

  it('shows an active province by its official name', () => {
    render(<MunicipalitySearch projectId="project" activeArea={{ id: 'a', project_id: 'project', name: 'Provincie Namen - NIS 90000' } as AreaRead} onActivate={vi.fn()} />)
    expect(screen.getByText('Provincie Namen')).toBeTruthy()
  })

  it('presents municipality search as optional and keeps free selection visible', () => {
    render(<MunicipalitySearch projectId="project" activeArea={null} onActivate={vi.fn()} />)
    expect(screen.getByText('optioneel')).toBeTruthy()
    expect(screen.getByText('Vrije kaartselectie')).toBeTruthy()
  })
})
