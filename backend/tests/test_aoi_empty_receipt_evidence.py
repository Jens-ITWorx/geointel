from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest
from app.core.errors import AppError
from app.services.aoi_operation_executor import AoiOperationExecutor
from geoalchemy2.shape import from_shape
from shapely.geometry import box


def _receipt(evidence: str, candidates: int) -> dict:
    return {
        "verified_empty": True,
        "feature_count": 0,
        "candidate_feature_count": candidates,
        "evidence_kind": evidence,
        "response_sha256": ["b" * 64],
    }


def _call(result: dict) -> dict:
    geometry = from_shape(box(2.91, 51.24, 2.92, 51.25), srid=4326)
    operation = SimpleNamespace(id=uuid4(), project_id=uuid4(), area_id=None, geometry=geometry)
    partition = SimpleNamespace(partition_key="p0", product_key="dov_soil_types", geometry=geometry)
    return AoiOperationExecutor._acquisition_result(None, operation, partition, result)


def test_candidates_outside_the_selection_are_an_empty_receipt():
    receipt = _call(_receipt("candidates_outside_selection", 3))
    assert receipt["verified_empty"] is True
    assert receipt["evidence_kind"] == "candidates_outside_selection"
    assert receipt["partition_key"] == "p0"


@pytest.mark.parametrize(("evidence", "candidates"), [
    ("wfs_matched_count", 3),
    ("unknown_evidence", 0),
    ("candidates_outside_selection", -1),
])
def test_other_evidence_still_needs_zero_candidates(evidence, candidates):
    with pytest.raises(AppError) as exc:
        _call(_receipt(evidence, candidates))
    assert exc.value.code == "AOI_ACQUISITION_OUTPUT_UNAVAILABLE"
