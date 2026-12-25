from types import SimpleNamespace
from uuid import uuid4

import pytest
from app.core.errors import AppError
from app.models import AoiOperation, AoiOperationPartition, Area, Project
from app.schemas.aoi_operation import AoiOperationCreate
from app.services.aoi_operation_service import AoiOperationService
from geoalchemy2.shape import from_shape
from shapely.geometry import MultiPolygon, box


class PlanningSession:
    def __init__(self, project_id, area_id):
        self.project_id = project_id
        self.area_id = area_id
        self.geometry = MultiPolygon([box(5.05, 51.15, 5.09, 51.18)])
        self.rows = []
        self.national_projects = [SimpleNamespace(id=uuid4())]
        self.flanders_areas = [SimpleNamespace(
            geometry=from_shape(MultiPolygon([box(4.5, 50.5, 6.0, 51.5)]), srid=4326)
        )]

    def query(self, model):
        if model is Project:
            return SingleOperationQuery(self.national_projects)
        if model is Area:
            return SingleOperationQuery(self.flanders_areas)
        return SingleOperationQuery([row for row in self.rows if isinstance(row, model)])

    def get(self, model, key, **_kwargs):
        if model is Project and key == self.project_id:
            return object()
        if model is Area and key == self.area_id:
            return SimpleNamespace(
                project_id=self.project_id,
                name="Kempen fixture",
                geometry=from_shape(self.geometry, srid=4326),
            )
        return next((row for row in self.rows if isinstance(row, model) and row.id == key), None)

    def add(self, row):
        self.rows.append(row)

    def commit(self):
        pass


def test_vector_publication_is_opt_in_and_applies_to_single_tile(monkeypatch):
    project_id, area_id = uuid4(), uuid4()
    db = PlanningSession(project_id, area_id)
    monkeypatch.setattr(AoiOperationService, "read", lambda *_args: {})
    payload = AoiOperationCreate(
        area_id=area_id,
        operation_type="acquire",
        provider_key="grb",
        product_key="buildings",
        publish_vector_layer=True,
    )

    AoiOperationService.create(db, project_id, payload)

    operation = next(row for row in db.rows if isinstance(row, AoiOperation))
    assert operation.plan_json["publish_vector_layer"] is True
    assert operation.plan_json["partition_count"] == 1
    partition = next(row for row in db.rows if isinstance(row, AoiOperationPartition))
    original_checkpoint = partition.checkpoint_json
    with pytest.raises(AppError) as error:
        AoiOperationService.claim_next(db, project_id, operation.id)
    assert error.value.code == "AOI_MANAGED_VECTOR_PARTITION"
    with pytest.raises(AppError) as error:
        AoiOperationService.checkpoint(db, project_id, operation.id, partition.id, {"forged": True})
    assert error.value.code == "AOI_MANAGED_VECTOR_PARTITION"
    assert partition.checkpoint_json == original_checkpoint


@pytest.mark.parametrize("changes", [
    {"provider_key": "dhmv"},
    {"product_key": "other"},
    {"provider_key": "official_vector", "product_key": "urbis_buildings"},
    {"operation_type": "summarize"},
    {"coverage_zone": "wallonia"},
    {"coverage_zone": "flanders", "product_key": "parcels"},
    {"area_id": None},
])
def test_vector_publication_rejects_unsupported_scopes(changes):
    project_id, area_id = uuid4(), uuid4()
    db = PlanningSession(project_id, area_id)
    values = {
        "area_id": area_id,
        "operation_type": "acquire",
        "provider_key": "grb",
        "product_key": "buildings",
        "publish_vector_layer": True,
    }
    payload = AoiOperationCreate(**(values | changes))

    with pytest.raises(AppError) as error:
        AoiOperationService.create(db, project_id, payload)
    assert error.value.code == "AOI_VECTOR_PUBLICATION_UNSUPPORTED"



