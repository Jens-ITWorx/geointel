# Contributing

Keep GeoIntel changes reproducible, privacy-preserving and free from generated
workspace state.

## Workflow

1. Branch from `main`; one topic per branch.
2. Add or update tests for every behavioural change.
3. Run the checks below and make sure they pass.
4. Open a pull request using the template. Explain data-model,
   coordinate-system, model, privacy and deployment impact.

When an endpoint changes, update [`docs/API_CONTRACTS.md`](docs/API_CONTRACTS.md),
the backend and the frontend client together. Record verified state in
[`docs/STATUS.md`](docs/STATUS.md) only with dated, reproducible evidence, and
new accuracy measurements in [`docs/EVIDENCE_LOG.md`](docs/EVIDENCE_LOG.md).
A change is complete when it meets the
[definition of done](docs/DEFINITION_OF_DONE.md).

## Checks

```bash
python -m compileall -q backend/app backend/scripts scripts
cd backend && python -m pytest
cd ../frontend && npm run typecheck && npm run test:unit && npm run build
```

The full offline gate is `bash scripts/run_readiness_check.sh`.

## What does not belong in the repository

- Live `.env` files, credentials, private keys, tokens or production backups.
- Local scratch inputs, SQLite/WAL/SHM files, archives, contact sheets, model
  weights and outputs, private maps or local deployment data.
- Coding-assistant instructions or state (`AGENTS.md`, `CLAUDE.md`,
  `.claude/`, `.codex/`, prompts and session logs). Keep these local; the
  hygiene check rejects them.

Use synthetic or explicitly redistributable imagery, coordinates and datasets
in tests and documentation, and document the origin, license and intended use
of every external dataset, model and media asset in
[`docs/ASSET_PROVENANCE.md`](docs/ASSET_PROVENANCE.md) or
[`docs/DATA_SOURCES.md`](docs/DATA_SOURCES.md).

## Product boundaries

GeoIntel is a single-operator workbench with an optional read-only guest demo.
Multi-user accounts, tenant isolation, LiDAR and an in-product training studio
are out of scope; see [`docs/KNOWN_LIMITATIONS.md`](docs/KNOWN_LIMITATIONS.md)
and the [scope freeze](docs/RC_SCOPE_FREEZE_BELGIUM_NORTH_SEA.md).

Report security issues according to [`SECURITY.md`](SECURITY.md).
