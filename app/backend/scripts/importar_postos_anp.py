"""Importa dados da API da ANP (ou arquivos locais) para gerar o catálogo de postos.

A data disponível é a publicação da autorização, não necessariamente a data
em que ela foi concedida; é utilizada como aproximação documentada.
Por padrão consulta a API pública de revendedores da ANP por UF, valida outliers
municipais via Nominatim e mantém suporte a entradas offline e geocodificação
opcional sob demanda.
"""

import argparse
import csv
import json
import math
import re
import statistics
import sys
import time
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx

ANP_API_URL = "https://revendedoresapi.anp.gov.br/v1/combustivel"
NOMINATIM_BASE_URL = "https://nominatim.openstreetmap.org"
NOMINATIM_USER_AGENT = "guia-turista-inteligente/1.0 (catalogo-postos-anp)"
NOMINATIM_INTERVALO_SEGUNDOS = 1.0
RAIO_OUTLIER_MUNICIPIO_KM = 30.0
MIN_PONTOS_MEDIANA_MUNICIPIO = 3
CACHE_NOMINATIM_PADRAO = (
    Path.home() / ".cache" / "guia-turista-inteligente" / "nominatim_cache.json"
)
CHAVES_MUNICIPIO_NOMINATIM = ("city", "town", "municipality", "village")
TIPOS_CENTROIDE_NOMINATIM = frozenset(
    {
        "municipality",
        "city",
        "town",
        "village",
        "administrative",
        "state",
        "county",
        "suburb",
        "neighbourhood",
        "quarter",
    }
)

PRODUTOS = {
    "GASOLINA C COMUM": "gasolina_comum",
    "GASOLINA C COMUM ADITIVADA": "gasolina_aditivada",
    "GASOLINA C PREMIUM": "gasolina_premium",
    "GASOLINA C PREMIUM ADITIVADA": "gasolina_premium_aditivada",
    "ETANOL HIDRATADO COMUM": "etanol",
    "ETANOL HIDRATADO ADITIVADO": "etanol_aditivado",
    "ÓLEO DIESEL B S10 - COMUM": "diesel_s10",
    "ÓLEO DIESEL B S10 - ADITIVADO": "diesel_s10_aditivado",
    "ÓLEO DIESEL B S500 - COMUM": "diesel_s500",
    "ÓLEO DIESEL B S500 - ADITIVADO": "diesel_s500_aditivado",
    "GÁS NATURAL VEICULAR": "gnv",
}
PRODUTOS_AVIACAO = frozenset(
    {
        "GASOLINA DE AVIAÇÃO",
        "QUEROSENE DE AVIAÇÃO (JET A-1)",
    }
)

LIMITE_LAT_BRASIL = (-33.75, 5.27)
LIMITE_LON_BRASIL = (-73.99, -34.79)
LIMITE_LAT_PIAUI = (-11.0, -2.5)
LIMITE_LON_PIAUI = (-46.5, -40.0)
RAIO_TERRA_KM = 6371.0

PREPOSICOES_MUNICIPIO = frozenset({"da", "das", "de", "do", "dos", "e"})
SAIDA = Path(__file__).resolve().parents[1] / "static/data/postos_pi.json"


@dataclass(frozen=True)
class _RegistroPreparado:
    cnpj: str
    legal_name: str
    authorized_since: str
    authorization_years: int
    fuels: list[str]
    logradouro: str
    address: str
    city: str
    municipio_norm: str
    coord: tuple[float, float] | None
    coord_manual: bool


def texto(valor: str) -> str:
    return unicodedata.normalize("NFKD", valor).encode("ascii", "ignore").decode().upper().strip()


def limpar_espacos(valor: str) -> str:
    return " ".join(valor.split())


def formatar_municipio(valor: str) -> str:
    palavras = limpar_espacos(valor).lower().split()
    return " ".join(
        p if i > 0 and p in PREPOSICOES_MUNICIPIO else p.capitalize()
        for i, p in enumerate(palavras)
    )


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * RAIO_TERRA_KM * math.asin(math.sqrt(a))


def limites_uf(uf: str) -> tuple[tuple[float, float], tuple[float, float]]:
    if uf == "PI":
        return LIMITE_LAT_PIAUI, LIMITE_LON_PIAUI
    return LIMITE_LAT_BRASIL, LIMITE_LON_BRASIL