def test_planned_request_bbox_encloses_tile_and_meets_provider_budget(monkeypatch):
    from app.core.config import get_settings
    from geoalchemy2.shape import to_shape

    project_id, area_id = uuid4(), uuid4()
    db = PlanningSession(project_id, area_id)
    # A broad Area makes planning exercise the member cells at full size.
    db.geometry = MultiPolygon([box(4.9, 51.05, 5.31, 51.34)])
    monkeypatch.setattr(AoiOperationService, "read", lambda *_args: {})
    AoiOperationService.create(
        db,
        project_id,
        AoiOperationCreate(
            area_id=area_id,
            operation_type="acquire",
            provider_key="grb",
            product_key="buildings",
            publish_vector_layer=True,
        ),
    )

    partitions = [row for row in db.rows if isinstance(row, AoiOperationPartition)]
    assert len(partitions) > 1
    settings = get_settings()
    for partition in partitions:
        bounds = partition.checkpoint_json["request_bbox_epsg4326"]
        assert box(*bounds).covers(to_shape(partition.geometry))
        left, bottom, right, top = AoiOperationService._to_metric.transform_bounds(*bounds)
        assert settings.grb_min_side_m <= right - left <= settings.grb_max_side_m
        assert settings.grb_min_side_m <= top - bottom <= settings.grb_max_side_m


class SingleOperationQuery:
    def __init__(self, rows):
        self.rows = rows

    def filter(self, *_conditions):
        return self

    def order_by(self, *_conditions):
        return self

    def limit(self, count):
        return SingleOperationQuery(self.rows[:count])

    def with_for_update(self, **_kwargs):
        return self

    def populate_existing(self):
        return self

    def first(self):
        return next(iter(self.rows), None)

    def one_or_none(self):
        assert len(self.rows) <= 1
        return self.first()

    def all(self):
        return self.rows


class ResumeSession(PlanningSession):
    def add(self, row):
        if row not in self.rows:
            super().add(row)

    def flush(self):
        pass

    def refresh(self, _row):
        pass

    def rollback(self):
        pass

    def get_bind(self):
        return SimpleNamespace(invalidated=False)


