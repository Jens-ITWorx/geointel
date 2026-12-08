export function terrainImageUrl(projectId: string, datasetId: string): string {
  return `/api/v1/projects/${projectId}/datasets/${datasetId}/raster/terrain/image`
}
