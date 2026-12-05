"""Converte viagens salvas para o contrato de entrega do roteiro."""

import math
import re
from typing import Any
from urllib.parse import urlencode

from pydantic import HttpUrl

from app.schemas.events import (
    MAX_ITINERARY_TEXT_LENGTH,
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
)


def _numero(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        result = float(value)
        if math.isfinite(result) and result >= 0:
            return result
    return None


def viagem_para_itinerary(viagem: dict[str, Any]) -> Itinerary:
    """Preserva conteúdo real; não inventa horários nem atividades da viagem."""
    origin = str(viagem.get("origem", ""))[:500]
    destination = str(viagem.get("destino", ""))[:500]
    route = viagem.get("percurso") or {}
    attractions = viagem.get("atrativos") or []
    activities = [
        ItineraryActivity(
            title=str(item["nome"])[:500],
            description=str(item.get("descricao") or "").strip()[:MAX_ITINERARY_TEXT_LENGTH] or None,
        )
        for item in attractions
        if isinstance(item, dict) and item.get("nome")
    ][:19]
    guide = str(viagem.get("dicas_destino") or "").strip()
    costs = route.get("custos")
    if isinstance(costs, dict) and costs.get("total_completo") is False:
        notice = "Custos e rateio parciais: os pedágios não estão completos; o valor não é o custo final da viagem."
        if guide:
            guide = guide[:MAX_ITINERARY_TEXT_LENGTH - len(notice) - 2] + "\n\n" + notice
        else:
            guide = notice
    # O guia completo fica somente no resumo; não o duplica nas atividades.
    if not activities and not guide:
        activities = [ItineraryActivity(title=f"Visita a {destination}"[:500])]
    # A viagem legada não possui agenda por dia. Agrupa os atrativos no dia 1.
    activities = activities[:20]
    distance = _numero(route.get("distancia_km"))
    duration_seconds = _numero(route.get("duracao_s"))
    duration_min = duration_seconds / 60 if duration_seconds is not None else None
    if duration_min is None:
        match = re.fullmatch(
            r"(?:(\d+)h\s*)?(?:(\d+)\s*min)?(?: de carro)?",
            str(route.get("tempo", "")).strip(),
        )
        if match and any(match.groups()):
            duration_min = float(int(match[1] or 0) * 60 + int(match[2] or 0))
    return Itinerary(
        trip_id=str(viagem["id"]),
        title=f"Roteiro de {origin} a {destination}"[:500],
        origin=origin,
        destination=destination,
        distance_km=distance,
        duration_min=duration_min,
        summary=guide[:MAX_ITINERARY_TEXT_LENGTH] or None,
        days=[ItineraryDay(day=1, activities=activities)],
        map_url=HttpUrl(
            "https://www.google.com/maps/dir/?"
            + urlencode(
                {
                    "api": "1",
                    "origin": origin,
                    "destination": destination,
                }
            )
        ),
    )
