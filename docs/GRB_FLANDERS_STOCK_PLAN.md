# Plan: a stored source stock on a fixed national grid

Status: M1 and M2 built on 2026-12-24, and the Flanders stock was filled that
day (see "Implementation" and "First fill" below). The same stock also serves
the BWK nature map and the three heaviest Walloon sources, with a compact tile
format. The measurement of M3 is done (see "Production measurement"); its
clean-up waits for a decision.
The plan started with GRB in Flanders, which the sections up to "Milestones"
describe. Figures are measurements of 2026-12-23 unless marked as an estimate.

Decisions of 2026-12-24: the freshness limit is 7 days; the stock is built and
filled first, and the duplicate GRB copies are retired afterwards from a list
of what goes. The disk minimum of 150 GB stays: on 2026-12-24 the cache pool
had 178 GB free, enough for the stock without crossing it.

## Why

A 30 km selection in Flanders takes about 29 minutes, and most of that time
goes to the GRB layers. The official GRB service returns at most 1,000 objects
per request. Over the last three days a GRB partition took 178 s on average and
up to 28 minutes (64 partitions). Every selection fetches its GRB objects
again, even where an earlier selection already fetched the same ones.

The goal is to fetch GRB for Flanders once, keep it fresh in the background,
and let selections clip the stored objects locally. Analyses must keep their
current provenance: which source, when fetched, which responses.

## How it works today

- `AoiOperationService._partition` lays a square EPSG:31370 grid that starts
  at the lower-left corner of each selection's bounds. Two different
  selections never share a cell.
- The partition identity includes the operation. `find_partition_output`
  therefore reuses a partition only within the same operation (resume). The
  request-hash cache of `GrbAcquisitionService` reuses a dataset only for an
  identical bounding box within 24 hours.
- Each partition stores its own dataset: a GeoJSON file plus rows in
  `vector_features`. Overlapping selections store the same objects again.
  Production now holds 446 GRB datasets, with 10.3 GB of files and 9.9 million
  `vector_features` rows. That is about half of the 25 GB database.
- GRB objects have an official identity (`<collection>:<id>`), which the
  acquisition already requires.

## Measured volume for Flanders

The national counts come from 40 random 2×2 km squares inside Flanders
(13,626 km²), counted with WFS `resultType=hits`. GRB reports no national
totals. The margins are 95 % intervals.

| Product | GRB collections | Objects | Margin |
|---|---|---|---|
| Buildings | GBG | 4.95 M | ±1.19 M |
| Parcels | ADP | 5.11 M | ±0.83 M |
| Roads | Wegsegment | 0.89 M | ±0.16 M |
| Water | WTZ, WLAS, WGR | 0.85 M | ±0.13 M |
| **Total** | | **11.8 M** | |

Storage measured in production:
- a `vector_features` row takes about 1.40 kB including indexes (26.3 GB for
  18.8 million rows);
- a GRB GeoJSON file takes 0.9-1.3 kB per object;
- the database dump of a pre-deploy backup is about 19 % of the database size
  (4.8 GB for 25 GB).

The measured throughput was 70-650 objects per second per product. That gives
about 21 hours to fetch the whole stock once with one request at a time per
product, and between 18 and 62 hours depending on how fast the service
answers.

## Design

### 1. A fixed national grid

- Cells are 5 km squares in EPSG:31370 with a fixed origin at (0, 0); the
  cell id is `e<x/5000>n<y/5000>`. About 700 cells cover Flanders, so the
  four products make about 2,800 tile fetches.
- A 5 km cell holds about 9,000 buildings on average. A dense urban cell can
  hold several times that, still below `GRB_MAX_FEATURES` (150,000). A cell
  above the limit is split into four, as partitions are today.
- The grid applies only to the stock; the current partition planning stays
  as it is for other providers.

### 2. A tile store

- A new table `source_stock_tiles` holds one row per provider, product and
  cell:
  - `cell_id`, `fetched_at` and `source_version`;
  - `feature_count`;
  - the receipt: request URLs, response SHA-256 digests and page count;
  - `status` (`ready`, `stale`, `failed`) and a link to the stored objects.
- Objects are stored once per tile, in PostGIS only: there is no GeoJSON file
  per tile. An export builds its file on request. This saves the 0.9-1.3 kB
  per object that files cost today.
