# Changelog

All notable public changes are recorded here. Internal deployment events,
runtime evidence and model-review artifacts are intentionally not part of the
public repository.

## Unreleased

- **Large rectangles keep their edges.** A straight line in degrees is curved
  in Lambert 72, but only the corners of a selection were converted. A
  rectangle then lost a strip along its southern edge and gained one along its
  northern edge: at most 1 m for 7 km, 21 m for 30 km (0.4 of
  888 km²) and 235 m for 100 km (16 of 9,870 km²). Between a part of a large
  selection and the quarters of a neighbour that had been split, a gap of up to
  4 m remained; a flood polygon of 4 m² disappeared in it. Edges are now
  converted in steps of about 500 m, a difference of millimetres, for vector
  selections, the stock and every raster analysis.
- **Walloon selections could stop at a full page.** The ArcGIS server of the
  Walloon region at times leaves the "there is more" flag out of a full first
  page, and the request ended there without an error: 1,000 of 18,782 buildings
  in one 5 km cell. Of the 636 PICC building tiles stored on 2026-12-24, 29
  were cut off at a multiple of 1,000; the other 607 held every object that the
  source lists. This concerned PICC (buildings, roads, water), the soil map and
  Natura 2000. Paging now ends only at a page that is not full, and the objects
  received are compared with the count of the service. That count can be one off
  in either direction, so at a difference the source's own object list decides,
  and a missing object makes the request fail. Results from before this change
  are not reused for a new request. Parcels, the flood hazard map and the
  agricultural parcels already followed the object list. The names of Flemish
  watercourses beside depth profiles are paged the same way.
- **Nature map selections could miss objects.** The BWK and Natura 2000
  service filters a bounding box only approximately, and differently per page.
  Pages by offset then skip objects without an error: on 2026-12-24 four of
  five test areas of 5 to 8 km missed 17 of 1,745, 81 of 4,867, 58 of 2,940
  and 23 of 3,778 objects. The request now uses an exact window in Lambert 72,
  each page continues after the last object key, and the number of objects is
  checked against a count from the service; a difference makes the request fail
  instead of giving a result. The same five areas are complete that way. The
  operator scripts for Mol and the Kempen do the same. Results of more than
  1,000 objects from before this change can be incomplete and are not reused
  for a new request. The other sources that page by offset (GRB, the DOV soil
  map and UrbIS) were checked against smaller areas and missed nothing.
- The operator scripts for historical land use use the same exact window, a
  fixed page order and a count check, as a precaution: the stored Mol and
  Kempen editions that were compared with the source missed nothing. They ask
  for 1,000 objects per page, because a page takes the source 4 to 10 seconds
  whatever its size.
- **Faster image builds.** The release image copied 86 operator scripts in 86
  steps. They were repeated for every backend change and took 44 to 262 s per
  deploy on 2026-12-23 and 2026-12-24, and more on a busy server. It is one
  step now; the list of allowed scripts is unchanged.
- The source stock also serves the BWK and Natura 2000 map for Flanders.
- **Faster writes of large selections.** The embedded PostgreSQL ran with the
  defaults for a small machine (128 MB of cache, a checkpoint after 1 GB of
  log). It now gets 1 GB of cache, 4 GB of log between checkpoints, a
  checkpoint every 15 minutes and compressed log pages. New map features get
  keys that start with the time, so an import writes to a few pages of the key
  index instead of to a different page for every row. Measured on a copy with
  2.5 million rows, 60,000 new rows: 9.3-14.6 s with the old settings and
  4.2-5.6 s with the new ones; with an index larger than the cache, 9.1-10.3 s
  with the new keys against 14.8-15.6 s, and 51 MB of log against 135 MB. The
  log can take up to 3 GB more disk space.
