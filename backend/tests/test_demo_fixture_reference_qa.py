"""The public demo compares two packaged fixtures; that QA must keep working.

On 2026-11-19 the release gate found guest login and ``/demo/workflow``
failing on production with ``DATASET_PROVENANCE_INCOMPLETE``: the demo reference
fixture was gated as ``reference_validation``, which requires an authoritative
source, so a fixture could never pass. The guest-login tests mocked the seed and
missed it. The demo now gates its fixture reference as fixture QA evidence, but
only inside the public demo project and only for explicit fixtures.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from shapely.geometry import box

from app.core.errors import AppError
from app.core.public_demo import PUBLIC_DEMO_PROJECT_ID
from app.services import qa_service as qa_module
from app.services.dataset_consumption_gate_service import DatasetConsumptionGate
from app.services.qa_service import QaService


def _dataset(project_id: UUID, *, fixture: bool, role: str) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        project_id=project_id,
        dataset_role=role,
        source="fixture" if fixture else "upload",
        source_name="fixture" if fixture else "manual",
        metadata_json={},
        source_metadata={"fixture": True} if fixture else {},
        provenance_metadata={},
        crs="EPSG:31370",
    )


@pytest.fixture
def gate_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[UUID, str]]:
    calls: list[tuple[UUID, str]] = []

    def fake_assert(dataset, *, purpose, **_kwargs):
        calls.append((dataset.id, purpose))

    monkeypatch.setattr(DatasetConsumptionGate, "assert_eligible", staticmethod(fake_assert))
    return calls


def _run(monkeypatch: pytest.MonkeyPatch, project_id: UUID, *, reference_fixture: bool, demo: bool):
    candidate = _dataset(project_id, fixture=True, role="source")
    reference = _dataset(project_id, fixture=reference_fixture, role="reference")
    by_id = {candidate.id: candidate, reference.id: reference}
    geometry = [({"type": "Feature"}, box(0, 0, 1, 1))]
    monkeypatch.setattr(
        QaService,
        "_load_dataset_payload",
        staticmethod(lambda _db, dataset_id, **_kw: (by_id[dataset_id], {"features": [{}]}, geometry)),
    )
    result = QaService.compare_candidate_with_reference(
        db=None,
        project_id=project_id,
        candidate_dataset_id=candidate.id,
        reference_dataset_id=reference.id,
        demo_fixture_reference=demo,
    )
    return candidate, reference, result


def test_demo_fixture_reference_is_gated_as_fixture_qa(monkeypatch, gate_calls) -> None:
    candidate, reference, result = _run(monkeypatch, PUBLIC_DEMO_PROJECT_ID, reference_fixture=True, demo=True)

    assert gate_calls == [(candidate.id, "quality_assessment"), (reference.id, "quality_assessment")]
    assert result.f1_score == pytest.approx(1.0)


def test_operator_qa_still_requires_reference_validation(monkeypatch, gate_calls) -> None:
    _candidate, reference, _result = _run(monkeypatch, PUBLIC_DEMO_PROJECT_ID, reference_fixture=True, demo=False)

    assert (reference.id, "reference_validation") in gate_calls


@pytest.mark.parametrize(
    ("project_id", "reference_fixture"),
    [(uuid4(), True), (PUBLIC_DEMO_PROJECT_ID, False)],
    ids=["outside-demo-project", "non-fixture-reference"],
)
def test_demo_flag_is_refused_outside_its_narrow_scope(monkeypatch, gate_calls, project_id, reference_fixture) -> None:
    with pytest.raises(AppError) as excinfo:
        _run(monkeypatch, project_id, reference_fixture=reference_fixture, demo=True)

    assert excinfo.value.code == "DEMO_FIXTURE_QA_NOT_ALLOWED"
    assert all(purpose != "reference_validation" for _id, purpose in gate_calls)


def test_only_the_demo_seed_uses_the_fixture_reference_path() -> None:
    backend = Path(qa_module.__file__).resolve().parents[2]
    users = [
        path.relative_to(backend).as_posix()
        for path in (backend / "app").rglob("*.py")
        if "demo_fixture_reference=True" in path.read_text(encoding="utf-8")
    ]
    assert users == ["app/services/demo_workflow_service.py"]
