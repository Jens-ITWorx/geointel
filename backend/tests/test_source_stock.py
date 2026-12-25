from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from pyproj import Transformer
from shapely import wkt
from shapely.geometry import box, mapping, shape
from shapely.ops import transform

from app.core.config import Settings
from app.core.errors import AppError
from app.services.grb_acquisition_service import GrbAcquisitionService
from app.services.official_vector_acquisition_service import OfficialVectorAcquisitionService
from app.services.source_stock_service import GRB, OFFICIAL_VECTOR, STOCK_PRODUCTS, SourceStockService

POSTGIS_URL = os.environ.get("GEOINTEL_TEST_POSTGIS_URL")
TO_WGS84 = Transformer.from_crs("EPSG:31370", "EPSG:4326", always_xy=True)
TO_METRIC = Transformer.from_crs("EPSG:4326", "EPSG:31370", always_xy=True)


BUILDINGS = SourceStockService.product(GRB, "buildings")
GRB_PRODUCTS = [product for product in STOCK_PRODUCTS if product.provider == GRB]


def settings(**overrides) -> Settings:
    return Settings(_env_file=None, **overrides)


def wgs84(geometry):
    return transform(TO_WGS84.transform, geometry)


# -- the grid --------------------------------------------------------------


def test_cell_ids_follow_the_fixed_national_grid() -> None:
    assert SourceStockService.cell_id(40, 41) == "e40n41"
    assert SourceStockService.parse_cell_id("e40n41") == (40, 41)
    assert SourceStockService.cell_box_metric(40, 41, 5000).bounds == (200000, 205000, 205000, 210000)
    with pytest.raises(ValueError):
        SourceStockService.parse_cell_id("x1y2")


def test_cells_for_geometry_takes_every_cell_with_area_and_no_touching_neighbour() -> None:
    selection = wgs84(box(201000, 206000, 207000, 208000))
    assert SourceStockService.cells_for_geometry(selection, 5000) == [(40, 41), (41, 41)]
    # A selection that ends exactly on a cell edge does not take the neighbour.
    exact = wgs84(box(200100, 205100, 204900, 209900))
    assert SourceStockService.cells_for_geometry(exact, 5000) == [(40, 41)]


def test_cell_request_box_covers_the_whole_cell_with_margin() -> None:
    for ix, iy in ((40, 41), (6, 30), (58, 34)):
        request = box(*SourceStockService.cell_request_bbox(ix, iy, 5000))
        cell = wgs84(SourceStockService.cell_box_metric(ix, iy, 5000))
        assert request.contains(cell)
        # The margin survives a corner-only mapping back to EPSG:31370.
        corners = TO_METRIC.transform_bounds(*request.bounds, densify_pts=0)
        assert box(*corners).buffer(-50).contains(SourceStockService.cell_box_metric(ix, iy, 5000))


def test_night_window_and_freshness() -> None:
    config = settings()
    brussels_night = datetime(2026, 12, 24, 1, 30, tzinfo=UTC)  # 02:30 in Brussels
    brussels_noon = datetime(2026, 12, 24, 11, 0, tzinfo=UTC)
    assert SourceStockService.in_window(config, brussels_night)
    assert not SourceStockService.in_window(config, brussels_noon)
    wrapped = settings(SOURCE_STOCK_WINDOW_START_HOUR=22, SOURCE_STOCK_WINDOW_END_HOUR=6)
    assert SourceStockService.in_window(wrapped, datetime(2026, 12, 24, 22, 30, tzinfo=UTC))
    assert not SourceStockService.in_window(wrapped, brussels_noon)
    always = settings(SOURCE_STOCK_WINDOW_START_HOUR=0, SOURCE_STOCK_WINDOW_END_HOUR=0)
    assert SourceStockService.in_window(always, brussels_noon)

    now = datetime(2026, 12, 24, tzinfo=UTC)
    fresh = SimpleNamespace(status="ready", fetched_at=now - timedelta(days=6))
    stale = SimpleNamespace(status="ready", fetched_at=now - timedelta(days=8))
    failed = SimpleNamespace(status="failed", fetched_at=None)
    assert SourceStockService.is_fresh(BUILDINGS, fresh, config, now)
    assert not SourceStockService.is_fresh(BUILDINGS, stale, config, now)
    assert not SourceStockService.is_fresh(BUILDINGS, failed, config, now)
    assert not SourceStockService.is_fresh(BUILDINGS, None, config, now)


