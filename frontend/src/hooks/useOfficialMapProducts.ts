import { useCallback, useEffect, useRef, useState } from 'react'
import { datasetsApi, externalApi } from '../services/api'
import { formatError } from '../lib/formatError'
import type {
  BathymetrySourceRead,
  BrusselsTerrainProductRead,
  DhmvProductRead,
  SpwTerrainProductRead,
  FloodHazardProductRead,
  GrbProductRead,
  OfficialVectorProductRead,
  ThematicRasterProductRead,
} from '../types'

export interface OfficialMapProducts {
  thematic: ThematicRasterProductRead[]
  walous: ThematicRasterProductRead[]
  flandersLandCover: ThematicRasterProductRead[]
  dhmv: DhmvProductRead[]
  spwTerrain: SpwTerrainProductRead[]
  brusselsTerrain: BrusselsTerrainProductRead[]
  floodHazard: FloodHazardProductRead[]
  grb: GrbProductRead[]
  officialVector: OfficialVectorProductRead[]
  bathymetry: BathymetrySourceRead[]
}

const EMPTY_PRODUCTS: OfficialMapProducts = {
  thematic: [],
  walous: [],
  flandersLandCover: [],
  dhmv: [],
  spwTerrain: [],
  brusselsTerrain: [],
  floodHazard: [],
  grb: [],
  officialVector: [],
  bathymetry: [],
}

export function useOfficialMapProducts(selectedProjectId: string | null) {
  const [products, setProducts] = useState<OfficialMapProducts>(EMPTY_PRODUCTS)
  const [loading, setLoading] = useState(false)
  const [catalogError, setCatalogError] = useState<string | null>(null)
  const sequence = useRef(0)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    setProducts(EMPTY_PRODUCTS)
    setCatalogError(null)
    if (!selectedProjectId) {
      setLoading(false)
      setError(null)
      return () => {
        cancelled = true
      }
    }

    setLoading(true)
    setError(null)
    void Promise.allSettled([
      datasetsApi.listThematicRasterProducts(selectedProjectId),
      datasetsApi.listWalousProducts(selectedProjectId),
      datasetsApi.listDhmvProducts(selectedProjectId),
      datasetsApi.listSpwTerrainProducts(selectedProjectId),
      datasetsApi.listBrusselsTerrainProducts(selectedProjectId),
      datasetsApi.listFloodHazardProducts(selectedProjectId),
      datasetsApi.listGrbProducts(selectedProjectId),
      datasetsApi.listOfficialVectorProducts(selectedProjectId),
      datasetsApi.listBathymetrySources(selectedProjectId),
      datasetsApi.listFlandersLandCoverProducts(selectedProjectId),
    ])
      .then((results) => {
        if (cancelled) return
        const names = ['Vlaamse themakaarten', 'WALOUS', 'DHMV', 'Waals terrein', 'Brussels terrein',
          'overstroming', 'GRB', 'officiële vectorlagen', 'waterbodem', 'Bodembedekkingskaart']
        const unavailable = results.flatMap((result, index) => result.status === 'rejected' ? [names[index]] : [])
        setCatalogError(unavailable.length ? `Catalogi niet bereikbaar: ${unavailable.join(', ')}.` : null)
        const items = <T>(result: PromiseSettledResult<{ items: T[] }>) =>
          result.status === 'fulfilled' ? result.value.items : []
        setProducts({
          thematic: items(results[0]),
          walous: items(results[1]),
          dhmv: items(results[2]),
          spwTerrain: items(results[3]),
          brusselsTerrain: items(results[4]),
          floodHazard: items(results[5]),
          grb: items(results[6]),
          officialVector: items(results[7]),
          bathymetry: items(results[8]),
          flandersLandCover: items(results[9]),
        })
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false)
        }
      })

    return () => {
      cancelled = true
      sequence.current += 1
    }
  }, [selectedProjectId])

  const resolveCoverage = useCallback(
    async (bbox: { minx: number; miny: number; maxx: number; maxy: number }, areaId?: string) => {
      if (!selectedProjectId) {
        setError('Selecteer eerst een werkruimte.')
        return null
      }
      const id = ++sequence.current
      try {
        const coverage = await externalApi.resolveCoverage({
          projectId: selectedProjectId,
          bbox,
          areaId,
        })
        if (id !== sequence.current) return null
        setError(null)
        return coverage
      } catch (requestError) {
        if (id !== sequence.current) return null
        setError(formatError(requestError, 'De regionale databronnen konden niet veilig worden bepaald.'))
        return null
      }
    },
    [selectedProjectId],
  )

  const cancelCoverage = useCallback(() => {
    sequence.current += 1
    setError(null)
  }, [])

  return { products, loading, error: error ?? catalogError, resolveCoverage, cancelCoverage }
}
