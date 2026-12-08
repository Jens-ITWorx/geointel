import type { AreaRead, RasterMetadataResponse, RasterPreviewResponse, RasterStatsResponse, RasterTileHandoff } from '../../types'

interface RasterControlsProps {
  areas: AreaRead[]
  selectedDatasetId: string | null
  selectedRasterMetadata: RasterMetadataResponse | null
  selectedRasterStats: RasterStatsResponse | null
  rasterPreview: RasterPreviewResponse | null
  latestRasterTileManifestPath: string
  latestRasterTileManifest: RasterTileHandoff | null
  rasterUnavailableMessage: string | null
  selectedClipAreaId: string
  rasterTileSize: number
  rasterTileOverlap: number
  rasterTileOutputName: string
  rasterReprojectCrs: string
  rasterReprojectResampling: string
  ndviNirBand: number
  ndviRedBand: number
  ndwiGreenBand: number
  ndwiNirBand: number
  ndbiSwirBand: number
  ndbiNirBand: number
  isRasterTileInputValid: boolean
  onSetSelectedClipAreaId: (value: string) => void
  onSetRasterTileSize: (value: number) => void
  onSetRasterTileOverlap: (value: number) => void
  onSetRasterTileOutputName: (value: string) => void
  onSetRasterReprojectCrs: (value: string) => void
  onSetRasterReprojectResampling: (value: string) => void
  onSetNdviNirBand: (value: number) => void
  onSetNdviRedBand: (value: number) => void
  onSetNdwiGreenBand: (value: number) => void
  onSetNdwiNirBand: (value: number) => void
  onSetNdbiSwirBand: (value: number) => void
  onSetNdbiNirBand: (value: number) => void
  onRunRasterInspect: () => void
  onRunRasterPreview: () => void
  onRunRasterStats: () => void
  onRunRasterReproject: () => void
  onRunRasterClip: () => void
  onRunRasterTile: () => void
  onUseTileManifestForDetection: () => void
  onUseTileManifestForSegmentation: () => void
  onRunRasterNdvi: () => void
  onRunRasterNdwi: () => void
  onRunRasterNdbi: () => void
}

function formatRasterBounds(bounds: number[] | undefined | null): string {
  if (!bounds || bounds.length < 4) {
    return 'n.v.t.'
  }
  const [minX, minY, maxX, maxY] = bounds
  return `${minX.toFixed(4)}, ${minY.toFixed(4)} -> ${maxX.toFixed(4)}, ${maxY.toFixed(4)}`
}

