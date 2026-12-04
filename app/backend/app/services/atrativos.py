"""Catálogo limitado de atrações já disponível na aplicação."""

import json
import unicodedata
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Any

CAPITAIS_UF: dict[str, str] = {
    "AC": "Rio Branco",
    "AL": "Maceió",
    "AP": "Macapá",
    "AM": "Manaus",
    "BA": "Salvador",
    "CE": "Fortaleza",
    "DF": "Brasília",
    "ES": "Vitória",
    "GO": "Goiânia",
    "MA": "São Luís",
    "MT": "Cuiabá",
    "MS": "Campo Grande",
    "MG": "Belo Horizonte",
    "PA": "Belém",
    "PB": "João Pessoa",
    "PR": "Curitiba",
    "PE": "Recife",
    "PI": "Teresina",
    "RJ": "Rio de Janeiro",
    "RN": "Natal",
    "RS": "Porto Alegre",
    "RO": "Porto Velho",
    "RR": "Boa Vista",
    "SC": "Florianópolis",
    "SP": "São Paulo",
    "SE": "Aracaju",
    "TO": "Palmas",
}


def _normalize(value: str) -> str:
    return "".join(
        char for char in unicodedata.normalize("NFD", value.strip().casefold())
        if not unicodedata.combining(char)
    )


@lru_cache(maxsize=1)
def _catalog() -> dict[str, Any]:
    path = Path(__file__).resolve().parent.parent / "data" / "atrativos.json"
    return json.loads(path.read_text(encoding="utf-8"))


def atrativos_por_destino(cidade: str, uf: str) -> list[dict[str, Any]]:
    """Retorna somente correspondência exata; não cria sugestões para outras cidades."""
    clean_cidade = (cidade or "").strip()
    clean_uf = (uf or "").strip().upper()
    if " - " in clean_cidade:
        part_city, _, part_uf = clean_cidade.rpartition(" - ")
        if part_city.strip():
            clean_cidade = part_city.strip()
            if not clean_uf and part_uf.strip():
                clean_uf = part_uf.strip().upper()
    elif "," in clean_cidade:
        part_city, _, part_uf = clean_cidade.rpartition(",")
        if part_city.strip():
            clean_cidade = part_city.strip()
            if not clean_uf and part_uf.strip():
                clean_uf = part_uf.strip().upper()

    wanted = _normalize(clean_cidade)
    for label, entries in _catalog().items():
        name, catalog_state = label.rsplit(" - ", 1)
        if _normalize(name) == wanted and (not clean_uf or clean_uf == catalog_state):
            return deepcopy(entries)
    return []


def enriquecer_viagem_legada(trip: dict[str, Any]) -> dict[str, Any]:
    """Filtra recomendações de outros destinos sem modificar o registro original."""
    destination = trip.get("destino")
    if not isinstance(destination, str) or not destination.strip():
        return trip
    local = atrativos_por_destino(destination, "")
    existing = trip.get("atrativos")
    regional = trip.get("atrativos_fonte") == "guia_regional"
    foreign_links = {
        item.get("linkMaps")
        for entries in _catalog().values()
        for item in entries
        if item.get("linkMaps")
    } - {item.get("linkMaps") for item in local}
    candidates = local if regional or not isinstance(existing, list) or not existing else existing
    safe = [item for item in candidates if isinstance(item, dict) and item.get("linkMaps") not in foreign_links]
    valid_ids = {item.get("id") for item in safe}
    visited = trip.get("atrativos_visitados_ids")
    result = {**trip, "atrativos": safe}
    if isinstance(visited, list):
        result["atrativos_visitados_ids"] = [item for item in visited if isinstance(item, str) and item in valid_ids]
    if safe or regional or existing:
        result["atrativos_status"] = "disponivel" if safe else "sem_resultados"
    if regional or (local and not existing):
        result["atrativos_fonte"] = "catalogo_local"
    return result
