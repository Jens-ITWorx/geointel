from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from shapely.geometry import box, shape
from shapely.ops import transform as transform_geometry

from app.models import Dataset
from app.schemas.operations import VectorSelectionSummary
from app.services.vector_feature_service import VectorFeatureService
from tests.frontend_contract import read_map_workspace, read_feature


ROOT = Path(__file__).resolve().parents[2]
BBOX = {"min_x": 5.0, "min_y": 51.1, "max_x": 5.2, "max_y": 51.3, "crs": "EPSG:4326"}


def load_operator():
    script_path = ROOT / "scripts" / "provision_mol_bwk_natura2000.py"
    spec = importlib.util.spec_from_file_location("bwk_natura2000_operator", script_path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class FakeResponse:
    ok = True
    status_code = 200
    text = ""

    def __init__(self, payload: dict, url: str):
        self.payload = payload
        self.url = url
        self.content = json.dumps(payload).encode("utf-8")

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class ScalarQuery:
    def __init__(self, value: float):
        self.value = value

    def filter(self, *args):  # noqa: ANN002, ARG002
        return self

    def scalar(self):
        return self.value


class SequenceScalarSession:
    def __init__(self, values: list[float]):
        self.values = iter(values)

    def query(self, *args):  # noqa: ANN002, ARG002
        return ScalarQuery(next(self.values))


def test_official_bwk_contract_and_class_labels_are_fixed() -> None:
    module = load_operator()

    assert module.WFS_URL == "https://geo.api.vlaanderen.be/BWK/wfs"
    assert module.TYPE_NAME == "BWK:Bwkhab"
    assert module.SOURCE_VERSION == "2025"
    assert module.TEMPORAL_SERIES_KEY == "inbo-bwk-natura2000:mol"
    assert module.ATTRIBUTION == "Bron: INBO"
    assert module.EVALUATION_LABELS == {
        "z": "Biologisch zeer waardevol",
        "w": "Biologisch waardevol",
        "m": "Biologisch minder waardevol",
        "wz": "Complex van waardevolle en zeer waardevolle elementen",
        "mwz": "Complex van minder waardevolle, waardevolle en zeer waardevolle elementen",
        "mz": "Complex van minder waardevolle en zeer waardevolle elementen",
        "mw": "Complex van minder waardevolle en waardevolle elementen",
    }


class KeyedBwk:
    """Answers pages by UIDN; ``lose`` drops objects from the pages only."""

    def __init__(self, uidns, lose=()):  # noqa: ANN001
        self.uidns, self.lose, self.calls = sorted(uidns), set(lose), []

    def get(self, url, params=None, timeout=None):  # noqa: ANN001, ARG002
        self.calls.append(params)
        assert "startIndex" not in params and "bbox" not in params
        after = re.search(r"UIDN > (\d+)", params["cql_filter"])
        up_to = re.search(r"UIDN <= (\d+)", params["cql_filter"])
        found = [
            uidn for uidn in self.uidns
            if (not after or uidn > int(after[1])) and (not up_to or uidn <= int(up_to[1]))
        ]
        if params.get("resultType") == "hits":
            response = FakeResponse({}, url)
            response.content = (
                '<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" '
                f'numberMatched="{min(len(found), 10_000)}" numberReturned="0"/>'
            ).encode()
            return response
        page = [uidn for uidn in found if uidn not in self.lose][: int(params["count"])]
        return FakeResponse(
            {
                "type": "FeatureCollection",
                "features": [{"id": f"Bwkhab.{uidn}", "properties": {"UIDN": uidn}} for uidn in page],
                "numberReturned": len(page),
                # The links of the service page by startIndex and are not followed.
                "links": [{"rel": "next", "href": "https://geo.api.vlaanderen.be/BWK/wfs?STARTINDEX=1"}],
            },
            url,
        )


BWK_BBOX = (200_000.0, 210_000.0, 208_000.0, 218_000.0)


def test_wfs_pages_continue_after_the_last_key() -> None:
    module = load_operator()
    session = KeyedBwk([3, 5, 8, 13, 21])
    pages = list(module.iter_wfs_pages(session, BWK_BBOX, page_limit=2, timeout=30))
    read = [feature["properties"]["UIDN"] for payload, _, _ in pages for feature in payload["features"]]
    assert read == [3, 5, 8, 13, 21]
    assert session.calls[0]["sortBy"] == "UIDN"
    assert session.calls[0]["srsName"] == "EPSG:4326"
    assert session.calls[1]["cql_filter"] == (
        "INTERSECTS(SHAPE,POLYGON((199999.00 209999.00,208001.00 209999.00,"
        "208001.00 218001.00,199999.00 218001.00,199999.00 209999.00))) AND UIDN > 5"
    )
    assert session.calls[-1]["resultType"] == "hits"


def test_wfs_counts_a_large_area_in_blocks_the_service_can_count() -> None:
    module = load_operator()
    session = KeyedBwk(range(1, 12_001))
    pages = list(module.iter_wfs_pages(session, BWK_BBOX, page_limit=5000, timeout=30))
    assert sum(len(payload["features"]) for payload, _, _ in pages) == 12_000
    assert sum(call.get("resultType") == "hits" for call in session.calls) == 3


@pytest.mark.parametrize("lost", [4, 9])
def test_wfs_refuses_an_incomplete_result(lost) -> None:
    module = load_operator()
    session = KeyedBwk(range(1, 10), lose=[lost])
    with pytest.raises(RuntimeError, match="8 of 9 matched"):
        list(module.iter_wfs_pages(session, BWK_BBOX, page_limit=3, timeout=30))


def test_wfs_accepts_an_area_without_objects() -> None:
    module = load_operator()
    pages = list(module.iter_wfs_pages(KeyedBwk([]), BWK_BBOX, page_limit=3, timeout=30))
    assert [payload["features"] for payload, _, _ in pages] == [[]]


def test_feature_is_clipped_in_lambert72_and_keeps_bwk_habitat_provenance() -> None:
    module = load_operator()
    boundary_wgs84 = box(5.10, 51.20, 5.11, 51.21)
    boundary_lambert72 = transform_geometry(module.TO_LAMBERT72.transform, boundary_wgs84)
    feature = {
        "type": "Feature",
        "id": "Bwkhab.42",
        "geometry": mapping_box(5.095, 51.195, 5.105, 51.205),
        "properties": {
            "UIDN": 42,
            "EVAL": "wz",
            "BWKLABEL": "qb + qs",
            "EENH1": "qb",
            "EENH2": "qs",
            "HERK": "225",
            "HAB1": "9190",
            "PHAB1": 60,
            "HAB2": "rbbppm",
            "PHAB2": 30,
            "HAB3": "gh",
            "PHAB3": 10,
            "HABLEGENDE": "phab",
            "HERKHAB": "225",
            "HERKPHAB": "a",
        },
    }

    normalized, was_clipped = module.normalize_feature(feature, boundary_lambert72)

    assert normalized is not None
    assert was_clipped is True
    normalized_geometry = shape(normalized["geometry"])
    assert normalized_geometry.difference(boundary_wgs84.buffer(1e-7)).area < 1e-12
    properties = normalized["properties"]
    assert properties["bwk_evaluation_code"] == "wz"
    assert properties["bwk_evaluation_label"].startswith("Complex van waardevolle")
    assert properties["natura2000_codes"] == "9190"
    assert properties["regional_biotope_codes"] == "rbbppm"
    assert properties["natura2000_area_ha"] == pytest.approx(properties["clipped_area_ha"] * 0.6)
    assert properties["regional_biotope_area_ha"] == pytest.approx(properties["clipped_area_ha"] * 0.3)
    assert properties["habitat_share_origin_code"] == "a"


def mapping_box(min_x: float, min_y: float, max_x: float, max_y: float) -> dict:
    return {
        "type": "Polygon",
        "coordinates": [[
            [min_x, min_y],
            [max_x, min_y],
            [max_x, max_y],
            [min_x, max_y],
            [min_x, min_y],
        ]],
    }


def test_uncertain_habitat_status_is_not_presented_as_confirmed_habitat() -> None:
    module = load_operator()

    entries, natura_share, regional_share, uncertain_share = module.habitat_breakdown(
        {"HAB1": "gh", "PHAB1": 100, "HABLEGENDE": "ohab"}
    )

    assert entries == [{"code": "gh", "share_percent": 100.0}]
    assert natura_share == 0
    assert regional_share == 0
    assert uncertain_share == 100


def test_nature_value_summary_returns_separate_official_classes_and_habitat_metrics() -> None:
    module = load_operator()
    dataset = Dataset(
        id=uuid4(),
        project_id=uuid4(),
        name="bwk_natura2000_2025_mol.geojson",
        dataset_type="vector",
        dataset_role="reference",
        source_name="inbo_bwk_natura2000",
        reference_layer_name="nature_value",
        source_metadata={
            "theme": "nature_value",
            "semantic_metrics": False,
            "selection_aggregation": {
                "metric_key": "bwk_mapped_area",
                "method": "intersection_area",
                "label": "BWK-gekarteerde oppervlakte",
                "unit": "ha",
                "geometry_dimension": 2,
            },
            "selection_metrics": module.selection_metrics(),
        },
    )

    result = VectorFeatureService.summarize_features_by_bbox(
        SequenceScalarSession([100_000.0, 10_000.0, 20_000.0, 30_000.0, 40_000.0, 5.5, 2.5, 1.5]),
        dataset=dataset,
        bbox=BBOX,
        total_feature_count=125,
        full_dataset_area=True,
    )

    assert result["primary_metric_key"] == "bwk_mapped_area"
    assert result["metric_value"] == 10.0
    metrics = {item["metric_key"]: item for item in result["metrics"]}
    assert metrics["bwk_very_valuable_area"]["metric_value"] == 1.0
    assert metrics["bwk_valuable_area"]["metric_value"] == 2.0
    assert metrics["bwk_less_valuable_area"]["metric_value"] == 3.0
    assert metrics["bwk_mixed_value_area"]["metric_value"] == 4.0
    assert metrics["natura2000_area"]["metric_value"] == 5.5
    assert metrics["natura2000_area"]["is_estimate"] is True
    assert metrics["regional_biotope_area"]["metric_value"] == 2.5
    assert metrics["uncertain_habitat_area"]["metric_value"] == 1.5
    assert metrics["feature_count"]["metric_value"] == 125
    VectorSelectionSummary(**result)


def test_operator_is_packaged_readiness_checked_and_wired_to_map() -> None:
    dockerfile = (ROOT / "deploy" / "unraid" / "Dockerfile.all-in-one").read_text(encoding="utf-8")
    readiness = (ROOT / "scripts" / "run_readiness_check.sh").read_text(encoding="utf-8")
    service = (ROOT / "backend" / "app" / "services" / "vector_feature_service.py").read_text(encoding="utf-8")
    map_workspace = read_map_workspace()
    source_catalog = read_feature("datasets")

    assert " scripts/provision_mol_bwk_natura2000.py \\\n" in dockerfile
    assert "-m compileall -q backend/app backend/scripts scripts" in readiness
    assert '"provision_mol_bwk_natura2000.py"' in service
    assert "id: 'nature_value'" in map_workspace
    assert "Natuurwaarde" in map_workspace
    assert "source.key === 'bwk'" in source_catalog
