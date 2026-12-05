"""Testes unitários e de contrato para resolução de idioma com Accept-Language (T0005 / #13a)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.main import app
from app.routers.chat import obter_idioma_requisicao
from app.schemas.events import (
    DISPATCH_EVENT_EXAMPLE,
    DLQ_EVENT_EXAMPLE,
    WEATHER_REQUEST_EXAMPLE,
    DispatchEvent,
    DlqEvent,
    WeatherRequest,
)
from app.services.events import resolver_idioma_seguro
from app.services.guide import (
    _montar_instrucoes_guia,
    _validated_guide,
    fallback_guide_with_diagnostics,
    montar_instrucao_idioma_chat,
)
from app.services.idioma import (
    IDIOMA_PADRAO,
    IDIOMAS_ACEITOS,
    MAX_ACCEPT_LANGUAGE_BYTES,
    instrucao_idioma_prompt,
    resolver_idioma,
)


@pytest.mark.parametrize("codigo", IDIOMAS_ACEITOS)
def test_resolver_idioma_aceita_os_oito_codigos_do_contrato(codigo: str) -> None:
    assert resolver_idioma(codigo) == codigo
    assert resolver_idioma(f"  {codigo}  ") == codigo
    assert resolver_idioma(codigo.lower()) == codigo
    assert resolver_idioma(codigo.upper()) == codigo


def test_resolver_idioma_le_apenas_o_primeiro_valor_e_ignora_q_valido() -> None:
    assert resolver_idioma("en;q=0.9, pt-BR;q=0.8") == "en"
    assert resolver_idioma("ar, en;q=0.8") == "ar"
    assert resolver_idioma("zh-CN;q=1.0, fr;q=0.5") == "zh-CN"
    # Se o primeiro código não está na lista, não faz fallback para o segundo: cai em pt-BR.
    assert resolver_idioma("de, en;q=0.9") == IDIOMA_PADRAO
    assert resolver_idioma("it;q=0.9, es;q=0.8") == IDIOMA_PADRAO


@pytest.mark.parametrize(
    "entrada_invalida",
    [
        None,
        "",
        "   ",
        "*",
        "*;q=0.8",
        ",en",
        ";q=0.9",
        "de",
        "it-IT",
        "en-US",
        "pt",
        "pt-PT",
        "zh-TW",
        "en;q=0",
        "en;q=0.0",
        "en;q=0.000",
        "en;q=-0.5",
        "en;q=1.1",
        "en;q=abc",
        "en; invalid",
        "en;q=",
        "en;foo=bar",
        "pt-BR;level=1",
    ],
)
def test_resolver_idioma_retorna_pt_br_para_desconhecido_vazio_ou_q_zero(
    entrada_invalida: str | None,
) -> None:
    assert resolver_idioma(entrada_invalida) == IDIOMA_PADRAO
    assert resolver_idioma_seguro(entrada_invalida) == IDIOMA_PADRAO


def test_resolver_idioma_respeita_limite_de_128_bytes() -> None:
    exato_128 = "en," + ("a" * (MAX_ACCEPT_LANGUAGE_BYTES - 3))
    assert len(exato_128.encode("utf-8")) == MAX_ACCEPT_LANGUAGE_BYTES
    assert resolver_idioma(exato_128) == "en"

    acima_128 = exato_128 + "a"
    assert len(acima_128.encode("utf-8")) == MAX_ACCEPT_LANGUAGE_BYTES + 1
    assert resolver_idioma(acima_128) == IDIOMA_PADRAO

    multibyte_acima_128 = "en," + ("á" * 63)  # 3 + 126 = 129 bytes em UTF-8
    assert len(multibyte_acima_128.encode("utf-8")) == 129
    assert resolver_idioma(multibyte_acima_128) == IDIOMA_PADRAO


@pytest.mark.parametrize("idioma", ["pt-BR", "en", "ar", "hi"])
def test_prompt_preserva_nomes_proprios_sem_traducao_em_multiplos_idiomas(
    idioma: str,
) -> None:
    instrucao = instrucao_idioma_prompt(idioma)
    assert f"código {idioma}" in instrucao
    assert "Parque Nacional de Sete Cidades" in instrucao
    assert "Cachoeira do Urubu" in instrucao
    assert "Maria Isabel" in instrucao
    assert montar_instrucao_idioma_chat(idioma) == instrucao


def test_router_chat_extrai_accept_language_e_repassa_ao_prompt() -> None:
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/chat/mensagens",
        "headers": [(b"accept-language", b"en")],
    }
    request = Request(scope)
    idioma = obter_idioma_requisicao(request)
    assert idioma == "en"

    instrucao = montar_instrucao_idioma_chat(idioma)
    assert "código en" in instrucao
    assert "Parque Nacional de Sete Cidades" in instrucao
    assert "Cachoeira do Urubu" in instrucao


@pytest.mark.parametrize("codigo", IDIOMAS_ACEITOS)
def test_eventos_n8n_aceitam_language_resolvido_por_resolver_idioma(
    codigo: str,
) -> None:
    idioma = resolver_idioma(codigo)

    dlq = DlqEvent.model_validate(
        {
            **DLQ_EVENT_EXAMPLE,
            "request": {**DLQ_EVENT_EXAMPLE["request"], "language": idioma},
        }
    )
    assert dlq.request.language == codigo

    dispatch = DispatchEvent.model_validate(
        {**DISPATCH_EVENT_EXAMPLE, "language": idioma}
    )
    assert dispatch.language == codigo

    weather = WeatherRequest.model_validate(
        {**WEATHER_REQUEST_EXAMPLE, "language": idioma}
    )
    assert weather.language == codigo


@pytest.mark.parametrize("codigo", IDIOMAS_ACEITOS)
def test_fallback_guide_responde_nos_oito_idiomas_do_contrato(codigo: str) -> None:
    texto, diag = fallback_guide_with_diagnostics("Piripiri - PI", "chave_ausente", codigo)
    assert diag["fallback_utilizado"] is True
    assert "Piripiri - PI" in texto
    assert "📍 " in texto
    assert "🍽️ " in texto
    assert "💡 " in texto
    if codigo != "pt-BR":
        assert "Guia de contingência" not in texto
        assert "Pontos turísticos" not in texto


def test_validated_guide_aceita_secoes_em_ingles_e_arabe_sem_cair_em_fallback() -> None:
    instrucao_en = _montar_instrucoes_guia("en")
    assert "código en" in instrucao_en
    assert "📍 Attractions" in instrucao_en

    guia_en = (
        "📍 Attractions\n"
        "Visit Parque Nacional de Sete Cidades and Cachoeira do Urubu.\n\n"
        "🍽️ Cuisine\n"
        "Try Maria Isabel at local restaurants.\n\n"
        "💡 Golden tip\n"
        "Wear light clothes for warm weather."
    )
    assert _validated_guide(guia_en, "en") == guia_en

    guia_ar = (
        "📍 المعالم السياحية\n"
        "قم بزيارة Parque Nacional de Sete Cidades و Cachoeira do Urubu.\n\n"
        "🍽️ المأكولات المحلية\n"
        "تذوق طبق Maria Isabel المحلي.\n\n"
        "💡 نصيحة ذهبية\n"
        "ارتدِ ملابس خفيفة ومناسبة للطقس الدافئ."
    )
    assert _validated_guide(guia_ar, "ar") == guia_ar


def test_stream_guia_aplica_accept_language_no_fallback_e_no_gemini(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers import streaming as streaming_router
    from app.services import guide as guide_service

    monkeypatch.setattr(
        streaming_router,
        "get_settings",
        lambda: SimpleNamespace(gemini_api_key="", gemini_timeout_seconds=5.0),
    )

    with TestClient(app) as client:
        assert client.post("/api/v1/auth/visitor").status_code == 200

        resp_en = client.post(
            "/api/v1/roteiros/stream-guia",
            json={"destino": "Piripiri - PI"},
            headers={"Accept-Language": "en"},
        )
        assert resp_en.status_code == 200
        assert "Contingency guide for Piripiri - PI" in resp_en.text
        assert "📍 Attractions" in resp_en.text

        resp_ar = client.post(
            "/api/v1/roteiros/stream-guia",
            json={"destino": "Piripiri - PI"},
            headers={"Accept-Language": "ar"},
        )
        assert resp_ar.status_code == 200
        assert "دليل احتياطي لوجهة Piripiri - PI" in resp_ar.text
        assert "📍 المعالم السياحية" in resp_ar.text

    idiomas_recebidos: list[str | None] = []

    async def fake_chunks(
        destination: str,
        api_key: str,
        timeout_seconds: float,
        context: dict[str, object] | None,
        accept_language: str | None = None,
    ):
        idiomas_recebidos.append(accept_language)
        yield (
            "📍 Attractions\n"
            "Explore Parque Nacional de Sete Cidades.\n\n"
            "🍽️ Cuisine\n"
            "Taste Maria Isabel.\n\n"
            "💡 Golden tip\n"
            "Carry water."
        )

    monkeypatch.setattr(
        streaming_router,
        "get_settings",
        lambda: SimpleNamespace(gemini_api_key="fake-key-test", gemini_timeout_seconds=5.0),
    )
    monkeypatch.setattr(guide_service, "_request_guide_chunks", fake_chunks)

    with TestClient(app) as client:
        assert client.post("/api/v1/auth/visitor").status_code == 200
        resp_gemini_en = client.post(
            "/api/v1/roteiros/stream-guia",
            json={"destino": "Piripiri - PI"},
            headers={"Accept-Language": "en"},
        )
        assert resp_gemini_en.status_code == 200
        assert idiomas_recebidos == ["en"]
        assert '"fallback_utilizado": false' in resp_gemini_en.text


def test_planejar_repassa_accept_language_para_o_guia_turistico(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import trips as trips_service

    captured_languages: list[str | None] = []

    async def fake_geocode(*args: object, **kwargs: object) -> tuple[float, float, str]:
        return (-5.09, -42.80, "Teresina - PI")

    async def fake_weather(*args: object, **kwargs: object) -> dict[str, str]:
        return {
            "temperatura": "30 °C",
            "sensacao_termica": "32 °C",
            "umidade": "60%",
            "vento": "10 km/h",
            "condicao": "Céu limpo",
        }

    async def fake_route(*args: object, **kwargs: object) -> dict[str, object]:
        return {
            "distancia": "165 km",
            "distancia_km": 165.0,
            "tempo": "2h 20min de carro",
            "modal": "carro",
            "status": "disponivel",
            "motivo": None,
            "geometria": [[-5.09, -42.80], [-4.27, -41.78]],
            "alternativas": [],
        }

    async def fake_attractions(*args: object, **kwargs: object) -> tuple[list[dict[str, object]], str]:
        return [], "sem_resultados"

    async def fake_guide(
        destination: str,
        *,
        api_key: str,
        timeout_seconds: float,
        context: dict[str, object] | None = None,
        accept_language: str | None = None,
    ) -> tuple[str, dict[str, object]]:
        captured_languages.append(accept_language)
        return (
            (
                "📍 Attractions\nParque Nacional de Sete Cidades\n\n"
                "🍽️ Cuisine\nMaria Isabel\n\n"
                "💡 Golden tip\nBring water."
            ),
            {"status": "sucesso", "modelo": "gemini-3.6-flash", "fallback_utilizado": False},
        )

    monkeypatch.setattr(trips_service, "geocode", fake_geocode)
    monkeypatch.setattr(trips_service, "get_weather", fake_weather)
    monkeypatch.setattr(trips_service, "get_route", fake_route)
    monkeypatch.setattr(trips_service, "buscar_atrativos_osm", fake_attractions)
    monkeypatch.setattr(trips_service, "get_guide_with_diagnostics", fake_guide)

    with TestClient(app) as client:
        assert client.post("/api/v1/auth/visitor").status_code == 200
        resp = client.post(
            "/api/v1/roteiros/planejar",
            json={
                "origem_cidade": "Teresina",
                "origem_uf": "PI",
                "destino_cidade": "Piripiri",
                "destino_uf": "PI",
            },
            headers={"Accept-Language": "en"},
        )
        assert resp.status_code == 200
        assert captured_languages == ["en"]
        assert "📍 Attractions" in resp.json()["viagem"]["dicas_destino"]
