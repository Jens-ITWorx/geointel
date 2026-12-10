from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from app.core.errors import AppError
from app.services.national_reference_requalification_service import (
    _assert_msp_source_schema,
    _read_manifest,
    _validate_existing_features,
    bind_validated_reference,
)
from app.services.vector_feature_service import VectorFeatureService
from shapely.geometry import box, mapping


def test_requalification_requires_the_independently_pinned_provisioning_manifest(tmp_path):
    (tmp_path / "manifest.json").write_text('{"schema_version":1,"status":"complete"}', encoding="utf-8")

    with pytest.raises(AppError, match="manifest checksum changed"):
        _read_manifest(tmp_path)


@pytest.mark.parametrize("drift", [None, "identity", "class", "attribute", "geometry", "duplicate"])
def test_persisted_feature_evidence_must_match_id_class_properties_and_geometry(drift):
    dataset = SimpleNamespace(id=uuid4(), reference_layer_name="belgium_regions")
    feature = {
        "type": "Feature",
        "id": "region-1",
        "properties": {"region": "verified"},
        "geometry": mapping(box(4, 50, 5, 51)),
    }
    payload = {"type": "FeatureCollection", "features": [feature]}
    actual_feature = dict(feature)
    if drift == "identity":
        actual_feature["id"] = "other-region"
    elif drift == "attribute":
        actual_feature["properties"] = {"region": "changed"}
    elif drift == "geometry":
        actual_feature["geometry"] = mapping(box(4, 50, 5.1, 51))
    row = VectorFeatureService._feature_row(dataset.id, actual_feature, 0, dataset.reference_layer_name)
    if drift == "class":
        row.feature_class = "a_different_reference"
    rows = [row, row] if drift == "duplicate" else [row]
    db = MagicMock()
    db.query.return_value.filter.return_value.with_for_update.return_value.yield_per.return_value = rows
    if drift:
        with pytest.raises(AppError, match="do not match the source"):
            _validate_existing_features(db, dataset, payload, 1)
    else:
        _validate_existing_features(db, dataset, payload, 1)


def test_binding_rejects_mismatched_bytes_before_creating_a_snapshot():
    dataset = SimpleNamespace(reference_layer_name="belgium_regions", checksum_sha256="a" * 64)
    version = SimpleNamespace(checksum_sha256=dataset.checksum_sha256)
    db = MagicMock()

    with pytest.raises(AppError, match="do not share a checksum"):
        bind_validated_reference(db, dataset, version, {}, b"different bytes", {}, {})

    assert not db.mock_calls


@pytest.mark.parametrize(("actual", "allowed"), [
    (["Polygon", "MultiPolygon"], False),
    (["Polygon", "MultiPoint"], False),
    (["Polygon", "MultiPolygon", "Point", "MultiPoint"], False),
    (["Polygon", "MultiPolygon", "Point", "MultiPoint", "LineString", "GeometryCollection"], True),
])
def test_msp_schema_requires_the_approved_migration_without_changing_the_registry(actual, allowed):
    source = SimpleNamespace(classification="authoritative", expected_geometry_types_json=actual)
    db = MagicMock()
    db.query.return_value.filter.return_value.with_for_update.return_value.one_or_none.return_value = source

    if allowed:
        _assert_msp_source_schema(db)
    else:
        with pytest.raises(AppError, match="approved Alembic source-contract correction"):
            _assert_msp_source_schema(db)
    assert source.expected_geometry_types_json == actual
    db.flush.assert_not_called()
