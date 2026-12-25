import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

rasterio = pytest.importorskip("rasterio")

ROOT = Path(__file__).resolve().parents[2]


def _script():
    spec = importlib.util.spec_from_file_location(
        "provision_spw_terrain_source", ROOT / "scripts" / "provision_spw_terrain_source.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _stripped_source(path: Path) -> np.ndarray:
    from rasterio.transform import from_origin

    rng = np.random.default_rng(7)
    values = rng.uniform(80.0, 690.0, size=(900, 1300)).astype("float32")
    values[:40, :60] = -9999.0
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=1300,
        height=900,
        count=1,
        dtype="float32",
        crs="EPSG:3812",
        transform=from_origin(600000.0, 600000.0, 1.0, 1.0),
        nodata=-9999.0,
        compress="lzw",
        blockysize=5,
    ) as target:
        target.write(values, 1)
    return values


def test_stripped_source_is_rewritten_as_tiles_with_identical_cells(tmp_path):
    script = _script()
    target = tmp_path / script.TARGET_FILENAME
    values = _stripped_source(target)
    assert not script.is_tiled(target)

    assert script.retile_geotiff(target) is True

    with rasterio.open(target) as tiled:
        assert tiled.block_shapes[0] == (script.TILE_SIDE, script.TILE_SIDE)
        assert tiled.crs.to_epsg() == 3812
        assert tiled.nodata == -9999.0
        assert np.array_equal(tiled.read(1), values)
    assert script.retile_geotiff(target) is False
    assert not list(tmp_path.glob("*.part"))


def test_provisioning_records_extracted_and_served_checksums(tmp_path):
    script = _script()
    target = tmp_path / script.TARGET_FILENAME
    _stripped_source(target)
    extracted = script.sha256_file(target)
    (tmp_path / "provisioning-report.json").write_text(
        json.dumps({"source_sha256": extracted, "archive_sha256": "a" * 64}), encoding="utf-8"
    )

    report = script.provision(tmp_path, force=False, keep_archive=False)
    assert report["archive_sha256"] == "a" * 64

    assert report["extracted_sha256"] == extracted
    assert report["source_sha256"] == script.sha256_file(target) != extracted
    assert (tmp_path / "spw_mnt_1m_2021_2022_3812.sha256").read_text(encoding="ascii").split()[0] == report["source_sha256"]

    # A later validation of the tiled file keeps the original provenance.
    again = script.provision(tmp_path, force=False, keep_archive=False)
    assert again["extracted_sha256"] == extracted
    assert again["source_sha256"] == report["source_sha256"]
    assert again["archive_sha256"] == "a" * 64
    assert json.loads((tmp_path / "provisioning-report.json").read_text(encoding="utf-8"))["layout"].startswith("tiled")
