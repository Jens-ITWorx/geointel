export function floodHazardImageUrl(projectId: string, datasetId: string): string {
  return `/api/v1/projects/${projectId}/datasets/${datasetId}/raster/flood-hazard/image`
}
