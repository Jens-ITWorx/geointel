"""Provinces and regions as work areas, next to municipalities."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.errors import AppError
from app.db.session import get_db
from app.main import create_app
from app.services import area_service as area_service_module
from app.services.area_scope import area_coverage_scope
from app.services.area_service import AreaService

PROPERTIES = {
    "region": [
        {"niscode": "03000", "namedut": "Waals Gewest", "namefre": "Région wallonne", "nameger": "Wallonische Region"},
        {"niscode": "04000", "namedut": "Brussels Hoofdstedelijk Gewest", "namefre": "Région de Bruxelles-Capitale"},
    ],
    "province": [
        {"niscode": "90000", "namedut": "Provincie Namen", "namefre": "Province de Namur", "nameger": "Provinz Namur"},
        {"niscode": "10000", "namedut": "Provincie Antwerpen", "namefre": "Province d’Anvers"},
    ],
    "municipality": [
        {"niscode": "92094", "namedut": "Namen", "namefre": "Namur", "nameger": "Namur"},
        {"niscode": "13025", "namedut": "Mol", "namefre": "Mol", "nameger": "Mol"},
    ],
}


@pytest.fixture
def catalog(monkeypatch):
    monkeypatch.setattr(
        AreaService,
        "_admin_unit_properties",
        staticmethod(lambda _db, _project_id, kind: PROPERTIES[kind]),
    )


def test_search_offers_province_before_municipality(catalog):
    items, total = AreaService.search_admin_units(object(), uuid4(), "namur")

    assert total == 2
    assert [(item["kind"], item["niscode"]) for item in items] == [("province", "90000"), ("municipality", "92094")]
    assert items[0]["name"] == "Provincie Namen"


def test_search_can_be_limited_to_kinds(catalog):
    items, total = AreaService.search_admin_units(object(), uuid4(), "gewest", ["region"])

    assert total == 2
    assert {item["kind"] for item in items} == {"region"}


def test_search_rejects_unknown_kind(catalog):
    with pytest.raises(AppError) as error:
        AreaService.search_admin_units(object(), uuid4(), "x", ["arrondissement"])

    assert error.value.code == "ADMIN_UNIT_KIND_UNKNOWN"
    assert error.value.status_code == 400


class _Query:
    def __init__(self, result):
        self._result = result

    def filter(self, *_args):
        return self

    def first(self):
        return self._result


class _Session:
    """Returns the province feature first, then no existing Area."""

    def __init__(self, feature):
        self._results = [feature, None]

    def query(self, *_args):
        return _Query(self._results.pop(0))


def test_province_activation_creates_named_area(monkeypatch):
    from shapely.geometry import box
    from geoalchemy2.shape import from_shape

    project_id = uuid4()
    feature = SimpleNamespace(
        properties_json=PROPERTIES["province"][0],
        geometry=from_shape(box(4.3, 49.9, 5.4, 50.6), srid=4326),
    )
    monkeypatch.setattr(AreaService, "_admin_unit_dataset", staticmethod(lambda *_args: SimpleNamespace(id=uuid4())))
    created = {}

    def create_area(_db, requested_project_id, payload):
        created["project_id"] = requested_project_id
        created["payload"] = payload
        return SimpleNamespace(name=payload.name)

    monkeypatch.setattr(AreaService, "create_area", staticmethod(create_area))

    area = AreaService.activate_admin_unit(_Session(feature), project_id, "province", "90000")

    assert area.name == "Provincie Namen - NIS 90000"
    assert created["project_id"] == project_id
    assert created["payload"].geometry["type"] == "Polygon"


def test_unknown_province_is_not_found(monkeypatch):
    monkeypatch.setattr(AreaService, "_admin_unit_dataset", staticmethod(lambda *_args: None))

    with pytest.raises(AppError) as error:
        AreaService.activate_admin_unit(object(), uuid4(), "province", "99999")

    assert error.value.code == "ADMIN_UNIT_NOT_FOUND"
    assert error.value.status_code == 404


def test_municipality_kind_keeps_municipality_activation(monkeypatch):
    sentinel = SimpleNamespace(name="Gemeente Mol - NIS 13025")
    monkeypatch.setattr(
        AreaService, "activate_municipality", staticmethod(lambda _db, _project_id, niscode: sentinel if niscode == "13025" else None)
    )

    assert AreaService.activate_admin_unit(object(), uuid4(), "municipality", "13025") is sentinel


def test_admin_unit_routes(monkeypatch, catalog):
    project_id = uuid4()
    area_id = uuid4()
    monkeypatch.setattr(
        AreaService,
        "activate_admin_unit",
        staticmethod(lambda _db, _project_id, kind, niscode: SimpleNamespace(id=area_id, kind=kind, niscode=niscode)),
    )
    monkeypatch.setattr(
        AreaService,
        "serialize_area",
        staticmethod(lambda area: {
            "id": area.id,
            "project_id": project_id,
            "name": f"{area.kind} {area.niscode}",
            "original_crs": "EPSG:4326",
            "area_m2": 3.6e9,
            "created_at": datetime(2026, 12, 23, tzinfo=timezone.utc),
            "geometry_type": "Polygon",
            "geometry": {"type": "Polygon", "coordinates": []},
        }),
    )
    app = create_app()
    app.dependency_overrides[get_db] = lambda: object()
    try:
        client = TestClient(app)
        search = client.get(f"/api/v1/projects/{project_id}/areas/admin-units?query=namur&kind=province&kind=region")
        activated = client.post(f"/api/v1/projects/{project_id}/areas/admin-units/province/90000/activate", json={})
    finally:
        app.dependency_overrides.clear()

    assert search.status_code == 200
    assert search.json()["data"]["items"] == [{
        "niscode": "90000",
        "name": "Provincie Namen",
        "name_nl": "Provincie Namen",
        "name_fr": "Province de Namur",
        "name_de": "Provinz Namur",
        "kind": "province",
    }]
    assert activated.status_code == 200
    assert activated.json()["data"]["name"] == "province 90000"


def test_coverage_scope_names_only_municipalities():
    assert area_coverage_scope(SimpleNamespace(name="Gemeente Mol - NIS 13025")) == "municipality"
    assert area_coverage_scope(SimpleNamespace(name="Provincie Namen - NIS 90000")) == "bounded_selection"
    assert area_coverage_scope(None) == "bounded_selection"


def test_layer_names_match_reference_layers():
    assert area_service_module.ADMIN_UNIT_LAYERS == {
        "municipality": "belgium_municipalities",
        "province": "belgium_provinces",
        "region": "belgium_regions",
    }
