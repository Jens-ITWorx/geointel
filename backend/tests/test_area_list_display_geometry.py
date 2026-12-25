"""The project area list draws large outlines simplified; bounds and detail stay exact."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from geoalchemy2.shape import from_shape
from shapely.geometry import MultiPolygon, Polygon, shape

from app.services.area_service import AreaService


def _detailed_outline(vertices: int) -> MultiPolygon:
    # A wavy ring around Namur with many vertices, like an official boundary.
    ring = [
        (
            4.86 + 0.2 * math.cos(2 * math.pi * index / vertices) + 0.00001 * math.sin(index),
            50.46 + 0.15 * math.sin(2 * math.pi * index / vertices) + 0.00001 * math.cos(index),
        )
        for index in range(vertices)
    ]
    return MultiPolygon([Polygon(ring)])


def _area(geometry) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        project_id=uuid4(),
        name="Provincie Namen - NIS 90000",
        original_crs="EPSG:4326",
        area_m2=1.0,
        created_at=datetime(2026, 12, 23, tzinfo=timezone.utc),
        geometry=from_shape(geometry, srid=4326),
    )


def test_a_large_outline_is_listed_simplified_with_exact_bounds():
    exact = _detailed_outline(20_000)
    area = _area(exact)

    listed = AreaService.serialize_area(area, display=True)
    detail = AreaService.serialize_area(area)

    shown = shape(listed["geometry"])
    assert listed["geometry_simplified"] is True
    assert listed["geometry_type"] == "MultiPolygon" == shown.geom_type
    assert shown.is_valid
    assert len(shown.geoms[0].exterior.coords) < len(exact.geoms[0].exterior.coords) / 4
    # The display outline stays within a few metres of the boundary.
    assert shown.hausdorff_distance(exact) < 0.0001
    assert listed["bbox"] == list(exact.bounds) == detail["bbox"]
    assert detail["geometry_simplified"] is False
    assert shape(detail["geometry"]).equals_exact(exact, 0)


def test_a_small_area_is_listed_exactly():
    rectangle = MultiPolygon([Polygon([(4.1, 50.1), (4.2, 50.1), (4.2, 50.2), (4.1, 50.2)])])
    listed = AreaService.serialize_area(_area(rectangle), display=True)
    assert listed["geometry_simplified"] is False
    assert shape(listed["geometry"]).equals_exact(rectangle, 0)
    assert listed["bbox"] == [4.1, 50.1, 4.2, 50.2]



def test_the_list_route_simplifies_only_when_asked(monkeypatch):
    from pathlib import Path

    from fastapi.testclient import TestClient

    from app.db.session import get_db
    from app.main import create_app

    exact = _detailed_outline(20_000)
    area = _area(exact)
    monkeypatch.setattr(AreaService, "list_areas", staticmethod(lambda *_a, **_k: ([area], 1)))
    app = create_app()
    app.dependency_overrides[get_db] = lambda: object()
    try:
        client = TestClient(app)
        default = client.get(f"/api/v1/projects/{area.project_id}/areas")
        display = client.get(f"/api/v1/projects/{area.project_id}/areas?geometry=display")
        invalid = client.get(f"/api/v1/projects/{area.project_id}/areas?geometry=rough")
    finally:
        app.dependency_overrides.clear()

    assert default.status_code == display.status_code == 200
    assert invalid.status_code == 422
    exact_item = default.json()["data"]["items"][0]
    display_item = display.json()["data"]["items"][0]
    assert exact_item["geometry_simplified"] is False
    assert shape(exact_item["geometry"]).equals_exact(exact, 0)
    assert display_item["geometry_simplified"] is True
    assert display_item["bbox"] == exact_item["bbox"] == list(exact.bounds)
    assert len(str(display_item["geometry"])) < len(str(exact_item["geometry"])) / 4

    client_source = (Path(__file__).resolve().parents[2] / "frontend/src/services/api/areas.ts").read_text(encoding="utf-8")
    assert "&geometry=display`" in client_source
