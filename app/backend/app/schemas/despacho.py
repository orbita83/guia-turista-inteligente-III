"""Entrada limitada do despacho, reutilizando os modelos oficiais dos eventos."""

import math
import re
import unicodedata
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.events import MAX_ITINERARY_TEXT_LENGTH, Itinerary, Recipient


class DestinatarioDespacho(Recipient):
    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def limpar_nome(cls, value: str) -> str:
        value = re.sub(r"<[^>]*>", "", value)
        value = "".join(c for c in value if not unicodedata.category(c).startswith("C"))
        value = " ".join(value.split())
        if not value:
            raise ValueError("Informe o nome do destinatário.")
        return value


class RequisicaoDespacho(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: Literal["email", "whatsapp"]
    recipient: DestinatarioDespacho
    trip_id: str | None = Field(default=None, min_length=1, max_length=500)
    itinerary: Itinerary | None = None

    @model_validator(mode="after")
    def validar_pedido(self) -> Self:
        if (self.trip_id is None) == (self.itinerary is None):
            raise ValueError("Informe exatamente um entre trip_id e itinerary.")
        if self.channel == "email" and not self.recipient.email:
            raise ValueError("Informe um e-mail válido.")
        if self.channel == "whatsapp" and not self.recipient.phone:
            raise ValueError("Informe um telefone no formato internacional.")
        if self.itinerary is not None:
            validar_tamanho_roteiro(self.itinerary)
        return self


def validar_tamanho_roteiro(itinerary: Itinerary) -> None:
    """Limita também os textos aninhados sem modificar o contrato compartilhado."""
    if len(itinerary.days) > 30 or any(
        len(day.activities) > 20 for day in itinerary.days
    ):
        raise ValueError("O roteiro aceita até 30 dias e 20 atividades por dia.")

    def verificar(value: object, key: str = "") -> None:
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("Informe números finitos no roteiro.")
        limit = MAX_ITINERARY_TEXT_LENGTH if key in {"summary", "description"} else 500
        if isinstance(value, str) and len(value) > limit:
            raise ValueError(f"O texto {key} aceita até {limit} caracteres.")
        if isinstance(value, dict):
            for field, item in value.items():
                verificar(item, field)
        if isinstance(value, list):
            for item in value:
                verificar(item)

    verificar(itinerary.model_dump(mode="json"))


class RespostaDespacho(BaseModel):
    trace_id: str
    scheduled: Literal[True] = True
