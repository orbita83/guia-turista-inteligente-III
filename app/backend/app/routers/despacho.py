"""Despacho autenticado de roteiros em segundo plano (issue #15)."""

import logging
from datetime import UTC, datetime
from time import monotonic
from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from app.core.dependencies import get_current_user, get_storage
from app.core.storage import TripStorage
from app.schemas.despacho import RequisicaoDespacho, RespostaDespacho
from app.schemas.events import DispatchEvent
from app.services.dispatch import viagem_para_itinerary
from app.services.events import publicar_evento
from app.services.idioma import resolver_idioma
from app.services.trips import list_trips

router = APIRouter(prefix="/api/v1/despacho", tags=["despacho"])
logger = logging.getLogger(__name__)
_DESPACHOS_POR_SESSAO: dict[str, list[float]] = {}


def limpar_rate_limit_despacho() -> None:
    _DESPACHOS_POR_SESSAO.clear()


def _reservar_despacho(session_id: str) -> None:
    # Sem await entre leitura e reserva: atômico no event loop deste processo.
    now = monotonic()
    for key in list(_DESPACHOS_POR_SESSAO):
        active = [ts for ts in _DESPACHOS_POR_SESSAO[key] if now - ts < 3600]
        if active:
            _DESPACHOS_POR_SESSAO[key] = active
        else:
            del _DESPACHOS_POR_SESSAO[key]
    recent = _DESPACHOS_POR_SESSAO.setdefault(session_id, [])
    if len(recent) >= 5:
        raise HTTPException(
            429, "Limite de cinco envios por hora. Tente novamente mais tarde."
        )
    recent.append(now)


@router.post("/roteiro", status_code=202, response_model=RespostaDespacho)
async def despachar_roteiro(
    payload: RequisicaoDespacho,
    request: Request,
    background_tasks: BackgroundTasks,
    user: Annotated[dict[str, Any], Depends(get_current_user)],
    storage: Annotated[TripStorage, Depends(get_storage)],
) -> RespostaDespacho:
    itinerary = payload.itinerary
    if payload.trip_id is not None:
        trips = await run_in_threadpool(list_trips, storage, str(user["id"]))
        trip = next((item for item in trips if item.get("id") == payload.trip_id), None)
        if trip is None:
            raise HTTPException(404, "Roteiro não encontrado.")
        itinerary = viagem_para_itinerary(trip)
    assert itinerary is not None
    trace_id = getattr(request.state, "request_id", None) or uuid4().hex
    event = DispatchEvent(
        event_id=uuid4(),
        occurred_at=datetime.now(UTC),
        trace_id=trace_id,
        channel=payload.channel,
        recipient=payload.recipient,
        language=resolver_idioma(request.headers.get("accept-language")),
        itinerary=itinerary,
    )
    _reservar_despacho(str(request.session["session_id"]))
    # Destinatário e conteúdo nunca entram nos logs.
    logger.info("despacho agendado event_id=%s trace_id=%s", event.event_id, trace_id)
    background_tasks.add_task(
        publicar_evento, "turismo-despachar-roteiro", event.model_dump(mode="json")
    )
    return RespostaDespacho(trace_id=trace_id)