def test_session_doubles_keep_the_live_path() -> None:
    assert SourceStockService.selection(object(), BUILDINGS, wgs84(box(201000, 206000, 207000, 208000))) is None


# -- a stand-in GRB service --------------------------------------------------


def _pool() -> list[dict]:
    """Small buildings every 400 m over four cells, plus one long building on a cell edge."""

    features = []
    index = 0
    for x in range(200_100, 210_000, 400):
        for y in range(205_100, 215_000, 400):
            index += 1
            features.append(
                {
                    "type": "Feature",
                    "id": str(index),
                    "geometry": mapping(wgs84(box(x, y, x + 30, y + 20))),
                    "properties": {"OIDN": index},
                }
            )
    features.append(
        {
            "type": "Feature",
            "id": "edge",
            "geometry": mapping(wgs84(box(204_900, 206_000, 205_100, 206_050))),
            "properties": {"OIDN": "edge"},
        }
    )
    return features


class StandInGrb:
    """Answers OGC API item requests with the pool features that meet the bbox."""

    def __init__(self, features: list[dict]) -> None:
        self.features = features
        self.requests: list[tuple[float, ...]] = []
        self.fail = False

    def __call__(self, raw_request, timeout):
        query = parse_qs(urlparse(raw_request.full_url).query)
        bbox = tuple(float(value) for value in query["bbox"][0].split(","))
        self.requests.append(bbox)
        if self.fail:
            raise TimeoutError("down")
        area = box(*bbox)
        hits = [feature for feature in self.features if shape(feature["geometry"]).intersects(area)]
        content = json.dumps({"type": "FeatureCollection", "features": hits, "links": []}).encode()
        return _Response(content)


class _Response:
    def __init__(self, content: bytes) -> None:
        self.content = content

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, size=-1):
        return self.content if size < 0 else self.content[:size]


# -- PostGIS behaviour ---------------------------------------------------------

postgis = pytest.mark.skipif(not POSTGIS_URL, reason="set GEOINTEL_TEST_POSTGIS_URL to an empty PostGIS database")


@pytest.fixture()
def db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    import app.models  # noqa: F401
    from app.db.base import Base

    engine = create_engine(POSTGIS_URL)
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            yield session
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def _ids(features: list[dict]) -> list[str]:
    return sorted(feature["id"] for feature in features)


@postgis
def test_stock_matches_the_live_path_and_shares_tiles(db) -> None:
    config = settings(SOURCE_STOCK_LIVE_MAX_AREA_KM2=0)
    product = GrbAcquisitionService._product("buildings")
    grb = StandInGrb(_pool())
    first_scope = wgs84(box(201_000, 205_500, 207_000, 208_000))

    stock = SourceStockService.selection(db, BUILDINGS, first_scope, settings=config, opener=grb)
    assert stock is not None and stock.fetched_tile_count == 2
    assert [tile["cell_id"] for tile in stock.tiles] == ["e40n41", "e41n41"]
    stored, stored_transfer = GrbAcquisitionService._fetch_features(
        product, first_scope, first_scope.bounds, "bounded_selection", config, None, stock=stock
    )
    live, _ = GrbAcquisitionService._fetch_features(
        product, first_scope, first_scope.bounds, "bounded_selection", config, StandInGrb(_pool())
    )
    assert _ids(stored) == _ids(live)
    assert {feature["id"]: shape(feature["geometry"]).wkt for feature in stored} == {
        feature["id"]: shape(feature["geometry"]).wkt for feature in live
    }
    # The edge building sits in both tiles and is kept once.
    assert [feature["id"] for feature in stored].count("GBG:edge") == 1
    assert stock.provenance()["stock_tiles"][0]["response_sha256"]
    assert stored_transfer["complete_pages"] is True

    # An overlapping selection fetches only the cell it adds.
    requests_before = len(grb.requests)
    second_scope = wgs84(box(204_000, 206_000, 207_000, 211_000))
    second = SourceStockService.selection(db, BUILDINGS, second_scope, settings=config, opener=grb)
    assert second is not None and second.fetched_tile_count == 2
    assert {tile["cell_id"] for tile in second.tiles} == {"e40n41", "e41n41", "e40n42", "e41n42"}
    assert len(grb.requests) - requests_before == 2


