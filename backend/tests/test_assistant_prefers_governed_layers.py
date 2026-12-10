"""The Geo-assistant measures the governed copy of a layer when one covers the area."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4

import pytest
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import box

from app.models import Area, Dataset, Project
from app.schemas.assistant import AssistantQueryRequest
from app.services.aoi_operation_service import AoiOperationService
from app.services.geo_assistant_service import GeoAssistantService
from app.services.vector_feature_service import VectorFeatureService

AREA = Area(id=uuid4(), project_id=uuid4(), name="Gemeente Mol", geometry=from_shape(box(5.0354, 51.1535, 5.2422, 51.3227), srid=4326))
FULL_EXTENT = [5.0353, 51.1534, 5.2423, 51.3228]


def _grb(*, provenance: str, metadata: dict, observed: datetime | None, area_id=AREA.id) -> Dataset:
    return Dataset(
        id=uuid4(),
        project_id=uuid4(),
        area_id=area_id,
        name="grb.geojson",
        dataset_type="vector",
        dataset_role="reference",
        source="grb",
        source_name="grb",
        reference_layer_name="buildings",
        provenance_status=provenance,
        observed_at=observed,
        source_metadata={"theme": "buildings", **metadata},
        metadata_json={"feature_count": 36_941},
    )


CLIPPED = {"geometry_clipped_to_area": True, "geometry_clipped_to_selection": True}
LEGACY = _grb(provenance="incomplete", metadata={}, observed=datetime(2026, 7, 14, tzinfo=timezone.utc))
GOVERNED = _grb(provenance="complete", metadata={**CLIPPED, "bbox_epsg4326": FULL_EXTENT}, observed=None)


def test_governed_area_copy_wins_over_legacy_copy() -> None:
    assert GeoAssistantService._current_datasets([LEGACY, GOVERNED], AREA) == [GOVERNED]


def test_a_drawn_selection_gets_no_governed_bonus() -> None:
    drawn = _grb(
        provenance="complete",
        metadata={"geometry_clipped_to_selection": True, "bbox_epsg4326": [5.11, 51.18, 5.12, 51.19]},
        observed=datetime(2026, 11, 20, tzinfo=timezone.utc),
    )

    assert GeoAssistantService._current_dataset_score(drawn, AREA)[0] == 500


def test_one_tile_of_a_partitioned_acquisition_gets_no_bonus() -> None:
    tile = _grb(
        provenance="complete",
        metadata={**CLIPPED, "bbox_epsg4326": [5.0353, 51.1534, 5.15, 51.3228]},
        observed=None,
    )

    assert GeoAssistantService._current_dataset_score(tile, AREA)[0] == 500
    assert GeoAssistantService._current_datasets([LEGACY, tile], AREA) == [LEGACY]


def test_governed_bonus_requires_the_same_area() -> None:
    other_area = _grb(provenance="complete", metadata={**CLIPPED, "bbox_epsg4326": FULL_EXTENT}, observed=None, area_id=uuid4())

    assert GeoAssistantService._current_dataset_score(other_area, AREA)[0] == 500
    assert GeoAssistantService._current_dataset_score(GOVERNED, AREA)[0] == 525


def test_area_context_uses_only_the_published_layer_for_the_exact_area(monkeypatch) -> None:
    published = _grb(
        provenance="complete",
        metadata={**CLIPPED, "bbox_epsg4326": FULL_EXTENT, "aoi_vector_layer_complete": True},
        observed=None,
    )
    other_area = _grb(
        provenance="complete",
        metadata={**CLIPPED, "bbox_epsg4326": FULL_EXTENT, "aoi_vector_layer_complete": True},
        observed=datetime(2026, 11, 20, tzinfo=timezone.utc),
        area_id=uuid4(),
    )
    tile = _grb(
        provenance="complete",
        metadata={**CLIPPED, "bbox_epsg4326": FULL_EXTENT, "aoi_vector_partition": True},
        observed=datetime(2026, 11, 20, tzinfo=timezone.utc),
    )
    stale = _grb(
        provenance="complete",
        metadata={
            **CLIPPED,
            "bbox_epsg4326": FULL_EXTENT,
            "aoi_vector_layer_complete": True,
            "aoi_vector_area_changed": True,
        },
        observed=datetime(2026, 11, 20, tzinfo=timezone.utc),
    )
    legacy = _grb(provenance="incomplete", metadata={}, observed=None)
    rows = [other_area, tile, stale, legacy, published]
    project = Project(id=AREA.project_id, name="Kempen Regional Workbench", region="Kempen")
    for dataset in rows:
        dataset.project_id = project.id
        dataset.status = "ready"

    class DatasetQuery:
        def filter(self, *_criteria):
            return self

        def all(self):
            return rows

    db = SimpleNamespace(
        get=lambda model, _key: {Area: AREA, Project: project}[model],
        query=lambda _model: DatasetQuery(),
    )
    measured = []
    scopes = []

    def summarize(_db, *, dataset, selection_geometry, full_dataset_area, **_kwargs):
        measured.append(dataset.id)
        scopes.append((to_shape(selection_geometry), full_dataset_area))
        return {"metric_label": "Gebouwen", "metric_value": 2, "metric_unit": "objecten"}

    monkeypatch.setattr(VectorFeatureService, "summarize_features_by_bbox", summarize)
    query = AssistantQueryRequest(area_id=AREA.id, question="Hoeveel gebouwen?")
    _, metrics, _, source_ids, _, _ = GeoAssistantService()._build_context(
        db,
        project_id=project.id,
        payload=query,
    )

    assert measured == source_ids == [published.id]
    assert metrics[0].value == 2
    assert scopes[0][0].equals(to_shape(AREA.geometry))
    assert scopes[0][1] is True

    measured.clear()
    subset_bbox = {"min_x": 5.11, "min_y": 51.18, "max_x": 5.12, "max_y": 51.19, "crs": "EPSG:4326"}
    _, _, _, source_ids, _, _ = GeoAssistantService()._build_context(
        db,
        project_id=project.id,
        payload=AssistantQueryRequest(area_id=AREA.id, bbox=subset_bbox, question="Hoeveel gebouwen?"),
    )
    assert measured == source_ids == [published.id]
    assert scopes[-1][0].equals(box(5.11, 51.18, 5.12, 51.19))
    assert scopes[-1][1] is False

    rows.remove(published)
    measured.clear()
    _, _, _, source_ids, _, _ = GeoAssistantService()._build_context(
        db,
        project_id=project.id,
        payload=query,
    )
    assert measured == source_ids == [legacy.id]


@pytest.mark.parametrize(
    ("theme", "question", "coverage_key", "metric_label", "unit", "partial_label"),
    [
        ("roads", "Hoeveel kilometer wegen?", "road_coverage", "Weglengte", "km", "wegendekking"),
        ("buildings", "Hoeveel gebouwen?", "building_coverage", "Gebouwoppervlakte", "ha", "gebouwendekking"),
    ],
)
def test_scoped_context_keeps_canonical_jurisdictions_separate_and_reports_missing(
    monkeypatch, theme, question, coverage_key, metric_label, unit, partial_label,
) -> None:
    area = Area(
        id=uuid4(),
        project_id=uuid4(),
        name="Language boundary",
        geometry=from_shape(box(4.0, 50.7, 4.2, 50.9), srid=4326),
    )
    project = Project(id=area.project_id, name="Language Boundary Workbench", region="Language boundary")
    shapes = {
        "flanders": box(4.0, 50.8, 4.2, 50.9),
        "wallonia": box(4.0, 50.7, 4.2, 50.8),
    }
    evidence = {zone: {"coverage_zone": zone, "boundary_geometry_sha256": zone} for zone in shapes}

    def scoped_geometry(_db, project_id, area_id, zone):
        assert (project_id, area_id) == (project.id, area.id)
        return shapes[zone], evidence[zone]

    monkeypatch.setattr(AoiOperationService, "scoped_vector_geometry", scoped_geometry)

    def scoped_layer(zone, source, *, when):
        return Dataset(
            id=uuid4(),
            project_id=project.id,
            area_id=area.id,
            name=source,
            source=source,
            source_name=source,
            status="ready",
            dataset_type="vector",
            reference_layer_name=theme,
            provenance_status="complete",
            observed_at=when,
            source_metadata={
                "theme": theme,
                "aoi_vector_layer_complete": True,
                "aoi_vector_coverage_zone": zone,
                "aoi_vector_scope_sha256": sha256(
                    json.dumps(evidence[zone], sort_keys=True, separators=(",", ":")).encode()
                ).hexdigest(),
                "coverage_zones": [zone],
                "geometry_clipped_to_selection": True,
                "geometry_clipped_to_area": False,
            },
        )

    old = datetime(2026, 10, 12, tzinfo=timezone.utc)
    current = datetime(2026, 11, 12, tzinfo=timezone.utc)
    flanders = scoped_layer("flanders", "grb", when=current)
    flanders_previous = scoped_layer("flanders", "grb", when=old)
    wallonia = scoped_layer("wallonia", "spw_picc", when=current)
    wallonia.source_metadata["observed_at_basis"] = "acquisition_timestamp"
    rows = [flanders_previous, wallonia, flanders]

    class DatasetQuery:
        def filter(self, *_criteria):
            return self

        def all(self):
            return rows

    db = SimpleNamespace(
        get=lambda model, _key: {Area: area, Project: project}[model],
        query=lambda _model: DatasetQuery(),
    )

    def summarize(_db, *, dataset, full_dataset_area, **_kwargs):
        assert full_dataset_area is False
        return {"metric_label": metric_label, "metric_value": 12 if dataset.id == flanders.id else 9, "metric_unit": unit}

    monkeypatch.setattr(VectorFeatureService, "summarize_features_by_bbox", summarize)
    query = AssistantQueryRequest(area_id=area.id, question=question)
    context, metrics, _, selected_ids, warnings, _ = GeoAssistantService()._build_context(
        db, project_id=project.id, payload=query,
    )
    assert selected_ids == [flanders.id, wallonia.id]
    assert [(item.source, item.value) for item in metrics] == [("grb", 12), ("spw_picc", 9)]
    assert metrics[1].observed_at is None
    assert context["current_measurements"][1]["acquired_at"] == current.isoformat()
    assert [entry["coverage_zone"] for entry in context["current_measurements"]] == ["flanders", "wallonia"]
    assert context[coverage_key]["missing_zones"] == []
    assert context[coverage_key]["combined_metrics_available"] is False
    assert len(warnings) == 1

    # Simulate a replaced canonical authority geometry with the old publication still present.
    evidence["wallonia"]["boundary_geometry_sha256"] = "changed"
    context, metrics, _, selected_ids, warnings, _ = GeoAssistantService()._build_context(
        db, project_id=project.id, payload=query,
    )
    assert selected_ids == [flanders.id]
    assert [item.value for item in metrics] == [12]
    assert context[coverage_key]["missing_zones"] == ["wallonia"]
    assert any(f"Gedeeltelijke {partial_label}" in warning and "Wallonië" in warning for warning in warnings)
