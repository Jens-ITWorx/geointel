interface ExportPreviewProps {
  content: Record<string, unknown> | null
}

function formatBytes(value: number): string {
  if (value < 1024) {
    return `${value} B`
  }
  if (value < 1024 * 1024) {
    return `${(value / 1024).toFixed(1)} KB`
  }
  return `${(value / (1024 * 1024)).toFixed(1)} MB`
}

export function ExportPreview({ content }: ExportPreviewProps): JSX.Element {
  const previewJson = content ? JSON.stringify(content, null, 2) : ''
  const previewStats = content
    ? {
        rootKeys: Object.keys(content).length,
        previewSize: formatBytes(new Blob([previewJson]).size),
        rootType: Array.isArray(content) ? 'lijst' : 'object',
      }
    : null

  return (
    <section className="export-preview-panel">
      <div className="panel-title-row">
        <div>
          <h2>Voorbeeld</h2>
          <p className="muted">Bekijk hier de inhoud van een gekozen JSON- of GeoJSON-bestand.</p>
        </div>
        <span className="count-pill">voorbeeld</span>
      </div>
      {content ? (
        <>
          <div className="export-preview-summary" aria-label="Samenvatting van het voorbeeld">
            <div className="export-preview-summary-card">
              <span>Type inhoud</span>
              <strong>{previewStats?.rootType}</strong>
            </div>
            <div className="export-preview-summary-card">
              <span>Velden</span>
              <strong>{previewStats?.rootKeys}</strong>
            </div>
            <div className="export-preview-summary-card">
              <span>Grootte</span>
              <strong>{previewStats?.previewSize}</strong>
            </div>
          </div>
          <div className="export-preview-json-shell">
            <div className="export-preview-json-toolbar">
              <span>Bewaarde JSON-inhoud</span>
              <span>{previewStats?.previewSize}</span>
            </div>
            <div className="export-preview-json-body">
              <pre className="job-result">{previewJson}</pre>
            </div>
          </div>
        </>
      ) : (
        <div className="empty-state">
          <strong>Nog geen bestand gekozen.</strong>
          <p>Kies bij een JSON- of GeoJSON-download voor Bekijken om de bewaarde inhoud hier te openen.</p>
        </div>
      )}
    </section>
  )
}
