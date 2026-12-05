"""Regressões da issue #63: cache, espera e recuperação sem serviços reais."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest

from app.services import altimetria_service as elevation
from app.services import atrativos_osm as osm
from app.services.dispatch import viagem_para_itinerary
from app.services.provider_http import retry_after_seconds


def test_retry_after_seconds_and_http_date():
    assert retry_after_seconds("300") == 300
    assert retry_after_seconds("invalid") == 60
    assert retry_after_seconds(None) == 60
    assert retry_after_seconds("0") == 1
    seconds = retry_after_seconds(format_datetime(datetime.now(UTC) + timedelta(seconds=120)))
    assert 118 <= seconds <= 120


@pytest.mark.asyncio
async def test_elevation_cooldown_is_shared_between_routes_and_recovers(monkeypatch):
    now = 100.0
    monkeypatch.setattr(elevation.time, "monotonic", lambda: now)
    calls = 0

    def respond(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "300"})
        locations = json.loads(request.content)["locations"]
        return httpx.Response(200, json={"results": [{"elevation": 42} for _ in locations]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        first = await elevation.obter_perfil_topografico([(-5.0, -42.0), (-4.0, -41.0)], client=client)
        now += 200
        blocked = await elevation.obter_perfil_topografico([(-5.1, -42.0), (-4.1, -41.0)], client=client)
        assert first.status.value == blocked.status.value == "cota_excedida"
        assert not first.pontos and not blocked.pontos
        assert calls == 1
        now += 101
        recovered = await elevation.obter_perfil_topografico([(-5.1, -42.0), (-4.1, -41.0)], client=client)
        assert recovered.sucesso
        assert calls == 2


@pytest.mark.asyncio
async def test_elevation_reuses_valid_samples_and_expires_cache(monkeypatch):
    now = 100.0
    monkeypatch.setattr(elevation.time, "monotonic", lambda: now)
    calls = 0

    async def respond(request):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0)
        return httpx.Response(200, json={"results": [{"elevation": 42}, {"elevation": 43}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        points = [(-5.0, -42.0), (-4.0, -41.0)]
        results = await asyncio.gather(*(elevation.consultar_open_elevation(client, points) for _ in range(3)))
        assert results == [[42, 43]] * 3
        assert calls == 1
        results[0][0] = 999
        assert await elevation.consultar_open_elevation(client, points) == [42, 43]
        now += 3601
        await elevation.consultar_open_elevation(client, points)
        assert calls == 2
        await elevation.consultar_open_elevation(client, points, api_key="different-test-key")
        assert calls == 3


@pytest.mark.asyncio
async def test_elevation_timeout_does_not_poison_recovery():
    calls = 0

    def respond(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ReadTimeout("test", request=request)
        return httpx.Response(200, json={"results": [{"elevation": 42}, {"elevation": 43}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        points = [(-5.0, -42.0), (-4.0, -41.0)]
        assert not (await elevation.obter_perfil_topografico(points, client=client)).sucesso
        assert (await elevation.obter_perfil_topografico(points, client=client)).sucesso


@pytest.mark.parametrize("elements", [[], [{"type": "area", "id": 1}]])
def test_overpass_remark_is_failure_not_empty_catalog(elements):
    assert osm._parse_elements({"remark": "runtime error: timeout", "elements": elements}) == ([], "indisponivel")


@pytest.mark.asyncio
async def test_overpass_respects_retry_after_across_cities_and_recovers(monkeypatch):
    now = 100.0
    monkeypatch.setattr(osm.time, "monotonic", lambda: now)
    monkeypatch.setattr(osm, "_cache", {})
    calls = 0

    def respond(request):
        nonlocal calls
        calls += 1
        assert request.extensions["timeout"]["read"] > 5
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "300"})
        return httpx.Response(200, json={"elements": [{"type": "area", "id": 1}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        assert await osm.buscar_atrativos_osm(client, "Piripiri", "PI", {"PI": "Piauí"}) == ([], "indisponivel")
        now += 200
        assert await osm.buscar_atrativos_osm(client, "Outra", "PI", {"PI": "Piauí"}) == ([], "indisponivel")
        assert calls == 1
        now += 101
        assert await osm.buscar_atrativos_osm(client, "Piripiri", "PI", {"PI": "Piauí"}) == ([], "sem_resultados")
        assert calls == 2


def test_dispatch_preserves_partial_cost_notice_even_when_guide_is_at_limit():
    itinerary = viagem_para_itinerary({
        "id": "partial", "origem": "A", "destino": "B",
        "dicas_destino": "g" * 20_000,
        "percurso": {"custos": {"total_completo": False}},
    })
    assert itinerary.summary and len(itinerary.summary) <= 20_000
    assert itinerary.summary.endswith("o valor não é o custo final da viagem.")


def test_dispatch_does_not_label_complete_costs_as_partial():
    itinerary = viagem_para_itinerary({
        "id": "complete", "origem": "A", "destino": "B", "dicas_destino": "Guia",
        "percurso": {"custos": {"total_completo": True}},
    })
    assert itinerary.summary == "Guia"


@pytest.mark.asyncio
async def test_overpass_timeout_cache_expires_and_valid_results_are_reused(monkeypatch):
    now = 100.0
    monkeypatch.setattr(osm.time, "monotonic", lambda: now)
    monkeypatch.setattr(osm, "_cache", {})
    calls = 0

    def respond(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ReadTimeout("test", request=request)
        return httpx.Response(200, json={"elements": [
            {"type": "area", "id": 1},
            {"type": "node", "id": 10, "tags": {"name": "FIXTURE Museu", "tourism": "museum"}},
        ]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        assert await osm.buscar_atrativos_osm(client, "Piripiri", "PI", {"PI": "Piauí"}) == ([], "indisponivel")
        assert await osm.buscar_atrativos_osm(client, "Piripiri", "PI", {"PI": "Piauí"}) == ([], "indisponivel")
        assert calls == 1
        now += 121
        places, status = await osm.buscar_atrativos_osm(client, "Piripiri", "PI", {"PI": "Piauí"})
        assert status == "disponivel" and len(places) == 1
        places.clear()
        places, status = await osm.buscar_atrativos_osm(client, "Piripiri", "PI", {"PI": "Piauí"})
        assert len(places) == 1 and calls == 2