@postgis
def test_small_selection_over_missing_cells_uses_the_live_path(db) -> None:
    grb = StandInGrb(_pool())
    small = wgs84(box(201_000, 206_000, 201_500, 206_500))
    assert SourceStockService.selection(db, BUILDINGS, small, settings=settings(), opener=grb) is None
    assert grb.requests == []
    # Once the cell is stored, the same small selection uses it.
    SourceStockService.fetch_tile(db, BUILDINGS, "e40n41", settings=settings(), opener=grb)
    stock = SourceStockService.selection(db, BUILDINGS, small, settings=settings(), opener=grb)
    assert stock is not None and stock.fetched_tile_count == 0


@postgis
def test_stale_and_forced_tiles_are_fetched_again_and_failures_keep_the_old_tile(db) -> None:
    from app.models import SourceStockTile

    config = settings(SOURCE_STOCK_LIVE_MAX_AREA_KM2=0)
    grb = StandInGrb(_pool())
    scope = wgs84(box(201_000, 206_000, 204_000, 208_000))
    tile = SourceStockService.fetch_tile(db, BUILDINGS, "e40n41", settings=config, opener=grb)
    assert tile.status == "ready" and tile.feature_count > 0

    db.query(SourceStockTile).update({"fetched_at": datetime.now(UTC) - timedelta(days=8)})
    db.commit()
    stock = SourceStockService.selection(db, BUILDINGS, scope, settings=config, opener=grb)
    assert stock is not None and stock.fetched_tile_count == 1

    forced = SourceStockService.selection(db, BUILDINGS, scope, settings=config, opener=grb, force_refresh=True)
    assert forced is not None and forced.fetched_tile_count == 1

    grb.fail = True
    with pytest.raises(AppError):
        SourceStockService.fetch_tile(db, BUILDINGS, "e40n41", settings=config, opener=grb)
    db.expire_all()
    kept = db.query(SourceStockTile).filter_by(cell_id="e40n41").one()
    assert kept.status == "ready" and kept.error_code == "GRB_PROVIDER_UNAVAILABLE"
    assert kept.feature_count == tile.feature_count

    with pytest.raises(AppError):
        SourceStockService.fetch_tile(db, BUILDINGS, "e41n41", settings=config, opener=grb)
    db.expire_all()
    assert db.query(SourceStockTile).filter_by(cell_id="e41n41").one().status == "failed"


@postgis
def test_fill_job_order_window_disk_guard_and_status(db, monkeypatch) -> None:
    config = settings(SOURCE_STOCK_MIN_FREE_GB=10)
    monkeypatch.setattr(
        SourceStockService, "zone_cells", staticmethod(lambda _db, _zone, _settings: ["e40n41", "e41n41"])
    )
    monkeypatch.setattr(SourceStockService, "free_disk_gb", staticmethod(lambda _settings: 500.0))
    grb = StandInGrb(_pool())
    noon = datetime(2026, 12, 24, 11, 0, tzinfo=UTC)
    fill = {"settings": config, "opener": grb, "products": GRB_PRODUCTS}

    assert SourceStockService.run_once(db, now=noon, **fill) == 0
    assert SourceStockService._paused_reason == "outside_window"

    assert SourceStockService.next_target(db, config) == (BUILDINGS, "e40n41")
    reported = []
    while SourceStockService.run_once(
        db, ignore_window=True, report=lambda tile, failure: reported.append((tile, failure)), **fill
    ):
        assert len(reported) <= 8
    assert len(reported) == 8 and reported[0] == ("grb/buildings/e40n41", None)
    assert SourceStockService._paused_reason == "complete"
    # With GRB complete, the next product in the list follows.
    following = SourceStockService.next_target(db, config)
    assert following is not None and following[0].product_key == "bwk_natura2000_2025"

    status = SourceStockService.status(db, config)
    buildings = next(item for item in status["products"] if item["product_key"] == "buildings")
    assert (buildings["ready"], buildings["missing"], buildings["cell_count"]) == (2, 0, 2)
    assert buildings["feature_count"] > 0 and buildings["stored_bytes"] > 0
    picc = next(item for item in status["products"] if item["product_key"] == "spw_picc_buildings")
    assert (picc["ready"], picc["missing"], picc["zone"]) == (0, 2, "wallonia")
    # Read from the tiles, so a fill in another process shows too.
    assert status["active"] is True and status["last_tile"].startswith("grb/")

    monkeypatch.setattr(SourceStockService, "free_disk_gb", staticmethod(lambda _settings: 5.0))
    assert SourceStockService.run_once(db, ignore_window=True, **fill) == 0
    assert SourceStockService._paused_reason == "disk_guard"


