import hashlib
from types import SimpleNamespace

import pytest

from scripts import publish_demo_marine_references as marine


@pytest.fixture
def artifact(monkeypatch, tmp_path):
    path = tmp_path / "source.geojson"
    path.write_bytes(b"fixture")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setattr(marine, "APPROVED", {"marine_legal_scopes": digest})
    return SimpleNamespace(project_id="national", reference_layer_name="marine_legal_scopes",
                           size_bytes=7, checksum_sha256=digest), path


def test_only_approved_public_layers():
    assert set(marine.APPROVED) == {"marine_legal_scopes", "marine_spatial_plan_2026"}


def test_read_verified_artifact(artifact):
    row, path = artifact
    assert marine.verify_artifact(row, "national", path.parent, path) == b"fixture"


@pytest.mark.parametrize("change", ["wrong_owner", "wrong_root", "other_layer", "modified", "replaced"])
def test_fail_closed(artifact, change):
    row, path = artifact
    root = path.parent
    if change == "wrong_owner":
        row.project_id = "other"
    elif change == "wrong_root":
        root = root.parent
    elif change == "other_layer":
        row.reference_layer_name = "belgium_regions"
    else:
        path.write_bytes(b"changed")
        if change == "replaced":
            row.checksum_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError):
        marine.verify_artifact(row, "national", root, path)