export function RasterControls({
  areas,
  selectedDatasetId,
  selectedRasterMetadata,
  selectedRasterStats,
  rasterPreview,
  latestRasterTileManifestPath,
  latestRasterTileManifest,
  rasterUnavailableMessage,
  selectedClipAreaId,
  rasterTileSize,
  rasterTileOverlap,
  rasterTileOutputName,
  rasterReprojectCrs,
  rasterReprojectResampling,
  ndviNirBand,
  ndviRedBand,
  ndwiGreenBand,
  ndwiNirBand,
  ndbiSwirBand,
  ndbiNirBand,
  isRasterTileInputValid,
  onSetSelectedClipAreaId,
  onSetRasterTileSize,
  onSetRasterTileOverlap,
  onSetRasterTileOutputName,
  onSetRasterReprojectCrs,
  onSetRasterReprojectResampling,
  onSetNdviNirBand,
  onSetNdviRedBand,
  onSetNdwiGreenBand,
  onSetNdwiNirBand,
  onSetNdbiSwirBand,
  onSetNdbiNirBand,
  onRunRasterInspect,
  onRunRasterPreview,
  onRunRasterStats,
  onRunRasterReproject,
  onRunRasterClip,
  onRunRasterTile,
  onUseTileManifestForDetection,
  onUseTileManifestForSegmentation,
  onRunRasterNdvi,
  onRunRasterNdwi,
  onRunRasterNdbi,
}: RasterControlsProps) {
  const previewState = rasterPreview ? 'gereed' : 'nog niet aangemaakt'
  const rasterReadinessItems = [
    {
      label: 'Bestandsprofiel',
      state: selectedRasterMetadata ? 'gereed' : 'controle nodig',
      detail: selectedRasterMetadata
        ? `${selectedRasterMetadata.driver} | ${selectedRasterMetadata.width} x ${selectedRasterMetadata.height} | ${selectedRasterMetadata.band_count} banden`
        : 'Controleer eerst de metadata voordat je afgeleide rasters maakt.',
    },
    {
      label: 'Coördinatenstelsel',
      state: selectedRasterMetadata?.crs ? 'gereed' : 'ontbreekt',
      detail: selectedRasterMetadata?.crs ?? 'Een coördinatenstelsel is vereist om veilig te begrenzen en op de kaart te tonen.',
    },
    {
      label: 'Voorbeeldweergave',
      state: previewState,
      detail: rasterPreview
        ? `${rasterPreview.preview.width ?? 'n.v.t.'} x ${rasterPreview.preview.height ?? 'n.v.t.'} pixels`
        : 'Maak een voorbeeld om de oriëntatie te controleren vóór beeldanalyse.',
    },
    {
      label: 'Beeldtegels',
      state: isRasterTileInputValid ? 'instellingen geldig' : 'instellingen geblokkeerd',
      detail: isRasterTileInputValid
        ? 'GeoIntel kan een manifest maken voor detectie en segmentatie.'
        : 'De tegelgrootte moet positief zijn en de overlap moet kleiner blijven.',
    },
    {
      label: 'Werkgebied voor begrenzing',
      state: areas.length > 0 ? 'beschikbaar' : 'ontbreekt',
      detail: areas.length > 0 ? `${areas.length} ${areas.length === 1 ? 'gebied' : 'gebieden'} beschikbaar.` : 'Maak eerst een gebied aan.',
    },
  ]
  const rasterGuardrailItems = [
    !selectedDatasetId ? 'Kies eerst een rasterbestand.' : null,
    rasterUnavailableMessage ? `Raster niet beschikbaar: ${rasterUnavailableMessage}` : null,
    selectedDatasetId && !selectedRasterMetadata ? 'Controleer de metadata vóór herprojectie, begrenzing, tegels of indexberekening.' : null,
    selectedRasterMetadata && !selectedRasterMetadata?.crs ? 'Het coördinatenstelsel ontbreekt; herstel dit vóór verdere ruimtelijke analyse.' : null,
    !rasterPreview ? 'Er is nog geen voorbeeldweergave gemaakt.' : null,
    !isRasterTileInputValid ? 'De tegelinstellingen zijn ongeldig.' : null,
    areas.length === 0 ? 'Er bestaat nog geen werkgebied; begrenzen is daarom uitgeschakeld.' : null,
  ].filter((item): item is string => Boolean(item))

  return (
    <div className="dataset-tool-panel raster-tool-panel">
      <section className="raster-readiness-surface" aria-label="Gereedheid van rasterverwerking">
        <div className="panel-title-row">
          <div>
            <h3>Gereedheid van het raster</h3>
            <p>Status van metadata, voorbeeldweergave, begrenzing en beeldtegels.</p>
          </div>
        </div>
        <div className="raster-readiness-grid">
          {rasterReadinessItems.map((item) => (
            <div className="raster-readiness-item" key={item.label}>
              <span>{item.label}</span>
              <strong>{item.state}</strong>
              <p>{item.detail}</p>
            </div>
          ))}
        </div>
        <div className="raster-manifest-handoff">
          <span>Laatste beeldtegelmanifest</span>
          <p>
            {latestRasterTileManifestPath ||
              'Nog geen beeldtegels gemaakt. Maak beeldtegels voordat je dit raster gebruikt voor beeldanalyse.'}
          </p>
          {latestRasterTileManifest ? (
            <dl className="raster-manifest-details">
              <div>
                <dt>Aantal tegels</dt>
                <dd>{latestRasterTileManifest.count ?? 'n.v.t.'}</dd>
              </div>
              <div>
                <dt>Tegelgrootte</dt>
                <dd>{latestRasterTileManifest.tile_size ?? 'n.v.t.'}</dd>
              </div>
              <div>
                <dt>Overlap</dt>
                <dd>{latestRasterTileManifest.overlap ?? 'n.v.t.'}</dd>
              </div>
              <div>
                <dt>Tegelset</dt>
                <dd>{latestRasterTileManifest.tile_set_id ?? 'n.v.t.'}</dd>
              </div>
            </dl>
          ) : null}
          <button
            type="button"
            aria-label="Gebruik huidig manifest voor gebouwdetectie"
            onClick={onUseTileManifestForDetection}
            disabled={!latestRasterTileManifestPath}
          >
            Gebruik voor gebouwdetectie
          </button>
          <button
            type="button"
            aria-label="Gebruik huidig manifest voor segmentatie"
            onClick={onUseTileManifestForSegmentation}
            disabled={!latestRasterTileManifestPath}
          >
            Gebruik voor segmentatie
          </button>
        </div>
      </section>
      <section className="raster-guardrail-surface" aria-label="Veiligheidscontroles">
        <div className="panel-title-row">
          <div>
            <h3>Veiligheidscontroles</h3>
            <p>Controles die onduidelijke of ruimtelijk onveilige verwerking voorkomen.</p>
          </div>
        </div>
        {rasterGuardrailItems.length > 0 ? (
          <ul className="raster-guardrail-list">
            {rasterGuardrailItems.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        ) : (
          <p className="raster-readiness-state">Het raster is gereed voor veilige verwerking.</p>
        )}
      </section>
      <div className="dataset-tool-group">
        <h4 className="dataset-tool-heading">Rastermetadata</h4>
        <p>Bestandsdriver: {selectedRasterMetadata?.driver ?? 'n.v.t.'}</p>
        <p>Afmetingen: {selectedRasterMetadata ? `${selectedRasterMetadata.width} x ${selectedRasterMetadata.height}` : 'n.v.t.'}</p>
        <p>Controlesom: {selectedRasterMetadata?.checksum_sha256 ?? 'n.v.t.'}</p>
        <p>
          Profiel: CRS {selectedRasterMetadata?.crs ?? 'n.v.t.'} | banden {selectedRasterMetadata?.band_count ?? 'n.v.t.'} | datatype {
          (selectedRasterMetadata?.dtype as string[] | undefined)?.join(', ') ?? 'n.v.t.'}
        </p>
        <p>Begrenzing: {formatRasterBounds(selectedRasterMetadata?.bounds)}</p>
        <p>Resolutie: {selectedRasterMetadata?.resolution ? selectedRasterMetadata.resolution.join(', ') : 'n.v.t.'}</p>
        {rasterUnavailableMessage ? <p className="error">Raster niet beschikbaar: {rasterUnavailableMessage}</p> : null}
      </div>
      <h3>Rasterbewerkingen</h3>
      <p>Controleer metadata en statistieken, herprojecteer, begrens of maak beeldtegels.</p>
      <p>Voorbeeld: {rasterPreview ? 'aangemaakt' : 'nog niet aangemaakt'}</p>
      <p>Afmetingen voorbeeld: {rasterPreview?.preview.width ?? 'n.v.t.'} x {rasterPreview?.preview.height ?? 'n.v.t.'}</p>
      <button type="button" onClick={onRunRasterInspect}>
        Metadata controleren
      </button>
      <button type="button" onClick={onRunRasterPreview} disabled={!selectedDatasetId}>
        Voorbeeld maken
      </button>
      <button type="button" onClick={onRunRasterStats}>
        Bandstatistieken berekenen
      </button>
      {selectedRasterStats ? (
        <div>
          <h4>Bandstatistieken</h4>
          <p>Aangemaakt: {selectedRasterStats.generated_at ?? 'n.v.t.'}</p>
          <ul>
            {selectedRasterStats.bands.map((band) => (
              <li key={band.band_index}>
                Band {band.band_index}: minimum {band.min ?? 'n.v.t.'}, maximum {band.max ?? 'n.v.t.'}, gemiddelde {band.mean ?? 'n.v.t.'}, standaardafwijking {band.std ?? 'n.v.t.'},
                geldig {band.valid_pixel_count}, aandeel zonder data {(band.nodata_ratio * 100).toFixed(2)}%, datatype {band.dtype ?? 'n.v.t.'}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <div className="dataset-tool-group">
        <h4 className="dataset-tool-heading">Raster herprojecteren</h4>
        <p className="dataset-tool-helper">Maak een afgeleid raster in een ander coördinatenstelsel.</p>
        <div className="dataset-tool-grid">
          <label className="dataset-tool-field">
            <span className="dataset-tool-label">Doel-CRS</span>
            <input
              value={rasterReprojectCrs}
              onChange={(event) => onSetRasterReprojectCrs(event.target.value)}
              placeholder="EPSG:31370"
            />
            <span className="dataset-tool-helper">Coördinatenstelsel van het afgeleide raster.</span>
          </label>
          <label className="dataset-tool-field">
            <span className="dataset-tool-label">Herbemonstering</span>
            <select value={rasterReprojectResampling} onChange={(event) => onSetRasterReprojectResampling(event.target.value)}>
              <option value="nearest">nearest</option>
              <option value="bilinear">bilinear</option>
              <option value="cubic">cubic</option>
            </select>
            <span className="dataset-tool-helper">Dichtstbijzijnd behoudt klassen; bilineair en kubisch verzachten continue rasters.</span>
          </label>
        </div>
        <div className="dataset-tool-action-row">
          <button type="button" onClick={onRunRasterReproject}>
            Raster herprojecteren
          </button>
        </div>
      </div>
      <div className="dataset-tool-group">
        <h4 className="dataset-tool-heading">Raster begrenzen</h4>
        <p className="dataset-tool-helper">Beperk het raster tot een bestaand werkgebied.</p>
        <label className="dataset-tool-field">
          <span className="dataset-tool-label">Werkgebied</span>
          <select value={selectedClipAreaId} onChange={(event) => onSetSelectedClipAreaId(event.target.value)}>
            {areas.map((area) => (
              <option key={area.id} value={area.id}>
                {area.name}
              </option>
            ))}
          </select>
        </label>
        <div className="dataset-tool-action-row">
          <button type="button" onClick={onRunRasterClip} disabled={areas.length === 0}>
            Raster begrenzen
          </button>
        </div>
        {areas.length === 0 ? <p className="dataset-tool-error">Maak eerst een werkgebied aan.</p> : null}
      </div>
      <div className="dataset-tool-group">
        <h4 className="dataset-tool-heading">Beeldtegels maken</h4>
        <p className="dataset-tool-helper">Maak beeldtegels voor detectie of segmentatie.</p>
        <div className="dataset-tool-grid">
          <label className="dataset-tool-field">
            <span className="dataset-tool-label">Tegelgrootte</span>
            <input
              type="number"
              min={1}
              value={rasterTileSize}
              onChange={(event) => onSetRasterTileSize(Number(event.target.value))}
            />
            <span className="dataset-tool-helper">De tegelgrootte moet groter zijn dan nul.</span>
          </label>
          <label className="dataset-tool-field">
            <span className="dataset-tool-label">Overlap</span>
            <input
              type="number"
              min={0}
              value={rasterTileOverlap}
              onChange={(event) => onSetRasterTileOverlap(Number(event.target.value))}
            />
            <span className="dataset-tool-helper">De overlap moet kleiner zijn dan de tegelgrootte.</span>
          </label>
          <label className="dataset-tool-field">
            <span className="dataset-tool-label">Bestandsnaamvoorvoegsel</span>
            <input
              value={rasterTileOutputName}
              onChange={(event) => onSetRasterTileOutputName(event.target.value)}
              placeholder="optioneel"
            />
            <span className="dataset-tool-helper">Optioneel voorvoegsel voor de aangemaakte tegels.</span>
          </label>
        </div>
        <div className="dataset-tool-action-row">
          <button type="button" onClick={onRunRasterTile} disabled={!isRasterTileInputValid}>
            Beeldtegels maken
          </button>
        </div>
        {!isRasterTileInputValid ? (
          <p className="dataset-tool-error">
            De tegelgrootte moet groter zijn dan nul en de overlap moet positief en kleiner zijn dan de tegelgrootte.
          </p>
        ) : null}
      </div>
      <h4>Spectrale indexen</h4>
      <div>
        <p>Gebruik de beschikbare bandnummers uit het rasterbestand, beginnend bij 1.</p>
        <div className="dataset-tool-group">
          <h4 className="dataset-tool-heading">NDVI</h4>
          <p className="dataset-tool-helper">Vegetatie-index op basis van nabij-infrarood en rood.</p>
          <div className="dataset-tool-grid">
            <label className="dataset-tool-field">
              <span className="dataset-tool-label">NIR-band</span>
              <input type="number" min={1} value={ndviNirBand} onChange={(event) => onSetNdviNirBand(Number(event.target.value))} />
            </label>
            <label className="dataset-tool-field">
              <span className="dataset-tool-label">Rode band</span>
              <input type="number" min={1} value={ndviRedBand} onChange={(event) => onSetNdviRedBand(Number(event.target.value))} />
            </label>
          </div>
          <div className="dataset-tool-action-row">
            <button type="button" onClick={onRunRasterNdvi}>
              NDVI berekenen
            </button>
          </div>
        </div>
        <div className="dataset-tool-group">
          <h4 className="dataset-tool-heading">NDWI</h4>
          <p className="dataset-tool-helper">Waterindex op basis van nabij-infrarood en groen.</p>
          <div className="dataset-tool-grid">
            <label className="dataset-tool-field">
              <span className="dataset-tool-label">NIR-band</span>
              <input type="number" min={1} value={ndwiNirBand} onChange={(event) => onSetNdwiNirBand(Number(event.target.value))} />
            </label>
            <label className="dataset-tool-field">
              <span className="dataset-tool-label">Groene band</span>
              <input type="number" min={1} value={ndwiGreenBand} onChange={(event) => onSetNdwiGreenBand(Number(event.target.value))} />
            </label>
          </div>
          <div className="dataset-tool-action-row">
            <button type="button" onClick={onRunRasterNdwi}>
              NDWI berekenen
            </button>
          </div>
        </div>
        <div className="dataset-tool-group">
          <h4 className="dataset-tool-heading">NDBI</h4>
          <p className="dataset-tool-helper">Bebouwingsindex op basis van kortgolvig en nabij-infrarood.</p>
          <div className="dataset-tool-grid">
            <label className="dataset-tool-field">
              <span className="dataset-tool-label">SWIR-band</span>
              <input type="number" min={1} value={ndbiSwirBand} onChange={(event) => onSetNdbiSwirBand(Number(event.target.value))} />
            </label>
            <label className="dataset-tool-field">
              <span className="dataset-tool-label">NIR-band</span>
              <input type="number" min={1} value={ndbiNirBand} onChange={(event) => onSetNdbiNirBand(Number(event.target.value))} />
            </label>
          </div>
          <div className="dataset-tool-action-row">
            <button type="button" onClick={onRunRasterNdbi}>
              NDBI berekenen
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