@pytest.mark.parametrize("empty", [False, True])
@pytest.mark.parametrize("publish_vector_layer", [False, True])
def test_managed_worker_resumes_bound_output_and_publishes_only_after_success(
    monkeypatch, tmp_path, empty, publish_vector_layer,
):
    import json

    from app.models import Dataset, Job
    from app.services.aoi_operation_executor import AoiOperationExecutor
    from app.services.dataset_service import DatasetService
    from app.services.grb_acquisition_service import GrbAcquisitionService

    class SimulatedInterruption(BaseException):
        pass

    project_id, area_id = uuid4(), uuid4()
    db = ResumeSession(project_id, area_id)
    if not publish_vector_layer:
        from app.services.coverage_boundary_service import CoverageBoundaryService

        boundary = db.flanders_areas[0]
        boundary.id = uuid4()
        monkeypatch.setattr(CoverageBoundaryService, "canonical_areas", lambda *_args: {"flanders": boundary})
        monkeypatch.setattr(AoiOperationService, "_reusable_operation", lambda *_args: None)
    progress = AoiOperationService.create(
        db,
        project_id,
        AoiOperationCreate(
            area_id=area_id,
            operation_type="acquire",
            provider_key="grb",
            product_key="buildings",
            coverage_zone=None if publish_vector_layer else "flanders",
            parameters_json={"force_refresh": publish_vector_layer},
            publish_vector_layer=publish_vector_layer,
        ),
    )
    operation = db.get(AoiOperation, progress["id"])
    partition = next(row for row in db.rows if isinstance(row, AoiOperationPartition))
    bounds = partition.checkpoint_json["request_bbox_epsg4326"]
    monkeypatch.setattr(
        GrbAcquisitionService,
        "_validate_scope",
        lambda *_args: (db.geometry, list(bounds), [0, 0, 1000, 1000]),
    )
    counts = {"fetch": 0, "persist": 0, "publish": 0}
    response_hash = "d" * 64
    dataset_id = uuid4()

    def fetch(*_args):
        counts["fetch"] += 1
        features = [] if empty else [{"type": "Feature", "id": "one"}]
        return features, {
            "candidate_feature_count": len(features),
            "empty_evidence_kind": "ogc_feature_pages" if empty else None,
            "feature_count": len(features),
            "page_count": 1,
            "collection_feature_counts": {},
            "request_urls": [],
            "response_sha256": [response_hash],
            "response_size_bytes": 128,
        }

    def commit_dataset_then_interrupt(_db, **kwargs):
        counts["persist"] += 1
        identity = {
            "aoi_operation_id": str(operation.id),
            "aoi_partition_key": partition.partition_key,
        }
        if not publish_vector_layer:
            identity.update({
                "aoi_vector_coverage_zone": "flanders",
                "aoi_vector_scope_sha256": operation.plan_json["acquisition_coverage_scope"]["scope_geometry_sha256"],
            })
        assert json.loads(kwargs["content"])["geointel_aoi_partition"] == identity
        assert kwargs["source_metadata"]["aoi_vector_partition"] is True
        assert all(kwargs["source_metadata"][key] == value for key, value in identity.items())
        assert all(kwargs["provenance_metadata"][key] == value for key, value in identity.items())
        artifact_path = tmp_path / "retained.geojson"
        artifact_path.write_bytes(kwargs["content"])
        db.add(Dataset(
            id=dataset_id,
            project_id=project_id,
            area_id=area_id,
            source_name=kwargs["source_name"],
            source_metadata=kwargs["source_metadata"],
            provenance_metadata=kwargs["provenance_metadata"],
            metadata_json={"feature_count": 1},
            status="ready",
            provenance_status="complete",
            checksum_sha256="a" * 64,
            storage_path=str(artifact_path),
        ))
        raise SimulatedInterruption()

    def publish(_db, operation):
        counts["publish"] += 1
        assert operation.status == "running"
        assert operation.result_json["complete_coverage"] is False
        assert partition.status == "success"
        assert db.get(Job, partition.child_job_id).result_json == partition.result_json
        if empty:
            assert partition.result_json["empty"] is True
            assert partition.result_json["response_sha256"] == [response_hash]
            assert partition.result_json["bbox_epsg4326"] == list(bounds)
            assert "output_dataset_id" not in partition.result_json
        else:
            assert partition.result_json["output_dataset_id"] == str(dataset_id)
            assert partition.result_json["output_checksum_sha256"] == "a" * 64
            assert partition.result_json["reused"] is True
        operation.status = "success"
        return {"status": "success"}

    monkeypatch.setattr(GrbAcquisitionService, "_fetch_features", fetch)
    monkeypatch.setattr(DatasetService, "import_vector_bytes", commit_dataset_then_interrupt)
    monkeypatch.setattr(AoiOperationExecutor, "_publish_vector_layer", publish)

    if not empty:
        with pytest.raises(SimulatedInterruption):
            AoiOperationExecutor._execute_managed(db, project_id, operation.id)
        assert partition.status == "running"
        child_id = partition.child_job_id
        assert db.get(Job, child_id).status == "running"
        assert operation.result_json is None
        assert partition.attempt_count == 1

    response = AoiOperationExecutor._execute_managed(db, project_id, operation.id)
    assert response["status"] == "success"
    assert counts == {"fetch": 1, "persist": 0 if empty else 1, "publish": int(publish_vector_layer)}
    if not publish_vector_layer:
        assert response["result_json"]["complete_coverage"] is True
        assert response["result_json"]["output_dataset_ids"] == ([] if empty else [str(dataset_id)])
        if empty:
            receipt, = response["result_json"]["verified_empty_partitions"]
            assert receipt["evidence_kind"] == "ogc_feature_pages"
            assert receipt["scope_bbox_epsg4326"] == pytest.approx(db.geometry.bounds)
            assert receipt["response_sha256"] == [response_hash]
    if not empty:
        assert partition.child_job_id == child_id
        assert partition.attempt_count == 1
    assert len(db.query(Job).all()) == 1
    assert len(db.query(Dataset).all()) == (0 if empty else 1)



def test_busy_managed_lock_releases_connections_before_returning_progress(monkeypatch):
    from contextlib import contextmanager

    from app.services.aoi_operation_executor import AoiOperationExecutor

    calls = []

    @contextmanager
    def connect():
        calls.append("connect")
        def execute(*_args):
            return SimpleNamespace(scalar_one=lambda: False)
        try:
            yield SimpleNamespace(execute=execute, commit=lambda: calls.append("commit"))
        finally:
            calls.append("close")

    def read(*_args):
        calls.append("read")
        return {"status": "running"}

    db = SimpleNamespace(
        get_bind=lambda: SimpleNamespace(connect=connect),
        rollback=lambda: calls.append("rollback"),
    )
    monkeypatch.setattr(AoiOperationService, "read", read)

    assert AoiOperationExecutor._execute_locked(db, uuid4(), uuid4()) == {"status": "running"}
    assert calls == ["rollback", "connect", "commit", "close", "read"]



