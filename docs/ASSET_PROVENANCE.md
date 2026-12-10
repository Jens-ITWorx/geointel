# Asset provenance and redistribution

The visual files distributed with GeoIntel were created for this project and
are released by the repository owner with the source under Apache-2.0. They do
not include private operator data, proprietary model weights, unpublished
imagery, or a bundled third-party geospatial dataset.

## Project artwork

The original PNG masters in `frontend/design-assets/portfolio/` and their
optimized WebP derivatives in `frontend/public/portfolio/` are project artwork.
The WebP files are mechanical resizes of the corresponding masters; the
reproduction command is documented in `frontend/design-assets/README.md`.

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

The `geointel-demo-*.webp` images were captured from a clean local GeoIntel
1.0.0 stack at source revision `d769835ea529f6fb826e98a9eaaeb835d4d99c7e`.
The built-in **Demonstratiegegevens laden** action populated the sample from
repository fixtures, including generated raster context and both geometries
used in the saved quality comparison. The map shows the calculated coverage of the synthetic building
layer. External basemap tiles were left blank during capture.

To reproduce, start the Compose stack with an empty database, load the built-in
demo in **Bronnen**, and open the saved comparison in **Kwaliteit**. In **Kaart**, choose
**Volledig werkgebied**, select **Bebouwing**, and run **Analyseer selectie**.
The captures use Chrome at 1440 × 1050 and 390 × 844 CSS pixels, with reduced
motion. The quality image is cropped to the comparison and its measurements.

## Integrity

Release review verifies these paths through the repository's normal Git object
hashes and the public-release gate. Regenerated derivatives must come from a
tracked master or reproducible repository source; do not replace them with
unlicensed stock material, private screenshots, or local operator exports.
