"""Contratos HTTP de viagens e parâmetros de planejamento."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_serializer,
    model_validator,
)

from app.schemas.roteiros import ParametrosVeiculo
from app.services.trips import sanitize_input

UFS_BRASIL: frozenset[str] = frozenset(
    {
        "AC",
        "AL",
        "AP",
        "AM",
        "BA",
        "CE",
        "DF",
        "ES",
        "GO",
        "MA",
        "MT",
        "MS",
        "MG",
        "PA",
        "PB",
        "PR",
        "PE",
        "PI",
        "RJ",
        "RN",
        "RS",
        "RO",
        "RR",
        "SC",
        "SP",
        "SE",
        "TO",
    }
)

LIMITE_CIDADE = 80


def _normalizar_uf(valor: object) -> object:
    if not isinstance(valor, str):
        return valor
    uf = valor.strip().upper()
    if not uf:
        return ""
    if uf not in UFS_BRASIL:
        raise ValueError(
            f"UF inválida: {valor!r}. Informe uma das 27 siglas brasileiras válidas."
        )
    return uf


MENSAGEM_TEXTO_INVALIDO = "Informe um texto válido, sem marcação ou caracteres de controle."
_CONTROLES_BIDI_E_INVISIVEIS = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")
_ESQUEMA_PERIGOSO = re.compile(r"^\s*(?:javascript|vbscript|data)\s*:", re.IGNORECASE)


def higienizar_texto_livre(valor: str, max_length: int) -> str:
    """Limpa texto livre do usuário; se nada útil sobrar, rejeita em vez de usar o bruto (#3)."""
    sem_invisiveis = _CONTROLES_BIDI_E_INVISIVEIS.sub("", valor)
    texto = sanitize_input(sem_invisiveis, max_length=max_length)
    if not texto or _ESQUEMA_PERIGOSO.match(texto):
        raise ValueError(MENSAGEM_TEXTO_INVALIDO)
    return texto


def _normalizar_cidade(valor: object) -> object:
    if not isinstance(valor, str):
        return valor
    cidade = valor.strip()
    if not cidade:
        raise ValueError("O nome da cidade não pode ser vazio ou conter apenas espaços.")
    # Sem truncar: o limite de tamanho do Field continua rejeitando texto longo.
    return higienizar_texto_livre(cidade, max_length=len(cidade))


class TripCreateRequest(BaseModel):
    """Entrada do planejamento, preservando UFs opcionais por compatibilidade."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "origem_cidade": "Recife",
                    "origem_uf": "PE",
                    "destino_cidade": "Salvador",
                    "destino_uf": "BA",
                }
            ]
        }
    )

    origem_cidade: str = Field(
        ...,
        min_length=1,
        max_length=LIMITE_CIDADE,
        description="Nome da cidade de origem, com acentos preservados",
    )
    origem_uf: str = Field(
        default="",
        max_length=2,
        description="Sigla da UF de origem; vazio mantém compatibilidade legada",
    )
    destino_cidade: str = Field(
        ...,
        min_length=1,
        max_length=LIMITE_CIDADE,
        description="Nome da cidade de destino, com acentos preservados",
    )
    destino_uf: str = Field(
        default="",
        max_length=2,
        description="Sigla da UF de destino; vazio mantém compatibilidade legada",
    )
    duracao_dias: int | None = Field(default=None, ge=1, le=5, strict=True)
    perfis: list[Literal['cultural', 'gastronomico', 'ecoturismo-aventura', 'familia', 'economico']] | None = Field(default=None, min_length=1, max_length=5)
    propulsao: Literal['combustao', 'eletrico'] | None = None
    consumo_km_l: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    capacidade_tanque_l: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    preco_combustivel_l: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    eficiencia_km_kwh: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    capacidade_bateria_kwh: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    preco_energia_kwh: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    passageiros: int | None = Field(default=None, ge=1, le=8, strict=True)

    @model_validator(mode='after')
    def validar_veiculo(self) -> TripCreateRequest:
        names = ('propulsao', 'consumo_km_l', 'capacidade_tanque_l', 'preco_combustivel_l', 'eficiencia_km_kwh', 'capacidade_bateria_kwh', 'preco_energia_kwh')
        if any(getattr(self, name) is not None for name in names):
            if self.propulsao is None:
                raise ValueError('Informe a propulsão do veículo.')
            ParametrosVeiculo.model_validate({name: getattr(self, name) for name in names})
        return self

    @field_validator("origem_uf", "destino_uf", mode="before")
    @classmethod
    def validar_uf(cls, valor: object) -> object:
        return _normalizar_uf(valor)

    @field_validator("origem_cidade", "destino_cidade", mode="before")
    @classmethod
    def validar_cidade(cls, valor: object) -> object:
        return _normalizar_cidade(valor)


class ModeloViagemLegado(BaseModel):
    """Base tolerante para leitura de viagens antigas, preservando campos extras."""

    model_config = ConfigDict(extra="allow")

    @model_serializer(mode="wrap")
    def serializar_campos_informados(self, handler: Any) -> dict[str, Any]:
        dados = handler(self)
        extras = set(self.__pydantic_extra__ or {})
        return {
            chave: valor
            for chave, valor in dados.items()
            if chave in self.model_fields_set or chave in extras
        }


class ClimaViagem(ModeloViagemLegado):
    temperatura: str | None = None
    umidade: str | None = None
    vento: str | None = None


class PercursoViagem(ModeloViagemLegado):
    distancia: str | None = None
    tempo: str | None = None


class ViagemLegada(ModeloViagemLegado):
    """Formato histórico de viagem, mantendo campos adicionais sem perda."""

    id: str
    criado_em: str | None = None
    origem: str | None = None
    destino: str | None = None
    clima: ClimaViagem | None = None
    percurso: PercursoViagem | None = None
    dicas_destino: str | None = None
    diagnostico_ia: dict[str, Any] | None = None

    @model_serializer(mode="wrap")
    def serializar_sem_telemetria_interna(self, handler: Any) -> dict[str, Any]:
        """Mantém só campos informados e remove tempos internos por etapa da resposta pública (#3).

        O estado dos provedores (`telemetria.provedores`) continua: é conteúdo exibido ao usuário.
        """
        dados = handler(self)
        extras = set(self.__pydantic_extra__ or {})
        publicos = {
            chave: valor
            for chave, valor in dados.items()
            if chave in self.model_fields_set or chave in extras
        }
        telemetria = publicos.get("telemetria")
        if isinstance(telemetria, dict):
            publicos["telemetria"] = {
                chave: valor
                for chave, valor in telemetria.items()
                if chave == "provedores"
            }
        return publicos


class TripCreateResponse(BaseModel):
    viagem: ViagemLegada
    aviso: str | None = None


class TripListResponse(BaseModel):
    viagens: list[ViagemLegada]
