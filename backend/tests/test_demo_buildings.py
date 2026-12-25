import hashlib
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import pytest
from app.core.config import get_settings
from app.models import Area, Dataset, VectorFeature
from app.services.demo_workflow_service import DemoWorkflowService
from app.services.grb_acquisition_service import GrbAcquisitionService
from app.services.orthophoto_acquisition_service import OrthophotoAcquisitionService
from geoalchemy2.shape import from_shape
from scripts.provision_demo_buildings import provision
from shapely.geometry import box, shape


@pytest.fixture
def demo(monkeypatch, tmp_path):
    db = Mock()
    project = SimpleNamespace(id=DemoWorkflowService.PROJECT_ID, status="active")
    monkeypatch.setattr(DemoWorkflowService, "_find_existing_project", lambda db: project)
    scope = shape(DemoWorkflowService._demo_area_geometry())
    area = SimpleNamespace(id=uuid4(), project_id=project.id, geometry=from_shape(scope, srid=4326))
    queries = {entity: MagicMock() for entity in (Area, Dataset, VectorFeature)}
    db.query.side_effect = queries.__getitem__
    queries[Area].filter.return_value.one.return_value = area
    rows = [SimpleNamespace(source_feature_id="GBG:1", geometry=area.geometry)]
    queries[VectorFeature].filter.return_value.all.return_value = rows
    layers = []
    queries[Dataset].filter.return_value.order_by.side_effect = lambda *args: layers
    assets = {}
    db.get.side_effect = lambda model, key: assets[key]

    def asset(source, version):
        path = tmp_path / version
        path.write_bytes(version.encode())
        dataset = SimpleNamespace(
            id=uuid4(), project_id=project.id, area_id=area.id, status="ready", provenance_status="complete",
            validation_status="passed", quarantine_status="not_quarantined",
            storage_path=str(path), checksum_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            source_name=source, source_version=version, temporal_series_key="shared",
            source_metadata={"geometry_clipped_to_area": True, "bbox_epsg4326": list(scope.bounds), "feature_count": 1},
        )
        assets[dataset.id] = dataset
        return dataset

    buildings = asset("grb", "2026-12-18")
    acquire = Mock(return_value={"feature_count": 1, "output_dataset_id": str(buildings.id)})
    monkeypatch.setattr(GrbAcquisitionService, "acquire", acquire)
    images = Mock(side_effect=lambda db, project_id, req: {
        "output_dataset_id": str(asset("digitaal_vlaanderen_orthophoto", req.product_key).id)
    })
    monkeypatch.setattr(OrthophotoAcquisitionService, "acquire", images)
    return SimpleNamespace(
        db=db, project=project, area=area, scope=scope, layers=layers, rows=rows,
        buildings=buildings, acquire=acquire, images=images,
    )


def test_demo_grb_is_scoped_to_the_public_area(demo):
    assert provision(demo.db, imagery=True)["buildings"]["status"] == "missing"
    demo.acquire.assert_not_called()
    demo.images.assert_not_called()
    assert provision(demo.db, apply=True)["buildings"]["status"] == "verified"
    session, project_id, request = demo.acquire.call_args.args
    assert session is demo.db and project_id == demo.project.id
    assert request.product_key == "buildings" and request.area_id == demo.area.id
    bbox = request.bbox
    assert (bbox.min_x, bbox.min_y, bbox.max_x, bbox.max_y) == demo.scope.bounds
    demo.area.geometry = from_shape(box(4, 51, 5, 52), srid=4326)
    with pytest.raises(RuntimeError, match="boundary"):
        provision(demo.db, apply=True)
    demo.acquire.assert_called_once()


def test_repeat_reuses_verified_buildings_even_after_cache_expiry(demo):
    demo.layers.append(demo.buildings)
    assert provision(demo.db, apply=True)["buildings"]["reused"]
    demo.acquire.assert_not_called()
    demo.buildings.checksum_sha256 = "wrong"
    with pytest.raises(RuntimeError, match="Checksum"):
        provision(demo.db, apply=True)
    demo.acquire.assert_not_called()


def test_mismatched_features_are_rejected(demo):
    demo.rows.clear()
    with pytest.raises(RuntimeError, match="stored GRB"):
        provision(demo.db, apply=True)


def test_same_grid_for_both_official_winter_images(demo):
    report = provision(demo.db, apply=True, imagery=True)
    assert len(report["imagery"]) == 2
    requests = [call.args[2] for call in demo.images.call_args_list]
    assert [req.product_key for req in requests] == ["2024", "2025"]
    assert all(req.area_id == demo.area.id and req.bbox == demo.acquire.call_args.args[2].bbox for req in requests)
    grids = [OrthophotoAcquisitionService._prepared_request(req, get_settings()) for req in requests]
    assert grids[0]["spatial_hash"] == grids[1]["spatial_hash"]
    assert grids[0]["request_hash"] != grids[1]["request_hash"]