def coordenada_valida(lat: Any, lon: Any, uf: str) -> tuple[float, float] | None:
    if isinstance(lat, bool) or isinstance(lon, bool):
        return None
    try:
        lat_f = float(str(lat).strip().replace(",", ".")) if isinstance(lat, str) else float(lat)
        lon_f = float(str(lon).strip().replace(",", ".")) if isinstance(lon, str) else float(lon)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lat_f) and math.isfinite(lon_f)):
        return None
    lim_lat, lim_lon = limites_uf(uf)
    if not (lim_lat[0] <= lat_f <= lim_lat[1] and lim_lon[0] <= lon_f <= lim_lon[1]):
        return None
    return lat_f, lon_f


def registros_api(resposta: dict[str, Any] | list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    paginas = resposta if isinstance(resposta, list) else [resposta]
    if not paginas:
        raise ValueError("nenhuma página da API fornecida")
    registros: list[dict[str, Any]] = []
    numeros: set[int] = set()
    esperado: tuple[int, int, Any, Any] | None = None
    for pagina in paginas:
        meta = pagina.get("searchPageFilter") if isinstance(pagina, dict) else None
        if not isinstance(meta, dict):
            raise TypeError("metadados inválidos na resposta da API")
        total = meta.get("totalRegistro")
        total_paginas = meta.get("totalPagina")
        numero = meta.get("numeroPagina")
        if (
            not pagina.get("succeeded")
            or type(total) is not int
            or total < 0
            or type(total_paginas) is not int
            or total_paginas < 1
            or type(numero) is not int
            or not 1 <= numero <= total_paginas
            or not isinstance(pagina.get("data"), list)
        ):
            raise ValueError("metadados inválidos na resposta da API")
        assinatura_pagina = (
            total,
            total_paginas,
            meta.get("tamanhoPagina"),
            meta.get("filtroPesquisa"),
        )
        if esperado is not None and assinatura_pagina != esperado or numero in numeros:
            raise ValueError("metadados inconsistentes ou página duplicada")
        esperado = assinatura_pagina
        numeros.add(numero)
        registros.extend(pagina["data"])
    assert esperado is not None
    if numeros != set(range(1, esperado[1] + 1)) or len(registros) != esperado[0]:
        raise ValueError("resposta incompleta da API; reúna e confira todas as páginas")
    api: dict[str, dict[str, Any]] = {}
    for registro in registros:
        cnpj = str(registro["cnpj"]).strip()
        if cnpj in api:
            raise ValueError(f"CNPJ duplicado na API: {cnpj}")
        api[cnpj] = registro
    return api


def buscar_paginas_api(client: httpx.Client, uf: str) -> list[dict[str, Any]]:
    def obter_pagina(numero: int) -> dict[str, Any]:
        resposta = client.get(ANP_API_URL, params={"uf": uf, "numeropagina": numero})
        resposta.raise_for_status()
        payload = resposta.json()
        if not isinstance(payload, dict):
            raise TypeError("resposta inesperada da API da ANP")
        return payload

    primeira = obter_pagina(1)
    paginas = [primeira]
    meta = primeira.get("searchPageFilter")
    if isinstance(meta, dict):
        total_paginas = meta.get("totalPagina")
        if type(total_paginas) is int and total_paginas > 1:
            for numero in range(2, total_paginas + 1):
                paginas.append(obter_pagina(numero))
    return paginas


def cnpj_valido(cnpj: str) -> bool:
    if not re.fullmatch(r"\d{14}", cnpj) or len(set(cnpj)) == 1:
        return False
    for tamanho, pesos in (
        (12, (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)),
        (13, (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)),
    ):
        resto = sum(int(n) * p for n, p in zip(cnpj[:tamanho], pesos)) % 11
        if int(cnpj[tamanho]) != (0 if resto < 2 else 11 - resto):
            return False
    return True


def _formatar_cnpj(cnpj: str) -> str:
    return f"{cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}"


def _normalizar_municipios(valores: Sequence[str] | None) -> set[str] | None:
    if valores is None:
        return None
    municipios = {
        texto(item)
        for entrada in valores
        for item in entrada.split(",")
        if item.strip()
    }
    if not municipios:
        raise ValueError("nenhum município válido informado em --municipios")
    return municipios


def _corresponde_recorte(
    uf_registro: Any,
    municipio_registro: Any,
    uf: str,
    municipios: set[str] | None,
) -> bool:
    if str(uf_registro or "").strip().upper() != uf:
        return False
    return municipios is None or texto(str(municipio_registro or "")) in municipios


def _carregar_coordenadas_manuais(
    caminho: Path | None, uf: str
) -> dict[str, tuple[float, float] | None]:
    if caminho is None:
        return {}
    bruto = json.loads(caminho.read_text(encoding="utf-8"))
    if not isinstance(bruto, dict):
        raise TypeError("arquivo de coordenadas deve ser um objeto JSON")
    mapa: dict[str, tuple[float, float] | None] = {}
    for cnpj_bruto, valor in bruto.items():
        cnpj = str(cnpj_bruto).strip()
        if not cnpj_valido(cnpj):
            raise ValueError(f"CNPJ inválido em coordenadas: {cnpj_bruto}")
        if valor is None:
            mapa[cnpj] = None
            continue
        if not isinstance(valor, list | tuple) or len(valor) != 2:
            raise ValueError(f"coordenadas inválidas para {cnpj}")
        coord = coordenada_valida(valor[0], valor[1], uf)
        if coord is None:
            raise ValueError(f"coordenadas inválidas para {cnpj}")
        mapa[cnpj] = coord
    return mapa


def _carregar_api(
    api_json: Path | None,
    client: httpx.Client,
    uf: str,
) -> dict[str, dict[str, Any]]:
    if api_json is not None:
        resposta = json.loads(api_json.read_text(encoding="utf-8"))
        return registros_api(resposta)
    return registros_api(buscar_paginas_api(client, uf))


def _carregar_csv(
    caminho: Path | None,
    uf: str,
    municipios: set[str] | None,
    cnpjs_api: set[str],
) -> dict[str, dict[str, str]]:
    if caminho is None:
        return {}
    with caminho.open(encoding="utf-8-sig", newline="") as arquivo:
        linhas = [
            linha
            for linha in csv.DictReader(arquivo, delimiter=";")
            if _corresponde_recorte(linha.get("UF"), linha.get("MUNICIPIO"), uf, municipios)
        ]
    cnpjs_csv = [linha["CNPJ"].strip() for linha in linhas]
    if len(set(cnpjs_csv)) != len(cnpjs_csv) or set(cnpjs_csv) != cnpjs_api:
        raise ValueError("CNPJs do CSV e da API não coincidem; confira downloads e datas")
    return {linha["CNPJ"].strip(): linha for linha in linhas}


def _preparar_registro(
    cnpj: str,
    dado: dict[str, Any],
    linha_csv: dict[str, str] | None,
    coord: tuple[float, float] | None,
    coord_manual: bool,
    referencia: date,
) -> _RegistroPreparado | None:
    produtos_brutos = {str(p["produto"]).strip() for p in (dado.get("produtos") or [])}
    desconhecidos = produtos_brutos - PRODUTOS.keys() - PRODUTOS_AVIACAO
    if desconhecidos:
        raise ValueError(f"produtos sem mapeamento para {cnpj}: {sorted(desconhecidos)}")
    data_pub_api = str(dado["dataPublicacao"]).strip()
    if linha_csv is not None and data_pub_api != linha_csv["DATAPUBLICACAO"].strip():
        raise ValueError(f"data inconsistente para {cnpj}")
    publicada = datetime.strptime(data_pub_api, "%d/%m/%Y").date()
    if publicada > referencia:
        raise ValueError(f"data inconsistente para {cnpj}")
    razao_bruta = linha_csv.get("RAZAOSOCIAL") if linha_csv is not None else dado.get("razaoSocial")
    if not isinstance(razao_bruta, str) or not limpar_espacos(razao_bruta):
        raise ValueError(f"razão social vazia para {cnpj}")
    fuels = sorted({PRODUTOS[p] for p in produtos_brutos if p in PRODUTOS})
    if not fuels:
        return None
    anos = (
        referencia.year
        - publicada.year
        - ((referencia.month, referencia.day) < (publicada.month, publicada.day))
    )
    if linha_csv is not None:
        logradouro_bruto = linha_csv.get("ENDERECO") or ""
        partes_endereco = (
            logradouro_bruto,
            linha_csv.get("COMPLEMENTO") or "",
            linha_csv.get("BAIRRO") or "",
        )
    else:
        logradouro_bruto = str(dado.get("endereco") or "")
        partes_endereco = (
            logradouro_bruto,
            str(dado.get("complemento") or ""),
            str(dado.get("bairro") or ""),
        )
    endereco = ", ".join(limpar_espacos(x) for x in partes_endereco if x.strip())
    municipio_bruto = str(dado["municipio"])
    return _RegistroPreparado(
        cnpj=cnpj,
        legal_name=limpar_espacos(razao_bruta),
        authorized_since=publicada.isoformat(),
        authorization_years=anos,
        fuels=fuels,
        logradouro=limpar_espacos(logradouro_bruto),
        address=endereco,
        city=formatar_municipio(municipio_bruto),
        municipio_norm=texto(municipio_bruto),
        coord=coord,
        coord_manual=coord_manual,
    )


def _identificar_outliers_municipais(registros: Sequence[_RegistroPreparado]) -> set[str]:
    por_municipio: dict[str, list[tuple[str, float, float]]] = defaultdict(list)
    por_coord: dict[tuple[float, float], list[tuple[str, str]]] = defaultdict(list)
    for reg in registros:
        if not reg.coord_manual and reg.coord is not None:
            lat, lon = reg.coord
            por_municipio[reg.municipio_norm].append((reg.cnpj, lat, lon))
            por_coord[(round(lat, 4), round(lon, 4))].append((reg.cnpj, reg.municipio_norm))

    outliers: set[str] = set()
    for itens in por_coord.values():
        if len({mun for _, mun in itens}) >= 2:
            outliers.update(cnpj for cnpj, _ in itens)

    for pontos in por_municipio.values():
        if len(pontos) == 2:
            if (
                _haversine_km(pontos[0][1], pontos[0][2], pontos[1][1], pontos[1][2])
                > RAIO_OUTLIER_MUNICIPIO_KM
            ):
                outliers.update((pontos[0][0], pontos[1][0]))
            continue
        if len(pontos) < MIN_PONTOS_MEDIANA_MUNICIPIO:
            continue
        med_lat = statistics.median(p[1] for p in pontos)
        med_lon = statistics.median(p[2] for p in pontos)
        for cnpj, lat, lon in pontos:
            if _haversine_km(lat, lon, med_lat, med_lon) > RAIO_OUTLIER_MUNICIPIO_KM:
                outliers.add(cnpj)
    return outliers


class _ClienteNominatim:
    def __init__(
        self,
        client: httpx.Client,
        cache_path: Path,
        sleep_fn: Callable[[float], None],
        clock_fn: Callable[[], float],
    ) -> None:
        self._client = client
        self._cache_path = cache_path
        self._sleep_fn = sleep_fn
        self._clock_fn = clock_fn
        self._ultimo_envio: float | None = None
        self._reverse, self._search = self._carregar_cache()

    def _carregar_cache(self) -> tuple[dict[str, list[str]], dict[str, list[float] | None]]:
        if not self._cache_path.is_file():
            return {}, {}
        try:
            bruto = json.loads(self._cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}, {}
        if not isinstance(bruto, dict):
            return {}, {}
        reverse_bruto = bruto.get("reverse")
        search_bruto = bruto.get("search")
        reverse = dict(reverse_bruto) if isinstance(reverse_bruto, dict) else {}
        search = dict(search_bruto) if isinstance(search_bruto, dict) else {}
        return reverse, search

    def _salvar_cache(self) -> None:
        self._cache_path.parent.mkdir(parents=True, exist_ok=True)
        conteudo = json.dumps(
            {"reverse": self._reverse, "search": self._search},
            ensure_ascii=False,
            indent=2,
        )
        self._cache_path.write_text(conteudo + "\n", encoding="utf-8")

    def _requisitar(self, path: str, params: dict[str, str]) -> Any:
        if self._ultimo_envio is not None:
            decorrido = self._clock_fn() - self._ultimo_envio
            restante = NOMINATIM_INTERVALO_SEGUNDOS - decorrido
            if restante > 0:
                self._sleep_fn(restante)
        try:
            resposta = self._client.get(
                f"{NOMINATIM_BASE_URL}{path}",
                params=params,
                headers={
                    "User-Agent": NOMINATIM_USER_AGENT,
                    "Accept-Language": "pt-BR",
                },
            )
        finally:
            self._ultimo_envio = self._clock_fn()
        resposta.raise_for_status()
        return resposta.json()

    @staticmethod
    def _extrair_municipios(address: Any) -> list[str]:
        if not isinstance(address, dict):
            return []
        return sorted(
            {texto(str(address[k])) for k in CHAVES_MUNICIPIO_NOMINATIM if address.get(k)}
        )

    def validar_reverso(self, lat: float, lon: float, municipio_norm: str) -> bool:
        chave = f"{lat:.6f},{lon:.6f}"
        if chave in self._reverse:
            nomes = self._reverse[chave]
        else:
            payload = self._requisitar(
                "/reverse",
                {
                    "lat": f"{lat:.6f}",
                    "lon": f"{lon:.6f}",
                    "format": "jsonv2",
                    "addressdetails": "1",
                    "zoom": "10",
                },
            )
            if not isinstance(payload, dict):
                raise TypeError("resposta inesperada do Nominatim (/reverse)")
            nomes = self._extrair_municipios(payload.get("address"))
            self._reverse[chave] = nomes
            self._salvar_cache()
        return municipio_norm in nomes

    def geocodificar_endereco(
        self, logradouro: str, cidade: str, municipio_norm: str, uf: str
    ) -> tuple[float, float] | None:
        if not logradouro.strip():
            return None
        chave = texto(f"{logradouro}|{cidade}|{uf}")
        if chave in self._search:
            guardado = self._search[chave]
            if isinstance(guardado, list) and len(guardado) == 2:
                return float(guardado[0]), float(guardado[1])
            return None

        payload = self._requisitar(
            "/search",
            {
                "q": f"{logradouro}, {cidade}, {uf}, Brasil",
                "format": "jsonv2",
                "addressdetails": "1",
                "limit": "1",
                "countrycodes": "br",
            },
        )
        if not isinstance(payload, list):
            raise TypeError("resposta inesperada do Nominatim (/search)")

        coord: tuple[float, float] | None = None
        if payload and isinstance(payload[0], dict):
            item = payload[0]
            addresstype = str(item.get("addresstype") or "").strip().lower()
            tipo = str(item.get("type") or "").strip().lower()
            if (
                addresstype not in TIPOS_CENTROIDE_NOMINATIM
                and tipo not in TIPOS_CENTROIDE_NOMINATIM
            ):
                candidata = coordenada_valida(item.get("lat"), item.get("lon"), uf)
                nomes = self._extrair_municipios(item.get("address"))
                if candidata is not None and municipio_norm in nomes:
                    coord = candidata

        self._search[chave] = [coord[0], coord[1]] if coord is not None else None
        self._salvar_cache()
        return coord


def _serializar_registro(
    reg: _RegistroPreparado, coord: tuple[float, float], referencia: date
) -> dict[str, Any]:
    return {
        "cnpj": _formatar_cnpj(reg.cnpj),
        "legal_name": reg.legal_name,
        "authorized_since": reg.authorized_since,
        "authorization_years": reg.authorization_years,
        "fuels": reg.fuels,
        "address": reg.address,
        "city": reg.city,
        "latitude": coord[0],
        "longitude": coord[1],
        "rating": None,
        "rating_source": None,
        "rating_collected_at": None,
        "data_source": "ANP",
        "data_reference_date": referencia.isoformat(),
    }


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uf", default="PI", help="Sigla da UF na consulta da ANP (padrão: PI)")
    parser.add_argument(
        "--municipios",
        nargs="+",
        default=None,
        help="Lista opcional de municípios para filtrar (aceita múltiplos valores ou separados por vírgula)",
    )
    parser.add_argument(
        "--api-json",
        type=Path,
        default=None,
        help="JSON local opcional com resposta(s) da API de combustíveis da ANP (modo offline)",
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=None,
        help="CSV completo opcional baixado da ANP para validação cruzada offline",
    )
    parser.add_argument(
        "--coordenadas",
        type=Path,
        default=None,
        help="JSON local opcional com sobrescritas de coordenadas por CNPJ (ou null para excluir)",
    )
    parser.add_argument(
        "--validar-outliers",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Valida via Nominatim reverso coordenadas > 30 km da mediana do município ou compartilhadas entre municípios (padrão: ativo)",
    )
    parser.add_argument(
        "--validar-nominatim",
        action="store_true",
        default=False,
        help="Valida via Nominatim reverso todas as coordenadas não manuais da ANP",
    )
    parser.add_argument(
        "--geocodificar-faltantes",
        action="store_true",
        default=False,
        help="Geocodifica via Nominatim os postos sem coordenada na ANP",
    )
    parser.add_argument(
        "--cache-nominatim",
        type=Path,
        default=CACHE_NOMINATIM_PADRAO,
        help="Arquivo de cache JSON em disco para respostas do Nominatim",
    )
    parser.add_argument(
        "--data-referencia",
        default=date.today().isoformat(),
        help="Data de obtenção dos dados, AAAA-MM-DD (padrão: hoje)",
    )
    parser.add_argument(
        "--saida",
        type=Path,
        default=SAIDA,
        help="Caminho do JSON de saída gerado",
    )
    return parser


def _executar(
    args: argparse.Namespace,
    client: httpx.Client,
    sleep_fn: Callable[[float], None],
    clock_fn: Callable[[], float],
) -> None:
    uf = args.uf.strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", uf):
        raise ValueError(f"UF inválida: {args.uf}")
    referencia = date.fromisoformat(args.data_referencia)
    municipios = _normalizar_municipios(args.municipios)
    coordenadas_manuais = _carregar_coordenadas_manuais(args.coordenadas, uf)

    api_bruta = _carregar_api(args.api_json, client, uf)
    for cnpj in api_bruta:
        if not cnpj_valido(cnpj):
            raise ValueError(f"CNPJ inválido: {cnpj}")

    api = {
        cnpj: dado
        for cnpj, dado in api_bruta.items()
        if _corresponde_recorte(dado.get("uf"), dado.get("municipio"), uf, municipios)
    }
    csv_por_cnpj = _carregar_csv(args.csv, uf, municipios, set(api))

    preparados: list[_RegistroPreparado] = []
    for cnpj, dado in api.items():
        coord_manual = cnpj in coordenadas_manuais
        coord = (
            coordenadas_manuais[cnpj]
            if coord_manual
            else coordenada_valida(dado.get("latitude"), dado.get("longitude"), uf)
        )
        reg = _preparar_registro(
            cnpj,
            dado,
            csv_por_cnpj.get(cnpj),
            coord,
            coord_manual,
            referencia,
        )
        if reg is not None:
            preparados.append(reg)

    outliers = _identificar_outliers_municipais(preparados) if args.validar_outliers else set()
    nominatim_instancia: _ClienteNominatim | None = None

    def obter_nominatim() -> _ClienteNominatim:
        nonlocal nominatim_instancia
        if nominatim_instancia is None:
            nominatim_instancia = _ClienteNominatim(
                client, args.cache_nominatim, sleep_fn, clock_fn
            )
        return nominatim_instancia

    saida: list[dict[str, Any]] = []
    for reg in preparados:
        coord_final = reg.coord
        if not reg.coord_manual:
            if (
                coord_final is not None
                and (args.validar_nominatim or reg.cnpj in outliers)
                and not obter_nominatim().validar_reverso(
                    coord_final[0], coord_final[1], reg.municipio_norm
                )
            ):
                coord_final = None
            elif coord_final is None and args.geocodificar_faltantes and reg.logradouro.strip():
                coord_final = obter_nominatim().geocodificar_endereco(
                    reg.logradouro, reg.city, reg.municipio_norm, uf
                )
        if coord_final is not None:
            saida.append(_serializar_registro(reg, coord_final, referencia))

    if not saida:
        raise ValueError("nenhum posto com coordenada válida; arquivo não gerado")
    args.saida.parent.mkdir(parents=True, exist_ok=True)
    args.saida.write_text(json.dumps(saida, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Consultados: {len(api)}; incluídos: {len(saida)}")


def main(
    argv: Sequence[str] | None = None,
    *,
    client: httpx.Client | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.monotonic,
) -> None:
    args = _construir_parser().parse_args(argv)
    if client is None:
        with httpx.Client(timeout=30.0) as novo_client:
            _executar(args, novo_client, sleep_fn, clock_fn)
    else:
        _executar(args, client, sleep_fn, clock_fn)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError, httpx.HTTPError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        sys.exit(1)
