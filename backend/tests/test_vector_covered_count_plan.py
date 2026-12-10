"""The edge-disclosure count must not steer PostgreSQL onto the geometry index.

On 2026-11-19 an area-scoped Geo-assistant question took several minutes. As a
second index-assisted WHERE predicate, ``ST_CoveredBy`` made the planner
estimate one row and scan the geometry index over every dataset inside the
selection's bounding box (1.29 million rows for Mol) instead of using the
dataset filter: 60 s for the Mol GRB buildings instead of 3.6 s. The covered
count is therefore an aggregate FILTER over the same rows the object count
uses. The results were verified identical on the production data.
"""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy.dialects import postgresql

from app.models import Dataset
from app.services.vector_feature_service import VectorFeatureService


class _RecordingQuery:
    def __init__(self, session, entities):
        self.session = session
        self.entities = entities
        self.filters: list = []

    def filter(self, *criteria):
        self.filters.extend(criteria)
        return self

    def scalar(self):
        self.session.queries.append(self)
        return self.session.values.pop(0)


class _RecordingSession:
    def __init__(self, values):
        self.values = list(values)
        self.queries: list[_RecordingQuery] = []

    def query(self, *entities):
        return _RecordingQuery(self, entities)


def _sql(clause) -> str:
    return str(clause.compile(dialect=postgresql.dialect()))


def test_covered_count_is_an_aggregate_filter_not_a_where_predicate() -> None:
    dataset = Dataset(
        id=uuid4(),
        project_id=uuid4(),
        name="grb-buildings.geojson",
        dataset_type="vector",
        dataset_role="reference",
        source_name="grb",
        source_metadata={"theme": "buildings"},
    )
    session = _RecordingSession([88, 125_000.0])

    summary = VectorFeatureService.summarize_features_by_bbox(
        session,
        dataset=dataset,
        bbox={"min_x": 5.0, "min_y": 51.1, "max_x": 5.2, "max_y": 51.3, "crs": "EPSG:4326"},
        total_feature_count=100,
    )

    covered_query = session.queries[0]
    select_sql = " ".join(_sql(entity) for entity in covered_query.entities)
    where_sql = " ".join(_sql(criterion) for criterion in covered_query.filters)
    assert "FILTER (WHERE ST_CoveredBy" in select_sql
    assert "ST_CoveredBy" not in where_sql
    assert summary["fully_covered_feature_count"] == 88
