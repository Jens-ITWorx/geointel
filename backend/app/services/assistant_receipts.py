"""Project-bound assistant replies. Input text is never persisted for retry."""
from __future__ import annotations

import asyncio
import hashlib
import http.client
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.core.errors import AppError
from app.db.session import SessionLocal
from app.models import Job
from app.schemas.assistant import AssistantQueryResponse
from app.services import itworx_gateway

KIND = "assistant.reply"
logger = logging.getLogger(__name__)


def identity(project_id, handle):
    digest = hashlib.sha256(f"reply:{project_id}:{handle}".encode()).digest()
    return UUID(bytes=digest[:16], version=4)


def render(context, result):
    from app.services.geo_assistant_service import GeoAssistantService

    data = AssistantQueryResponse.model_validate(context["snapshot"])
    choice = result["choices"][0]
    message = choice["message"]
    answer = message["content"]
    if (choice.get("finish_reason") not in (None, "stop") or message.get("tool_calls")
            or not isinstance(answer, str) or not answer.strip() or len(answer) > 65536):
        raise ValueError("Incomplete result")
    if data.model == "public.text@1":
        metrics = [m for m in data.context_metrics if not context["estimates"] or m.is_estimate]
        answer = itworx_gateway.public_answer(json.loads(answer), any(m.is_estimate for m in metrics))
        if not answer:
            raise ValueError("Invalid overview")
        records = [
            f"{item.label}: {item.value} {item.unit} · {item.source}"
            + (f" · {item.observed_at.date()}" if item.observed_at else "")
            + (" · schatting" if item.is_estimate else "") for item in metrics
        ]
        data.answer = GeoAssistantService.normalize_plain_text(answer) + "\n\n" + "\n".join(records)
    else:
        plain = GeoAssistantService.normalize_plain_text(answer.strip())
        data.answer = GeoAssistantService.ensure_estimate_disclosure(plain, data.context_metrics)
    data.generated_at = datetime.now(timezone.utc)
    return data.model_dump(mode="json")


def reconcile(db, job_id, payload=None):
    row = db.scalar(select(Job).where(Job.id == job_id, Job.job_type == KIND)
                    .with_for_update().execution_options(populate_existing=True))
    if row is None:
        return
    context = row.parameters_json
    key = "geo-" + row.id.hex
    if row.status != "queued":
        jid = context.get("ack")
        if jid:
            code, response = itworx_gateway.exchange(None, 6, key=key, ack=jid)
            if code == 404 or (code == 200 and response.get("received") and response.get("id") == jid):
                row.parameters_json = {"receipt": jid}
                db.commit()
        return
    code, response = itworx_gateway.exchange(payload, 6, key=key)
    if code == 202 or code >= 500 or code in (401, 403):
        return
    now = datetime.now(timezone.utc)
    if code == 404 and now - row.started_at < timedelta(minutes=5):
        return
    row.finished_at = now
    row.status = "failed"
    row.error_message = "Controleer de onderbroken aanvraag voordat je hem opnieuw indient."
    if code == 200 and response.get("status") == "done":
        jid = response.get("id")
        if not isinstance(jid, str) or not re.fullmatch("[0-9a-f]{32}", jid):
            raise ValueError("Invalid receipt")
        row.parameters_json = {"ack":jid}
        try:
            row.result_json = render(context, response["result"])
            row.status = "success"
            row.error_message = None
        except (ValueError, KeyError, TypeError, IndexError, AttributeError):
            row.error_message = "Het ontvangen antwoord voldoet niet aan de bronvoorwaarden."
    else:
        row.parameters_json = {}
    db.commit()
    if row.parameters_json.get("ack"):
        reconcile(db, job_id)


def obtain(db, project_id, handle, *, snapshot=None, payload=None, estimates=False):
    job_id = identity(project_id, handle)
    if payload is not None:
        if db.get(Job, job_id) is not None:
            raise AppError("REPLY_EXISTS", "Deze aanvraag bestaat al.", status_code=409)
        db.add(Job(id=job_id, project_id=project_id, job_type=KIND, status="queued",
                   started_at=datetime.now(timezone.utc),
                   parameters_json={"snapshot":snapshot.model_dump(mode="json"), "estimates":estimates}))
        db.commit()
        try:
            reconcile(db, job_id, payload)
        except (OSError, ValueError, http.client.HTTPException):
            db.rollback()
    row = db.get(Job, job_id)
    if row is None or row.project_id != project_id or row.job_type != KIND:
        raise AppError("REPLY_UNKNOWN", "Geen antwoord voor deze aanvraag.", status_code=404)
    if row.status == "queued":
        raise AppError("REPLY_PENDING", "Het antwoord wordt voorbereid.", status_code=409)
    if row.status != "success":
        raise AppError("REPLY_FAILED", row.error_message or "Antwoord niet beschikbaar.", status_code=409)
    return AssistantQueryResponse.model_validate(row.result_json)


def sweep():
    with SessionLocal() as db:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
        db.query(Job).filter(Job.job_type == KIND, Job.finished_at < cutoff).delete(synchronize_session=False)
        db.commit()
        ids = list(db.scalars(select(Job.id).where(
            Job.job_type == KIND, (Job.status == "queued") | Job.parameters_json["ack"].as_string().is_not(None),
        )))
    for job_id in ids:
        with SessionLocal() as db:
            try:
                reconcile(db, job_id)
            except (OSError, ValueError, SQLAlchemyError, http.client.HTTPException):
                logger.warning("Assistant receipt deferred")


async def worker(stop):
    while not stop.is_set():
        try:
            await asyncio.to_thread(sweep)
        except Exception:
            logger.warning("Assistant recovery deferred")
        try:
            await asyncio.wait_for(stop.wait(), 8)
        except asyncio.TimeoutError:
            pass