- Storing an official vector selection is much faster. The import parsed every
  geometry up to six times, merged all of them only to find their bounding
  rectangle, and projected each polygon on its own for the approximate area.
  Each geometry is now parsed once and the checks run on all objects together;
  every check still runs. In a test environment on the busy production server,
  a selection of 54,500 GRB buildings went from 101 to 30 seconds, and the
  metadata step from 55 to 1.5 seconds. The stored objects and metadata are
  the same. Only a height value no longer takes part in the approximate area
  of a three-dimensional upload, a difference of millionths of a square metre.
- The source stock also serves the three heaviest Walloon sources: PICC
  buildings, AAPD cadastral parcels and the SPW flood hazard map. A selection
  uses it once its grid cells are stored, with the same result as a live
  request; until then it keeps requesting live. The Systeem page shows the
  stock per region, and `GET /api/v1/system/source-stock` replaces
  `/system/grb-stock`. The settings are now named `SOURCE_STOCK_*`.
- Stock tiles are stored as one compressed, verified payload instead of one
  table row per object: 81 bytes per GRB object instead of about 700, and
  about three times faster to read. Existing tiles are converted in place.
- Large polygons that need repair, such as the flood hazard areas along the
  Meuse, are repaired and checked once instead of up to six times per request.
- Selections of the NGI topographic constructions project and clip all
  objects at once. For 17,229 objects the clipping took 1.8 s instead of
  11 s, with the same geometries.
- A deploy with a migration that only changes the database no longer copies
  all of storage, and the capacity check before the backup respects the
  minimum free space of the Unraid pool. On 2026-12-24 a deploy passed that
  check and then ran out of space during the copy; the running release was
  restarted unchanged. The database dump uses zstd, which shortens the time
  the site is down during a deploy.
- GRB selections in Flanders use a stored stock. GRB objects are fetched once
  per 5 km grid cell and product, kept in PostGIS and clipped locally for each
  selection, with the same result as a live fetch. Results keep their receipt
  (the tiles used, their fetch time and response digests) and take their
  source version from the oldest tile. A night job (01:00-06:00 Brussels time)
  fills the stock and refreshes tiles before they turn 7 days old, and stops
  below 150 GB of free disk. The Systeem page shows the stock.
  Pre-deploy backups leave the stock rows out.

- The autodeploy keeps the newest 5 pre-deploy backups instead of 10. On
  2026-12-23 the 5 oldest were removed, which brought the free space on the
  cache pool from 141 GB to 162 GB.
- New plan [GRB_FLANDERS_STOCK_PLAN.md](docs/GRB_FLANDERS_STOCK_PLAN.md): a
  stored GRB stock for Flanders on a fixed national grid, based on volume and
  speed measurements of 2026-12-23.

- STATUS records the area list load measured in production after the display
  geometry change: 0.57 MB transferred instead of about 3.6 MB.

- The workspace loads a lighter area list. With `geometry=display` the list
  returns large region and province outlines simplified to about 2 m. Each
  area also reports the exact bounds of its stored geometry (`bbox`), which the
  workspace now uses for selections. The default list, the area detail and the
  analyses keep the exact geometry. For the production project the list drops
  from 9.8 MB to about 2 MB, and to about 0.6 MB compressed.

- STATUS records the dataset list load measured in production after the
  lighter list and API compression: 0.79 MB transferred instead of 47.1 MB.

- The project dataset list is lighter. Its items leave out the per-request
  audit trails of official-source acquisitions (request URLs and response
  digests) and report how many entries each trail holds; the dataset detail
  still returns them in full. The built-in proxy now compresses API JSON and
  the JavaScript and CSS assets. For the production project, loading the
  dataset list drops from 47.1 MB to 7.6 MB uncompressed, and to about 0.8 MB
  with compression.

- STATUS records the functional check of the workbench in production on
  2026-12-23: the audit and journey results, the defects found and fixed, the
  disk incident and the automatic backup retention.

- A coastal selection also gets a verified empty soil-map result when the
  provider returns an invalid (self-overlapping) polygon that lies outside the
  selection: after the usual geometry repair, or by its bounding box, the
  candidate is shown to miss the selection.

