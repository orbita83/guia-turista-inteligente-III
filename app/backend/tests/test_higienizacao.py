"""Higienização da interface pública (#3 / T0017): sem telemetria interna e sem texto técnico."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.dependencies import get_storage
from app.core.storage import TripStorage
from app.main import app
from app.routers.trips import MENSAGEM_FALHA_GENERICA
from app.schemas.trips import (
    MENSAGEM_TEXTO_INVALIDO,
    TripCreateRequest,
    ViagemLegada,
    higienizar_texto_livre,
)

RLO = chr(0x202E)  # RIGHT-TO-LEFT OVERRIDE
ZWSP = chr(0x200B)  # ZERO WIDTH SPACE

CHAVES_TECNICAS = (
    "duracoes_etapas_ms",
    "telemetria_operacional",
    "uptime_seconds",
    "stack_trace",
    "Traceback",
    "X-Process-Time",
)

VIAGEM_SALVA: dict[str, Any] = {
    "id": "viagem-higienizada",
    "origem": "Recife - PE",
    "destino": "Natal - RN",
    "percurso": {"distancia": "290 km", "tempo": "4h", "geometria": "invalida"},
    "telemetria": {
        "duracoes_etapas_ms": {"total_servicos_ms": 812.5},
        "provedores": {"gemini": "disponivel"},
    },
}


@pytest.fixture
def storage(tmp_path) -> TripStorage:
    return TripStorage(tmp_path / "viagens.json")


@pytest.fixture
def client(storage: TripStorage) -> Iterator[TestClient]:
    app.dependency_overrides[get_storage] = lambda: storage
    with TestClient(app) as test_client:
        test_client.app.state.trip_storage = storage  # type: ignore[attr-defined]
        yield test_client
    app.dependency_overrides.clear()


def _sem_dado_tecnico(resposta: Any) -> None:
    for chave in CHAVES_TECNICAS:
        assert chave not in resposta.text, chave
        assert chave.lower() not in {nome.lower() for nome in resposta.headers}


def _usuario_visitante(client: TestClient) -> str:
    resposta = client.post("/api/v1/auth/visitor")
    assert resposta.status_code == 200
    return str(resposta.json()["usuario"]["id"])


@pytest.mark.parametrize(
    "texto",
    [
        "<b></b>",
        "javascript:alert(1)",
        "  JavaScript : alert(1)",
        "data:text/html,oi",
        RLO,
        ZWSP * 2,
        "\x00\x01\x1f\x7f",
        "<script></script>" + RLO + chr(0x07),
    ],
)
def test_texto_que_zera_ou_e_perigoso_e_rejeitado(texto: str) -> None:
    with pytest.raises(ValueError, match=MENSAGEM_TEXTO_INVALIDO):
        higienizar_texto_livre(texto, max_length=80)
    with pytest.raises(ValidationError):
        TripCreateRequest(origem_cidade=texto, destino_cidade="Salvador")


def test_texto_valido_e_limpo_sem_voltar_ao_bruto() -> None:
    payload = TripCreateRequest(
        origem_cidade=f"<i>São{RLO} Luís</i>{chr(0x07)}", destino_cidade="Teresina"
    )
    assert payload.origem_cidade == "São Luís"


@pytest.mark.parametrize("texto", ["<b></b>", "javascript:alert(1)", RLO])
def test_planejar_rejeita_texto_invalido_com_mensagem_fixa(
    client: TestClient, texto: str
) -> None:
    _usuario_visitante(client)
    resposta = client.post(
        "/api/v1/roteiros/planejar",
        json={"origem_cidade": texto, "destino_cidade": "Salvador"},
    )
    assert resposta.status_code == 422
    # Lista de erros por campo (contrato que o frontend usa em parseValidationErrors).
    erro = resposta.json()["detail"][0]
    assert erro["loc"][-1] == "origem_cidade"
    assert MENSAGEM_TEXTO_INVALIDO in erro["msg"]
    _sem_dado_tecnico(resposta)


def test_viagem_publica_remove_tempos_internos_e_mantem_conteudo() -> None:
    publica = ViagemLegada.model_validate(VIAGEM_SALVA).model_dump()
    assert publica["telemetria"] == {"provedores": {"gemini": "disponivel"}}
    assert publica["percurso"]["distancia"] == "290 km"
    assert publica["percurso"]["tempo"] == "4h"


def test_respostas_publicas_nao_expoem_telemetria_interna(
    client: TestClient, storage: TripStorage
) -> None:
    _sem_dado_tecnico(client.get("/healthz"))
    _sem_dado_tecnico(client.get("/api/v1/auth/session"))

    usuario_id = _usuario_visitante(client)
    storage.add_for_user(usuario_id, dict(VIAGEM_SALVA), {"id": usuario_id, "tipo": "visitante"})

    for rota in (
        "/api/v1/auth/session",
        "/api/v1/roteiros/minhas-viagens",
        "/api/v1/roteiros/minhas-viagens/json",
    ):
        resposta = client.get(rota)
        assert resposta.status_code == 200, rota
        _sem_dado_tecnico(resposta)

    assert client.get("/api/v1/operacao/telemetria").status_code == 404


def test_erros_422_usam_mensagem_fixa_sem_texto_tecnico(
    client: TestClient, storage: TripStorage
) -> None:
    usuario_id = _usuario_visitante(client)
    storage.add_for_user(usuario_id, dict(VIAGEM_SALVA), {"id": usuario_id, "tipo": "visitante"})

    gpx = client.get("/api/v1/roteiros/viagem-higienizada/exportar/gpx")
    assert gpx.status_code == 422
    assert gpx.json() == {"detail": MENSAGEM_FALHA_GENERICA}

    visita = client.patch(
        "/api/v1/roteiros/viagem-higienizada/visitas",
        json={"atrativo_id": "nao-catalogado", "visitado": True},
    )
    assert visita.status_code == 422
    assert visita.json() == {"detail": MENSAGEM_FALHA_GENERICA}


@pytest.mark.parametrize(
    ("campos", "campo_rejeitado"),
    [
        ({"destino": "<b></b>"}, "destino"),
        ({"destino": "javascript:alert(1)"}, "destino"),
        ({"destino": RLO}, "destino"),
        ({"destino": chr(0x07)}, "destino"),
        ({"destino": "Recife", "estilo_viagem": "<i></i>"}, "estilo_viagem"),
        ({"destino": "Recife", "atrativos": ["Marco Zero", "javascript:alert(1)"]}, 1),
        ({"destino": "Recife", "gastronomia": [ZWSP]}, 0),
    ],
)
def test_stream_guia_rejeita_texto_invalido_sem_voltar_ao_bruto(
    client: TestClient, campos: dict[str, Any], campo_rejeitado: str | int
) -> None:
    _usuario_visitante(client)
    resposta = client.post("/api/v1/roteiros/stream-guia", json=campos)
    assert resposta.status_code == 422
    erro = resposta.json()["detail"][0]
    assert erro["loc"][-1] == campo_rejeitado
    assert MENSAGEM_TEXTO_INVALIDO in erro["msg"]
    _sem_dado_tecnico(resposta)


def test_stream_guia_limpa_texto_livre_e_preserva_acentos() -> None:
    from app.schemas.streaming import GuideStreamRequest

    payload = GuideStreamRequest(
        destino=f"<i>São{RLO} Luís</i>{chr(0x07)}",
        atrativos=["Café 3 Corações — 24h", "Restaurante O'Neill & Cia"],
    )
    assert payload.destino == "São Luís"
    assert payload.atrativos == ["Café 3 Corações — 24h", "Restaurante O'Neill & Cia"]
