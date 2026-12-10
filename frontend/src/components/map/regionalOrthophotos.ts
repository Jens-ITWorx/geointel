import { datasetsApi } from '../../services/api/datasets'
import { formatError } from '../../lib/formatError'
import type { CoverageResolveResponse, OrthophotoProductRead, VectorSelectionBBox } from '../../types'
import { selectionAnalysisScale } from './mapWorkspaceUtils'

export interface RegionalOrthophoto {
  product: OrthophotoProductRead
  imageUrl?: string
  note?: string
}

export async function analyzeRegionalOrthophotos(
  projectId: string,
  bbox: VectorSelectionBBox,
  areaId: string | undefined,
  coverage: Pick<CoverageResolveResponse, 'intersected_zones' | 'outside_supported_scope'> | null,
  products: OrthophotoProductRead[],
  acquire: boolean,
): Promise<RegionalOrthophoto[]> {
  if (!coverage) return []
  const zones = coverage.intersected_zones
  const latest = products.filter((product) => zones.includes(product.coverage_zone)
    && (product.key === 'most_recent' || product.key.endsWith('_latest')))
  return Promise.all(latest.map(async (product) => {
    if (!acquire) return { product, note: 'Alleen de broncatalogus is beschikbaar in deze sessie.' }
    if (selectionAnalysisScale(bbox) !== 'detail') return { product, note: 'Kies een detailselectie voor een luchtbeeld.' }
    try {
      const job = await datasetsApi.acquireOrthophoto(projectId, {
        area_id: areaId,
        bbox,
        product_key: product.key,
        ...(coverage.outside_supported_scope || zones.some((zone) => zone !== 'belgium' && zone !== product.coverage_zone)
          ? { clip_to_coverage_zone: true } : {}),
      })
      if (job.status !== 'success' || !job.output_dataset_id) {
        throw new Error(job.error_message || 'Geen beeldbestand beschikbaar.')
      }
      return { product, imageUrl: datasetsApi.orthophotoImageUrl(projectId, job.output_dataset_id) }
    } catch (error) {
      return { product, note: formatError(error, 'Het luchtbeeld kon niet worden opgehaald.') }
    }
  }))
}
