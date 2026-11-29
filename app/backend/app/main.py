import logging
import re
import threading
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from importlib import import_module
from time import monotonic, perf_counter
from typing import Any
from uuid import uuid4

import httpx
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.middleware.sessions import SessionMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.circuit_breaker import CircuitBreaker, CircuitState
from app.core.config import get_settings
from app.core.dependencies import get_current_user
from app.core.operational import operational_snapshot
from app.core.storage import TripStorage
from app.routers import auth, chat, despacho, postos, streaming, suporte, trips
from app.routers.suporte import exigir_chave_suporte
from app.services.events import (
    construir_evento_dlq,
    publicar_evento,
    resolver_idioma_seguro,
)

logging.basicConfig(
    level=logging.WARNING,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logging.getLogger("app").setLevel(logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

logger = logging.getLogger(__name__)

REQUEST_ID_PATTERN = re.compile(r"[A-Za-z0-9._-]{1,64}")


def _build_stream_observer(registry: CollectorRegistry) -> Any:
    try:
        module = import_module("app.core.stream_metrics")
        cls = getattr(module, "StreamMetrics", None)
        return cls(registry) if cls is not None else None
    except ModuleNotFoundError:
        return None


# Registro próprio: evita métricas duplicadas se o módulo for recarregado (--reload).
METRICS = CollectorRegistry()
STREAM_METRICS = _build_stream_observer(METRICS)
HTTP_REQUESTS = Counter(
    "http_requests_total",
    "Total de requisições HTTP.",
    ["method", "path", "status"],
    registry=METRICS,
)
HTTP_LATENCY = Histogram(
    "http_request_duration_seconds",
    "Latência das requisições HTTP em segundos.",
    ["method", "path"],
    registry=METRICS,
)
BREAKER_OPEN = Gauge(
    "circuit_breaker_open",
    "1 quando o circuito está aberto, 0 caso contrário.",
    ["name"],
    registry=METRICS,
)
BREAKER_FALLBACKS = Gauge(
    "circuit_breaker_fallbacks_total",
    "Total de respostas de contingência servidas pelo circuito.",
    ["name"],
    registry=METRICS,
)
HTTP_IN_FLIGHT = Gauge(
    "http_requests_in_flight",
    "Requisições HTTP em andamento neste processo, incluindo a leitura desta métrica.",
    registry=METRICS,
)
_active_http_lock = threading.Lock()
_active_http_requests = 0


def _adjust_active_http_requests(delta: int) -> None:
    global _active_http_requests
    with _active_http_lock:
        _active_http_requests += delta
        HTTP_IN_FLIGHT.set(_active_http_requests)


def _current_active_http_requests() -> int:
    with _active_http_lock:
        return _active_http_requests


def build_circuit_breakers() -> dict[str, CircuitBreaker]:
    """Um disjuntor por integração cujo serviço sinaliza falha real do provedor."""
    return {
        "weather": CircuitBreaker("weather", failure_threshold=3, recovery_timeout=30),
        "guide": CircuitBreaker("guide", failure_threshold=2, recovery_timeout=60),
    }


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    settings = get_settings()
    settings.migrate_legacy_trips_file()

    limits = httpx.Limits(
        max_keepalive_connections=5,
        max_connections=10,
    )
    app.state.http_client = httpx.AsyncClient(
        timeout=15.0,
        limits=limits,
    )
    try:
        # O try começa logo após criar o client: se algo abaixo falhar,
        # o pool de conexões ainda é fechado.
        app.state.trip_storage = TripStorage(settings.trips_file)
        app.state.started_at = monotonic()
        app.state.started_at_utc = datetime.now(UTC)
        app.state.circuit_breakers = build_circuit_breakers()
        app.state.stream_observer = STREAM_METRICS
        yield
    finally:
        await app.state.http_client.aclose()


OPENAPI_TAGS = [
    {"name": "autenticação", "description": "Sessão e autenticação de usuários."},
    {"name": "roteiros", "description": "Planejamento, histórico e streaming de roteiros."},
    {"name": "operação", "description": "Saúde, prontidão e métricas do processo."},
    {"name": "suporte", "description": "Endpoints operacionais de suporte em /api/v1/suporte (spec 003)."},
    {"name": "postos", "description": "Consulta de postos ANP em /api/v1/postos (spec 003)."},
    {"name": "chat", "description": "Diálogo com IA para montagem de roteiro em /api/v1/chat (spec 003)."},
    {"name": "despacho", "description": "Despacho multicanal de roteiros em /api/v1/despacho (spec 003)."},
]

AMBIENTES_SEM_DOCUMENTACAO = frozenset({"production", "staging"})


def documentacao_api_config(app_env: str) -> dict[str, str | None]:
    """Desliga /docs, /redoc e /openapi.json fora do ambiente local (defesa além do túnel)."""
    if app_env in AMBIENTES_SEM_DOCUMENTACAO:
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {"docs_url": "/docs", "redoc_url": "/redoc", "openapi_url": "/openapi.json"}


settings = get_settings()
_documentacao = documentacao_api_config(settings.app_env)
app = FastAPI(
    title="Guia do Turista Inteligente API",
    version="1.0.0",
    lifespan=lifespan,
    openapi_tags=OPENAPI_TAGS,
    docs_url=_documentacao["docs_url"],
    redoc_url=_documentacao["redoc_url"],
    openapi_url=_documentacao["openapi_url"],
)
app.state.http_requests_counter = HTTP_REQUESTS
app.state.http_latency_histogram = HTTP_LATENCY
app.state.get_in_flight_requests = _current_active_http_requests
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    session_cookie=settings.session_cookie_name,
    same_site=settings.session_cookie_samesite,
    https_only=settings.session_cookie_secure,
    max_age=None,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-Request-ID"],
    expose_headers=["X-Process-Time", "X-Request-ID"],
)
app.include_router(auth.router)
app.include_router(trips.router)
app.include_router(streaming.router)
app.include_router(suporte.router)
app.include_router(postos.router)
app.include_router(chat.router)
app.include_router(despacho.router)


def _request_id(scope: Scope) -> str:
    """Reaproveita o X-Request-ID do cliente só se for seguro; senão gera um novo."""
    received = Headers(scope=scope).get("X-Request-ID", "").strip()
    if REQUEST_ID_PATTERN.fullmatch(received):
        return received
    return uuid4().hex


def _route_template(scope: Scope) -> str:
    """Rota declarada (ex.: /api/v1/roteiros/{trip_id}); evita cardinalidade alta."""
    route = scope.get("route")
    return str(getattr(route, "path", "não_mapeada"))


class RequestObservabilityMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started_at = perf_counter()
        _adjust_active_http_requests(1)
        request_id = _request_id(scope)
        state = scope.setdefault("state", {})
        state["request_id"] = request_id
        state["request_started_at"] = started_at
        status_code = 500
        metrics_recorded = False

        def record_metrics() -> None:
            nonlocal metrics_recorded
            if metrics_recorded:
                return
            elapsed = perf_counter() - started_at
            if scope.get("path") != "/metrics":
                path = _route_template(scope)
                HTTP_REQUESTS.labels(
                    str(scope.get("method", "")), path, str(status_code)
                ).inc()
                HTTP_LATENCY.labels(str(scope.get("method", "")), path).observe(
                    elapsed
                )
            metrics_recorded = True

        async def send_with_observability(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                elapsed = perf_counter() - started_at
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() not in {b"x-process-time", b"x-request-id"}
                ]
                headers.extend(
                    (
                        (b"x-process-time", f"{elapsed * 1000:.3f}ms".encode()),
                        (b"x-request-id", request_id.encode("ascii")),
                    )
                )
                message = {**message, "headers": headers}
                record_metrics()
            await send(message)

        try:
            await self.app(scope, receive, send_with_observability)
        finally:
            record_metrics()
            _adjust_active_http_requests(-1)


app.add_middleware(RequestObservabilityMiddleware)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Converte exceções não tratadas em resposta pública mínima e envia alerta à DLQ."""
    trace_id = getattr(request.state, "request_id", None) or _request_id(request.scope)
    started_at = getattr(request.state, "request_started_at", None)
    elapsed = (
        max(0.0, perf_counter() - started_at)
        if isinstance(started_at, float)
        else 0.0
    )
    route = _route_template(request.scope)
    language = resolver_idioma_seguro(request.headers.get("accept-language"))

    logger.error(
        "Exceção não tratada capturada method=%s route=%s trace_id=%s error_type=%s",
        request.method,
        route,
        trace_id,
        type(exc).__name__,
    )

    payload = construir_evento_dlq(
        exc=exc,
        trace_id=trace_id,
        method=request.method,
        route=route,
        status_code=500,
        language=language,
        is_test=False,
    )

    response_headers: dict[str, str] = {
        "X-Request-ID": trace_id,
        "X-Process-Time": f"{elapsed * 1000:.3f}ms",
    }
    origin = request.headers.get("origin")
    if origin and origin in get_settings().allowed_origins:
        response_headers["Access-Control-Allow-Origin"] = origin
        response_headers["Access-Control-Allow-Credentials"] = "true"
        response_headers["Access-Control-Expose-Headers"] = (
            "X-Process-Time, X-Request-ID"
        )
        response_headers["Vary"] = "Origin"

    return JSONResponse(
        status_code=500,
        content={
            "detail": "Algo deu errado. Informe o código ao suporte.",
            "trace_id": trace_id,
        },
        headers=response_headers,
        background=BackgroundTask(publicar_evento, "turismo-dlq", payload),
    )


@app.get("/healthz", tags=["operação"])
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/readyz", tags=["operação"])
async def readyz(request: Request) -> JSONResponse:
    """Prontidão local: recursos inicializados, sem alegar saúde dos provedores."""
    client = getattr(request.app.state, "http_client", None)
    storage = getattr(request.app.state, "trip_storage", None)
    breakers = getattr(request.app.state, "circuit_breakers", None)
    if client is None or client.is_closed or storage is None or not isinstance(breakers, dict):
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return JSONResponse({"status": "ready"})


@app.get("/api/v1/operacao/telemetria", tags=["operação"])
async def operational_telemetry(
    request: Request,
    _user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
) -> dict[str, Any]:
    """Métricas operacionais: uptime deste processo e roteiros persistidos globalmente.

    Roteiros voláteis de visitantes não entram no contador.
    """
    return await run_in_threadpool(
        operational_snapshot,
        request.app.state.trip_storage,
        request.app.state.started_at,
        active_http_requests=_current_active_http_requests(),
    )


@app.get(
    "/circuits",
    tags=["operação"],
    dependencies=[Depends(exigir_chave_suporte)],
)
async def circuits(request: Request) -> dict[str, list[dict[str, Any]]]:
    """Estado de cada disjuntor (diagnóstico); exige X-Support-Key como /api/v1/suporte."""
    breakers: dict[str, CircuitBreaker] = request.app.state.circuit_breakers
    return {"circuit_breakers": [b.status() for b in breakers.values()]}


@app.get("/metrics", tags=["operação"], include_in_schema=False)
async def metrics(request: Request) -> Response:
    """Métricas no formato Prometheus/OpenMetrics."""
    breakers: dict[str, CircuitBreaker] = request.app.state.circuit_breakers
    for name, breaker in breakers.items():
        BREAKER_OPEN.labels(name).set(1 if breaker.state == CircuitState.OPEN else 0)
        BREAKER_FALLBACKS.labels(name).set(breaker.total_fallbacks)
    return Response(generate_latest(METRICS), headers={"Content-Type": CONTENT_TYPE_LATEST})
