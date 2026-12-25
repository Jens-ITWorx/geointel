from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.sql import select

from app.core.errors import AppError
from app.models import Dataset
from app.services.temporal_analysis_service import TemporalAnalysisService
from app.services.vector_feature_service import VectorFeatureService


class Aggregate:
    def __init__(self, value):
        self.value = value

    def query(self, expression):
        sql = str(select(expression).compile(dialect=postgresql.dialect()))
        assert "coalesce" not in sql.lower()
        assert "CASE WHEN" in sql and " ~ " in sql
        return self

    def filter(self, *args):
        return self

    def scalar(self):
        return self.value


def summarize(value, method="mean", optional=False):
    numeric = {"metric_key": "water_level", "method": method, "property": "reading", "unit": "m"}
    metadata = {"selection_aggregation": numeric}
    if optional:
        metadata = {"selection_aggregation": {"method": "feature_count"}, "selection_metrics": [numeric]}
    return VectorFeatureService.summarize_features_by_bbox(
        Aggregate(value),
        dataset=Dataset(id=uuid4(), source_metadata=metadata, dataset_type="vector", name="readings"),
        bbox={"min_x": 3, "min_y": 51, "max_x": 3.1, "max_y": 51.1, "crs": "EPSG:4326"},
        total_feature_count=2, full_dataset_area=True,
    )


@pytest.mark.parametrize("method", ["sum", "mean", "max", "min", "area_weighted_sum"])
def test_missing_numeric_reading_is_distinct_from_zero(method):
    assert summarize(0, method)["metric_value"] == 0
    with pytest.raises(AppError) as error:
        summarize(None, method)
    assert error.value.status_code == 422


def test_optional_missing_measurement_preserves_other_metrics():
    assert [item["metric_value"] for item in summarize(None, optional=True)["metrics"]] == [2]
    assert [item["metric_value"] for item in summarize(0, optional=True)["metrics"]] == [2, 0]


def test_temporal_change_requires_both_observations():
    compare = TemporalAnalysisService._compare_summary_metrics
    zero = {"metrics": [{"metric_value": 0}]}
    later = {"metrics": [{"metric_value": 2}]}
    assert compare({"metrics": [{"metric_value": None}]}, later) == []
    assert compare(zero, later)[0].absolute_change == 2
