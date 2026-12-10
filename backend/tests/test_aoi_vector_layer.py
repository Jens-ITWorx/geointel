from types import SimpleNamespace
from uuid import uuid4

import pytest
from shapely.geometry import LineString, box, shape

from app.core.errors import AppError
from app.services.aoi_vector_layer_service import AoiVectorLayerService


@pytest.mark.parametrize(
    ("west_shape", "east_shape", "expected"),
    [
        (box(4.001, 51.001, 4.018, 51.009), box(4.012, 51.001, 4.029, 51.009),
         box(4.001, 51.001, 4.029, 51.009)),
        (LineString([(4.001, 51.005), (4.018, 51.005)]),
         LineString([(4.012, 51.005), (4.029, 51.005)]),
         LineString([(4.001, 51.005), (4.029, 51.005)])),
    ],
)
def test_one_source_object_keeps_both_sides_of_a_partition_seam(west_shape, east_shape, expected):
    west, east = uuid4(), uuid4()
    area = box(4, 51, 4.03, 51.01)
    rows = [
        SimpleNamespace(dataset_id=dataset, geometry=geometry, properties_json={"source_feature_id": "source:1"})
        for dataset, geometry in [(west, west_shape), (east, east_shape)]
    ]

    feature, bounds = AoiVectorLayerService._merge_feature(
        "source:1", rows, area,
        {west: box(4, 51, 4.015, 51.01), east: box(4.015, 51, 4.03, 51.01)},
    )

    assert feature["id"] == "source:1"
    assert shape(feature["geometry"]).equals(expected)
    assert bounds == expected.bounds


def test_missing_source_id_fails_closed():
    with pytest.raises(AppError) as caught:
        AoiVectorLayerService._merge_feature(None, [], box(4, 51, 5, 52), {})

    assert caught.value.code == "AOI_VECTOR_MISSING_SOURCE_ID"



def test_a_partition_receipt_from_a_different_operation_cannot_be_published():
    operation = SimpleNamespace(
        id=uuid4(),
        request_json={"provider_key": "grb", "product_key": "buildings"},
    )
    part = SimpleNamespace(
        ordinal=0,
        status="success",
        provider_key="grb",
        product_key="buildings",
        child_job_id=None,
        partition_key="buildings:0",
        result_json={"aoi_operation_id": str(uuid4()), "aoi_partition_key": "buildings:0"},
    )

    with pytest.raises(AppError) as caught:
        AoiVectorLayerService._manifest(None, operation, [part])

    assert caught.value.code == "AOI_VECTOR_EVIDENCE_INCOMPLETE"


def test_bwk_area_based_properties_are_recomputed_after_union():
    first, second = uuid4(), uuid4()
    bounds = box(4, 51, 4.03, 51.01)
    properties = {
        "clipped_area_ha": 1.0,
        "natura2000_area_ha": 999.0,
        "natura2000_share_percent": 25.0,
    }
    feature, _ = AoiVectorLayerService._merge_feature(
        "BWK:1",
        [
            SimpleNamespace(dataset_id=first, geometry=box(4, 51, 4.02, 51.01), properties_json=properties),
            SimpleNamespace(dataset_id=second, geometry=box(4.01, 51, 4.03, 51.01), properties_json=properties),
        ],
        bounds,
        {first: box(4, 51, 4.015, 51.01), second: box(4.015, 51, 4.03, 51.01)},
    )

    hectares = feature["properties"]["clipped_area_ha"]
    assert hectares > 100
    assert feature["properties"]["natura2000_area_ha"] == pytest.approx(hectares / 4)


def test_stale_aoi_layer_never_uses_whole_area_fast_path():
    from app.services.vector_feature_service import VectorFeatureService

    area_id = uuid4()
    dataset = SimpleNamespace(
        area_id=area_id,
        source_metadata={"geometry_clipped_to_area": True, "aoi_vector_area_changed": True},
    )
    assert not VectorFeatureService.can_use_full_area_fast_path(dataset, area_id)



