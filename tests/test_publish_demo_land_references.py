import hashlib
import json
from types import SimpleNamespace

import pytest

from scripts import publish_demo_land_references as land


def test_quota_only_counts_missing_files():
    limit = 1024 ** 3
    assert land.remaining_bytes(limit, 14362704, list(land.RELEASES)) == 802188475
    assert land.remaining_bytes(limit, 14362704, []) == limit - 14362704
    with pytest.raises(ValueError):
        land.remaining_bytes(198238742, 0, ["population"])


@pytest.mark.parametrize("layer", ["population", "belgium_municipalities"])
def test_verify_owner_edition_licence_and_metadata(monkeypatch, layer):
    metadata = {"license": "CC BY 4.0", "provider": "Statbel"}
    edition, provider, size, count, digest, _ = land.RELEASES[layer]
    metadata_digest = hashlib.sha256(json.dumps(metadata, sort_keys=True).encode()).hexdigest()
    monkeypatch.setitem(land.RELEASES, layer, (edition, provider, size, count, digest, metadata_digest))
    row = SimpleNamespace(project_id="demo", source_name=provider, reference_layer_name=layer,
                          source_version=edition, size_bytes=size, checksum_sha256=digest, dataset_role="reference",
                          dataset_type="vector", crs="EPSG:4326", source_metadata=metadata)
    land.validate_identity(row, "demo", layer)
    with pytest.raises(ValueError):
        land.validate_identity(row, "other", layer)
    for attr, value in (("source_version", "2024"), ("checksum_sha256", "0" * 64),
                        ("source_metadata", dict(metadata, reviewer="private")),
                        ("source_metadata", dict(metadata, license="restricted"))):
        with pytest.raises(ValueError):
            land.validate_identity(SimpleNamespace(**{**vars(row), attr: value}), "demo", layer)
