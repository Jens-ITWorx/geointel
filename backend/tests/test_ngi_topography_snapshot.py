from contextlib import closing
from hashlib import file_digest
from sqlite3 import connect
from uuid import uuid4

import pytest
from pyproj import Transformer
from shapely import to_wkb
from shapely.geometry import box
from shapely.ops import transform

from app.core.config import Settings
from app.core.errors import AppError
from app.services import ngi_topography_snapshot as source
from app.services.official_vector_acquisition_service import OfficialVectorAcquisitionService


def test_qualified_topography_returns_only_intersecting_constructions(tmp_path, monkeypatch):
    settings = Settings(_env_file=None, storage_root=str(tmp_path))
    path = source.source_path(settings)
    path.parent.mkdir(parents=True)
    scope = box(4.35, 50.84, 4.36, 50.85)
    source_id = str(uuid4())
    with closing(connect(path)) as db:
        db.executescript(
            """CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT, srs_id INTEGER);
            INSERT INTO gpkg_geometry_columns VALUES ('CO_constructions', 'shape', 3812);
            CREATE TABLE gpkg_extensions (table_name TEXT, column_name TEXT, extension_name TEXT);
            INSERT INTO gpkg_extensions VALUES ('CO_constructions', 'shape', 'gpkg_rtree_index');
            CREATE TABLE CO_constructions (
                fid INTEGER PRIMARY KEY, tgid TEXT, modifdate TEXT, buildform INTEGER,
                builduse INTEGER, shape BLOB
            );
            CREATE VIRTUAL TABLE rtree_CO_constructions_shape USING rtree(id, minx, maxx, miny, maxy);"""
        )
        footprints = [
            (source_id, box(4.351, 50.841, 4.352, 50.842)),
            (str(uuid4()), box(5.1, 51.1, 5.2, 51.2)),
        ]
        for fid, (tgid, footprint) in enumerate(footprints, 1):
            native = transform(source._TO_NATIVE.transform, footprint)
            west, south, east, north = native.bounds
            blob = b"GP\x00\x01" + (3812).to_bytes(4, "little") + to_wkb(native)
            db.execute("INSERT INTO CO_constructions VALUES (?, ?, '2025-03-01', 2, 7, ?)", (fid, tgid, blob))
            db.execute("INSERT INTO rtree_CO_constructions_shape VALUES (?, ?, ?, ?, ?)", (fid, west, east, south, north))
        db.commit()
    monkeypatch.setattr(source, "_SIZE", path.stat().st_size)
    with path.open("rb") as stream:
        monkeypatch.setattr(source, "SOURCE_SHA256", file_digest(stream, "sha256").hexdigest())
    product = OfficialVectorAcquisitionService._product(source.PRODUCT_KEY)
    metric_scope = transform(Transformer.from_crs(4326, 31370, always_xy=True).transform, scope)
    features, receipt = OfficialVectorAcquisitionService._fetch_features(
        product, scope, metric_scope, "belgium", settings, None,
    )

    assert [feature["id"] for feature in features] == [f"{source.LAYER}:{source_id}"]
    assert features[0]["properties"]["source_modification_date"] == "2025-03-01"
    assert features[0]["properties"]["clipped_area_ha"] > 0
    assert receipt["candidate_feature_count"] == 1
    assert receipt["response_sha256"] == [source.SOURCE_SHA256]
    with path.open("ab") as stream:
        stream.write(b"altered")
    monkeypatch.setattr(source, "_SIZE", path.stat().st_size)
    with pytest.raises(AppError) as error:
        source.read_constructions(settings, scope, 5)
    assert error.value.code == "NGI_TOPOGRAPHY_CHECKSUM_MISMATCH"