- Switching projects no longer pulls the operator back to the map. When the
  new project's datasets arrived, the map picked a default layer and also
  opened the map view, even if the operator had meanwhile gone to another
  page such as image analysis. Automatic layer choices now leave the current
  view alone; opening a layer by hand still shows the map.

- On the Bronnen page each panel scrolls on its own. A tall project panel
  spilled over the areas panel and its technical management section could not
  be opened. The release journey reads every page of a project's datasets, and
  `scripts/run_rc8_release_journeys.sh` accepts absolute paths.

- Along the coast, analysing a selection no longer reports source errors
  for sources that simply have nothing there. An official vector source whose
  candidates for the bounding box all lie outside the exact selection now
  returns a verified empty result (`candidates_outside_selection`), and a
  raster source without valid cells in the selection (for example DHMV or the
  Flemish land-cover map over the sea) is shown as a coverage gap
  ("Geen brondata") instead of a source error. The browser audit scripts use
  the current "Opgehaald bij analyse" label.

- The Tower autodeploy keeps the newest 10 pre-deploy backups after a
  successful deploy (`GEOINTEL_DEPLOY_KEEP_BACKUPS`), using the existing
  checksum-verifying retention tool. Unbounded backups had filled the shared
  cache pool.

- STATUS records the production verification of province selection, the
  map run of a background statistics job and restart recovery of such a job
  (2026-12-23); the roadmap item for province-scale selections is closed.

- The map search offers provinces and regions next to municipalities
  (`GET .../areas/admin-units`, `POST .../areas/admin-units/{kind}/{niscode}/activate`).
  Statistics for a province now follow its official NGI outline instead of
  its bounding rectangle. Raster acquisitions over such an Area are no longer
  labelled as a municipality, and the startup log counts interrupted
  statistics jobs that were queued again.

- STATUS records the production verification of partitioned statistics as a
  background job (2026-12-23).

- Partitioned terrain and flood-hazard statistics run as a background job
  (`POST .../raster/terrain/select/jobs`, `.../raster/flood-hazard/select/jobs`)
  in their own worker lane. The map workspace queues and polls them, so a
  province-sized selection no longer holds a request open for minutes, and a
  restart queues an interrupted run again instead of failing it.

- STATUS records the production measurement of Walloon vector acquisition
  speed after the bulk normalisation, count and resolution changes
  (2026-12-23).

- Official vector acquisitions (PICC, AAPD, SPW flood hazard, SIGEC, CNSW,
  NGI, BWK, DOV, UrbIS and Leefmilieu Brussel) are several times faster. A
  page is reprojected with one pyproj call, tested against the selection and
  clipped in bulk; features that need repair keep the per-feature path. The
  next page downloads during processing, and OBJECTID manifest pages download
  three at a time. Against the live services for 5 x 4 km of Namur: PICC
  buildings 73.4 s to 26.1 s, AAPD parcels 74.3 s to 22.4 s, flood hazard
  79.6 s to 42.7 s, with identical features, area and clip flags.
- Paged Walloon ArcGIS layers (PICC, CNSW, Natura 2000) count a selection
  before paging, so a partition that is too dense is split at once instead
  of after downloading up to the feature limit (548 s for one PICC building
  partition around Charleroi).
- Outbound acquisition requests resolve a host once per five minutes instead
  of twice per request, and connect to the address the outbound guard
  checked. In production the upstream resolver stalled for 4 to 10 seconds on
  more than half of parallel lookups, and the page downloads spent 57 % of
  their time waiting on it. Connecting to the checked address also closes the
  gap in which a second resolution could return a different address.

- STATUS records the production measurement of GRB acquisition speed after
  the paging and bulk-write changes (2026-12-23).

