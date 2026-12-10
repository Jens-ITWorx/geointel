from contextlib import contextmanager
from types import SimpleNamespace

import numpy as np
import pytest
from rasterio.crs import CRS
from rasterio.transform import from_origin
from shapely.geometry import box

from app.core.errors import AppError
from app.services.clcplus_history_service import _read_edition, compare_clcplus, summarize_cells


def test_comparison_uses_only_valid_matching_cells_on_the_selected_grid():
    before = np.array([[1, 3, 10], [4, 253, 255]], dtype=np.uint8)
    after = np.array([[1, 1, 255], [3, 3, 10]], dtype=np.uint8)
    inside = np.array([[True, True, True], [False, True, True]])

    result = summarize_cells(before, after, inside)

    assert result["selection_cells"] == 5
    assert result["comparable_cells"] == 2
    assert result["changed_cells"] == 1
    assert [(row["code"], row["area_2018_ha"], row["area_2021_ha"]) for row in result["classes"]] == [
        (1, 0.01, 0.02), (3, 0.01, 0.0),
    ]


def test_unknown_source_code_fails_closed_even_when_other_cells_can_be_compared():
    with pytest.raises(AppError) as error:
        summarize_cells(np.array([[1, 99]]), np.array([[3, 3]]), np.ones((1, 2), dtype=bool))
    assert error.value.code == "CLCPLUS_UNKNOWN_CLASS"


def test_nodata_in_both_editions_cannot_be_reported_as_zero_change():
    with pytest.raises(AppError) as error:
        summarize_cells(np.array([[255]]), np.array([[255]]), np.ones((1, 1), dtype=bool))
    assert error.value.code == "CLCPLUS_NO_COMMON_CELLS"


def test_large_rectangles_are_refused_before_any_source_download(monkeypatch):
    def must_not_open(*_args, **_kwargs):
        raise AssertionError("A large selection must not request source bytes")

    monkeypatch.setattr("app.services.clcplus_history_service.rasterio.open", must_not_open)
    with pytest.raises(AppError) as error:
        compare_clcplus(box(4, 50.7, 4.5, 51.0))
    assert error.value.code == "CLCPLUS_SELECTION_TOO_LARGE"


def test_source_windows_join_at_the_western_belgian_tile_seam(monkeypatch):
    seen = []

    @contextmanager
    def open_tile(url):
        tile_left = 2_900_000 if "_2900000_" in url else 3_900_000
        code = 1 if tile_left == 2_900_000 else 3

        def read(band, *, window):
            seen.append((band, window.col_off, window.width))
            return np.full((window.height, window.width), code, dtype=np.uint8)

        yield SimpleNamespace(
            driver="GTiff", crs=CRS.from_epsg(3035), count=1, dtypes=("uint8",), nodata=255,
            transform=from_origin(tile_left, 3_500_000, 10, 10), width=100_000, height=100_000,
            read=read,
        )

    monkeypatch.setattr("app.services.clcplus_history_service.rasterio.open", open_tile)
    cells, evidence = _read_edition(2018, (3_899_980, 3_100_000, 3_900_020, 3_100_020))
    assert cells.tolist() == [[1, 1, 3, 3], [1, 1, 3, 3]]
    assert seen == [(1, 99_998, 2), (1, 0, 2)]
    assert len(evidence["urls"]) == 2
