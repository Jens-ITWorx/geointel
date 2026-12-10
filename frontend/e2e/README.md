# Browser journeys (e2e)

Two Playwright scripts run against a **running GeoIntel stack** (backend + frontend).
They are not part of `npm run test:unit` and are not run in CI.

| Script | npm script | What it checks |
| --- | --- | --- |
| `releaseJourneys.mjs` | `npm run test:e2e` | RC8 Belgium/North Sea release journeys on seven golden areas (API + browser) |
| `uxAudit.mjs` | `npm run test:e2e:ux` | RC9 UX audit: accessible names, layout at several viewports, screenshots |

## Prerequisites

```bash
cd frontend
npm ci
npx playwright install chromium
```

## Configuration

| Variable | Flag | Default | Used by |
| --- | --- | --- | --- |
| `GEOINTEL_BASE_URL` | `--base-url` | `http://127.0.0.1:1202` | both |
| `GEOINTEL_GOLDEN_AREA_MANIFEST` | `--golden-manifest` | `../artifacts/rc8-golden-areas.json` | `releaseJourneys.mjs` |
| `GEOINTEL_RELEASE_JOURNEY_OUTPUT` | `--output` | `../artifacts/rc8-release-journeys` | `releaseJourneys.mjs` |
| `GEOINTEL_RC9_OUTPUT` | `--output` | `../artifacts/rc9-ux-audit` | `uxAudit.mjs` |

`GE_INTEL_BASE_URL` (the old, misspelled name) is still accepted by
`releaseJourneys.mjs` as a fallback. Prefer `GEOINTEL_BASE_URL`.

Relative paths resolve from the directory you run the command in (normally `frontend/`).

## Running the release journeys

The release journeys need a golden-area manifest. It is **not** checked in; it is
written by the provisioning script against the target stack:

```bash
# from the repository root
python scripts/provision_release_golden_areas.py \
  --base-url http://127.0.0.1:1202 \
  --output artifacts/rc8-golden-areas.json \
  --apply

cd frontend
GEOINTEL_BASE_URL=http://127.0.0.1:1202 \
GEOINTEL_GOLDEN_AREA_MANIFEST=../artifacts/rc8-golden-areas.json \
npm run test:e2e
```

`scripts/run_rc8_release_journeys.sh` does both steps in one go. If the manifest
is missing, the script stops with an error that names the path it looked for.

## Running the UX audit

```bash
cd frontend
GEOINTEL_BASE_URL=http://127.0.0.1:1202 npm run test:e2e:ux
```

Screenshots and the JSON evidence land in the output directory.
