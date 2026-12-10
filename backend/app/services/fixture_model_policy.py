"""Policy for the explicit fixture detector and segmenter.

Fixture models persist caller-supplied geometries as if they were model
output. They exist for tests and explicit demo fixtures only, so they are
disabled unless ``GEOINTEL_FIXTURE_MODELS_ENABLED`` is set, and every result
they produce is marked as fixture output in QA findings and exports.
"""

from __future__ import annotations

from typing import Any

from app.core.config import Settings, get_settings
from app.core.errors import AppError


FIXTURE_DETECTION_MODEL_ID = "manual-fixture-detector"
FIXTURE_SEGMENTATION_MODEL_ID = "fixture-segmenter"
FIXTURE_MODEL_IDS = frozenset({FIXTURE_DETECTION_MODEL_ID, FIXTURE_SEGMENTATION_MODEL_ID})

FIXTURE_OUTPUT_WARNING = (
    "Fixture output: candidates were supplied by the caller with fixture_mode=true, "
    "not produced by model inference. Metrics describe the fixture, not a model."
)
FIXTURE_DISABLED_MESSAGE = (
    "Fixture models are disabled on this deployment. Fixture mode exists for tests and "
    "explicit demo fixtures only; set GEOINTEL_FIXTURE_MODELS_ENABLED=true to allow it."
)


def fixture_models_enabled(settings: Settings | None = None) -> bool:
    return bool((settings or get_settings()).fixture_models_enabled)


def assert_fixture_request_allowed(
    model_id: str | None,
    parameters_json: dict[str, Any] | None,
    settings: Settings | None = None,
) -> None:
    """Reject fixture model or ``fixture_mode`` requests while fixtures are disabled."""

    parameters = parameters_json if isinstance(parameters_json, dict) else {}
    requests_fixture = (
        str(model_id or "").strip() in FIXTURE_MODEL_IDS
        or parameters.get("fixture_mode") is True
    )
    if requests_fixture and not fixture_models_enabled(settings):
        raise AppError(
            code="FIXTURE_MODELS_DISABLED",
            message=FIXTURE_DISABLED_MESSAGE,
            details={"model_id": model_id, "setting": "GEOINTEL_FIXTURE_MODELS_ENABLED"},
            status_code=403,
        )


def is_fixture_run(run: Any) -> bool:
    """Return whether a persisted analysis run holds fixture output."""

    if getattr(run, "model_name", None) in FIXTURE_MODEL_IDS:
        return True
    run_parameters = getattr(run, "parameters_json", None)
    if not isinstance(run_parameters, dict):
        return False
    if run_parameters.get("model_id") in FIXTURE_MODEL_IDS:
        return True
    nested = run_parameters.get("parameters_json")
    return isinstance(nested, dict) and nested.get("fixture_mode") is True