@postgis
def test_a_zone_without_a_boundary_does_not_stop_the_others(db, monkeypatch) -> None:
    def zone_cells(_db, zone, _settings):
        if zone == "wallonia":
            raise AppError(code="AOI_VECTOR_AUTHORITY_UNAVAILABLE", message="none", status_code=409)
        return ["e40n41"]

    monkeypatch.setattr(SourceStockService, "zone_cells", staticmethod(zone_cells))
    assert SourceStockService.next_target(db, settings()) == (BUILDINGS, "e40n41")
    walloon = [product for product in STOCK_PRODUCTS if product.zone == "wallonia"]
    with pytest.raises(AppError):
        SourceStockService.next_target(db, settings(), products=walloon)


# -- tiles stored as rows, before payloads existed -------------------------------


def _store_as_rows(db, tile_id) -> None:
    """Put a tile back in its first form: one row per object and no payload."""

    from geoalchemy2.shape import from_shape
    from sqlalchemy import insert, select

    from app.models import SourceStockFeature, SourceStockTile
    from app.services import source_stock_codec

    payload = db.execute(select(SourceStockTile.payload).where(SourceStockTile.id == tile_id)).scalar_one()
    db.execute(
        insert(SourceStockFeature),
        [
            {
                "tile_id": tile_id,
                "collection": collection,
                "feature_id": feature_id,
                "properties_json": properties,
                "geometry": from_shape(geometry, srid=4326),
            }
            for collection, feature_id, properties, geometry, _ in source_stock_codec.decode(payload)
        ],
    )
    db.query(SourceStockTile).filter_by(id=tile_id).update({"payload": None})
    db.commit()


@postgis
def test_tiles_stored_as_rows_read_the_same_and_become_payloads(db) -> None:
    from app.models import SourceStockFeature, SourceStockTile

    grb = StandInGrb(_pool())
    scope = wgs84(box(201_000, 205_500, 207_000, 208_000))
    tiles = [
        SourceStockService.fetch_tile(db, BUILDINGS, cell, settings=settings(), opener=grb)
        for cell in ("e40n41", "e41n41")
    ]
    as_payload = SourceStockService.selection(db, BUILDINGS, scope, settings=settings())
    for tile in tiles:
        _store_as_rows(db, tile.id)
    as_rows = SourceStockService.selection(db, BUILDINGS, scope, settings=settings())

    def comparable(selection):
        return [(name, key, properties, geometry.wkb) for name, key, properties, geometry, _ in selection.objects]

    assert as_payload is not None and as_rows is not None
    assert comparable(as_rows) == comparable(as_payload)

    assert SourceStockService.compact_once(db) is not None
    # Rows stay until the last tile is converted: one tile still needs them.
    assert db.query(SourceStockFeature).count() > 0
    assert SourceStockService.compact_once(db) is not None
    # This session still reads the rows: the removal steps aside at once.
    assert SourceStockService.compact_once(db) is None
    assert db.query(SourceStockFeature).count() > 0
    db.commit()
    assert SourceStockService.compact_once(db) is None
    assert db.query(SourceStockFeature).count() == 0
    assert db.query(SourceStockTile).filter(SourceStockTile.payload.is_(None)).count() == 0
    converted = SourceStockService.selection(db, BUILDINGS, scope, settings=settings())
    assert converted is not None and comparable(converted) == comparable(as_payload)


