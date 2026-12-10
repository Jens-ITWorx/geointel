import json
from hashlib import sha256

import pytest
from app.core.errors import AppError
from app.services.statbel_reference_requalification_service import (
    _read_approved_release,
)


def test_statbel_requalification_requires_both_retained_source_archives(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path))
    from app.core.config import get_settings

    get_settings.cache_clear()
    path = tmp_path / "manifest.json"
    provenance = {"preflight_manifest_path": str(path)}
    artifacts = {"derived_snapshot": {"feature_count": 20781}}
    for kind, url_key, hash_key in (
        ("population", "population_url", "population_archive_sha256"),
        ("geometry", "sector_geometry_url", "sector_archive_sha256"),
    ):
        archive = tmp_path / f"{kind}.zip"
        content = f"{kind} archive".encode()
        archive.write_bytes(content)
        provenance[url_key] = f"https://statbel.fgov.be/{kind}.zip"
        provenance[hash_key] = sha256(content).hexdigest()
        artifacts[kind] = {
            "retained_path": str(archive),
            "source_url": provenance[url_key],
            "archive_sha256": provenance[hash_key],
            "archive_size_bytes": len(content),
        }
    data = json.dumps({
        "status": "passed",
        "import_eligible": True,
        "release": {"year": 2025},
        "scope_accounting": {"scope_key": "belgium"},
        "artifacts": artifacts,
    }).encode()
    path.write_bytes(data)
    digest = provenance["preflight_manifest_sha256"] = sha256(data).hexdigest()

    try:
        assert _read_approved_release(provenance, "2025", digest) == artifacts["derived_snapshot"]
        with pytest.raises(AppError, match="approved national preflight"):
            _read_approved_release(provenance, "2024", digest)
        (tmp_path / "geometry.zip").write_bytes(b"geometry archivE")
        with pytest.raises(AppError, match="geometry archive differs"):
            _read_approved_release(provenance, "2025", digest)
        path.write_bytes(data + b"\n")
        with pytest.raises(AppError, match="approved release"):
            _read_approved_release(provenance, "2025", digest)
    finally:
        get_settings.cache_clear()