- Vector features are written to the database much faster. Rows go in as
  one bulk INSERT per batch of 5,000 instead of through per-object session
  bookkeeping, the CRS transformer is built once per source CRS instead of
  once per feature, and canonical WGS84 features that need no repair are
  checked and WKB-encoded in bulk (other features keep the per-feature path,
  with the same repairs and errors). Writing 100,000 features to PostGIS
  went from 32.2 s to about 14 s.

- GRB acquisitions are several times faster. Pages hold 10,000 features
  instead of 1,000 (the service answers 10,000 in about 2 s), the next page
  downloads while the current one is processed, and valid geometries are
  clipped in bulk with vectorised Shapely, keeping the per-feature path for
  geometries that need repair or cross the selection edge. On 5 x 5 km of
  Ghent the fetch went from 76.1 s to 13.7 s with identical features, area
  and clip flags.

- STATUS records the production measurement of large selections on
  2026-12-22/23 (Ghent-Aalst and Namur at about 900 km², the province of Namur
  envelope at 7,824 km² for elevation); the roadmap lists province-scale
  statistics and the missing Walloon sources as open work.

- A theme readout keeps waiting on a server acquisition while the backend
  restarts. Polling now continues over 502, 503, 504 and unreachable answers
  until the 60-minute wait ends; before, a deploy during a readout marked
  every waiting theme as a source error although the server finished it.

- The SPW 1 m terrain source is provisioned as a tiled GeoTIFF. The official
  file stores full-width strips, and one 17 km partition of an 895 km²
  readout around Namur read more than 150 GB from it in 35 minutes. The
  provisioner now rewrites a stripped source as 512 x 512 tiles with identical
  cells and records both checksums.
- A replayed AOI acquisition retries an unexpected partition error within its
  attempt budget, as other partitions already did. A transient CNSW failure in
  the same readout had marked the whole theme partial.

- AOI worker lanes follow the upstream service instead of the adapter. The
  eleven Walloon vector products of a 895 km² readout around Namur queued 44
  partitions behind each other in one lane; the SPW ArcGIS layers now share a
  lane while SIGEC, CNSW, Natura 2000, habitats, flood hazard, AAPD and NGI
  each run in their own, up to six lanes at a time.

- A deploy no longer fails while an AOI partition is downloading. The release
  script stops the backend within 60 seconds before its backup; a worker that
  waited for a running GRB partition of several minutes made the deploy
  refuse and briefly took the site offline while the old release restarted.
  Worker lanes now run on daemon threads and are not awaited on shutdown; the
  interrupted partition is requeued at the next start.

- Large selections in dense areas now finish for buildings and other vector
  sources. A 906 km² readout around Ghent failed for GRB buildings because
  one 17 km partition held more than 150,000 buildings. A partition that
  exceeds its source's feature or byte limit is now replaced by quadrants, up
  to three levels deep, and the remaining partitions continue. The worker
  also runs each provider in its own lane, so a slow building download no
  longer holds back land cover, elevation or other themes of the same
  selection. In the map readout, waiting for such a server acquisition no
  longer occupies one of the three read slots: stored sources and direct
  requests of the other themes appear meanwhile. A readout waits up to an
  hour for a server acquisition and then reports how far it got; reading the
  theme again later reuses the parts already fetched.

- Brussels environment layers (flood hazard, biotopes, soil quality, water
  atlas) are fetched in verified quadrants when a selection holds more
  features than one provider request returns. The pluvial flood map for a
  4.7 km² selection in central Brussels previously failed with
  `OFFICIAL_VECTOR_SELECTION_TOO_LARGE`.
- UrbIS Land Cover blocks now answer the land-cover theme in Brussels instead
  of built-up area, including blocks acquired earlier. A theme no longer lists
  a smaller stored snapshot of another product beside a source that measures
  the whole selection in the same region, and the coverage gap note no longer
  appears for Brussels when DHMV measured the whole selection there.
