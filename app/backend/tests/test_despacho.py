"""Contrato, isolamento, cota e entrega HTTP antes do publicador lento (#15)."""

import asyncio
import json
import logging
from copy import deepcopy
from time import perf_counter
from typing import Any

import jsonschema
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware
from starlette.types import Message

from app.core.config import REPOSITORY_ROOT
from app.core.dependencies import get_current_user, get_storage
from app.core.storage import TripStorage
from app.main import app
from app.routers import despacho
from app.schemas.events import ITINERARY_EXAMPLE
from app.services.dispatch import viagem_para_itinerary

URL = "/api/v1/despacho/roteiro"


@pytest.fixture
def pedido() -> dict[str, Any]:
    return {
        "channel": "email",
        "recipient": {"name": "<b>Ana</b>", "email": "ana@example.com"},
        "itinerary": deepcopy(ITINERARY_EXAMPLE),
    }


@pytest.fixture
def cliente(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> Any:
    despacho.limpar_rate_limit_despacho()
    captured: list[dict[str, Any]] = []

    async def publicar(path: str, payload: dict[str, Any]) -> None:
        assert path == "turismo-despachar-roteiro"
        captured.append(payload)

    monkeypatch.setattr(despacho, "publicar_evento", publicar)
    storage = TripStorage(tmp_path / "trips.json")
    try:
        with TestClient(app) as client:
            monkeypatch.setattr(app.state, "trip_storage", storage)
            assert client.post("/api/v1/auth/visitor").status_code == 200
            yield client, storage, captured
    finally:
        app.dependency_overrides.clear()
        despacho.limpar_rate_limit_despacho()


def test_exige_sessao(pedido: dict[str, Any]) -> None:
    with TestClient(app) as client:
        assert client.post(URL, json=pedido).status_code == 401


@pytest.mark.parametrize("channel", ["email", "whatsapp"])
def test_evento_valida_contrato_idioma_e_logs(
    cliente: Any, pedido: dict[str, Any], channel: str, caplog: pytest.LogCaptureFixture
) -> None:
    client, _, captured = cliente
    pedido["channel"] = channel
    if channel == "whatsapp":
        pedido["recipient"] = {"name": "Ana", "phone": "+5586999999999"}
    with caplog.at_level(logging.INFO, logger="app.routers.despacho"):
        response = client.post(URL, json=pedido, headers={"Accept-Language": "en"})
    assert response.status_code == 202
    assert response.json() == {
        "trace_id": response.headers["X-Request-ID"],
        "scheduled": True,
    }
    event = captured[0]
    schema = json.loads(
        (
            REPOSITORY_ROOT
            / "specs/003-integracao-eda-n8n/contracts/dispatch-event.schema.json"
        ).read_text()
    )
    jsonschema.Draft202012Validator(
        schema, format_checker=jsonschema.FormatChecker()
    ).validate(event)
    assert event["language"] == "en"
    assert event["trace_id"] == response.json()["trace_id"]
    assert event["recipient"]["name"] == "Ana"
    assert "despacho agendado" in caplog.text
    assert event["event_id"] in caplog.text
    assert "ana@example.com" not in caplog.text
    assert "+5586999999999" not in caplog.text


@pytest.mark.parametrize(
    "alteracao",
    [
        {"trip_id": "trip-exemplo-001"},
        {"itinerary": None},
        {"recipient": {"name": "Ana", "email": "invalido"}},
        {"recipient": {"name": "Ana", "email": None}},
        {"recipient": {"name": "Ana", "phone": "+5586999999999"}},
        {"channel": "whatsapp", "recipient": {"name": "Ana", "phone": "86999999999"}},
        {"channel": "whatsapp", "recipient": {"name": "Ana", "phone": None}},
        {"recipient": {"name": "<b></b>", "email": "ana@example.com"}},
        {"recipient": {"name": "A" * 81, "email": "ana@example.com"}},
    ],
)
def test_rejeita_pedidos_invalidos(
    cliente: Any, pedido: dict[str, Any], alteracao: dict[str, Any]
) -> None:
    client, _, captured = cliente
    pedido.update(alteracao)
    assert client.post(URL, json=pedido).status_code == 422
    assert captured == []


@pytest.mark.parametrize(
    "excesso", ["dias", "atividades", "titulo", "descricao", "infinito"]
)
def test_limites_roteiro(cliente: Any, pedido: dict[str, Any], excesso: str) -> None:
    itinerary = pedido["itinerary"]
    if excesso == "dias":
        itinerary["days"] *= 31
    elif excesso == "atividades":
        itinerary["days"][0]["activities"] *= 21
    elif excesso == "titulo":
        itinerary["title"] = "a" * 501
    elif excesso == "infinito":
        itinerary["distance_km"] = "Infinity"
    else:
        itinerary["days"][0]["activities"][0]["description"] = "a" * 20_001
    assert cliente[0].post(URL, json=pedido).status_code == 422
    assert cliente[2] == []


def test_isolamento_e_conversao_da_viagem(cliente: Any, pedido: dict[str, Any]) -> None:
    client, storage, captured = cliente
    user = client.get("/api/v1/auth/session").json()["usuario"]
    trip = {
        "id": "minha-viagem",
        "origem": "Teresina - PI",
        "destino": "Piripiri - PI",
        "percurso": {"distancia_km": 165.4, "tempo": "2h 20min de carro"},
        "atrativos": [{"nome": "Sete Cidades", "descricao": "Trilha"}],
        "dicas_destino": "Leve água.",
    }
    storage.add_for_user(str(user["id"]), trip, user)
    foreign = {**trip, "id": "viagem-alheia"}
    storage.add_for_user(
        "visitante_outro", foreign, {"id": "visitante_outro", "tipo": "visitante"}
    )
    pedido.pop("itinerary")
    for trip_id in ("viagem-alheia", "nao-existe"):
        assert client.post(URL, json={**pedido, "trip_id": trip_id}).status_code == 404
    assert captured == []
    response = client.post(URL, json={**pedido, "trip_id": "minha-viagem"})
    assert response.status_code == 202
    itinerary = captured[0]["itinerary"]
    assert itinerary["distance_km"] == 165.4
    assert itinerary["duration_min"] == 140
    assert itinerary["summary"] == "Leve água."
    assert itinerary["days"][0]["activities"][0]["title"] == "Sete Cidades"
    assert "origin=Teresina" in itinerary["map_url"]


def test_cota_por_sessao_e_expiracao(
    cliente: Any, pedido: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, captured = cliente
    now = 10000.0
    monkeypatch.setattr(despacho, "monotonic", lambda: now)
    for _ in range(5):
        assert client.post(URL, json=pedido).status_code == 202
    assert client.post(URL, json=pedido).status_code == 429
    assert len(captured) == 5
    # Uma nova sessão possui sua própria cota, sem reutilizar a anterior.
    assert client.post("/api/v1/auth/visitor").status_code == 200
    assert client.post(URL, json=pedido).status_code == 202
    now += 3601
    assert client.post(URL, json=pedido).status_code == 202


def test_conversao_sem_rota_nao_inventa_metricas() -> None:
    itinerary = viagem_para_itinerary(
        {"id": "x", "origem": "A", "destino": "B", "percurso": {"tempo": "N/D"}}
    )
    assert itinerary.distance_km is None
    assert itinerary.duration_min is None


@pytest.mark.asyncio
async def test_http_202_entregue_antes_do_publicador_de_cinco_segundos(
    pedido: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # ASGI direto observa a entrega na rede; TestClient aguarda BackgroundTasks.
    test_app = FastAPI()
    test_app.add_middleware(SessionMiddleware, secret_key="test-only")
    test_app.include_router(despacho.router)

    from fastapi import Request

    def usuario_com_sessao(request: Request) -> dict[str, Any]:
        request.session["session_id"] = "latencia"
        return {"id": "visitante_teste"}

    test_app.dependency_overrides[get_current_user] = usuario_com_sessao
    test_app.dependency_overrides[get_storage] = lambda: None
    finished = asyncio.Event()
    delivered = asyncio.Event()
    started = asyncio.Event()
    response_messages: list[dict[str, Any]] = []

    async def lento(path: str, payload: dict[str, Any]) -> None:
        started.set()
        await asyncio.sleep(5)
        finished.set()

    monkeypatch.setattr(despacho, "publicar_evento", lento)
    body = json.dumps(pedido).encode()
    consumed = False

    async def receive() -> dict[str, Any]:
        nonlocal consumed
        if not consumed:
            consumed = True
            return {"type": "http.request", "body": body, "more_body": False}
        await asyncio.Event().wait()
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        response_messages.append(dict(message))
        if message["type"] == "http.response.body" and not message.get(
            "more_body", False
        ):
            delivered.set()

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": URL,
        "raw_path": URL.encode(),
        "query_string": b"",
        "headers": [(b"content-type", b"application/json")],
        "client": ("127.0.0.1", 1),
        "server": ("test", 80),
    }
    despacho.limpar_rate_limit_despacho()
    before = perf_counter()
    task = asyncio.create_task(test_app(scope, receive, send))
    try:
        await asyncio.wait_for(delivered.wait(), timeout=1)
        assert perf_counter() - before < 1
        assert response_messages[0]["status"] == 202
        await asyncio.wait_for(started.wait(), timeout=1)
        assert not finished.is_set()
        await task
        assert finished.is_set()
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        despacho.limpar_rate_limit_despacho()


def test_saved_guide_is_complete_and_not_duplicated():
    guide = "📍 Pontos turísticos\n" + "História e cultura local. " * 30 + "\n🍽️ Culinária\nQueijos artesanais completos.\n💡 Dica de ouro\nConfirme a previsão."
    itinerary = viagem_para_itinerary({"id":"complete","origem":"Abadiânia - GO","destino":"Abaeté - MG","dicas_destino":guide})
    assert len(guide) > 500
    assert itinerary.summary == guide
    assert itinerary.days[0].activities == []


def test_saved_attraction_description_is_not_truncated():
    description = "Descrição da visita. " * 30 + "Final preservado."
    itinerary = viagem_para_itinerary({"id":"full","origem":"A","destino":"B","atrativos":[{"nome":"Museu","descricao":description}]})
    assert itinerary.days[0].activities[0].description == description


@pytest.mark.parametrize("field", ["summary", "description"])
def test_dispatch_long_text_boundaries(cliente: Any, pedido: dict[str, Any], field: str) -> None:
    client, _, captured = cliente
    target = pedido["itinerary"] if field == "summary" else pedido["itinerary"]["days"][0]["activities"][0]
    target[field] = "😀" * 20_000
    assert client.post(URL, json=pedido).status_code == 202
    assert captured
    target[field] += "a"
    assert client.post(URL, json=pedido).status_code == 422


def test_saved_texts_are_bounded_before_event_creation() -> None:
    itinerary = viagem_para_itinerary({
        "id": "bounded", "origem": "A", "destino": "B",
        "dicas_destino": "g" * 20_001,
        "atrativos": [{"nome": "Museu", "descricao": "d" * 20_001}],
    })
    assert itinerary.summary == "g" * 20_000
    assert itinerary.days[0].activities[0].description == "d" * 20_000
