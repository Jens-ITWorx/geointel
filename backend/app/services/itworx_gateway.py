"""Bounded capability requests. A gateway failure never changes the privacy tier."""

import http.client
import json
import os
import re
from urllib.parse import urlsplit


def enabled() -> bool:
    return bool(os.getenv("ITWORX_AI_URL") or os.getenv("ITWORX_AI_TOKEN"))


def request(payload: dict | None, timeout: float) -> dict:
    code, data = exchange(payload, timeout)
    if code != 200:
        raise ValueError("Gateway unavailable")
    return data


def exchange(payload, timeout, *, key=None, ack=None):
    url = os.getenv("ITWORX_AI_URL", "").rstrip("/")
    token = os.getenv("ITWORX_AI_TOKEN", "").strip()
    parsed = urlsplit(url)
    if (
        not token
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Invalid gateway configuration")
    if url in {"http://itworx-ai-gateway:8080", "http://127.0.0.1:8080"}:
        transport = http.client.HTTPConnection
    elif parsed.scheme == "https":
        transport = http.client.HTTPSConnection
    else:
        raise ValueError("Untrusted gateway transport")
    conn = transport(parsed.hostname, parsed.port, timeout=timeout)
    try:
        path = "/v1/chat/completions" if payload else "/v1/models"
        headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
        if key:
            headers["Idempotency-Key"] = key
            headers["Prefer"] = "respond-async"
            if not payload:
                path = "/v1/jobs/by-key"
        if ack:
            if not re.fullmatch("[0-9a-f]{32}", ack):
                raise ValueError("Invalid receipt")
            path = "/v1/inbox/" + ack
        conn.request("POST" if payload or ack else "GET", path,
                     body=json.dumps(payload).encode() if payload else None, headers=headers)
        response = conn.getresponse()
        if response.status not in (200, 202):
            return response.status, {}
        raw = response.read(524289)
        if len(raw) > 524288:
            raise ValueError("Gateway response too large")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise TypeError("Invalid gateway response")
        return response.status, data
    finally:
        conn.close()


def completion_payload(
    system: str,
    user: str,
    *,
    public: bool = False,
    limit: int = 1400,
    schema: dict | None = None,
) -> dict:
    payload = {
        "model": "public.text@1" if public else "local.text@1",
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0,
        "max_tokens": min(limit, 4096),
        "stream": False,
    }
    if schema:
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "analysis", "schema": schema},
        }
    return payload


def complete(system, user, *, public=False, timeout=90, limit=1400, schema=None) -> str:
    payload = completion_payload(system, user, public=public, limit=limit, schema=schema)
    item = request(payload, timeout)["choices"][0]
    content = item["message"]["content"]
    if (
        item.get("finish_reason") not in (None, "stop")
        or not isinstance(content, str)
        or not content.strip()
    ):
        raise ValueError("Incomplete gateway response")
    return content.strip()


_PUBLIC_TASKS = {
    "Vat de belangrijkste gebiedsmetingen samen.": "summary",
    "Welke metingen zijn schattingen?": "estimates",
    "Welke gegevens ontbreken voor dit gebied?": "gaps",
    "Welke officiële bronnen zijn voor dit gebied beschikbaar?": "sources",
}
_PUBLIC_THEMES = {
    "buildings", "space_occupation", "open_space", "population", "forest",
    "nature_value", "agriculture", "roads", "water", "accessibility", "services",
}


def public_payload(question, history, metrics):
    task = _PUBLIC_TASKS.get(question)
    if not enabled() or history or not task or not metrics or len(metrics) > 24:
        return None
    if any(item.theme not in _PUBLIC_THEMES for item in metrics):
        return None
    pairs = sorted({(m.theme, bool(m.is_estimate)) for m in metrics})
    # Never infer gaps, attribution or official status from anonymized themes.
    # Those tasks need the complete local dataset context.
    if task in {"gaps", "sources"}:
        return None
    if task == "estimates":
        pairs = [p for p in pairs if p[1]]
        if not pairs:
            return None
    data = {"task": task, "themes": [{"theme": t, "estimate": e} for t, e in pairs]}
    payload = {
        "model": "public.text@1", "stream": False, "temperature": 0, "max_tokens": 1200,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "Vat de aangeleverde meetthemas kort samen in het Nederlands. Gebruik alleen de gegeven kenmerken. Geen cijfers, locaties of conclusies verzinnen. Geef JSON met answer."},
            {"role": "user", "content": json.dumps(data, separators=(",", ":"))},
        ],
    }
    return payload


def public_answer(payload, estimates):
    answer = payload["answer"]
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 750:
        return None
    if any(c.isdigit() or c in "<>" for c in answer):
        return None
    if estimates and "schat" not in answer.casefold():
        return None
    return answer.strip()


def public_overview(question, history, metrics, timeout):
    payload = public_payload(question, history, metrics)
    if not payload:
        return None
    try:
        choice = request(payload, timeout)["choices"][0]
        if choice.get("finish_reason") not in (None, "stop"):
            return None
        return public_answer(json.loads(choice["message"]["content"]), any(m.is_estimate for m in metrics))
    except (OSError, ValueError, IndexError, KeyError, TypeError, http.client.HTTPException):
        return None