- The Unraid container can join the reverse proxy's Docker network
  (`GEOINTEL_PROXY_NETWORK`). Behind a proxy that reached GeoIntel through
  the published port, operator sign-in was refused as plaintext whenever
  Docker's address pool lay outside `172.16.0.0/12`; the runner now joins the
  proxy network and refuses a network outside the trusted range.
- Large selections, up to a province or a region, now return complete raster
  results. Land cover in Flanders and Wallonia, the Departement Omgeving
  themes (space occupation, open space, forest, agriculture, population
  density, node value, service level), elevation in Flanders and Wallonia and
  Flemish flood hazard combine every stored partition of the selection,
  counting each cell once; before, several of them answered from the first
  partition only. Elevation and flood hazard no longer stop at about 300 km²:
  beyond the mosaic budget they are analysed partition by partition, with
  histogram percentiles that say so in their aggregation method. A raster
  that covers only part of a selection states the covered share instead of
  passing as complete. Walloon land-cover evolution stays available for
  selections up to 20 km; a larger selection no longer fails on fetching the
  earlier editions whole.
- Reading out all themes in the guest demo no longer waits minutes for the
  guest budget. Source fetches and selections of stored data now have their
  own per-session budgets (24 and 60 per minute,
  `GEOINTEL_GUEST_ACQUIRE_REQUESTS_PER_MINUTE` and
  `GEOINTEL_GUEST_READ_REQUESTS_PER_MINUTE`); assistant, AI/QA, export,
  comparison and derivation requests keep the budget of four per minute, and
  the limit of two concurrent guest computations is unchanged.
- The map legend, scale bar and position readout stay above the analysis
  progress bar, and the progress steps show as icons when the map column is
  narrow instead of overlapping.
- A selection below a source's minimum size shows as "Te klein" with the
  minimum, not as a source failure; size limits are explained in Dutch. The
  share of the selection that a layer covers is capped at 100%.
- The land-cover theme now works in Flanders with the Digitaal Vlaanderen
  Bodembedekkingskaart 2021 (1 m), fetched for the selection at analysis
  time. Cells are mapped to the 16 legend classes by exact colour, and an
  unknown colour stops the request instead of being guessed.
- Landbouw no longer shows the forest result. Products derived from one
  source edition, such as forest and agricultural land use, could share one
  dataset when both happened to be empty in an area; each product now keeps
  its own dataset and source snapshot.
- The theme list no longer says "Op aanvraag": themes fetched at analysis
  time say so and name their source, or "bron per regio" while the region is
  still unknown. A stored layer from another region, such as Walloon land
  cover or North Sea planning in a Flemish work area, no longer counts as a
  local source; without a work area the visible map decides.
- The insight panel lists a layer once when an older, smaller snapshot of the
  same product overlaps the current one. Opening a layer for another theme
  no longer makes the map switch between two themes in a loop.
- Class maps such as the Bodembedekkingskaart show their classes with the
  official colours in the map legend instead of a lower-to-higher value ramp.
  The insight panel no longer reports a source as partly covered when a layer
  fetched for the selection covers all of it.
- The map workbench docks the theme panel and the insight panel to the
  screen edges at full height instead of floating them over the map. Both
  collapse to a tab on the map's edge at every desktop width, and the
  workbench remembers the choice. The insight sections sit on one row,
  per-layer areas use two decimals and bars in the layer's own colour, and
  the map toolbar keeps its buttons intact on narrower screens.
- The background workers keep running when a database poll fails and retry
  with a backoff of at most one minute; readiness reports a worker that
  stopped unexpectedly. Retryable area-operation partitions now wait 30 s,
  doubling up to ten minutes, before the worker tries them again.
- Guest sessions can no longer start a detection-versus-reference quality
  check on datasets outside the demo project.
- The all-in-one container stops nginx, the backend and PostgreSQL in order
  on `docker stop`, and the release script stops the container before
  removing it, so PostgreSQL no longer needs crash recovery after every
  deploy. The container also ends when nginx or PostgreSQL exits, so Docker
  restarts it instead of serving a frontend without a database.
