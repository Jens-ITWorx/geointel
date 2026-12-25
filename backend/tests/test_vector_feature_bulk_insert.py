from __future__ import annotations

import os
from uuid import uuid4

import pytest

from app.services.vector_feature_service import VectorFeatureService

POSTGIS_URL = os.environ.get("GEOINTEL_TEST_POSTGIS_URL")


def _payload(count: int) -> dict:
    features = []
    for index in range(count):
        x = 4.0 + (index % 200) * 0.001
        y = 51.0 + (index // 200) * 0.001
        features.append(
            {
                "type": "Feature",
                "id": f"GBG:{index}",
                "properties": {"index": index, "name": f"gebouw {index}"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[x, y], [x + 0.0005, y], [x + 0.0005, y + 0.0005], [x, y + 0.0005], [x, y]]],
                },
            }
        )
    # An invalid bow-tie is repaired, an empty geometry is skipped.
    features.append(
        {
            "type": "Feature",
            "id": "GBG:bowtie",
            "properties": {},
            "geometry": {"type": "Polygon", "coordinates": [[[5, 51], [5.01, 51.01], [5.01, 51], [5, 51.01], [5, 51]]]},
        }
    )
    features.append({"type": "Feature", "id": "GBG:none", "properties": {}, "geometry": None})
    return {"type": "FeatureCollection", "features": features}


def test_session_doubles_still_receive_each_row() -> None:
    class Recorder:
        def __init__(self) -> None:
            self.rows = []

        def add(self, row) -> None:
            self.rows.append(row)

    db = Recorder()
    persisted = VectorFeatureService.persist_geojson_features(db, uuid4(), _payload(7), commit=False)
    assert len(persisted) == 8
    assert db.rows == persisted


def test_wgs84_transformer_is_reused_and_skipped_for_wgs84() -> None:
    from app.services.vector_feature_service import _to_wgs84_transformer

    assert _to_wgs84_transformer("EPSG:4326") is None
    assert _to_wgs84_transformer("EPSG:31370") is _to_wgs84_transformer("EPSG:31370")


@pytest.mark.skipif(not POSTGIS_URL, reason="set GEOINTEL_TEST_POSTGIS_URL to an empty PostGIS database")
def test_bulk_insert_stores_every_feature_with_geometry_and_properties() -> None:
    from sqlalchemy import create_engine, func, select
    from sqlalchemy.orm import Session

    import app.models  # noqa: F401  registers every table on Base.metadata
    from app.db.base import Base
    from app.models import Dataset, Project, VectorFeature

    engine = create_engine(POSTGIS_URL)
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            project = Project(id=uuid4(), name="bulk-insert")
            db.add(project)
            db.flush()
            dataset = Dataset(id=uuid4(), project_id=project.id, name="grb.geojson", dataset_type="vector", source="test")
            db.add(dataset)
            db.flush()

            count = VectorFeatureService.BULK_INSERT_ROWS * 2 + 1_999
            persisted = VectorFeatureService.persist_geojson_features(
                db, dataset.id, _payload(count), feature_class="buildings", commit=True
            )
            assert len(persisted) == count + 1

            stored = db.scalar(select(func.count()).select_from(VectorFeature).where(VectorFeature.dataset_id == dataset.id))
            assert stored == count + 1
            assert db.scalar(select(func.count(func.distinct(VectorFeature.id)))) == count + 1
            row = db.execute(
                select(
                    VectorFeature.feature_class,
                    VectorFeature.properties_json,
                    func.ST_SRID(VectorFeature.geometry),
                    func.ST_IsValid(VectorFeature.geometry),
                    func.ST_Area(VectorFeature.geometry),
                    VectorFeature.created_at,
                ).where(VectorFeature.source_feature_id == "GBG:1234")
            ).one()
            assert row[0] == "buildings"
            assert row[1] == {"index": 1234, "name": "gebouw 1234"}
            assert row[2] == 4326 and row[3] is True
            assert row[4] == pytest.approx(0.0005 * 0.0005)
            assert row[5] is not None
            repaired = db.scalar(
                select(func.ST_IsValid(VectorFeature.geometry)).where(VectorFeature.source_feature_id == "GBG:bowtie")
            )
            assert repaired is True

            # A failed transaction leaves no rows behind.
            other = Dataset(id=uuid4(), project_id=project.id, name="b.geojson", dataset_type="vector", source="test")
            db.add(other)
            db.flush()
            VectorFeatureService.persist_geojson_features(db, other.id, _payload(10), commit=False)
            db.rollback()
            assert db.scalar(select(func.count()).select_from(VectorFeature).where(VectorFeature.dataset_id == other.id)) == 0
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def _mixed_features() -> list[dict]:
    def feature(geometry, fid=None, **properties):
        item = {"type": "Feature", "properties": properties, "geometry": geometry}
        if fid is not None:
            item["id"] = fid
        return item

    return [
        feature({"type": "Point", "coordinates": [4.4, 51.2]}, "p"),
        feature({"type": "LineString", "coordinates": [[4.4, 51.2], [4.5, 51.3]]}, None, id="from-properties"),
        feature({"type": "MultiPolygon", "coordinates": [[[[4, 51], [4.1, 51], [4.1, 51.1], [4, 51]]]]}, 7),
        feature({"type": "Polygon", "coordinates": [[[5, 51], [5.01, 51.01], [5.01, 51], [5, 51.01], [5, 51]]]}, "bowtie"),
        feature({"type": "Point", "coordinates": [4.4, 51.2, 12.5]}, "with-z"),
        feature({"type": "GeometryCollection", "geometries": []}, "empty"),
        feature(None, "no-geometry"),
        feature({"type": "Point", "coordinates": [4.4, 51.2]}, None, source_feature_id="sfid"),
    ]