@pytest.mark.parametrize("failure_stage", ["dispatch", "publication", "connection"])
def test_managed_internal_failure_reaches_safe_outcome(monkeypatch, caplog, failure_stage):
    from app.models import Job
    from app.services.aoi_operation_executor import AoiOperationExecutor
    from app.services.aoi_vector_layer_service import AoiVectorLayerService

    project_id, area_id = uuid4(), uuid4()
    db = ResumeSession(project_id, area_id)
    created = AoiOperationService.create(
        db,
        project_id,
        AoiOperationCreate(
            area_id=area_id,
            operation_type="acquire",
            provider_key="grb",
            product_key="buildings",
            publish_vector_layer=True,
        ),
    )
    operation = db.get(AoiOperation, created["id"])
    partition = next(row for row in db.rows if isinstance(row, AoiOperationPartition))
    diagnostic = "internal diagnostic must not cross API boundary"

    def unexpected(*_args):
        raise RuntimeError(diagnostic)

    if failure_stage == "publication":
        monkeypatch.setattr(
            AoiOperationExecutor,
            "_dispatch",
            lambda *_args: {
                "empty": True,
                "aoi_operation_id": str(operation.id),
                "aoi_partition_key": partition.partition_key,
            },
        )
        monkeypatch.setattr(AoiVectorLayerService, "publish", unexpected)
    else:
        monkeypatch.setattr(AoiOperationExecutor, "_dispatch", unexpected)

    if failure_stage == "connection":
        monkeypatch.setattr(db, "get_bind", lambda: SimpleNamespace(invalidated=True))
        with pytest.raises(RuntimeError, match=diagnostic):
            AoiOperationExecutor._execute_managed(db, project_id, operation.id)
        assert operation.status == "running"
        assert partition.status == "running"
        assert db.get(Job, partition.child_job_id).status == "running"
        return

    result = AoiOperationExecutor._execute_managed(db, project_id, operation.id)
    assert result["status"] == "failed"
    assert diagnostic not in repr(result)
    assert "Managed vector" in caplog.text
    if failure_stage == "publication":
        assert result["result_json"]["publication_error"]["code"] == "AOI_VECTOR_PUBLICATION_INTERNAL_ERROR"
        assert partition.status == "success"
    else:
        assert partition.result_json["details"]["code"] == "AOI_PARTITION_INTERNAL_ERROR"
        child = db.get(Job, partition.child_job_id)
        assert child.status == "failed"
        assert diagnostic not in child.error_message



def test_vector_coverage_uses_quarter_meter_metric_boundary_tolerance():
    from shapely.ops import transform

    db = PlanningSession(uuid4(), uuid4())
    inverse = AoiOperationService._to_wgs84
    x, y = 150_000, 200_000
    flanders = transform(inverse.transform, box(x, y, x + 1000, y + 1000))
    db.flanders_areas[0].geometry = from_shape(flanders, srid=4326)
    narrow_seam = transform(inverse.transform, box(x + 100, y + 100, x + 1000.1, y + 900))
    outside = transform(inverse.transform, box(x + 100, y + 100, x + 1000.4, y + 900))
    AoiOperationService.validate_vector_coverage(db, narrow_seam)

    with pytest.raises(AppError) as error:
        AoiOperationService.validate_vector_coverage(db, outside)
    assert error.value.code == "AOI_VECTOR_OUTSIDE_FLANDERS"


@pytest.mark.parametrize(("attribute", "count"), [
    ("national_projects", 0),
    ("national_projects", 2),
    ("flanders_areas", 0),
    ("flanders_areas", 2),
])
def test_vector_coverage_requires_an_unambiguous_persisted_boundary(attribute, count):
    db = PlanningSession(uuid4(), uuid4())
    setattr(db, attribute, getattr(db, attribute) * count)
    with pytest.raises(AppError) as error:
        AoiOperationService.validate_vector_coverage(db, db.geometry)
    assert error.value.code == "AOI_VECTOR_AUTHORITY_UNAVAILABLE"



class NamedScopeQuery(SingleOperationQuery):
    def filter(self, *conditions):
        names = []
        for condition in conditions:
            if condition.left.name == "name":
                value = condition.right.value
                names.extend(value if isinstance(value, list) else [value])
        return SingleOperationQuery([row for row in self.rows if row.name in names])


class CrossJurisdictionSession(ResumeSession):
    def __init__(self):
        super().__init__(uuid4(), uuid4())
        self.geometry = MultiPolygon([box(4.95, 50.78, 5.18, 50.84)])
        self.scope_rows = [
            SimpleNamespace(id=uuid4(), name=name, geometry=from_shape(boundary, srid=4326))
            for name, boundary in (
                ("Flanders", MultiPolygon([box(4.75, 50.81, 5.35, 51.0)])),
                ("Wallonia", MultiPolygon([box(4.75, 50.6, 5.35, 50.81)])),
            )
        ]

    def query(self, model):
        if model is Area:
            return NamedScopeQuery(self.scope_rows)
        return super().query(model)