@postgis
def test_a_tile_with_missing_rows_is_fetched_again_instead_of_converted(db) -> None:
    from app.models import SourceStockFeature, SourceStockTile

    tile = SourceStockService.fetch_tile(db, BUILDINGS, "e40n41", settings=settings(), opener=StandInGrb(_pool()))
    _store_as_rows(db, tile.id)
    db.delete(db.query(SourceStockFeature).first())
    db.commit()
    assert SourceStockService.compact_once(db) is not None
    db.expire_all()
    kept = db.query(SourceStockTile).one()
    assert (kept.status, kept.error_code) == ("failed", "SOURCE_STOCK_TILE_INCOMPLETE")
    assert SourceStockService.selection(
        db, BUILDINGS, wgs84(box(201_000, 206_000, 201_500, 206_500)), settings=settings()
    ) is None


# -- Walloon sources: a stand-in ArcGIS service ------------------------------------


def _walloon_pool() -> list[dict]:
    features = []
    index = 0
    for x in range(200_100, 210_000, 300):
        for y in range(125_100, 130_000, 300):
            index += 1
            features.append(
                {
                    "type": "Feature",
                    "id": index,
                    "geometry": mapping(wgs84(box(x, y, x + 120, y + 90))),
                    "properties": {
                        "OBJECTID": index,
                        "GEOREF_ID": f"G{index}",
                        "LOCALID": f"L{index}",
                        "nationalCadastralRef": f"P{index}",
                        "id_versionId": "2026-01-01",
                    },
                }
            )
    return features


class StandInArcgis:
    """Answers count, OBJECTID list, OBJECTID page and offset page requests."""

    def __init__(self, features: list[dict], max_ids: int | None = None) -> None:
        self.features = features
        self.max_ids = max_ids
        self.requests = 0

    def __call__(self, raw_request, timeout):
        self.requests += 1
        query = {key: values[0] for key, values in parse_qs(urlparse(raw_request.full_url).query).items()}
        if "objectIds" in query:
            wanted = {int(value) for value in query["objectIds"].split(",")}
            hits = [feature for feature in self.features if feature["id"] in wanted]
            return self._answer({"type": "FeatureCollection", "features": hits})
        area = box(*(float(value) for value in query["geometry"].split(",")))
        hits = [feature for feature in self.features if shape(feature["geometry"]).intersects(area)]
        if query.get("returnIdsOnly"):
            if self.max_ids is not None and len(hits) > self.max_ids:
                # More OBJECTIDs than one selection may hold.
                ids = list(range(1, 200_001))
            else:
                ids = [feature["id"] for feature in hits]
            return self._answer({"objectIdFieldName": "OBJECTID", "objectIds": ids})
        if query.get("returnCountOnly"):
            return self._answer({"count": len(hits)})
        start, size = int(query["resultOffset"]), int(query["resultRecordCount"])
        page = hits[start : start + size]
        return self._answer(
            {
                "type": "FeatureCollection",
                "features": page,
                **({"exceededTransferLimit": True} if start + size < len(hits) else {}),
            }
        )

    @staticmethod
    def _answer(payload: dict):
        return _Response(json.dumps(payload).encode())


@postgis
@pytest.mark.parametrize("product_key", ["spw_picc_buildings", "aapd_cadastral_parcels", "spw_flood_hazard_2021"])
def test_walloon_stock_matches_the_live_path(db, product_key: str) -> None:
    config = settings()
    stock_product = SourceStockService.product(OFFICIAL_VECTOR, product_key)
    product = OfficialVectorAcquisitionService._product(product_key)
    service = StandInArcgis(_walloon_pool())
    metric = box(202_010, 126_020, 206_990, 128_510)
    scope = wgs84(metric)

    # These sources never fetch whole cells while someone waits.
    assert SourceStockService.selection(db, stock_product, scope, settings=config, opener=service) is None
    assert service.requests == 0
    for cell in ("e40n25", "e41n25"):
        SourceStockService.fetch_tile(db, stock_product, cell, settings=config, opener=service)
    stock = SourceStockService.selection(db, stock_product, scope, settings=config)
    assert stock is not None and stock.fetched_tile_count == 0

    stored, transfer = OfficialVectorAcquisitionService._fetch_features(
        product, scope, metric, "wallonia", config, None, stock=stock
    )
    live, _ = OfficialVectorAcquisitionService._fetch_features(
        product, scope, metric, "wallonia", config, StandInArcgis(_walloon_pool())
    )
    by_id = {feature["id"]: feature for feature in stored}
    assert len(by_id) == len(stored) == len(live) > 50
    for feature in live:
        assert by_id[feature["id"]]["properties"] == feature["properties"]
        assert shape(by_id[feature["id"]]["geometry"]).equals_exact(shape(feature["geometry"]), 0)
    assert transfer["response_sha256"] and transfer["empty_evidence_kind"] is None
    # The OBJECTID list is kept once, not again in the URL of every page.
    assert all("objectIds=" not in url for url in transfer["request_urls"])


