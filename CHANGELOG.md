# Changelog

All notable public changes are recorded here. Internal deployment events,
runtime evidence and model-review artifacts are intentionally not part of the
public repository.

## Unreleased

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