def test_large_rectangle_has_independent_canonical_plans_and_reuses_identical_requests(monkeypatch):
    from app.core.config import get_settings
    from app.models import Job
    from app.services.aoi_operation_executor import AoiOperationExecutor
    from geoalchemy2.shape import to_shape

    db = CrossJurisdictionSession()

    def reusable(db, _project_id, _provider_key, key):
        return next((
            row for row in db.rows
            if isinstance(row, AoiOperation) and row.plan_json.get("acquisition_resume_key") == key
        ), None)

    monkeypatch.setattr(AoiOperationService, "_reusable_operation", reusable)
    bbox = {"min_x": 4.85, "min_y": 50.63, "max_x": 5.25, "max_y": 50.99}
    request = AoiOperationCreate(
        bbox=bbox, operation_type="acquire", provider_key="grb", product_key="roads",
        coverage_zone="flanders", parameters_json={"force_refresh": False},
    )
    flemish = AoiOperationService.create(db, db.project_id, request)
    walloon_request = request.model_copy(update={
        "provider_key": "official_vector", "product_key": "spw_picc_roads", "coverage_zone": "wallonia",
    })
    walloon = AoiOperationService.create(db, db.project_id, walloon_request)
    assert flemish["id"] != walloon["id"]
    assert len(flemish["partitions"]) > 1 and len(walloon["partitions"]) > 1
    settings = get_settings()
    for planned, boundary, limit in (
        (flemish, db.scope_rows[0], settings.grb_max_side_m),
        (walloon, db.scope_rows[1], settings.official_vector_max_side_m),
    ):
        operation = db.get(AoiOperation, planned["id"])
        expected = box(*bbox.values()).intersection(to_shape(boundary.geometry))
        assert operation.area_id is None and to_shape(operation.geometry).equals(expected)
        assert AoiOperationService.validate_acquisition_scope(db, operation).equals(expected)
        for tile in planned["partitions"]:
            bounds = tile.checkpoint_json["request_bbox_epsg4326"]
            left, bottom, right, top = AoiOperationService._to_metric.transform_bounds(*bounds, densify_pts=21)
            assert max(right - left, top - bottom) <= limit
    assert AoiOperationService.create(db, db.project_id, request)["id"] == flemish["id"]
    assert AoiOperationService.create(db, db.project_id, walloon_request)["id"] == walloon["id"]
    forced = request.model_copy(update={"parameters_json": {"force_refresh": True}})
    assert AoiOperationService.create(db, db.project_id, forced)["id"] != flemish["id"]
    db.scope_rows[0].geometry = from_shape(MultiPolygon([box(4.75, 50.82, 5.35, 51.0)]), srid=4326)
    replacement = AoiOperationService.create(db, db.project_id, request)
    assert replacement["id"] != flemish["id"]
    with pytest.raises(AppError) as error:
        AoiOperationService.validate_acquisition_scope(db, db.get(AoiOperation, flemish["id"]))
    assert error.value.code == "AOI_ACQUISITION_SCOPE_CHANGED"
    with pytest.raises(AppError) as error:
        AoiOperationService.claim_next(db, db.project_id, replacement["id"])
    assert error.value.code == "AOI_EXECUTOR_OWNS_PARTITION"

    original = db.get(AoiOperation, flemish["id"])
    original_tiles = [row for row in db.rows if isinstance(row, AoiOperationPartition) and row.operation_id == original.id]
    original.status = "running"
    original_tiles[0].status = "running"
    child = Job(id=uuid4(), project_id=db.project_id, job_type="aoi.acquire.partition", status="running")
    original_tiles[0].child_job_id = child.id
    db.rows = [original, *original_tiles, child]
    result = AoiOperationExecutor._execute_managed(db, db.project_id, original.id)
    assert result["status"] == "failed" and result["result_json"]["complete_coverage"] is False
    assert result["result_json"]["acquisition_error"]["code"] == "AOI_ACQUISITION_SCOPE_CHANGED"
    assert child.status == "failed" and child.finished_at is not None
    assert all(partition.status == "failed" for partition in original_tiles)


