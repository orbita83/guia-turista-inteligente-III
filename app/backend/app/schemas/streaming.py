"""Payload da aba de guia, independente da criação de uma viagem."""
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.trips import higienizar_texto_livre

_MAX_TEXTO = 256


def _higienizar(valor: str) -> str:
    # Mesma limpeza do /planejar (#3): texto que zera ou é perigoso é rejeitado, nunca volta ao bruto.
    return higienizar_texto_livre(valor, max_length=_MAX_TEXTO)


ShortText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=_MAX_TEXTO),
    AfterValidator(_higienizar),
]


class GuideStreamRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    destino: ShortText
    dias_estadia: int | None = Field(default=None, ge=1, le=5)
    estilo_viagem: ShortText | None = None
    clima_info: dict[str, str] | None = Field(default=None, max_length=10)
    atrativos: list[ShortText] | None = Field(default=None, max_length=30)
    gastronomia: list[ShortText] | None = Field(default=None, max_length=30)