class StandInBwk:
    """A WFS that sorts by UIDN and reports the number of matches."""

    def __init__(self) -> None:
        self.features = []
        for index, x in enumerate(range(200_100, 210_000, 260), start=1):
            for offset, y in enumerate(range(205_100, 210_000, 400)):
                uidn = index * 100 + offset
                self.features.append(
                    {
                        "type": "Feature",
                        "id": f"Bwkhab.{uidn}",
                        "geometry": mapping(wgs84(box(x, y, x + 300, y + 250))),
                        "properties": {
                            "UIDN": uidn,
                            "OIDN": uidn + 5,
                            "EVAL": ("z", "w", "m")[offset % 3],
                            "HAB1": "9120",
                            "PHAB1": 60,
                            "HAB2": "gh",
                            "PHAB2": 40,
                        },
                    }
                )

    def __call__(self, raw_request, timeout):
        query = {key: values[0] for key, values in parse_qs(urlparse(raw_request.full_url).query).items()}
        window = wkt.loads(re.search(r"INTERSECTS\(SHAPE,(POLYGON\(\(.+?\)\))\)", query["cql_filter"])[1])
        area = transform(TO_WGS84.transform, window)
        after = re.search(r"UIDN > (\d+)", query["cql_filter"])
        hits = [
            feature
            for feature in self.features
            if shape(feature["geometry"]).intersects(area)
            and (after is None or feature["properties"]["UIDN"] > int(after[1]))
        ]
        if query.get("resultType") == "hits":
            return _Response(
                '<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" '
                f'numberMatched="{len(hits)}" numberReturned="0"/>'.encode()
            )
        assert query["sortBy"] == "UIDN"
        page = hits[: int(query["count"])]
        return _Response(
            json.dumps(
                {
                    "type": "FeatureCollection",
                    "features": page,
                    "totalFeatures": "unknown",
                    "numberReturned": len(page),
                }
            ).encode()
        )


@postgis
def test_nature_value_stock_matches_the_live_path(db) -> None:
    config = settings()
    stock_product = SourceStockService.product(OFFICIAL_VECTOR, "bwk_natura2000_2025")
    product = OfficialVectorAcquisitionService._product("bwk_natura2000_2025")
    metric = box(202_010, 206_020, 206_990, 208_510)
    scope = wgs84(metric)
    for cell in ("e40n41", "e41n41"):
        SourceStockService.fetch_tile(db, stock_product, cell, settings=config, opener=StandInBwk())
    stock = SourceStockService.selection(db, stock_product, scope, settings=config)
    assert stock is not None
    stored, _ = OfficialVectorAcquisitionService._fetch_features(
        product, scope, metric, "flanders", config, None, stock=stock
    )
    live, _ = OfficialVectorAcquisitionService._fetch_features(
        product, scope, metric, "flanders", config, StandInBwk()
    )
    # Objects on the border of both cells are stored twice and used once.
    assert sum(tile["feature_count"] for tile in stock.tiles) > len({item.feature_id for item in stock.objects})
    by_id = {feature["id"]: feature for feature in stored}
    assert len(by_id) == len(stored) == len(live) > 50
    for feature in live:
        assert by_id[feature["id"]]["properties"] == feature["properties"]
        assert shape(by_id[feature["id"]]["geometry"]).equals_exact(shape(feature["geometry"]), 0)


