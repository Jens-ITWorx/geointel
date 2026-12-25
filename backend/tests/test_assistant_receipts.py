import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.errors import AppError
from app.models import Job
from app.schemas.assistant import AssistantQueryResponse
from app.services import assistant_receipts as ar
from app.services.job_service import JobService


def test_recovery_has_project_isolation_no_duplicate_and_commits_before_ack(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///" + str(tmp_path / "replies.db"))
    Job.__table__.create(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(ar, "SessionLocal", sessions)
    project = uuid.uuid4()
    handle = "c" * 48
    target = ar.identity(project, handle)
    job = "e" * 32
    calls = []

    def exchange(payload, timeout, *, key, ack=None):
        assert key == "geo-" + target.hex
        calls.append((payload, ack))
        if payload:
            raise TimeoutError()
        if ack:
            with sessions() as check:
                row = check.get(Job, target)
                assert row.status == "success" and row.parameters_json["ack"] == job
            if len(calls) == 3:
                raise TimeoutError()
            return 200, {"received": True, "id": job}
        return 200, {"id": job, "status": "done", "result": {
            "choices": [{"message": {"content": "Een geldig antwoord."}}]
        }}

    monkeypatch.setattr(ar.itworx_gateway, "exchange", exchange)
    snapshot = AssistantQueryResponse(
        answer="", model="local.text@1", scope_label="Mol",
        context_metrics=[], temporal_series=[], source_dataset_ids=[],
        warnings=[], generated_at=datetime.now(timezone.utc),
    )
    with sessions() as db:
        with pytest.raises(AppError, match="voorbereid"):
            ar.obtain(db, project, handle, snapshot=snapshot, payload={"private":"question"})
        assert "question" not in str(db.get(Job, target).parameters_json)
    ar.sweep()
    ar.sweep()
    ar.sweep()
    assert len(calls) == 4 and len([payload for payload, _ in calls if payload]) == 1
    with sessions() as db:
        assert JobService.list_jobs(db, project_id=project) == ([], 0)
        with pytest.raises(AppError):
            JobService.get_job(db, target)
        with pytest.raises(AppError):
            ar.obtain(db, uuid.uuid4(), handle)
        assert ar.obtain(db, project, handle).answer == "Een geldig antwoord."


def test_public_answer_cannot_supply_new_numbers():
    with pytest.raises(ValueError):
        ar.render({"snapshot": {
            "answer":"", "model":"public.text@1", "scope_label":"Mol",
            "context_metrics":[], "temporal_series":[], "source_dataset_ids":[],
            "warnings":[], "generated_at":datetime.now(timezone.utc),
        }, "estimates":False}, {"choices":[{"message":{"content":'{"answer":"999"}'}}]})