@pytest.mark.parametrize(("change", "error_code"), [
    ({"aoi_vector_scope_sha256": "d" * 64}, "AOI_VECTOR_EVIDENCE_INCOMPLETE"),
    ({"bbox_epsg4326": [4.0, 50.0, 6.0, 52.0]}, "AOI_VECTOR_COVERAGE_INVALID"),
])
def test_scoped_manifest_rejects_unbound_receipts_even_when_bounds_cover_tile(change, error_code):
    from app.services.aoi_operation_service import AoiOperationService

    geometry = box(4.95, 50.78, 5.18, 50.81)
    workbench = uuid4()
    area_id = uuid4()
    evidence = {
        "coverage_zone": "wallonia",
        "area_geometry_sha256": "a" * 64,
        "boundary_area_id": str(uuid4()),
        "boundary_geometry_sha256": "b" * 64,
        "scope_geometry_sha256": AoiOperationService._geometry_sha256(geometry),
    }
    operation = SimpleNamespace(
        id=uuid4(),
        project_id=workbench,
        area_id=area_id,
        geometry=geometry,
        plan_json={"vector_coverage_scope": evidence},
        request_json={
            "provider_key": "official_vector",
            "product_key": "spw_picc_roads",
            "coverage_zone": "wallonia",
        },
    )
    key = "official_vector:spw_picc_roads:00000:" + AoiVectorLayerService._hash(geometry.wkb)[:20]
    bounds = [4.9, 50.7, 5.2, 50.9]
    receipt = {
        **AoiOperationService.managed_scope_fields(operation),
        "aoi_operation_id": str(operation.id),
        "aoi_partition_key": key,
        "bbox_epsg4326": bounds,
        "empty": True,
        "request_hash": "c" * 64,
        "response_sha256": ["f" * 64],
        "source_name": "spw_picc",
        "source_version": "2026-07-11",
        "source_version_basis": "configured_adapter_reference",
        "observed_at_basis": "acquisition_timestamp",
        **change,
    }
    part = SimpleNamespace(
        child_job_id=uuid4(),
        ordinal=0,
        provider_key="official_vector",
        product_key="spw_picc_roads",
        status="success",
        geometry=geometry,
        partition_key=key,
        checkpoint_json={"request_bbox_epsg4326": bounds},
        result_json=receipt,
    )
    job = SimpleNamespace(
        project_id=workbench, status="success", result_json=receipt, output_dataset_id=None,
    )
    db = SimpleNamespace(get=lambda *_args: job)

    with pytest.raises(AppError) as error:
        AoiVectorLayerService._manifest(db, operation, [part])
    assert error.value.code == error_code



def test_scoped_asset_is_fenced_if_boundary_changes_during_the_import_commit(monkeypatch, tmp_path):
    from datetime import UTC, datetime
    from unittest.mock import MagicMock

    from app.services.aoi_operation_service import AoiOperationService
    from app.services.dataset_service import DatasetService

    geometry = box(4.95, 50.78, 5.18, 50.81)
    operation = SimpleNamespace(
        id=uuid4(), project_id=uuid4(), area_id=uuid4(), geometry=geometry,
        request_json={"provider_key": "official_vector", "product_key": "spw_picc_roads", "coverage_zone": "wallonia"},
        plan_json={"partition_count": 1, "vector_coverage_scope": {"coverage_zone": "wallonia"}},
    )
    boundary_error = AppError(
        code="AOI_VECTOR_BOUNDARY_CHANGED", message="Boundary changed", status_code=409
    )
    verify = MagicMock(side_effect=[geometry, boundary_error])
    monkeypatch.setattr(AoiOperationService, "validate_managed_vector_scope", verify)
    tile_id = uuid4()
    tile = SimpleNamespace(
        source_registry_id=uuid4(), reference_layer_name="roads",
        observed_at=datetime(2026, 11, 21, tzinfo=UTC), valid_from=None, valid_to=None,
        source_metadata={}, source="SPW PICC", source_name="spw_picc", dataset_role="reference",
        temporal_granularity="snapshot", source_version="2026-07-11", id=tile_id, checksum_sha256="a" * 64,
    )
    manifest = {"product_key": "spw_picc_roads"}
    monkeypatch.setattr(
        AoiVectorLayerService, "_manifest", lambda *_args: (manifest, {tile_id: tile}, {tile_id: geometry})
    )
    artifact = tmp_path / "artifact"
    artifact.write_text("example", encoding="utf-8")
    monkeypatch.setattr(
        AoiVectorLayerService, "_write_layer",
        lambda *_args: (artifact, [artifact], 1, ["LineString"], geometry.bounds),
    )
    persisted = SimpleNamespace(id=uuid4(), source_metadata={})

    def import_layer(_db, **kwargs):
        persisted.status = "ready"
        persisted.source_metadata = kwargs["source_metadata"]
        return persisted

    monkeypatch.setattr(DatasetService, "import_partitioned_vector_artifact", import_layer)
    db = MagicMock()
    db.query.return_value.filter.return_value.order_by.return_value.all.return_value = [object()]
    db.get.return_value = persisted

    with pytest.raises(AppError) as error:
        AoiVectorLayerService.publish(db, operation)

    assert error.value is boundary_error
    assert verify.call_count == 2
    assert persisted.source_metadata["aoi_vector_area_changed"] is True
    assert persisted.source_metadata["coverage_zones"] == ["wallonia"]
    assert persisted.source_metadata["geometry_clipped_to_area"] is False
    db.commit.assert_called_once()
