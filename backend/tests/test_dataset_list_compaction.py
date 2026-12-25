"""The project dataset list omits per-request audit trails; the detail keeps them."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from app.services.dataset_service import DatasetService

ROOT = Path(__file__).resolve().parents[2]


def _provenance() -> dict:
    return {
        "provider": "Digitaal Vlaanderen",
        "request_hash": "a" * 64,
        "request_urls": [f"https://example.test/wfs?page={index}" for index in range(250)],
        "response_sha256": ["b" * 64] * 250,
        "tile_request_urls": ["https://example.test/wcs?tile=1"],
        "validation": {"feature_count": 12},
    }


def test_trails_are_replaced_by_their_entry_counts():
    original = _provenance()
    compact = DatasetService.compact_list_provenance(original)

    assert "request_urls" not in compact
    assert "response_sha256" not in compact
    assert "tile_request_urls" not in compact
    assert compact["list_omitted_trails"] == {
        "request_urls": 250,
        "tile_request_urls": 1,
        "response_sha256": 250,
    }
    assert compact["provider"] == "Digitaal Vlaanderen"
    assert compact["request_hash"] == "a" * 64
    assert compact["validation"] == {"feature_count": 12}
    # The stored provenance itself is never changed.
    assert len(original["request_urls"]) == 250


def test_provenance_without_trails_is_returned_unchanged():
    provenance = {"provider": "NGI", "request_urls": "not a list"}
    assert DatasetService.compact_list_provenance(provenance) is provenance
    assert DatasetService.compact_list_provenance(None) is None


def test_the_list_compacts_and_the_detail_route_does_not(monkeypatch):
    rows = [SimpleNamespace(id=uuid4())]

    class Query:
        def filter(self, *_args):
            return self

        def order_by(self, *_args):
            return self

        def offset(self, *_args):
            return self

        def limit(self, *_args):
            return self

        def count(self):
            return len(rows)

        def all(self):
            return rows

    db = SimpleNamespace(query=lambda *_args: Query())
    monkeypatch.setattr(
        DatasetService, "_to_response", staticmethod(lambda _row: SimpleNamespace(provenance_metadata=_provenance()))
    )

    items, total = DatasetService.list_datasets(db, uuid4())

    assert total == 1
    assert items[0].provenance_metadata["list_omitted_trails"]["request_urls"] == 250
    routes = (ROOT / "backend" / "app" / "api" / "routes" / "datasets.py").read_text(encoding="utf-8")
    detail = routes.split('@router.get("/datasets/{dataset_id}"', 1)[1].split("@router.", 1)[0]
    assert "compact_list_provenance" not in detail
    assert "DatasetCreateResponse.model_validate(dataset)" in detail


def test_both_proxies_compress_api_json_but_not_the_sign_in_routes():
    for path in ("deploy/unraid/nginx-all-in-one.conf", "frontend/nginx.conf"):
        config = (ROOT / path).read_text(encoding="utf-8")
        api = config.split("location /api/ {", 1)[1].split("}", 1)[0]
        assert "gzip on;" in api
        assert "gzip_types application/json application/geo+json;" in api
        assert "text/event-stream" not in api
    all_in_one = (ROOT / "deploy/unraid/nginx-all-in-one.conf").read_text(encoding="utf-8")
    auth = all_in_one.split("location /api/v1/auth/ {", 1)[1].split("}", 1)[0]
    assert "gzip" not in auth
    assert "gzip on;" not in all_in_one.split("server {", 1)[1].split("location", 1)[0]
