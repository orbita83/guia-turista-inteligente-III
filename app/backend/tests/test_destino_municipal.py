from copy import deepcopy

import pytest

from app.services.atrativos import atrativos_por_destino, enriquecer_viagem_legada
from app.services.atrativos_osm import _query


@pytest.mark.parametrize("city,state,capital", [
    ("Piripiri", "PI", "Teresina"),
    ("Abaeté", "MG", "Belo Horizonte"),
    ("Cidade sem catálogo", "CE", "Fortaleza"),
])
@pytest.mark.parametrize("source", ["guia_regional", "catalogo_local", None])
def test_historico_remove_locais_de_outro_municipio(city, state, capital, source):
    foreign = atrativos_por_destino(capital, state)
    assert foreign
    original = {"destino": f"{city} - {state}", "atrativos": foreign,
                "atrativos_fonte": source, "atrativos_visitados_ids": [foreign[0]["id"]]}
    snapshot = deepcopy(original)
    result = enriquecer_viagem_legada(original)
    assert result["atrativos"] == []
    assert result["atrativos_visitados_ids"] == []
    assert result["atrativos_status"] == "sem_resultados"
    assert original == snapshot


def test_preserva_osm_local_e_catalogo_da_propria_cidade():
    local = {"id": "osm-node-1", "nome": "Local municipal", "linkMaps": "https://www.openstreetmap.org/node/1"}
    result = enriquecer_viagem_legada({
        "destino": "Piripiri - PI", "atrativos": atrativos_por_destino("Teresina", "PI") + [local],
        "atrativos_visitados_ids": ["osm-node-1", "invalido"],
    })
    assert result["atrativos"] == [local]
    assert result["atrativos_visitados_ids"] == ["osm-node-1"]
    for label in ["Teresina - PI", "teresina, pi", "Fortaleza - CE"]:
        expected = atrativos_por_destino(label, "")
        assert expected
        assert enriquecer_viagem_legada({"destino": label, "atrativos": expected})["atrativos"] == expected


def test_brasilia_fora_do_df_nao_consulta_estado_inteiro():
    query = _query("Brasília", "Minas Gerais")
    assert 'admin_level"="8"' in query
    assert 'name"="Brasília"' in query


@pytest.mark.asyncio
@pytest.mark.parametrize("city,uf", [("Piripiri", "PI"), ("Abaeté", "MG"), ("Abaiara", "CE")])
@pytest.mark.parametrize("status", ["indisponivel", "sem_resultados"])
async def test_planejamento_nao_completa_com_capital(monkeypatch, tmp_path, city, uf, status):
    import httpx

    from app.core.circuit_breaker import CircuitBreaker
    from app.core.storage import TripStorage
    from app.services import trips

    async def geocode(*args):
        return (0.0, 0.0, "")
    async def weather(*args):
        return {}
    async def route(*args):
        return {"distancia": "N/D", "tempo": "N/D"}
    async def mapped(*args, **kwargs):
        return [], status
    monkeypatch.setattr(trips, "geocode", geocode)
    monkeypatch.setattr(trips, "get_weather", weather)
    monkeypatch.setattr(trips, "get_route", route)
    monkeypatch.setattr(trips, "buscar_atrativos_osm", mapped)
    breakers = {key: CircuitBreaker(key) for key in ["weather", "route", "guide"]}
    async with httpx.AsyncClient() as client:
        result = await trips.plan_trip(
            {"origem_cidade": "Recife", "origem_uf": "PE", "destino_cidade": city, "destino_uf": uf},
            {"id": "visitante_issue56", "tipo": "visitante"}, client=client,
            storage=TripStorage(tmp_path / "trips.json"), states={uf: uf},
            gemini_api_key="", gemini_timeout_seconds=1, circuit_breakers=breakers, persist=False,
        )
    assert result["atrativos"] == atrativos_por_destino(city, uf)
    assert result["atrativos_fonte"] != "guia_regional"
    if not result["atrativos"] or status == "indisponivel":
        assert result["atrativos_status"] == status