- The container's nginx takes the visitor's address from Nginx Proxy
  Manager's `X-Forwarded-For`, so sign-in limits apply per visitor instead of
  to everyone behind the proxy, and refuses sign-in requests over 64 KiB.
- `docs/CI_SUPPLY_CHAIN.md` no longer describes a CI deploy job: production
  deploys from `main` on the host without waiting for CI.

- Group map themes and show source availability and test data beside the
  measurements. Add location search, map styles, scale, layer controls,
  object zoom, area comparisons and a wider results view.
- Add a searchable source inventory, selection outlines in AI Questions,
  clearer quality explanations and a comparison view for linked aerial images.
- Support a separate validated GRB building import for the Geel demo.
  Existing QA fixtures remain available for repeatable comparisons.

- Update the Debian kernel headers (linux-libc-dev) in the production image
  and enforce the 6.1.195-1 security floor for CVE-2026-145924 and related
  kernel advisories, which the image scan reported as CRITICAL and HIGH and
  which blocked the deploy.
- README screenshots show the current light workbench with square corners:
  the map analysis, sources, quality review and both mobile views.
- **Bewijs op kaart tonen** in **Kwaliteit** now opens the review lens on the
  map, so the evidence layer (or its honest count of zero objects) is visible
  instead of a map without the evidence.
- The quality check lists the six core measurements once; only measurements
  outside that set appear under **Overige meetwaarden**. Long measurement
  labels wrap inside their own column.
- The mobile **Inzichten** button keeps a dark background on hover and after a
  tap, so its white label stays readable.
- Refinement of the workbench and landing page: the workspace tabs form one
  segmented track with icons, steps show as points on a line with a check when
  done, key figures sit in tiles, theme rows on the map highlight on hover and
  selection, and panels share one radius and a lighter shadow. Inter now uses
  its optical-size axis. The landing page centres its opening above a large,
  framed capture of the current workbench, with the capabilities as cards.
- Square corners throughout the workbench, the landing page and the logo;
  only status dots, loading dots and radio buttons stay round.
- Error messages are Dutch and readable: technical error codes no longer
  appear in the visible text, network and gateway failures get a Dutch
  sentence by HTTP status, and the frontend fallback texts for map selection,
  dataset tools, change detection and building detection are translated.
- Backend messages that reach the interface are Dutch: coverage notes and
  warnings, generic validation and server errors, guest limits, change
  detection and quality-control warnings (without dataset identifiers),
  provider and model notes (without internal release references), the
  dataset consumption gate and all "not found" messages. Error codes, status
  codes and response shapes are unchanged.
- The dataset download on the Downloads page is disabled, with the reason,
  when the server's export gate would refuse the dataset (test data,
  incomplete provenance, validation not passed, quarantine). Analysis run
  identifiers are no longer shown as raw values there.
- Raw status values in the calibration table and the latest selection check
  are shown as Dutch labels, with the check time in nl-BE format.
- Removed an unused workspace illustration component.
- Update the Debian login and passwd packages in the production image and
  enforce the Bookworm deb12u1 security floor for CVE-2026-150246, which the
  image scan reported as HIGH and which blocked the deploy.
- New visual identity for the sign-in page and the workbench, replacing
  Obsidian Atlas: the map fills the screen and the theme and insight panels
  float over it as white panels; the other workspaces are white panels on a
  grey canvas. One petrol accent replaces the former teal and marks the
  selection and primary action, with the Inter typeface, a new mark and one
  top bar with tabs instead of the navigation rail. Analysis results lead with
  the main figure and its share of the selection. The light theme is now the
  default; the dark theme remains available.
- The landing page leads with a capture of the workbench itself, a short
  heading and two actions. Its heading and the national workspace name no
  longer mention the North Sea; maritime sources and themes still do.
