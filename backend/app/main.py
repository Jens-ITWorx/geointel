from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import (
    analysis,
    aoi_operations,
    areas,
    assistant,
    auth,
    datasets,
    demo,
    detection,
    exports,
    external,
    health,
    jobs,
    projects,
    qa,
    quality_checks,
    segmentation,
    selection_partitions,
    source_registry,
    source_stock,
    temporal,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import configure_logging
from app.core.request_context import reset_request_id, set_request_id
from app.db.session import SessionLocal
from app.services.analysis_job_worker import AnalysisJobWorker
from app.services.selection_statistics_job_service import SelectionStatisticsJobService
from app.services.aoi_operation_worker import AoiOperationWorker
from app.services.auth_service import AuthService
from app.services.demo_quota_service import DemoQuotaService
from app.services.runtime_reconciliation_service import RuntimeReconciliationService
from app.services.source_stock_service import SourceStockService

logger = logging.getLogger("geointel")
SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
UNSAFE_HOST = re.compile(r"[/\\@?#\s\x00-\x1f\x7f]")


def _to_error_payload(
    code: str,
    message: str,
    details: dict | list | None = None,
    request_id: str | None = None,
) -> dict:
    return {
        "error": code,
        "message": message,
        "details": details or {},
        "request_id": request_id,
    }


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.sql_log_level)
    if settings.auth_enabled and settings.loopback_auth_bypass_enabled:
        logger.warning(
            "GEOINTEL_LOOPBACK_AUTH_BYPASS_ENABLED is set: direct 127.0.0.1/::1 API requests "
            "without proxy headers skip session authentication"
        )

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        worker_stop = asyncio.Event()
        worker_task = None
        analysis_worker_task = None
        statistics_worker_task = None
        receipt_task = None
        if settings.reconcile_interrupted_runs_on_startup:
            db = SessionLocal()
            try:
                result = RuntimeReconciliationService.reconcile(db)
                logger.info(
                    "Runtime reconciliation completed: jobs=%s analysis_runs=%s resumed_aoi_partitions=%s exhausted_aoi_partitions=%s requeued_statistics_jobs=%s",
                    result.interrupted_jobs,
                    result.interrupted_analysis_runs,
                    result.resumed_aoi_partitions,
                    result.exhausted_aoi_partitions,
                    result.requeued_statistics_jobs,
                )
            except Exception:
                db.rollback()
                logger.exception("Runtime reconciliation failed")
                raise
            finally:
                db.close()
        stock_task = None
        if settings.aoi_worker_enabled:
            worker_task = asyncio.create_task(AoiOperationWorker.run(worker_stop, settings.aoi_worker_poll_seconds))
            if settings.source_stock_enabled and settings.source_stock_fill_enabled:
                stock_task = asyncio.create_task(SourceStockService.run(worker_stop, settings.aoi_worker_poll_seconds))
        from app.services import assistant_receipts, itworx_gateway
        if itworx_gateway.enabled() and settings.ollama_enabled:
            receipt_task = asyncio.create_task(assistant_receipts.worker(worker_stop))
        if settings.analysis_worker_enabled:
            analysis_worker_task = asyncio.create_task(
                AnalysisJobWorker.run(worker_stop, settings.analysis_worker_poll_seconds)
            )
            statistics_worker_task = asyncio.create_task(
                SelectionStatisticsJobService.run(worker_stop, settings.analysis_worker_poll_seconds)
            )
        try:
            yield
        finally:
            worker_stop.set()
            for task in (worker_task, analysis_worker_task, statistics_worker_task, receipt_task, stock_task):
                if task is not None:
                    await task

    app = FastAPI(
        title="GeoIntel",
        version=settings.app_version,
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=True,
    )

    app.include_router(health.router)
    app.include_router(auth.router, prefix=settings.api_prefix)
    app.include_router(analysis.router, prefix=settings.api_prefix)
    app.include_router(aoi_operations.router, prefix=settings.api_prefix)
    app.include_router(projects.router, prefix=settings.api_prefix)
    app.include_router(areas.router, prefix=settings.api_prefix)
    app.include_router(datasets.router, prefix=settings.api_prefix)
    app.include_router(jobs.router, prefix=settings.api_prefix)
    app.include_router(quality_checks.router, prefix=settings.api_prefix)
    app.include_router(exports.router, prefix=settings.api_prefix)
    app.include_router(external.router, prefix=settings.api_prefix)
    app.include_router(source_stock.router, prefix=settings.api_prefix)
    app.include_router(source_registry.router, prefix=settings.api_prefix)
    app.include_router(demo.router, prefix=settings.api_prefix)
    app.include_router(qa.router, prefix=settings.api_prefix)
    app.include_router(detection.router, prefix=settings.api_prefix)
    app.include_router(segmentation.router, prefix=settings.api_prefix)
    app.include_router(selection_partitions.router, prefix=settings.api_prefix)
    app.include_router(temporal.router, prefix=settings.api_prefix)
    app.include_router(assistant.router, prefix=settings.api_prefix)

    @app.middleware("http")
    async def request_identity(request: Request, call_next):
        supplied_request_id = request.headers.get("x-request-id", "")
        request_id = supplied_request_id if SAFE_REQUEST_ID.fullmatch(supplied_request_id) else str(uuid.uuid4())
        request.state.request_id = request_id
        token = set_request_id(request_id)
        started_at = time.perf_counter()
        raw_path = str(request.scope.get("path") or "")
        guest_compute_acquired = False
        guest_project_id = None
        try:
            host = request.headers.get("host", "")
            content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if not raw_path.startswith("/") or not host or UNSAFE_HOST.search(host):
                response = JSONResponse(
                    status_code=400,
                    content=_to_error_payload(
                        "INVALID_REQUEST_TARGET",
                        "Het verzoekadres of de Host-header is ongeldig.",
                        request_id=request_id,
                    ),
                )
                response.headers["x-request-id"] = request_id
                return response
            if content_type == "application/x-www-form-urlencoded":
                response = JSONResponse(
                    status_code=415,
                    content=_to_error_payload(
                        "UNSUPPORTED_CONTENT_TYPE",
                        "URL-gecodeerde formulieren worden niet ondersteund.",
                        request_id=request_id,
                    ),
                )
                response.headers["x-request-id"] = request_id
                return response
            public_auth_paths = {
                f"{settings.api_prefix}/auth/session",
                f"{settings.api_prefix}/auth/login",
                f"{settings.api_prefix}/auth/guest",
                f"{settings.api_prefix}/auth/logout",
                f"{settings.api_prefix}/auth/authentik/start",
                f"{settings.api_prefix}/auth/authentik/callback",
            }
            # Header absence alone is not proof of a trusted caller: anything
            # that can reach the loopback listener without nginx (another
            # process in the container, a mis-published port) would skip
            # authentication. Operator scripts that run inside the container
            # must therefore be enabled explicitly per deployment.
            direct_loopback_request = (
                settings.loopback_auth_bypass_enabled
                and request.client is not None
                and request.client.host in {"127.0.0.1", "::1"}
                and not request.headers.get("x-real-ip")
                and not request.headers.get("x-forwarded-for")
            )
            if (
                settings.auth_enabled
                and raw_path.startswith(f"{settings.api_prefix}/")
                and raw_path not in public_auth_paths
                and not direct_loopback_request
            ):
                principal = AuthService.verify_session_token(
                    request.cookies.get(auth.COOKIE_NAME),
                    settings,
                )
                if principal is None:
                    response = JSONResponse(
                        status_code=401,
                        content=_to_error_payload(
                            "AUTHENTICATION_REQUIRED",
                            "Meld u aan om de GeoIntel API te gebruiken.",
                            request_id=request_id,
                        ),
                    )
                    response.headers["x-request-id"] = request_id
                    return response
                request.state.auth_principal = principal
                if principal.role == "guest":
                    guest_project_id = principal.project_id
                    project_path_prefix = f"{settings.api_prefix}/projects/"
                    guest_project_root = f"{project_path_prefix}{principal.project_id}"
                    if raw_path.startswith(project_path_prefix):
                        scoped_path = raw_path[len(project_path_prefix):]
                        requested_project_id = scoped_path.split("/", 1)[0]
                        if str(principal.project_id) != requested_project_id:
                            response = JSONResponse(
                                status_code=403,
                                content=_to_error_payload(
                                    "GUEST_PROJECT_SCOPE_REQUIRED",
                                    "Deze gastensessie heeft alleen toegang tot de GeoIntel-demowerkruimte.",
                                    request_id=request_id,
                                ),
                            )
                            response.headers["x-request-id"] = request_id
                            return response
                    query_project_id = request.query_params.get("project_id")
                    if query_project_id and query_project_id != str(principal.project_id):
                        response = JSONResponse(
                            status_code=403,
                            content=_to_error_payload(
                                "GUEST_PROJECT_SCOPE_REQUIRED",
                                "Deze gastensessie heeft alleen toegang tot de GeoIntel-demowerkruimte.",
                                request_id=request_id,
                            ),
                        )
                        response.headers["x-request-id"] = request_id
                        return response
                    guest_safe_read_paths = {
                        f"{settings.api_prefix}/projects",
                        f"{settings.api_prefix}/external/providers",
                        f"{settings.api_prefix}/assistant/status",
                        f"{settings.api_prefix}/assistant/models",
                        f"{settings.api_prefix}/detection/models",
                        f"{settings.api_prefix}/detection/model-assets",
                        f"{settings.api_prefix}/detection/yolo/preflight",
                        f"{settings.api_prefix}/segmentation/models",
                    }
                    normalized_path = raw_path.rstrip("/") or "/"
                    guest_project_read = (
                        normalized_path == guest_project_root
                        or normalized_path.startswith(f"{guest_project_root}/")
                    )
                    is_read_request = request.method in {"GET", "HEAD", "OPTIONS"}
                    if is_read_request:
                        if (
                            normalized_path == f"{settings.api_prefix}/detection/yolo/preflight"
                            and request.query_params.get("check_model_load", "").lower() in {"1", "true", "yes", "on"}
                        ):
                            response = JSONResponse(
                                status_code=403,
                                content=_to_error_payload(
                                    "GUEST_MODEL_LOAD_FORBIDDEN",
                                    "Alleen aangemelde operators kunnen een model laden.",
                                    request_id=request_id,
                                ),
                            )
                            response.headers["x-request-id"] = request_id
                            return response
                        guest_scoped_analysis_read = (
                            query_project_id == str(principal.project_id)
                            and normalized_path.startswith(
                                (
                                    f"{settings.api_prefix}/detection/",
                                    f"{settings.api_prefix}/segmentation/",
                                    f"{settings.api_prefix}/exports/",
                                )
                            )
                        )
                        if (
                            normalized_path not in guest_safe_read_paths
                            and not guest_project_read
                            and not guest_scoped_analysis_read
                        ):
                            response = JSONResponse(
                                status_code=403,
                                content=_to_error_payload(
                                    "GUEST_ROUTE_NOT_AVAILABLE",
                                    "Deze API-route maakt geen deel uit van de afgeschermde GeoIntel-demo.",
                                    request_id=request_id,
                                ),
                            )
                            response.headers["x-request-id"] = request_id
                            return response
                    else:
                        guest_coverage_path = f"{settings.api_prefix}/external/coverage/resolve"
                        guest_safe_post_paths = {
                            f"{settings.api_prefix}/demo/workflow",
                            guest_coverage_path,
                            f"{guest_project_root}/areas/locations",
                            f"{settings.api_prefix}/external/coverage/land-cover-history",
                            f"{settings.api_prefix}/analysis/change-detection",
                        }
                        guest_scoped_analysis_post_paths = {
                            f"{settings.api_prefix}/detection/run",
                            f"{settings.api_prefix}/detection/run-async",
                            f"{settings.api_prefix}/segmentation/run",
                            f"{settings.api_prefix}/segmentation/run-async",
                            f"{settings.api_prefix}/qa/detections-vs-reference",
                            f"{settings.api_prefix}/exports/geojson",
                            f"{settings.api_prefix}/exports/metadata",
                            f"{settings.api_prefix}/exports/report",
                            f"{settings.api_prefix}/exports/map-result",
                        }
                        guest_safe_post_suffixes = (
                            "/acquire",
                            "/vector/select",
                            "/vector/select/derive",
                            "/raster/tile",
                            "/raster/bathymetry/select",
                            "/raster/terrain/select",
                            "/raster/flood-hazard/select",
                            "/raster/thematic/select",
                            "/raster/walous/select",
                            "/raster/flanders-land-cover/select",
                            "/raster/terrain/select/jobs",
                            "/raster/flood-hazard/select/jobs",
                            "/temporal/compare",
                            "/datasets/vector/partitions/select",
                            "/datasets/bathymetry/profiles/partitions/select",
                        )
                        # Budget classes for guest-safe project routes. Deriving a
                        # dataset, tiling and everything not listed here keep the
                        # stricter general compute budget.
                        guest_acquire_suffixes = ("/acquire",)
                        guest_read_suffixes = (
                            "/vector/select",
                            "/raster/bathymetry/select",
                            "/raster/terrain/select",
                            "/raster/flood-hazard/select",
                            "/raster/thematic/select",
                            "/raster/walous/select",
                            "/raster/flanders-land-cover/select",
                            "/datasets/vector/partitions/select",
                            "/datasets/bathymetry/profiles/partitions/select",
                        )
                        is_guest_safe_post = request.method == "POST" and (
                            raw_path in guest_safe_post_paths
                            or (
                                raw_path in guest_scoped_analysis_post_paths
                                and query_project_id == str(principal.project_id)
                            )
                            or (
                                query_project_id == str(principal.project_id)
                                and raw_path.startswith(
                                    (
                                        f"{settings.api_prefix}/detection/runs/",
                                        f"{settings.api_prefix}/segmentation/runs/",
                                    )
                                )
                                and raw_path.endswith("/qa/reference")
                            )
                            or (
                                raw_path.startswith(project_path_prefix)
                                and (
                                    raw_path.endswith(guest_safe_post_suffixes)
                                    or raw_path.endswith("/assistant/query")
                                )
                            )
                        )
                        if not is_guest_safe_post:
                            response = JSONResponse(
                                status_code=403,
                                content=_to_error_payload(
                                    "GUEST_READ_ONLY",
                                    "Gasttoegang laat alleen projectgebonden demo-analyses toe. Meld u aan als operator voor beheerwijzigingen.",
                                    request_id=request_id,
                                ),
                            )
                            response.headers["x-request-id"] = request_id
                            return response
                        if raw_path == guest_coverage_path:
                            budget = "coverage"
                            max_requests = settings.guest_coverage_requests_per_minute
                            rate_error = "GUEST_COVERAGE_RATE_LIMITED"
                            rate_message = "Te veel dekkingscontroles. Probeer het over even opnieuw."
                        elif raw_path.startswith(project_path_prefix) and raw_path.endswith(
                            guest_acquire_suffixes
                        ):
                            budget = "acquire"
                            max_requests = settings.guest_acquire_requests_per_minute
                            rate_error = "GUEST_COMPUTE_RATE_LIMITED"
                            rate_message = "Het rekenbudget van de publieke demo is tijdelijk op. Probeer het over even opnieuw."
                        elif raw_path.startswith(project_path_prefix) and raw_path.endswith(
                            guest_read_suffixes
                        ):
                            budget = "read"
                            max_requests = settings.guest_read_requests_per_minute
                            rate_error = "GUEST_COMPUTE_RATE_LIMITED"
                            rate_message = "Het rekenbudget van de publieke demo is tijdelijk op. Probeer het over even opnieuw."
                        else:
                            budget = "compute"
                            max_requests = settings.guest_compute_requests_per_minute
                            rate_error = "GUEST_COMPUTE_RATE_LIMITED"
                            rate_message = "Het rekenbudget van de publieke demo is tijdelijk op. Probeer het over even opnieuw."
                        retry_after = AuthService.consume_guest_request(
                            f"guest-{budget}:{principal.session_id}",
                            max_requests=max_requests,
                        )
                        if retry_after:
                            response = JSONResponse(
                                status_code=429,
                                content=_to_error_payload(
                                    rate_error,
                                    rate_message,
                                    request_id=request_id,
                                ),
                            )
                            response.headers["retry-after"] = str(retry_after)
                            response.headers["x-request-id"] = request_id
                            return response
                        guest_compute_acquired = AuthService.try_acquire_guest_compute(
                            max_concurrency=settings.guest_compute_max_concurrency,
                        )
                        if not guest_compute_acquired:
                            response = JSONResponse(
                                status_code=429,
                                content=_to_error_payload(
                                    "GUEST_COMPUTE_BUSY",
                                    "De publieke demo verwerkt al het maximale aantal taken. Probeer het over even opnieuw.",
                                    request_id=request_id,
                                ),
                            )
                            response.headers["retry-after"] = "10"
                            response.headers["x-request-id"] = request_id
                            return response
            if guest_project_id is None:
                response = await call_next(request)
            else:
                with DemoQuotaService.guest_scope(guest_project_id, settings):
                    response = await call_next(request)
            response.headers["x-request-id"] = request_id
            logger.info(
                "request_complete request_id=%s method=%s path=%s status=%s duration_ms=%.1f",
                request_id,
                request.method,
                raw_path,
                response.status_code,
                (time.perf_counter() - started_at) * 1000,
            )
            return response
        finally:
            if guest_compute_acquired:
                AuthService.release_guest_compute()
            reset_request_id(token)

    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError):  # noqa: ARG001
        headers = None
        if exc.code == "GUEST_QUEUE_QUOTA_EXCEEDED":
            headers = {"Retry-After": str(exc.details["retry_after_seconds"])}
        return JSONResponse(
            status_code=exc.status_code,
            headers=headers,
            content=_to_error_payload(
                exc.code,
                exc.message,
                exc.details,
                request_id=request.state.request_id,
            ),
        )

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):  # noqa: ARG001
        code = "HTTP_ERROR"
        message = str(exc.detail)
        details = {}
        if isinstance(exc.detail, dict):
            code = str(exc.detail.get("error") or exc.detail.get("code") or code)
            message = str(exc.detail.get("message") or message)
            raw_details = exc.detail.get("details")
            details = raw_details if isinstance(raw_details, (dict, list)) else {}
        return JSONResponse(
            status_code=exc.status_code,
            content=_to_error_payload(
                code,
                message,
                details,
                request_id=request.state.request_id,
            ),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):  # noqa: ARG001
        return JSONResponse(
            status_code=422,
            content=_to_error_payload(
                "VALIDATION_ERROR",
                "Validatie mislukt.",
                exc.errors(),
                request_id=request.state.request_id,
            ),
        )

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        logger.exception(
            "Unhandled request error request_id=%s method=%s path=%s",
            request.state.request_id,
            request.method,
            str(request.scope.get("path") or ""),
        )
        return JSONResponse(
            status_code=500,
            content=_to_error_payload(
                "INTERNAL_ERROR",
                "Onverwachte serverfout.",
                {"type": exc.__class__.__name__},
                request_id=request.state.request_id,
            ),
        )

    return app


app = create_app()


def main() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=settings.app_env == "development",
    )