@pytest.mark.parametrize(("zone", "provider", "product"), [
    ("flanders", "grb", "roads"),
    ("wallonia", "official_vector", "spw_picc_roads"),
    ("flanders", "grb", "buildings"),
    ("wallonia", "official_vector", "spw_picc_buildings"),
])
def test_scoped_publication_plans_only_canonical_authority_intersection(zone, provider, product):
    from geoalchemy2.shape import to_shape

    db = CrossJurisdictionSession()
    response = AoiOperationService.create(
        db,
        db.project_id,
        AoiOperationCreate(
            area_id=db.area_id,
            operation_type="acquire",
            provider_key=provider,
            product_key=product,
            coverage_zone=zone,
            publish_vector_layer=True,
        ),
    )
    operation = db.get(AoiOperation, response["id"])
    boundary = next(row for row in db.scope_rows if row.name.lower() == zone)
    expected = db.geometry.intersection(to_shape(boundary.geometry))
    assert to_shape(operation.geometry).equals(expected)
    assert operation.area_id == db.area_id

    evidence = operation.plan_json["vector_coverage_scope"]
    assert evidence["coverage_zone"] == zone
    assert evidence["boundary_area_id"] == str(boundary.id)
    assert AoiOperationService.managed_scope_fields(operation)["aoi_vector_coverage_zone"] == zone
    assert AoiOperationService.validate_managed_vector_scope(db, operation).equals(expected)

    boundary.geometry = from_shape(MultiPolygon([box(4.75, 50.72, 5.35, 50.815)]), srid=4326)
    with pytest.raises(AppError) as error:
        AoiOperationService.validate_managed_vector_scope(db, operation)
    assert error.value.code == "AOI_VECTOR_BOUNDARY_CHANGED"

    db.geometry = MultiPolygon([box(4.96, 50.78, 5.18, 50.84)])
    with pytest.raises(AppError) as error:
        AoiOperationService.validate_managed_vector_scope(db, operation)
    assert error.value.code == "AOI_VECTOR_AREA_CHANGED"



@pytest.mark.parametrize(("zone", "provider", "product"), [
    ("flanders", "grb", "roads"),
    ("wallonia", "official_vector", "spw_picc_roads"),
    ("flanders", "grb", "buildings"),
    ("wallonia", "official_vector", "spw_picc_buildings"),
])
def test_scoped_dispatch_binds_only_the_exact_authority_to_provider_request(monkeypatch, zone, provider, product):
    from app.services.aoi_operation_executor import AoiOperationExecutor
    from app.services.grb_acquisition_service import GrbAcquisitionService
    from app.services.official_vector_acquisition_service import (
        OfficialVectorAcquisitionService,
    )
    from geoalchemy2.shape import to_shape

    db = CrossJurisdictionSession()
    response = AoiOperationService.create(
        db, db.project_id,
        AoiOperationCreate(
            area_id=db.area_id,
            operation_type="acquire",
            provider_key=provider,
            product_key=product,
            coverage_zone=zone,
            publish_vector_layer=True,
        ),
    )
    operation = db.get(AoiOperation, response["id"])
    part = response["partitions"][0]
    bounds = part.checkpoint_json["request_bbox_epsg4326"]
    expected_request = to_shape(operation.geometry).intersection(box(*bounds))
    provider_class = GrbAcquisitionService if provider == "grb" else OfficialVectorAcquisitionService

    def read_empty_tile(_product, scope, *_args):
        assert scope.equals(expected_request)
        return [], {
            "response_sha256": ["e" * 64],
            "candidate_feature_count": 0,
            "empty_evidence_kind": "arcgis_count",
        }

    monkeypatch.setattr(provider_class, "_fetch_features", read_empty_tile)
    receipt = AoiOperationExecutor._dispatch(db, db.project_id, operation, part)

    assert receipt["empty"] is True
    assert receipt["bbox_epsg4326"] == list(bounds)
    assert receipt["aoi_vector_scope_sha256"] == AoiOperationService.managed_scope_fields(operation)["aoi_vector_scope_sha256"]
    assert receipt["aoi_vector_coverage_zone"] == zone
    assert receipt["aoi_partition_key"] == part.partition_key
    if zone == "wallonia":
        assert receipt["source_version_basis"] == "configured_adapter_reference"
        assert receipt["observed_at_basis"] == "acquisition_timestamp"