- Finishing pass over the workspaces: a compact page header with the active
  context as one framed group, status labels with a dot, source domains as
  tiles, neutral empty states, warnings with a single amber line, one heading
  size per panel, the active tab and pressed toggles in light petrol, and
  footnote-style explanations and non-wrapping actions in the insights panel.
- The validation scope of the building detection model is now written in
  Dutch, so the image analysis view no longer shows an English sentence.
- Scores in the detection, segmentation and quality views use Belgian Dutch
  notation. Guest sessions run at most two theme queries at once, matching the
  server limit.

- Update the installed Debian util-linux packages in the production image
  and enforce the Bookworm deb12u4 security floor for CVE-2026-53613.

- Obsidian Atlas updates the sign-in screen and workbench, reserves space for
  map results and progress, and adds coverage and quality inspection, keyboard
  navigation of historical measurements, motion controls and high contrast.
  A selected theme alone no longer marks its sources as ready.

- Repository prepared for publication: coding-assistant prompts, handoffs,
  milestone archives and agent instructions removed; the repository hygiene
  check now rejects them. The measurement record is now
  `docs/EVIDENCE_LOG.md`.
- Readiness gate repaired: it no longer requires the removed `AGENTS.md`.
- README, CONTRIBUTING and the documentation index restructured.
- Gitleaks allowlist covers dataset product keys such as `urbis_dtm_2021`.
- The public-source workflow now only builds, scans and verifies the export;
  automatic publishing to a separate repository was retired. The repository
  hygiene check no longer exempts that workflow.

## 1.0.0 - 2026-11-19

- Initial public GeoIntel workbench for Belgium and the Belgian North Sea.
- Map-first raster/vector workflows, governed acquisitions, GeoAI adapters,
  QA/QC, provenance, exports and an Unraid-oriented container deployment.
- Prepared the repository for public release under Apache-2.0.
- Reworked the README around user workflows, capabilities and supported setup.
- Removed generated accuracy evidence, production snapshots and internal
  execution records from the public source tree.
- Bound guest access to a reserved public-demo identity, protected that project
  from operator uploads and mutations, and added guest compute limits.
- Required production provenance before HTTP-triggered model loading.
- Added decoded-raster resource budgets and downsampled preview reads.
- Reduced unauthenticated health responses to coarse status information.
- Pinned production container base images by digest.
- Self-contained Tower deployment (`geointel-autodeploy.sh` on a five-minute
  schedule) without a CI runner or external deploy controller; the
  pre-deploy storage snapshot is skipped when no migration is pending.
- Container scan and SBOM run on the candidate root filesystem instead of an
  exported image archive, with a Docker free-space guard before build and scan.
- The all-in-one image ships the PostgreSQL server matching its PostGIS
  library and checks `CREATE EXTENSION postgis` at build time.
- Backups that still contain the unused legacy `postgis_tiger_geocoder`
  extension restore on the PostGIS 3.7 image again; a migration drops that
  extension, and a failed rollback restore restarts the previous container.
- Guest login and the public demo workflow work again on databases whose
  demo fixtures carry source provenance; the demo gates its fixture reference
  as fixture QA evidence, while operator QA still requires a governed
  reference.
- The Unraid deployment runs the queued analysis worker
  (`GEOINTEL_ANALYSIS_WORKER_ENABLED=true`); Detection Lab runs queued from the
  UI no longer stay `queued` forever.
- An area-scoped Geo-assistant question no longer takes several minutes: the
  edge-disclosure count stopped steering PostgreSQL onto the geometry index
  (Mol context 168 s to 24 s, identical results).
- The open "Sluit inzichten" toggle sits next to the insights drawer again
  instead of underneath it.
- Release journeys follow the current workbench (municipality search,
  explicit "Analyseer selectie", queued GPU detection on a governed
  orthophoto) and assert that legacy datasets without provenance are refused
  for export.
- Security updates for Pillow, certifi, filelock, libexpat, apt and Perl.
- Release tags are SSH-signed with the key in `docs/release-allowed-signers`.