- An object that crosses a cell border is stored in each tile it touches.
  Assembly removes duplicates by its official identity.
- Stock tiles do not appear in the project dataset list. Otherwise that list
  would grow by about 2,800 items, which would undo the gain from #115.

### 3. The selection path

For a GRB request on a selection in Flanders:

1. Take the grid cells the selection intersects.
2. A cell with a `ready` tile within the freshness limit is clipped locally:
   PostGIS intersection with the selection, duplicates removed by identity.
3. A missing or stale cell is fetched in full, stored as a tile and then
   clipped. A selection therefore fills the stock as it goes.
4. The selection receipt lists the tiles used, with their `fetched_at` and
   response digests. The result shows the oldest fetch date ("GRB opgehaald
   op …").

Metrics such as footprint area, road length and parcel area stay as they are,
computed on the clipped objects.

### 4. Freshness

- `GRB_STOCK_MAX_AGE_DAYS` defaults to 7. A tile older than that counts as
  `stale`.
- The operator can still ask for a fresh fetch for one selection; it replaces
  the tiles involved.
- A result never presents stale objects as current. The fetch date is part of
  the result and the receipt.

### 5. Filling and refreshing

- A background job uses the existing job queue and restart recovery. It runs
  within a night window (default 01:00-06:00), one request at a time per GRB
  product, and the oldest or missing tiles go first.
- It can be stopped and resumed per tile, and it pauses during a deploy.
- Disk guard: the job stops when the cache pool has less than 150 GB free,
  and reports it on the Systeem page.
- The first fill takes about 4 nights inside the window, or about 21 hours
  when run without a window.

### 6. Backups

- Stock tiles can be rebuilt from the source, so the pre-deploy database dump
  leaves out the rows of both stock tables (`pg_dump --exclude-table-data`).
  The receipts that matter stay: every selection copies the receipts of the
  tiles it used into its own dataset provenance.
- After a restore the stock is empty, and the fill job fetches it again.
- With this, the stock adds nothing to the backups. Without it, every backup
  would grow by about 3 GB, or about 16 GB with 5 backups kept.

### 7. Retiring existing copies (separate decision)

Once the stock is live, the 446 per-selection GRB datasets are mostly
duplicates. Retiring the ones no analysis cites as evidence frees roughly the
10.3 GB of files and most of the database rows they hold. That is a deletion
of stored data, so it waits for an explicit decision and a list of what goes.

## Disk budget

The cache pool has 162 GB free on 2026-12-23, after reducing the pre-deploy
retention to 5. The agreed minimum is 150 GB.

| Step | Change | Free afterwards (estimate) |
|---|---|---|
| Stock, objects in PostGIS only (11.8 M × 1.40 kB) | +16.5 GB | ~145 GB |
| Backups, stock data excluded from the dump | +0 GB | ~145 GB |
| Retiring duplicate GRB copies (section 7) | −10 to −24 GB | ~155-170 GB |

Without step 7 the stock goes below the 150 GB minimum. The order is
therefore: build the stock, fill it, verify it, and retire the duplicates
before the minimum is crossed (the disk guard enforces it). The other option
is to agree on a lower minimum for this period.

## Milestones

### M1: grid, tile store and selection path

Build the grid, the tile store and the selection path, with a live fallback
and no background fill.

Acceptance:
- **Shared tiles:** two overlapping selections share their tiles; the second
  one fetches only missing cells.
- **Same results:** for Mol and a Ghent-Aalst rectangle the object counts and
  metrics equal those of the current path for the same day.
- **Complete receipts:** the receipt lists tiles, fetch dates and digests, and
  provenance stays `complete`.
- **No list growth:** the project dataset list does not grow.
- **Tests:** tests for the cell layout, duplicate removal on cell borders,
  freshness and the fallback.

### M2: fill and refresh job, backup exclusion

Acceptance:
- **Full stock:** the Flanders stock fills completely: all cells `ready` and
  the counts per product within the margins above.
- **Behaviour:** the night window, stop and resume, the deploy pause and the
  disk guard are each shown to work.
- **Backups:** a pre-deploy backup does not grow by more than 0.5 GB, and a
  test restore marks the tiles `stale`.

### M3: production measurement and clean-up

- **Measurement:** time a 30 km selection in Flanders before and after the
  stock, and record both in STATUS.
- **Clean-up:** retire the duplicate GRB copies after an explicit decision
  (section 7).

## Implementation (2026-12-24)

- **Products:** `STOCK_PRODUCTS` in `source_stock_service.py` lists what is
  kept in stock, per coverage zone:

  | Zone | Products | Fresh for |
  |---|---|---|
  | Flanders | GRB buildings, parcels, roads, water | 7 days |
  | Flanders | BWK and Natura 2000 habitat map 2025 (a fixed edition) | 30 days |
  | Wallonia | PICC buildings, AAPD cadastral parcels | 7 days |
  | Wallonia | SPW flood hazard map 2021 (a fixed edition) | 30 days |

- **Table:** `source_stock_tiles` has one row per product and cell, with the
  receipt and the objects as one compressed `payload` (migrations
  `202612240001` and `202612240002`).
- **Payload:** properties per column, identities as one list, coordinates as
  one array, each compressed (`source_stock_codec.py`). Sources that round to
  8 decimals have their coordinates stored as whole numbers. The encoder
  decodes its own result and compares every identity, property and geometry
  before a tile is stored. Eight production tiles with 201,057 GRB objects
  took 81 bytes per object, against about 700 bytes as table rows, and were
  read about three times faster.
- **Geometry checks:** for the Walloon sources the payload also records which
  geometries are valid, and the repaired area of those that are not. A
  selection then does not repeat checks that take seconds on a flood polygon
  with thousands of holes.
- **Tiles stored as rows:** the first version kept one row per object in
  `source_stock_features`. The stock job turns those tiles into payloads and
  empties the table when none is left. A tile whose rows do not match its
  object count is fetched again. A later migration can drop the table.
- **Request box:** a tile asks for the WGS84 envelope of its cell grown by
  200 m. EPSG:31370 is rotated up to about 1.5° against WGS84 at the edges of
  Belgium, and the service may map the box back by its corners only; the
  margin keeps the whole cell covered. Objects near a border sit in two tiles.
- **Dense cells:** a Walloon cell above the request limits is fetched as four
  quadrants, each with the same margin, up to three levels deep.
- **Completeness:** Walloon tiles go through the live request path with its
  checks: exact counts, OBJECTID lists and a hash per page. Only the clipping
  is left out. The receipt keeps the list requests and the hash of every page,
  not the page URLs that repeat the OBJECTID list.
- **Selection path:** `SourceStockService.selection` takes the cells a
  selection intersects and hands the stored objects within its bounds to the
  same normalisation and clipping code as a live fetch. Duplicates are removed
  by official identity, the newest tile first. For GRB it first fetches
  missing or stale cells. For the Walloon sources, whose cells take longer
  than the selection itself, a missing or stale cell means the live path.
- **Small selections:** a GRB selection whose bounding box is under 10 km²
  (`SOURCE_STOCK_LIVE_MAX_AREA_KM2`) and needs a missing or stale cell takes
  the live path. Once its cells are stored it uses the stock.
- **Fill job:** an in-process worker next to the AOI worker fetches one tile
  at a time inside the night window: missing cells first (Flanders, then
  Wallonia), then failed ones (after 6 hours), then tiles a day before they go
  stale. It stops below the disk minimum. A tile is replaced in one
  transaction, so a deploy or restart interrupts at most the tile in progress
  and leaves the previous one intact. There is no separate deploy signal.
- **Operator commands:** `python -m app.services.source_stock_service fill
  [--product grb/buildings] [--max-tiles N]` fills outside the window;
  `... compact` turns tiles stored as rows into payloads; `... status` prints
  the status.
- **Status:** `GET /api/v1/system/source-stock`, shown on the Systeem page.
- **Settings:** `SOURCE_STOCK_*` (the names started with `GRB_STOCK_` until
  the Walloon sources were added).
- **Space:** selections still store their own clipped dataset, as before, so
  every analysis keeps working unchanged. The stock removes the waiting, not
  those copies; retiring old copies is M3.

## First fill of Flanders (2026-12-24)

| Product | Cells | Stored objects |
|---|---|---|
| Buildings | 642 | 6,632,495 |
| Parcels | 642 | 6,529,740 |
| Roads | 642 | 1,122,406 |
| Water | 642 | 885,227 |

- All 2,568 tiles are `ready` without an error. The fill ran from 10:24 to
  12:38 UTC: 2 hours and 14 minutes, against an estimate of 21 hours.
- Stored objects count an object once per tile it touches and include the
  200 m margin and the parts of edge cells outside Flanders, so they are
  higher than the national estimate.
- A selection of 13 × 12 km near Ieper gave the same identities and geometries
  from the stock as live, for all four products: 35,856 buildings (4.3 s
  against 7.0 s), 37,557 parcels (5.1 against 10.5), 7,714 roads (0.8 against
  2.4) and 8,874 water objects (0.9 against 3.7).

## Production measurement (2026-12-24)

Work time of the partitions in production, for rectangles of about 30 km. The
earlier runs used the live services.

| Selection | Before | From the stock |
|---|---|---|
| GRB buildings, Ghent-Aalst (about 470,000) | 3,510 s | 363 s |
| BWK nature map, Ghent-Aalst (about 49,000) | 584 s | 47 s |
| PICC buildings, Mons-La Louvière (about 437,000) | 1,535 s (incomplete) | 563 s, during the fill |
| SPW flood hazard map, Mons-La Louvière (about 447,000) | 1,766 s | 253 s |
| AAPD parcels, Mons-La Louvière (about 326,000) | 1,440 s | 324 s |

Part of the gain for buildings comes from the import, which reads each geometry
once and writes with time-ordered keys. The server was busy with other work
during the runs from the stock.

The BWK map was filled the same day: 642 tiles without an error in about 25
minutes. In three blocks of 8 × 8 cells, 59,900 objects lie in the overlap of
neighbouring tiles, and every one was present in both.

## Why the Walloon sources came next

In the seven days up to 2026-12-24 these partitions took the most time:

| Source | Total |
|---|---|
| SPW flood hazard map 2021 | 238 min |
| AAPD cadastral parcels | 141 min |
| PICC buildings | 137 min |
| GRB buildings | 104 min |
| GRB parcels | 70 min |

Two test cells were fetched from the live services on 2026-12-24 in an
isolated environment: a rural one (`e42n18`, a selection of 3 × 3 km) and one
in Liège (`e47n29`, 2 × 2 km). For all three sources the stock gave the same
identities, geometries and properties as the live request:

| Source, cell | Objects in tile | Tile fetch | Selected | Stock | Live |
|---|---|---|---|---|---|
| PICC buildings, rural | 8,284 | 6 s | 483 | 0.1 s | 0.7 s |
| PICC buildings, Liège | 82,389 | 89 s | 15,777 | 2.6 s | 10.6 s |
| AAPD parcels, rural | 7,525 | 9 s | 1,102 | 0.2 s | 1.9 s |
| AAPD parcels, Liège | 46,244 | 64 s | 9,549 | 1.5 s | 9.8 s |
| Flood hazard, rural | 6,074 | 9 s | 1,466 | 0.2 s | 1.4 s |
| Flood hazard, Liège | 11,687 | 44 s | 634 | 0.3 s | 28.4 s |

Before the geometry checks were kept with the tile, the last row took 43.7 s
from the stock and 57.5 s live: one repaired flood polygon with 239,000 points
and 8,097 holes was checked in full six times per request.

## Out of scope for now

The BWK nature map was added on 2026-12-24: it is a fixed yearly edition, is
part of most Flemish selections, and 22 of the 26 s for a 9 × 9 km area were
spent waiting for the service.

The remaining vector sources (DOV, SIGEC, CNSW, the other PICC layers and
Brussels) take little time themselves. The PICC road axes took 16 minutes in a
30 km selection, but almost all of that was waiting behind the three Walloon
sources that now come from the stock. Adding a source is a line in
`STOCK_PRODUCTS`, once its volume and fill time are measured.

## Decisions

1. **Freshness limit:** 7 days (2026-12-24).
2. **Retirement:** once the stock is full and verified, from a list of what
   goes (section 7).
3. **Disk minimum:** stays at 150 GB; enough room on 2026-12-24.
