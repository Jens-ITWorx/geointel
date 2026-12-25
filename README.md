# GeoIntel

**A map-first geospatial workbench for Belgium and the Belgian North Sea.**

Choose an area, inspect source coverage and compare spatial results with the evidence behind them. GeoIntel keeps data versions, spatial context and review records together so a GeoJSON export can be traced back to the analysis that produced it.

![GeoIntel map showing two synthetic building footprints, their calculated coverage, and the GeoJSON download](docs/assets/portfolio/geointel-demo-map.webp)

## Explore the workbench

The built-in **Geel Building QA** demo compares a synthetic candidate layer with a synthetic reference layer. It includes a generated context raster and runs without a model download. Its measurements describe the sample only.

1. In **Bronnen** (Sources), open **Geavanceerd projectbeheer** and choose **Demonstratiegegevens laden**.
2. In **Kaart** (Map), choose **Volledig werkgebied**, select **Bebouwing** and run **Analyseer selectie** to see building coverage and GeoJSON export.
3. In **Kwaliteit** (Quality), inspect the saved comparison, precision, recall and the counts of missed and extra detections.

![Saved quality comparison showing precision, recall, and mismatched object counts](docs/assets/portfolio/geointel-demo-quality.webp)

[Demo sources](docs/assets/portfolio/geointel-demo-sources.webp) · [Mobile demo](docs/assets/portfolio/geointel-demo-mobile.webp) · [Asset provenance](docs/ASSET_PROVENANCE.md)

| Map workbench | Quality review |
| --- | --- |
| ![Drawn area with building coverage and the insights panel](docs/assets/portfolio/geointel-workbench-map.png) | ![Saved quality check with its score, status and history](docs/assets/portfolio/geointel-workbench-quality.png) |

The mobile workbench keeps the same analysis context on a narrow screen.

<p align="center"><img src="docs/assets/portfolio/geointel-workbench-mobile.png" width="300" alt="GeoIntel mobile workbench"></p>

The interactive map requires WebGL 2.

## What it does

- **Source-aware mapping:** official boundaries, vector and raster layers, orthophotos, regional and maritime sources, and explicit coverage.
- **Spatial analysis:** coordinate-system normalization, clipping, buffering, joins and raster statistics.
- **Governed GeoAI:** PyTorch, YOLO and SAM-compatible model workflows with immutable revisions and release gates.
- **Quality before publication:** precision, recall, F1, IoU, false-positive and false-negative evidence, plus human review.
- **Traceable output:** reproducible GeoJSON and artifacts linked to the selected area, input versions and model revision.

Model detections are reviewable proposal evidence until the relevant release gate passes. Official footprints are not assumed to be perfect image labels; temporal validity and spatial leakage are checked during training and calibration.

## Quick start

Requirements: Docker Engine with Compose. From the repository root:

```bash
docker compose up --build
```

Open <http://localhost:1202>. The development stack uses Python 3.11+, Node 20.19+ or 22.12+, and PostgreSQL/PostGIS. Set `GEOINTEL_AUTH_ENABLED=true` and explicitly opt in with `GEOINTEL_GUEST_ACCESS_ENABLED=true` only for a dedicated public-data demo. Guest sessions are short-lived and project-bound; administration and uploads remain restricted.

## Work through an area of interest

Begin with a small area, select the appropriate source coverage and inspect acquisition dates, coordinate reference systems and quality indicators. Compare the source layers before running an optional model. Review the result against the input evidence, then export the geometry with its provenance.

Do not treat missing coverage as an empty real-world scene. Building footprints and roof geometry answer different questions, and results from different dates may not be directly comparable. An inference workflow needs the configured model artifacts and supported runtime in addition to a working map interface.

## Technical overview

```mermaid
flowchart LR
    Web[React, TypeScript and MapLibre] --> API[FastAPI]
    API --> GIS[GeoPandas, Shapely and Rasterio]
    API --> Jobs[PostgreSQL job queue]
    Jobs --> AI[PyTorch inference]
    GIS --> DB[(PostgreSQL and PostGIS)]
    AI --> DB
    DB --> QA[QA and provenance]
    QA --> Web
```

Configured AI inference can use NVIDIA/CUDA and fails closed when a required accelerator is unavailable. A deployment needs persistent PostGIS and artifact storage, authentication, HTTPS, health checks, backups and a tested restore path. Do not place private model weights, credentials or operational exports in this repository.

For source checks, run `python -m compileall backend/app`, the backend pytest suite, and the frontend typecheck, unit tests and build. `backend/` contains the API and spatial workflows; `frontend/` contains the UI; `contracts/` contains shared interfaces; `fixtures/` contains safe examples.

## Public-source provenance

This is a reviewed content-only export from a private canonical repository. `PUBLIC_SOURCE_MANIFEST.json` records the source revision and hashes; private Git history is absent. GeoIntel is licensed under [Apache 2.0](LICENSE). See [SECURITY.md](SECURITY.md) for vulnerability reporting.