def test_scoped_picc_building_clips_storage_polygon_and_retains_metric_footprint(monkeypatch):
    import json

    from app.models import Dataset
    from app.services.aoi_operation_executor import AoiOperationExecutor
    from app.services.dataset_service import DatasetService
    from app.services.official_vector_acquisition_service import (
        OfficialVectorAcquisitionService,
    )
    from shapely.geometry import mapping, shape
    from shapely.ops import transform

    db = CrossJurisdictionSession()
    response = AoiOperationService.create(
        db, db.project_id,
        AoiOperationCreate(
            area_id=db.area_id,
            operation_type="acquire",
            provider_key="official_vector",
            product_key="spw_picc_buildings",
            coverage_zone="wallonia",
            publish_vector_layer=True,
        ),
    )
    operation = db.get(AoiOperation, response["id"])
    part = response["partitions"][0]
    expected = {}
    captured = {}
    dataset_id = uuid4()

    def fetch(_product, scope, *_args):
        left, _bottom, right, top = scope.bounds
        centre = (left + right) / 2
        footprint = box(centre - 0.0001, top - 0.0001, centre + 0.0001, top + 0.0001)
        expected["geometry"] = footprint.intersection(scope)
        return [{
            "type": "Feature", "id": "11:77", "geometry": mapping(footprint),
            "properties": {"source_feature_id": "11:77", "clipped_area_ha": 999999.0},
        }], {
            "request_urls": [], "response_sha256": ["f" * 64], "response_size_bytes": 256,
            "page_count": 1, "candidate_feature_count": 1, "feature_count": 1,
        }

    def ingest(_db, **kwargs):
        captured.update(kwargs)
        db.add(Dataset(
            id=dataset_id, source_name="spw_picc", source_version=kwargs["source_version"],
            metadata_json={"feature_count": 1}, source_metadata=kwargs["source_metadata"],
            provenance_metadata=kwargs["provenance_metadata"],
        ))
        return SimpleNamespace(id=dataset_id)

    monkeypatch.setattr(OfficialVectorAcquisitionService, "_fetch_features", fetch)
    monkeypatch.setattr(DatasetService, "import_vector_bytes", ingest)
    receipt = AoiOperationExecutor._dispatch(db, db.project_id, operation, part)

    assert receipt["output_dataset_id"] == str(dataset_id)
    feature, = json.loads(captured["content"])["features"]
    geometry = shape(feature["geometry"])
    assert feature["id"] == "11:77"
    assert geometry.geom_type == "Polygon"
    assert geometry.equals(expected["geometry"])
    metric_area = transform(AoiOperationService._to_metric.transform, geometry).area
    assert feature["properties"]["clipped_area_ha"] == pytest.approx(metric_area / 10_000.0, abs=1e-8)
    assert "clipped_length_km" not in feature["properties"]
    assert captured["source_metadata"]["selection_aggregation"]["method"] == "intersection_area"
    assert captured["source_metadata"]["geometry_clipped_to_area"] is False
    assert captured["source_metadata"]["source_version_basis"] == "configured_adapter_reference"
    assert captured["provenance_metadata"]["observed_at_basis"] == "acquisition_timestamp"


