# Asset provenance and redistribution

The visual files distributed with GeoIntel were created for this project and
are released by the repository owner with the source under Apache-2.0. They do
not include private operator data, proprietary model weights, unpublished
imagery, or a bundled third-party geospatial dataset.

## Project artwork

The original PNG masters in `frontend/design-assets/portfolio/` are project
artwork from earlier versions of the landing page. Their WebP derivatives are
no longer distributed with the application.

The GeoIntel mark (`frontend/public/geointel-icon.svg` and the PNG sizes made
from it, including `deploy/unraid/`) is project artwork: a geometric letter G
on a rounded slate square, with a petrol selection point.

### Landing page

`frontend/public/portfolio/geointel-werkbank.webp` is a capture of the GeoIntel
workbench with the public demo project in Geel, whose two buildings are
synthetic. The visible basemap is © OpenStreetMap contributors; the attribution
is part of the image.

## Product captures and generated documents

Files in `docs/assets/portfolio/` are captures or diagrams of the GeoIntel
public-demo interface using synthetic/public demonstration content. The case
study at `output/pdf/geointel-case-study.pdf` is generated from repository
sources by `scripts/create_portfolio_case_study.py`.

Any provider name, logo, map attribution, or dataset title visible inside a
capture remains the property of its respective owner and is included only to
identify the source or reproduce the application's attribution UI. This
repository does not relicense or redistribute the underlying provider data.

### Geel Building QA captures

The `geointel-demo-*.webp` images and the `geointel-workbench-map.png`,
`geointel-workbench-quality.png` and `geointel-workbench-mobile.png` captures
were renewed on 2026-12-17 from the public guest demo of the running
workbench (revision `bb77f590`, with the quality-panel and map fixes of that
date applied in the interface). The demo project in Geel holds two synthetic
buildings and a saved comparison between a synthetic candidate layer and a
synthetic reference layer. The visible basemap is © OpenStreetMap
contributors; the attribution is part of each map image.

To reproduce, open the guest demo or load the built-in demo in **Bronnen** on
an empty stack. In **Kaart**, choose **Volledig werkgebied** (or draw a
rectangle around both buildings), keep **Bebouwing** selected and run
**Analyseer selectie**. In **Kwaliteit**, open **Meetwaarden bekijken** on the
saved comparison. The captures use Chromium with reduced motion at
1440 × 1050 (`demo-map`, `demo-sources`), 1366 × 900 (`workbench-map`,
`workbench-quality`), 390 × 844 (`demo-mobile`) and 375 × 812
(`workbench-mobile`) CSS pixels. The quality image is cropped to the saved
comparison and its measurements.

## Integrity

Release review verifies these paths through the repository's normal Git object
hashes and the public-release gate. Regenerated derivatives must come from a
tracked master or reproducible repository source; do not replace them with
unlicensed stock material, private screenshots, or local operator exports.
