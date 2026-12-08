import { MapAdvancedWorkbench } from './MapAdvancedWorkbench'
import { MapExplorerView } from './MapExplorerView'
import type { MapWorkspaceProps } from './mapWorkspaceProps'
import { useMapWorkspaceViewModel } from './useMapWorkspaceViewModel'

/**
 * The map workspace has two render paths over one body of derived state: the
 * map-first explorer, and the advanced workbench behind it. Both read the same
 * view model, so the choice between them is all that is left here.
 */
export function MapWorkspace(props: MapWorkspaceProps): JSX.Element {
  const view = useMapWorkspaceViewModel(props)

  return view.advancedMode
    ? <MapAdvancedWorkbench props={props} view={view} />
    : <MapExplorerView props={props} view={view} />
}
