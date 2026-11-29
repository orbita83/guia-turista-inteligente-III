from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app import main
from app.core.circuit_breaker import CircuitState
from app.core.config import get_settings
from app.main import app


@pytest.mark.asyncio
async def test_readyz_rejects_uninitialized_resources() -> None:
    empty_app = FastAPI()
    request = Request({"type": "http", "app": empty_app, "path": "/readyz", "method": "GET"})
    response = await main.readyz(request)
    assert response.status_code == 503


def test_readyz_accepts_initialized_resources() -> None:
    with TestClient(app) as client:
        response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_lifespan_creates_circuit_breakers() -> None:
    with TestClient(app) as client:
        breakers = client.app.state.circuit_breakers  # type: ignore[attr-defined]
        assert set(breakers) == {"weather", "guide"}
        assert all(b.state == CircuitState.CLOSED for b in breakers.values())


CHAVE_SUPORTE_TESTE = "sup_chave_teste_circuits_32_caracteres_ok"


@pytest.fixture
def chave_suporte(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    get_settings.cache_clear()
    monkeypatch.setenv("SUPPORT_API_KEY", CHAVE_SUPORTE_TESTE)
    yield CHAVE_SUPORTE_TESTE
    get_settings.cache_clear()


def test_circuits_endpoint_reports_state(chave_suporte: str) -> None:
    with TestClient(app) as client:
        response = client.get("/circuits", headers={"X-Support-Key": chave_suporte})
    assert response.status_code == 200
    body = response.json()
    names = {item["name"] for item in body["circuit_breakers"]}
    assert names == {"weather", "guide"}
    assert all(item["state"] == "closed" for item in body["circuit_breakers"])


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-Support-Key": "chave-errada"},
        {"X-Support-Key": "çhave-não-ascii".encode()},
    ],
)
def test_circuits_exige_chave_de_suporte(
    chave_suporte: str, headers: dict[str, Any]
) -> None:
    with TestClient(app) as client:
        response = client.get("/circuits", headers=headers)
    assert response.status_code == 401
    assert "circuit_breakers" not in response.text


def test_circuits_sem_chave_configurada_responde_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    get_settings.cache_clear()
    monkeypatch.setenv("SUPPORT_API_KEY", "")
    try:
        with TestClient(app) as client:
            response = client.get("/circuits", headers={"X-Support-Key": ""})
    finally:
        get_settings.cache_clear()
    assert response.status_code == 503


@pytest.mark.parametrize("app_env", ["production", "staging"])
def test_documentacao_desligada_fora_do_local(app_env: str) -> None:
    config = main.documentacao_api_config(app_env)
    assert config == {"docs_url": None, "redoc_url": None, "openapi_url": None}

    app_isolado = FastAPI(**config)  # type: ignore[arg-type]

    @app_isolado.get("/healthz")
    async def _healthz() -> dict[str, str]:
        return {"status": "ok"}

    with TestClient(app_isolado) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404
        assert client.get("/healthz").status_code == 200


def test_documentacao_mantida_no_local() -> None:
    assert main.documentacao_api_config("local") == {
        "docs_url": "/docs",
        "redoc_url": "/redoc",
        "openapi_url": "/openapi.json",
    }
    with TestClient(app) as client:
        assert client.get("/docs").status_code == 200
        assert client.get("/openapi.json").status_code == 200


def test_metrics_endpoint_exposes_requests_and_breakers() -> None:
    with TestClient(app) as client:
        client.get("/healthz")
        response = client.get("/metrics")
    assert response.status_code == 200
    assert (
        'http_requests_total{method="GET",path="/healthz",status="200"}'
        in response.text
    )
    assert 'circuit_breaker_open{name="weather"} 0.0' in response.text
    assert "http_requests_in_flight 1.0" in response.text
    assert main._current_active_http_requests() == 0


def test_valid_request_id_is_preserved_and_unsafe_one_is_replaced() -> None:
    with TestClient(app) as client:
        ok = client.get("/healthz", headers={"X-Request-ID": "abc-123"})
        long = client.get("/healthz", headers={"X-Request-ID": "x" * 500})
        weird = client.get("/healthz", headers={"X-Request-ID": "a b<script>"})
    assert ok.headers["X-Request-ID"] == "abc-123"
    assert long.headers["X-Request-ID"] != "x" * 500
    assert len(long.headers["X-Request-ID"]) <= 64
    assert weird.headers["X-Request-ID"] != "a b<script>"


def test_http_client_is_closed_when_startup_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created: list[httpx.AsyncClient] = []

    class SpyClient(httpx.AsyncClient):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            created.append(self)

    def broken_storage(*args, **kwargs):
        raise RuntimeError("storage indisponível")

    monkeypatch.setattr(main.httpx, "AsyncClient", SpyClient)
    monkeypatch.setattr(main, "TripStorage", broken_storage)

    with pytest.raises(RuntimeError, match="storage indisponível"), TestClient(app):
        pass

    assert created and created[0].is_closed


def test_http_client_is_closed_after_successful_lifespan() -> None:
    with TestClient(app) as client:
        http_client = client.app.state.http_client  # type: ignore[attr-defined]
        assert not http_client.is_closed

    assert http_client.is_closed