@pytest.mark.parametrize(("provider", "product", "zone", "code"), [
    ("grb", "buildings", "flanders", "GRB_SELECTION_TOO_LARGE"),
    ("official_vector", "spw_picc_buildings", "wallonia", "OFFICIAL_VECTOR_PROVIDER_RESPONSE_TOO_LARGE"),
])
def test_oversized_vector_partition_is_replaced_by_covering_quadrants(monkeypatch, provider, product, zone, code):
    from geoalchemy2.shape import to_shape
    from shapely.ops import unary_union

    db = CrossJurisdictionSession()
    monkeypatch.setattr(AoiOperationService, "_reusable_operation", lambda *_args: None)
    bbox = {"min_x": 4.85, "min_y": 50.63, "max_x": 5.25, "max_y": 50.99}
    planned = AoiOperationService.create(db, db.project_id, AoiOperationCreate(
        bbox=bbox, operation_type="acquire", provider_key=provider, product_key=product,
        coverage_zone=zone, parameters_json={"force_refresh": False},
    ))
    operation = db.get(AoiOperation, planned["id"])
    tiles = [row for row in db.rows if isinstance(row, AoiOperationPartition)]
    parent = tiles[0]
    parent_geometry = to_shape(parent.geometry)
    planned_count = len(tiles)

    def fail_running(partition):
        partition.status = "running"
        partition.attempt_count += 1
        return AoiOperationService.fail(
            db, db.project_id, operation.id, partition.id, "too large", False,
            {"code": code, "details": {}}, managed=True,
        )

    progress = fail_running(parent)

    children = [row for row in db.rows if isinstance(row, AoiOperationPartition) and row not in tiles]
    assert parent.status == "skipped"
    assert parent.result_json["split_into"] == [child.partition_key for child in children]
    assert parent.result_json["details"]["code"] == code
    assert 2 <= len(children) <= 4
    assert [child.ordinal for child in children] == list(range(planned_count, planned_count + len(children)))
    union = unary_union([to_shape(child.geometry) for child in children])
    assert union.symmetric_difference(parent_geometry).area < 1e-12
    for child in children:
        assert child.status == "queued" and child.attempt_count == 0
        assert child.checkpoint_json["split_from"] == parent.partition_key
        assert child.checkpoint_json["split_depth"] == 1
        assert box(*child.checkpoint_json["request_bbox_epsg4326"]).covers(to_shape(child.geometry))
    assert progress["status"] in {"queued", "running"}
    assert progress["partition_counts"].get("failed", 0) == 0

    # The split is bounded: a partition at the maximum depth fails as before.
    leaf = children[0]
    leaf.checkpoint_json = {**leaf.checkpoint_json, "split_depth": AoiOperationService.MAX_SPLIT_DEPTH}
    fail_running(leaf)
    assert leaf.status == "failed"
    assert len([row for row in db.rows if isinstance(row, AoiOperationPartition)]) == planned_count + len(children)


def test_unrelated_and_publication_failures_are_not_split(monkeypatch):
    db = CrossJurisdictionSession()
    monkeypatch.setattr(AoiOperationService, "_reusable_operation", lambda *_args: None)
    planned = AoiOperationService.create(db, db.project_id, AoiOperationCreate(
        bbox={"min_x": 4.85, "min_y": 50.63, "max_x": 5.25, "max_y": 50.99},
        operation_type="acquire", provider_key="grb", product_key="buildings",
        coverage_zone="flanders", parameters_json={"force_refresh": False},
    ))
    tiles = [row for row in db.rows if isinstance(row, AoiOperationPartition)]
    tiles[0].status = "running"
    AoiOperationService.fail(
        db, db.project_id, planned["id"], tiles[0].id, "down", False,
        {"code": "GRB_PROVIDER_UNAVAILABLE", "details": {}}, managed=True,
    )
    assert tiles[0].status == "failed"

    operation = db.get(AoiOperation, planned["id"])
    operation.plan_json = {**operation.plan_json, "publish_vector_layer": True}
    tiles[1].status = "running"
    AoiOperationService.fail(
        db, db.project_id, planned["id"], tiles[1].id, "too large", False,
        {"code": "GRB_SELECTION_TOO_LARGE", "details": {}}, managed=True,
    )
    assert tiles[1].status == "failed"
    assert len([row for row in db.rows if isinstance(row, AoiOperationPartition)]) == len(tiles)


def test_replayed_acquisition_retries_unexpected_partition_error(monkeypatch, caplog):
    from app.services.aoi_operation_executor import AoiOperationExecutor

    db = CrossJurisdictionSession()
    monkeypatch.setattr(AoiOperationService, "_reusable_operation", lambda *_args: None)
    planned = AoiOperationService.create(db, db.project_id, AoiOperationCreate(
        bbox={"min_x": 4.65, "min_y": 50.35, "max_x": 5.07, "max_y": 50.62},
        operation_type="acquire", provider_key="official_vector", product_key="spw_cnsw",
        coverage_zone="wallonia", parameters_json={"force_refresh": False},
    ))
    operation = db.get(AoiOperation, planned["id"])
    assert AoiOperationService.replays_acquisition(operation)
    assert not AoiOperationService.manages_vector_layer(operation)

    def unexpected(*_args):
        raise RuntimeError("transient parser failure")

    monkeypatch.setattr(AoiOperationExecutor, "_dispatch", unexpected)
    result = AoiOperationExecutor._execute_managed(db, db.project_id, operation.id)

    partition = next(
        row for row in db.rows if isinstance(row, AoiOperationPartition) and row.attempt_count == 1
    )
    assert partition.status == "queued"
    assert partition.attempt_count < partition.max_attempts
    assert result["status"] in {"queued", "running"}
    assert "transient parser failure" not in repr(result)
