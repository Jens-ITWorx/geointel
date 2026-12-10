"""Operator re-acquisition of golden-area layers through governed providers."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "reacquire_governed_layers", ROOT / "scripts" / "reacquire_governed_layers.py"
)
assert _spec and _spec.loader
reacquire = importlib.util.module_from_spec(_spec)
sys.modules["reacquire_governed_layers"] = reacquire
_spec.loader.exec_module(reacquire)


def test_existing_active_or_successful_operations_are_not_created_again() -> None:
    products = [("grb", "buildings"), ("grb", "roads"), ("dhmv", "dtm_1m")]
    existing = [
        {"provider_key": "grb", "product_key": "buildings", "status": "success"},
        {"provider_key": "grb", "product_key": "roads", "status": "failed"},
        {"provider_key": "dhmv", "product_key": "dtm_1m", "status": "running"},
    ]

    to_create, skipped = reacquire.plan_operations(products, existing)

    assert to_create == [("grb", "roads")]
    assert {(item["provider_key"], item["product_key"]) for item in skipped} == {
        ("grb", "buildings"),
        ("dhmv", "dtm_1m"),
    }


def test_partial_operations_can_be_retried() -> None:
    to_create, _ = reacquire.plan_operations(
        [("flood_hazard", "fluviaal_current_t100")],
        [{"provider_key": "flood_hazard", "product_key": "fluviaal_current_t100", "status": "partial"}],
    )

    assert to_create == [("flood_hazard", "fluviaal_current_t100")]


def test_targets_only_request_governed_registry_products() -> None:
    from app.services.dhmv_acquisition_service import DhmvAcquisitionService
    from app.services.flood_hazard_acquisition_service import (
        FloodHazardAcquisitionService,
    )
    from app.services.grb_acquisition_service import GrbAcquisitionService
    from app.services.official_vector_acquisition_service import (
        OfficialVectorAcquisitionService,
    )
    from app.services.thematic_raster_acquisition_service import (
        ThematicRasterAcquisitionService,
    )

    def keys(service) -> set[str]:
        out = set()
        for item in service.list_products():
            data = item if isinstance(item, dict) else item.model_dump()
            out.add(data["key"])
        return out

    registry = {
        "grb": keys(GrbAcquisitionService),
        "official_vector": keys(OfficialVectorAcquisitionService),
        "thematic_raster": keys(ThematicRasterAcquisitionService),
        "dhmv": keys(DhmvAcquisitionService),
        "flood_hazard": keys(FloodHazardAcquisitionService),
    }
    for target in reacquire.TARGETS.values():
        for provider, product in target.products:
            assert product in registry[provider], (target.key, provider, product)


def test_municipal_target_covers_each_municipality_with_vector_products() -> None:
    target = reacquire.TARGETS["kempen-municipalities"]

    assert target.area_prefix == "Gemeente "
    assert target.products
    assert {provider for provider, _ in target.products} == {"grb", "official_vector"}


def test_mol_status_keeps_the_single_area_output(monkeypatch, capsys) -> None:
    import json
    from types import SimpleNamespace

    from app.db import session

    area = SimpleNamespace(id="area-1", name="Mol")
    monkeypatch.setattr(session, "SessionLocal", lambda: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(reacquire, "_resolve", lambda db, target: (SimpleNamespace(id="project-1"), [area]))
    monkeypatch.setattr(reacquire, "_status", lambda db, project, area: [])

    assert reacquire.main(["--target", "mol", "--status"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "target": "mol",
        "project_id": "project-1",
        "area_id": "area-1",
        "area": "Mol",
        "operations": [],
    }

    assert reacquire.main(["--target", "kempen-municipalities", "--status"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "target": "kempen-municipalities",
        "mode": "status",
        "areas": [{"project_id": "project-1", "area_id": "area-1", "area": "Mol", "operations": []}],
    }


def test_municipal_comparison_limits_legacy_datasets_to_the_selected_area(monkeypatch) -> None:
    from types import SimpleNamespace
    from unittest.mock import Mock

    from app.db import session
    from app.models.entities import Dataset

    project = SimpleNamespace(id="project-1")
    area = SimpleNamespace(id="area-1", name="Mol")
    governed = SimpleNamespace(id="dataset-1", source_name="GRB", reference_layer_name="buildings", provenance_status="complete")
    db = Mock()
    db.get.return_value = governed
    query = Mock()
    query.filter.return_value.all.return_value = []
    monkeypatch.setattr(session, "SessionLocal", lambda: db)
    monkeypatch.setattr(reacquire, "_resolve", lambda db, target: (project, [area]))
    monkeypatch.setattr(
        reacquire,
        "_status",
        lambda db, project, area: [{"provider_key": "grb", "product_key": "buildings", "datasets": [governed.id]}],
    )
    db.query.return_value.filter.return_value.scalar.return_value = 1
    feature_query = db.query.return_value
    db.query.side_effect = lambda model: query if model is Dataset else feature_query

    assert reacquire.main(["--target", "kempen-municipalities", "--compare"]) == 0
    conditions = query.filter.call_args.args
    assert any(condition.compare(Dataset.area_id == area.id) for condition in conditions)
