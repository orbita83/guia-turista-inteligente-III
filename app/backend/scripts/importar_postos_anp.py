"""Importa dados da API da ANP (ou arquivos locais) para gerar o catálogo de postos.

A data disponível é a publicação da autorização, não necessariamente a data
em que ela foi concedida; é utilizada como aproximação documentada.
Por padrão consulta a API pública de revendedores da ANP por UF, mantendo
suporte opcional a entradas offline (--api-json, --csv e --coordenadas).
"""

import argparse
import csv
import json
import math
import re
import sys
import unicodedata
from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx

ANP_API_URL = "https://revendedoresapi.anp.gov.br/v1/combustivel"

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

PREPOSICOES_MUNICIPIO = frozenset({"da", "das", "de", "do", "dos", "e"})
SAIDA = Path(__file__).resolve().parents[1] / "static/data/postos_pi.json"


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
    client: httpx.Client | None,
    uf: str,
) -> dict[str, dict[str, Any]]:
    if api_json is not None:
        resposta = json.loads(api_json.read_text(encoding="utf-8"))
        return registros_api(resposta)
    if client is None:
        with httpx.Client(timeout=30.0) as novo_client:
            paginas = buscar_paginas_api(novo_client, uf)
    else:
        paginas = buscar_paginas_api(client, uf)
    return registros_api(paginas)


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


def _construir_registro(
    cnpj: str,
    dado: dict[str, Any],
    linha_csv: dict[str, str] | None,
    coord: tuple[float, float] | None,
    referencia: date,
) -> dict[str, Any] | None:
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
    if not fuels or coord is None:
        return None
    lat, lon = coord
    anos = (
        referencia.year
        - publicada.year
        - ((referencia.month, referencia.day) < (publicada.month, publicada.day))
    )
    if linha_csv is not None:
        partes_endereco = (
            linha_csv.get("ENDERECO") or "",
            linha_csv.get("COMPLEMENTO") or "",
            linha_csv.get("BAIRRO") or "",
        )
    else:
        partes_endereco = (
            str(dado.get("endereco") or ""),
            str(dado.get("complemento") or ""),
            str(dado.get("bairro") or ""),
        )
    endereco = ", ".join(limpar_espacos(x) for x in partes_endereco if x.strip())
    return {
        "cnpj": _formatar_cnpj(cnpj),
        "legal_name": limpar_espacos(razao_bruta),
        "authorized_since": publicada.isoformat(),
        "authorization_years": anos,
        "fuels": fuels,
        "address": endereco,
        "city": formatar_municipio(str(dado["municipio"])),
        "latitude": lat,
        "longitude": lon,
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


def main(argv: Sequence[str] | None = None, *, client: httpx.Client | None = None) -> None:
    args = _construir_parser().parse_args(argv)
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

    saida: list[dict[str, Any]] = []
    for cnpj, dado in api.items():
        if cnpj in coordenadas_manuais:
            coord = coordenadas_manuais[cnpj]
        else:
            coord = coordenada_valida(dado.get("latitude"), dado.get("longitude"), uf)
        registro = _construir_registro(
            cnpj,
            dado,
            csv_por_cnpj.get(cnpj),
            coord,
            referencia,
        )
        if registro is not None:
            saida.append(registro)

    if not saida:
        raise ValueError("nenhum posto com coordenada válida; arquivo não gerado")
    args.saida.parent.mkdir(parents=True, exist_ok=True)
    args.saida.write_text(json.dumps(saida, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Consultados: {len(api)}; incluídos: {len(saida)}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError, httpx.HTTPError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        sys.exit(1)
