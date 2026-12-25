from urllib.error import HTTPError, URLError

import pytest

from app.core.config import Settings
from app.core.errors import AppError
from app.schemas.thematic_raster import ThematicRasterAcquireRequest
from app.services.thematic_raster_acquisition_service import (
    ThematicRasterAcquisitionService as Service,
)


@pytest.mark.parametrize("key", ["population_density_2019", "forest_land_use_2025", "space_occupation_2025"])
@pytest.mark.parametrize("timeout", [5, 300])
def test_unresponsive_mercator_does_not_block_small_rectangles(key, timeout):
    settings = Settings(_env_file=None, thematic_raster_timeout_seconds=timeout)
    payload = ThematicRasterAcquireRequest(
        product_key=key,
        bbox={"min_x": 5.109, "min_y": 51.183, "max_x": 5.112, "max_y": 51.185},
    )
    prepared = Service._prepared_request(payload, settings)
    attempts = []

    def unresponsive(request, *, timeout):
        attempts.append(timeout)
        if key == "population_density_2019":
            raise TimeoutError("The read operation timed out")
        if key == "space_occupation_2025":
            raise URLError(TimeoutError())
        raise HTTPError(request.full_url, 504, "Gateway timeout", {}, None)

    with pytest.raises(AppError) as error:
        Service._fetch_coverage(prepared, settings, unresponsive)

    assert attempts == [min(15, timeout)]
    assert error.value.code == "THEMATIC_RASTER_PROVIDER_UNAVAILABLE"
    assert error.value.details == {"reason": "timeout", "attempts": 1}
    assert error.value.status_code == 502


def test_verified_regional_file_uses_native_cells_and_rejects_tampering(tmp_path, monkeypatch):
    import hashlib

    import numpy as np
    import rasterio
    from rasterio.io import MemoryFile
    from rasterio.transform import from_origin

    from app.services import thematic_raster_acquisition_service as mod

    settings = Settings(_env_file=None, storage_root=str(tmp_path))
    product = Service._product("forest_land_use_2025")
    key = product.coverage_id.split(":")[-1]
    path = tmp_path / mod.REFERENCE_DIR / f"{key}.tif"
    path.parent.mkdir(parents=True)
    prepared = {"product": product, "bbox_epsg31370": [103, 172, 119, 189]}
    assert Service._reference_window(prepared, settings) is None
    with rasterio.open(path, "w", driver="GTiff", width=4, height=4, count=1, dtype="int32",
                       crs="EPSG:31370", transform=from_origin(100, 200, 10, 10), nodata=-9999) as dst:
        dst.write(np.arange(16, dtype="int32").reshape(4, 4), 1)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setitem(mod.REFERENCE_SHA256, key, digest)
    content, metadata = Service._fetch_coverage(prepared, settings)
    assert metadata["reference_sha256"] == digest
    with MemoryFile(content) as mem, mem.open() as src:
        assert src.read(1).tolist() == [[4, 5], [8, 9]]
        assert src.nodata == -9999
        assert src.transform == from_origin(100, 190, 10, 10)
    path.write_bytes(b"corrupted")
    with pytest.raises(AppError) as error:
        Service._fetch_coverage(prepared, settings)
    assert error.value.code == "THEMATIC_REFERENCE_INVALID"


def test_cadastral_outage_is_reported_before_proxy_timeout():
    from app.services.official_vector_acquisition_service import OfficialVectorAcquisitionService

    def timeout(request, *, timeout):
        assert timeout == 20
        raise TimeoutError()

    with pytest.raises(AppError) as error:
        OfficialVectorAcquisitionService._read_page(
            "https://eservices.minfin.fgov.be/geoservices/arcgis/rest/services/INSPIRE/CP/MapServer/1/query",
            Settings(_env_file=None), timeout,
        )
    assert error.value.code == "OFFICIAL_VECTOR_PROVIDER_UNAVAILABLE"
    assert "AAPD" in error.value.message