@postgis
def test_an_empty_walloon_tile_proves_zero(db) -> None:
    config = settings()
    stock_product = SourceStockService.product(OFFICIAL_VECTOR, "spw_flood_hazard_2021")
    product = OfficialVectorAcquisitionService._product("spw_flood_hazard_2021")
    SourceStockService.fetch_tile(db, stock_product, "e40n25", settings=config, opener=StandInArcgis([]))
    metric = box(201_000, 126_000, 203_000, 128_000)
    stock = SourceStockService.selection(db, stock_product, wgs84(metric), settings=config)
    assert stock is not None
    features, transfer = OfficialVectorAcquisitionService._fetch_features(
        product, wgs84(metric), metric, "wallonia", config, None, stock=stock
    )
    assert features == [] and transfer["candidate_feature_count"] == 0
    assert transfer["empty_evidence_kind"] == "source_stock_tiles"
    assert transfer["response_sha256"]


def test_a_dense_cell_is_fetched_in_quadrants_without_losing_or_doubling_objects() -> None:
    product = OfficialVectorAcquisitionService._product("aapd_cadastral_parcels")
    bounds = SourceStockService.cell_box_metric(40, 25, 5000).bounds
    whole, _ = SourceStockService._fetch_official_objects(product, bounds, settings(), StandInArcgis(_walloon_pool()))
    split_service = StandInArcgis(_walloon_pool(), max_ids=len(whole) - 1)
    split, receipt = SourceStockService._fetch_official_objects(product, bounds, settings(), split_service)
    assert sorted(item[1] for item in split) == sorted(item[1] for item in whole)
    assert len(receipt["request_urls"]) == 4 and receipt["page_count"] == len(receipt["response_sha256"])

    never = StandInArcgis(_walloon_pool(), max_ids=0)
    with pytest.raises(AppError) as error:
        SourceStockService._fetch_official_objects(product, bounds, settings(), never)
    assert error.value.code == "OFFICIAL_VECTOR_SELECTION_TOO_LARGE"


def test_a_fixed_edition_stays_fresh_longer_than_a_living_source() -> None:
    config = settings()
    now = datetime(2026, 12, 24, tzinfo=UTC)
    tile = SimpleNamespace(status="ready", fetched_at=now - timedelta(days=20))
    flood = SourceStockService.product(OFFICIAL_VECTOR, "spw_flood_hazard_2021")
    parcels = SourceStockService.product(OFFICIAL_VECTOR, "aapd_cadastral_parcels")
    assert SourceStockService.is_fresh(flood, tile, config, now)
    assert not SourceStockService.is_fresh(parcels, tile, config, now)


def test_a_source_that_is_switched_off_is_not_kept_in_stock() -> None:
    picc = SourceStockService.product(OFFICIAL_VECTOR, "spw_picc_buildings")
    assert picc.enabled(settings())
    assert not picc.enabled(settings(SPW_PICC_ENABLED=False))
    assert not picc.enabled(settings(SOURCE_STOCK_ENABLED=False))
    assert not BUILDINGS.enabled(settings(GRB_ENABLED=False))


@postgis
def test_status_route_answers_with_the_contract(db, monkeypatch) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.routes import source_stock
    from app.db.session import get_db

    monkeypatch.setattr(SourceStockService, "zone_cells", staticmethod(lambda _db, _zone, _settings: ["e40n41"]))
    monkeypatch.setattr(SourceStockService, "free_disk_gb", staticmethod(lambda _settings: 500.0))
    SourceStockService.fetch_tile(db, BUILDINGS, "e40n41", settings=settings(), opener=StandInGrb(_pool()))
    application = FastAPI()
    application.include_router(source_stock.router, prefix="/api/v1")
    application.dependency_overrides[get_db] = lambda: db
    response = TestClient(application).get("/api/v1/system/source-stock")
    assert response.status_code == 200
    data = response.json()["data"]
    assert [item["product_key"] for item in data["products"]] == [item.product_key for item in STOCK_PRODUCTS]
    assert data["products"][0]["ready"] == 1 and data["last_tile"] == "grb/buildings/e40n41"


def test_backup_leaves_the_stock_rows_out_of_the_dump() -> None:
    from pathlib import Path

    script = (Path(__file__).resolve().parents[2] / "scripts" / "backup_release_state.sh").read_text(encoding="utf-8")
    assert "--exclude-table-data=source_stock_features" in script
    assert "--exclude-table-data=source_stock_tiles" in script