def _reference_rows(features, source_crs="EPSG:4326"):
    rows = []
    for index, item in enumerate(features):
        row = VectorFeatureService._feature_row(uuid4(), item, index, "c", source_crs=source_crs)
        if row is not None:
            rows.append(row)
    return rows


def _comparable(row):
    return (row.feature_class, row.source_feature_id, row.properties_json, bytes(row.geometry.data), row.geometry.srid)


@pytest.mark.parametrize("source_crs", ["EPSG:4326", "OGC:CRS84"])
def test_batched_rows_match_the_per_feature_rows(source_crs) -> None:
    features = _mixed_features()
    rows = VectorFeatureService._feature_rows(uuid4(), features, 0, "c", source_crs=source_crs)
    assert [_comparable(row) for row in rows] == [_comparable(row) for row in _reference_rows(features, source_crs)]


def test_batched_rows_transform_lambert_like_the_per_feature_rows() -> None:
    features = [
        {"type": "Feature", "id": "a", "properties": {}, "geometry": {"type": "Point", "coordinates": [152000, 212000]}},
        {"type": "Feature", "id": "b", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [[[152000, 212000], [152100, 212000], [152100, 212100], [152000, 212000]]]}},
    ]
    rows = VectorFeatureService._feature_rows(uuid4(), features, 0, "c", source_crs="EPSG:31370")
    assert [_comparable(row) for row in rows] == [_comparable(row) for row in _reference_rows(features, "EPSG:31370")]


def test_batched_rows_raise_the_first_error_in_feature_order() -> None:
    from app.core.errors import AppError

    features = [
        {"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [4.4, 51.2]}},
        {"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [400, 51.2]}},
        {"type": "Feature", "properties": {}, "geometry": {"type": "Nope", "coordinates": []}},
    ]
    with pytest.raises(AppError) as error:
        VectorFeatureService._feature_rows(uuid4(), features, 10, None, source_crs="EPSG:4326")
    assert error.value.code == "VECTOR_GEOMETRY_OUTSIDE_EPSG4326"
    assert "index 11" in error.value.message
    with pytest.raises(AppError) as error:
        VectorFeatureService._feature_rows(uuid4(), features[2:], 0, None, source_crs="EPSG:4326")
    assert error.value.code == "INVALID_GEOJSON"
