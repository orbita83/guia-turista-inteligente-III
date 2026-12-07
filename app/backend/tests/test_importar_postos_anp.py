"""Testes de CLI do importador estadual de postos ANP."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import TypeAdapter

from app.schemas.postos import PostoCatalogo
from scripts import importar_postos_anp

CATALOGO_ADAPTER = TypeAdapter(list[PostoCatalogo])


def _registro_api(
    *,
    cnpj: str,
    razao_social: str | None = "POSTO TESTE LTDA",
    municipio: str = "PIRIPIRI",
    uf: str = "PI",
    data_publicacao: str = "10/05/2020",
    endereco: str = "BR 343 KM 180",
    complemento: str = "",
    bairro: str = "CENTRO",
    latitude: str | float | bool | None = "-4.2820",
    longitude: str | float | bool | None = "-41.7774",
    produtos: list[str] | None = None,
) -> dict[str, Any]:
    lista_produtos = ["GASOLINA C COMUM", "ÓLEO DIESEL B S10 - COMUM"] if produtos is None else produtos
    return {
        "cnpj": cnpj,
        "razaoSocial": razao_social,
        "dataPublicacao": data_publicacao,
        "endereco": endereco,
        "complemento": complemento,
        "bairro": bairro,
        "municipio": municipio,
        "uf": uf,
        "latitude": latitude,
        "longitude": longitude,
        "produtos": [{"produto": nome} for nome in lista_produtos],
    }


def _pagina_api(
    registros: list[dict[str, Any]],
    *,
    numero_pagina: int = 1,
    total_paginas: int = 1,
    total_registros: int | None = None,
    tamanho_pagina: int = 5000,
    filtro: str = "",
) -> dict[str, Any]:
    return {
        "succeeded": True,
        "searchPageFilter": {
            "filtroPesquisa": filtro,
            "numeroPagina": numero_pagina,
            "tamanhoPagina": tamanho_pagina,
            "totalRegistro": len(registros) if total_registros is None else total_registros,
            "totalPagina": total_paginas,
        },
        "data": registros,
    }


def _client_fixo(payload: dict[str, Any]) -> httpx.Client:
    return httpx.Client(
        transport=httpx.MockTransport(lambda _request: httpx.Response(200, json=payload))
    )


def _escrever_csv(caminho: Path, linhas: list[dict[str, str]]) -> None:
    colunas = [
        "UF",
        "MUNICIPIO",
        "CNPJ",
        "RAZAOSOCIAL",
        "ENDERECO",
        "COMPLEMENTO",
        "BAIRRO",
        "DATAPUBLICACAO",
    ]
    corpo = [";".join(colunas)]
    for linha in linhas:
        corpo.append(";".join(linha.get(col, "") for col in colunas))
    caminho.write_text("\n".join(corpo) + "\n", encoding="utf-8-sig")


def test_importacao_padrao_api_paginada_por_uf(tmp_path: Path) -> None:
    chamadas: list[tuple[str | None, str | None]] = []
    paginas = {
        "1": _pagina_api(
            [
                _registro_api(
                    cnpj="10000001000190",
                    razao_social="POSTO  RODOVIA   UM LTDA",
                    municipio="PIRIPIRI",
                    data_publicacao="10/05/2020",
                    latitude="-4.2820",
                    longitude="-41.7774",
                )
            ],
            numero_pagina=1,
            total_paginas=2,
            total_registros=2,
        ),
        "2": _pagina_api(
            [
                _registro_api(
                    cnpj="10000002000134",
                    razao_social="POSTO CAMPO MAIOR LTDA",
                    municipio="CAMPO MAIOR",
                    data_publicacao="01/12/2021",
                    latitude=-4.8337,
                    longitude=-42.1646,
                    produtos=["ETANOL HIDRATADO COMUM"],
                )
            ],
            numero_pagina=2,
            total_paginas=2,
            total_registros=2,
        ),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/combustivel"
        uf = request.url.params.get("uf")
        pagina = request.url.params.get("numeropagina")
        chamadas.append((uf, pagina))
        assert pagina in paginas
        return httpx.Response(200, json=paginas[pagina])

    saida = tmp_path / "postos_pi.json"
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        importar_postos_anp.main(
            ["--saida", str(saida), "--data-referencia", "2026-12-05"],
            client=client,
        )

    assert chamadas == [("PI", "1"), ("PI", "2")]
    bruto = json.loads(saida.read_text(encoding="utf-8"))
    assert len(bruto) == 2
    validados = CATALOGO_ADAPTER.validate_python(bruto)
    assert [p.cnpj for p in validados] == ["10.000.001/0001-90", "10.000.002/0001-34"]
    assert bruto[0]["legal_name"] == "POSTO RODOVIA UM LTDA"
    assert bruto[0]["city"] == "Piripiri"
    assert bruto[1]["city"] == "Campo Maior"
    assert bruto[0]["authorized_since"] == "2020-05-10"
    assert bruto[0]["authorization_years"] == 6
    assert bruto[0]["fuels"] == ["diesel_s10", "gasolina_comum"]
    assert bruto[0]["rating"] is None
    assert bruto[0]["rating_source"] is None
    assert bruto[0]["rating_collected_at"] is None
    assert bruto[0]["data_source"] == "ANP"
    assert {item["data_reference_date"] for item in bruto} == {"2026-12-05"}


@pytest.mark.parametrize(
    "paginas_por_numero",
    [
        # Página 2 faltando registro prometido em totalRegistro
        {
            "1": _pagina_api(
                [_registro_api(cnpj="10000001000190")],
                numero_pagina=1,
                total_paginas=2,
                total_registros=2,
            ),
            "2": _pagina_api(
                [],
                numero_pagina=2,
                total_paginas=2,
                total_registros=2,
            ),
        },
        # Metadados inconsistentes entre páginas
        {
            "1": _pagina_api(
                [_registro_api(cnpj="10000001000190")],
                numero_pagina=1,
                total_paginas=2,
                total_registros=2,
                tamanho_pagina=5000,
            ),
            "2": _pagina_api(
                [_registro_api(cnpj="10000002000134")],
                numero_pagina=2,
                total_paginas=2,
                total_registros=2,
                tamanho_pagina=100,
            ),
        },
        # CNPJ duplicado entre páginas
        {
            "1": _pagina_api(
                [_registro_api(cnpj="10000001000190")],
                numero_pagina=1,
                total_paginas=2,
                total_registros=2,
            ),
            "2": _pagina_api(
                [_registro_api(cnpj="10000001000190")],
                numero_pagina=2,
                total_paginas=2,
                total_registros=2,
            ),
        },
        # CNPJ inválido
        {
            "1": _pagina_api(
                [_registro_api(cnpj="12345678000199")],
                numero_pagina=1,
                total_paginas=1,
                total_registros=1,
            ),
        },
        # Campos de paginação obrigatórios ausentes (totalPagina)
        {
            "1": {
                "succeeded": True,
                "searchPageFilter": {
                    "filtroPesquisa": "",
                    "numeroPagina": 1,
                    "tamanhoPagina": 5000,
                    "totalRegistro": 1,
                },
                "data": [_registro_api(cnpj="10000001000190")],
            },
        },
        # Campos de paginação obrigatórios ausentes (numeroPagina)
        {
            "1": {
                "succeeded": True,
                "searchPageFilter": {
                    "filtroPesquisa": "",
                    "tamanhoPagina": 5000,
                    "totalRegistro": 1,
                    "totalPagina": 1,
                },
                "data": [_registro_api(cnpj="10000001000190")],
            },
        },
    ],
)
def test_rejeita_paginacao_inconsistente_ou_cnpj_invalido(
    tmp_path: Path, paginas_por_numero: dict[str, dict[str, Any]]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        pagina = request.url.params.get("numeropagina", "1")
        return httpx.Response(200, json=paginas_por_numero[pagina])

    saida = tmp_path / "postos_pi.json"
    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as client,
        pytest.raises(ValueError),
    ):
        importar_postos_anp.main(
            ["--saida", str(saida), "--data-referencia", "2026-12-05"],
            client=client,
        )
    assert not saida.exists()


def test_filtra_por_lista_opcional_de_municipios(tmp_path: Path) -> None:
    payload = _pagina_api(
        [
            _registro_api(cnpj="10000001000190", municipio="PIRIPIRI"),
            _registro_api(
                cnpj="10000002000134",
                municipio="TERESINA",
                latitude="-5.0892",
                longitude="-42.8024",
            ),
            _registro_api(
                cnpj="10000003000189",
                municipio="CAPITAO DE CAMPOS",
                latitude="-4.4597",
                longitude="-41.9422",
            ),
            _registro_api(
                cnpj="10000004000123",
                municipio="CAMPO MAIOR",
                latitude="-4.8337",
                longitude="-42.1646",
            ),
        ]
    )

    saida = tmp_path / "postos_recorte.json"
    with _client_fixo(payload) as client:
        importar_postos_anp.main(
            [
                "--municipios",
                "Piripiri",
                "Capitão de Campos, Campo Maior",
                "--saida",
                str(saida),
                "--data-referencia",
                "2026-12-05",
            ],
            client=client,
        )

    bruto = json.loads(saida.read_text(encoding="utf-8"))
    assert [item["city"] for item in bruto] == ["Piripiri", "Capitao de Campos", "Campo Maior"]
    assert [item["cnpj"] for item in bruto] == [
        "10.000.001/0001-90",
        "10.000.003/0001-89",
        "10.000.004/0001-23",
    ]


def test_rejeita_municipios_vazios(tmp_path: Path) -> None:
    payload = _pagina_api([_registro_api(cnpj="10000001000190")])
    saida = tmp_path / "postos_pi.json"
    with (
        _client_fixo(payload) as client,
        pytest.raises(ValueError, match="nenhum município válido"),
    ):
        importar_postos_anp.main(
            ["--municipios", " , ", "--saida", str(saida), "--data-referencia", "2026-12-05"],
            client=client,
        )
    assert not saida.exists()


def test_mapeia_combustiveis_pi_ignora_aviacao_e_descarta_exclusivo_aviacao(tmp_path: Path) -> None:
    payload = _pagina_api(
        [
            _registro_api(
                cnpj="10000001000190",
                razao_social="POSTO PREMIUM LTDA",
                produtos=[
                    "ETANOL HIDRATADO ADITIVADO",
                    "ÓLEO DIESEL B S500 - ADITIVADO",
                    "GASOLINA C PREMIUM",
                    "GASOLINA C PREMIUM ADITIVADA",
                ],
            ),
            _registro_api(
                cnpj="10000002000134",
                razao_social="POSTO MISTO LTDA",
                produtos=["GASOLINA C COMUM", "GASOLINA DE AVIAÇÃO"],
            ),
            _registro_api(
                cnpj="10000003000189",
                razao_social="AEROCLUBE EXCLUSIVO LTDA",
                produtos=["GASOLINA DE AVIAÇÃO", "QUEROSENE DE AVIAÇÃO (JET A-1)"],
            ),
        ]
    )

    saida = tmp_path / "postos_combustiveis.json"
    with _client_fixo(payload) as client:
        importar_postos_anp.main(
            ["--saida", str(saida), "--data-referencia", "2026-12-05"],
            client=client,
        )

    bruto = json.loads(saida.read_text(encoding="utf-8"))
    assert [item["cnpj"] for item in bruto] == ["10.000.001/0001-90", "10.000.002/0001-34"]
    assert bruto[0]["fuels"] == [
        "diesel_s500_aditivado",
        "etanol_aditivado",
        "gasolina_premium",
        "gasolina_premium_aditivada",
    ]
    assert bruto[1]["fuels"] == ["gasolina_comum"]


@pytest.mark.parametrize(
    ("latitude", "longitude"),
    [
        ("-4.2820", "-41.7774"),
        (None, None),
    ],
)
def test_rejeita_produto_desconhecido(
    tmp_path: Path, latitude: str | None, longitude: str | None
) -> None:
    payload = _pagina_api(
        [
            _registro_api(
                cnpj="10000001000190",
                latitude=latitude,
                longitude=longitude,
                produtos=["GASOLINA C COMUM", "COMBUSTIVEL DESCONHECIDO"],
            )
        ]
    )

    saida = tmp_path / "postos_pi.json"
    with (
        _client_fixo(payload) as client,
        pytest.raises(ValueError, match="produtos sem mapeamento"),
    ):
        importar_postos_anp.main(
            ["--saida", str(saida), "--data-referencia", "2026-12-05"],
            client=client,
        )
    assert not saida.exists()


@pytest.mark.parametrize("razao_social", [None, "", "   "])
def test_rejeita_razao_social_vazia(tmp_path: Path, razao_social: str | None) -> None:
    payload = _pagina_api(
        [_registro_api(cnpj="10000001000190", razao_social=razao_social)]
    )
    saida = tmp_path / "postos_pi.json"
    with (
        _client_fixo(payload) as client,
        pytest.raises(ValueError, match="razão social vazia"),
    ):
        importar_postos_anp.main(
            ["--saida", str(saida), "--data-referencia", "2026-12-05"],
            client=client,
        )
    assert not saida.exists()


def test_descarta_coordenadas_ausentes_malformadas_ou_fora_do_pi_e_prioriza_manuais(
    tmp_path: Path,
) -> None:
    payload = _pagina_api(
        [
            # 1: sem coordenada na ANP, mas fornecida em --coordenadas (incluído com override)
            _registro_api(cnpj="10000001000190", latitude=None, longitude=None),
            # 2: sem coordenada na ANP e ausente em --coordenadas (excluído)
            _registro_api(cnpj="10000002000134", latitude="", longitude=""),
            # 3: coordenada fora do PI (ex.: Rio de Janeiro) (excluído)
            _registro_api(cnpj="10000003000189", latitude="-22.7780", longitude="-43.3371"),
            # 4: coordenada válida na ANP, porém explicitamente excluído com null em --coordenadas
            _registro_api(cnpj="10000004000123", latitude="-4.2820", longitude="-41.7774"),
            # 5: coordenada válida na ANP e sobrescrita por --coordenadas
            _registro_api(cnpj="10000005000178", latitude="-4.2820", longitude="-41.7774"),
            # 6: coordenada booleana da API (descartada sem erro)
            _registro_api(cnpj="10000006000112", latitude=True, longitude=-41.7774),
            # 7: coordenada não numérica da API (descartada sem erro)
            _registro_api(cnpj="10000007000167", latitude="invalido", longitude="-41.7774"),
            # 8: coordenada NaN da API (descartada sem erro)
            _registro_api(cnpj="10000008000101", latitude="NaN", longitude="-41.7774"),
        ]
    )
    coordenadas = {
        "10000001000190": [-4.2901, -41.7711],
        "10000004000123": None,
        "10000005000178": [-4.3005, -41.7805],
    }
    arq_coords = tmp_path / "coords.json"
    arq_coords.write_text(json.dumps(coordenadas), encoding="utf-8")

    saida = tmp_path / "postos_pi.json"
    with _client_fixo(payload) as client:
        importar_postos_anp.main(
            [
                "--coordenadas",
                str(arq_coords),
                "--saida",
                str(saida),
                "--data-referencia",
                "2026-12-05",
            ],
            client=client,
        )

    bruto = json.loads(saida.read_text(encoding="utf-8"))
    assert [(item["cnpj"], item["latitude"], item["longitude"]) for item in bruto] == [
        ("10.000.001/0001-90", -4.2901, -41.7711),
        ("10.000.005/0001-78", -4.3005, -41.7805),
    ]


@pytest.mark.parametrize(
    "entrada_invalida",
    [
        [-22.778, -43.337],  # fora do Piauí
        [True, -41.777],
        "invalido",
        [-4.28],
    ],
)
def test_rejeita_coordenada_manual_invalida(
    tmp_path: Path, entrada_invalida: Any
) -> None:
    payload = _pagina_api([_registro_api(cnpj="10000001000190")])
    arq_coords = tmp_path / "coords_invalidas.json"
    arq_coords.write_text(json.dumps({"10000001000190": entrada_invalida}), encoding="utf-8")

    saida = tmp_path / "postos_pi.json"
    with (
        _client_fixo(payload) as client,
        pytest.raises(ValueError, match="coordenadas inválidas"),
    ):
        importar_postos_anp.main(
            [
                "--coordenadas",
                str(arq_coords),
                "--saida",
                str(saida),
                "--data-referencia",
                "2026-12-05",
            ],
            client=client,
        )
    assert not saida.exists()


def test_modo_offline_com_api_json_nao_realiza_chamadas_http(tmp_path: Path) -> None:
    paginas = [
        _pagina_api(
            [_registro_api(cnpj="10000001000190", municipio="PIRIPIRI")],
            numero_pagina=1,
            total_paginas=2,
            total_registros=2,
        ),
        _pagina_api(
            [
                _registro_api(
                    cnpj="10000002000134",
                    municipio="ALTOS",
                    latitude="-5.0384",
                    longitude="-42.4497",
                )
            ],
            numero_pagina=2,
            total_paginas=2,
            total_registros=2,
        ),
    ]
    arq_api = tmp_path / "api.json"
    arq_api.write_text(json.dumps(paginas), encoding="utf-8")

    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("Modo offline com --api-json não deve chamar HTTP")

    saida = tmp_path / "postos_offline.json"
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        importar_postos_anp.main(
            ["--api-json", str(arq_api), "--saida", str(saida), "--data-referencia", "2026-12-05"],
            client=client,
        )

    bruto = json.loads(saida.read_text(encoding="utf-8"))
    assert [item["city"] for item in bruto] == ["Piripiri", "Altos"]


def test_modo_offline_com_csv_e_api_json_valida_e_gera_catalogo(tmp_path: Path) -> None:
    arq_api = tmp_path / "api.json"
    arq_api.write_text(
        json.dumps(
            _pagina_api(
                [
                    _registro_api(
                        cnpj="10000001000190",
                        razao_social="POSTO API",
                        municipio="PIRIPIRI",
                        data_publicacao="10/05/2020",
                    ),
                    _registro_api(
                        cnpj="10000002000134",
                        municipio="TERESINA",
                        latitude="-5.0892",
                        longitude="-42.8024",
                    ),
                ]
            )
        ),
        encoding="utf-8",
    )
    arq_csv = tmp_path / "anp.csv"
    _escrever_csv(
        arq_csv,
        [
            {
                "UF": "PI",
                "MUNICIPIO": "PIRIPIRI",
                "CNPJ": "10000001000190",
                "RAZAOSOCIAL": "POSTO CSV   OFICIAL",
                "ENDERECO": "BR 343 KM 185",
                "COMPLEMENTO": "SALA 1",
                "BAIRRO": "PACIENCIA",
                "DATAPUBLICACAO": "10/05/2020",
            },
            {
                "UF": "MA",
                "MUNICIPIO": "CAXIAS",
                "CNPJ": "10000003000189",
                "RAZAOSOCIAL": "OUTRO ESTADO",
                "ENDERECO": "RUA A",
                "COMPLEMENTO": "",
                "BAIRRO": "CENTRO",
                "DATAPUBLICACAO": "10/05/2020",
            },
        ],
    )

    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("Modo offline com --api-json não deve chamar HTTP")

    saida = tmp_path / "postos_csv.json"
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        importar_postos_anp.main(
            [
                "--api-json",
                str(arq_api),
                "--csv",
                str(arq_csv),
                "--municipios",
                "Piripiri",
                "--saida",
                str(saida),
                "--data-referencia",
                "2026-12-05",
            ],
            client=client,
        )

    bruto = json.loads(saida.read_text(encoding="utf-8"))
    assert len(bruto) == 1
    assert bruto[0]["legal_name"] == "POSTO CSV OFICIAL"
    assert bruto[0]["address"] == "BR 343 KM 185, SALA 1, PACIENCIA"


def test_rejeita_divergencia_entre_csv_e_api(tmp_path: Path) -> None:
    arq_api = tmp_path / "api.json"
    arq_api.write_text(
        json.dumps(
            _pagina_api(
                [
                    _registro_api(
                        cnpj="10000001000190",
                        data_publicacao="10/05/2020",
                    )
                ]
            )
        ),
        encoding="utf-8",
    )
    arq_csv = tmp_path / "anp_divergente.csv"
    _escrever_csv(
        arq_csv,
        [
            {
                "UF": "PI",
                "MUNICIPIO": "PIRIPIRI",
                "CNPJ": "10000001000190",
                "RAZAOSOCIAL": "POSTO",
                "ENDERECO": "BR 343",
                "COMPLEMENTO": "",
                "BAIRRO": "CENTRO",
                "DATAPUBLICACAO": "11/05/2020",
            }
        ],
    )

    saida = tmp_path / "postos_err.json"
    with pytest.raises(ValueError, match="data inconsistente"):
        importar_postos_anp.main(
            [
                "--api-json",
                str(arq_api),
                "--csv",
                str(arq_csv),
                "--saida",
                str(saida),
                "--data-referencia",
                "2026-12-05",
            ]
        )
    assert not saida.exists()


def test_rejeita_cnpjs_divergentes_entre_csv_e_api(tmp_path: Path) -> None:
    arq_api = tmp_path / "api.json"
    arq_api.write_text(
        json.dumps(_pagina_api([_registro_api(cnpj="10000001000190")])),
        encoding="utf-8",
    )
    arq_csv = tmp_path / "anp_outro_cnpj.csv"
    _escrever_csv(
        arq_csv,
        [
            {
                "UF": "PI",
                "MUNICIPIO": "PIRIPIRI",
                "CNPJ": "10000002000134",
                "RAZAOSOCIAL": "POSTO",
                "ENDERECO": "BR 343",
                "COMPLEMENTO": "",
                "BAIRRO": "CENTRO",
                "DATAPUBLICACAO": "10/05/2020",
            }
        ],
    )

    saida = tmp_path / "postos_err.json"
    with pytest.raises(ValueError, match="CNPJs do CSV e da API não coincidem"):
        importar_postos_anp.main(
            [
                "--api-json",
                str(arq_api),
                "--csv",
                str(arq_csv),
                "--saida",
                str(saida),
                "--data-referencia",
                "2026-12-05",
            ]
        )
    assert not saida.exists()


def test_uf_diferente_de_pi_usa_limites_do_brasil(tmp_path: Path) -> None:
    payload = _pagina_api(
        [
            _registro_api(
                cnpj="10000001000190",
                municipio="FORTALEZA",
                uf="CE",
                latitude="-3.7319",
                longitude="-38.5267",
            )
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params.get("uf") == "CE"
        return httpx.Response(200, json=payload)

    saida = tmp_path / "postos_ce.json"
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        importar_postos_anp.main(
            ["--uf", "ce", "--saida", str(saida), "--data-referencia", "2026-12-05"],
            client=client,
        )

    bruto = json.loads(saida.read_text(encoding="utf-8"))
    assert len(bruto) == 1
    assert bruto[0]["city"] == "Fortaleza"


def test_valida_outliers_via_nominatim_descarta_divergente_e_preserva_rural(
    tmp_path: Path,
) -> None:
    payload = _pagina_api(
        [
            # Piripiri: 3 pontos normais + 1 outlier em Teresina (> 40 km da mediana)
            _registro_api(cnpj="10000001000190", municipio="PIRIPIRI", latitude="-4.2810", longitude="-41.7760"),
            _registro_api(cnpj="10000002000134", municipio="PIRIPIRI", latitude="-4.2820", longitude="-41.7770"),
            _registro_api(cnpj="10000003000189", municipio="PIRIPIRI", latitude="-4.2830", longitude="-41.7780"),
            _registro_api(cnpj="10000004000123", municipio="PIRIPIRI", latitude="-5.0779", longitude="-42.7853"),
            # Luís Correia: 3 pontos urbanos + 1 ponto rural legítimo > 40 km da mediana
            _registro_api(cnpj="10000005000178", municipio="LUIS CORREIA", latitude="-2.8790", longitude="-41.6670"),
            _registro_api(cnpj="10000006000112", municipio="LUIS CORREIA", latitude="-2.8800", longitude="-41.6680"),
            _registro_api(cnpj="10000007000167", municipio="LUIS CORREIA", latitude="-2.8810", longitude="-41.6690"),
            _registro_api(cnpj="10000008000101", municipio="LUIS CORREIA", latitude="-3.2831", longitude="-41.4162"),
            # Município com < 3 pontos não sofre checagem de mediana
            _registro_api(cnpj="10000009000156", municipio="COCAL DE TELHA", latitude="-4.5560", longitude="-41.9760"),
        ]
    )
    chamadas_nominatim: list[tuple[str | None, str | None, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "revendedoresapi.anp.gov.br":
            return httpx.Response(200, json=payload)
        assert request.url.host == "nominatim.openstreetmap.org"
        assert request.url.path == "/reverse"
        ua = request.headers.get("User-Agent", "")
        lat = request.url.params.get("lat")
        lon = request.url.params.get("lon")
        chamadas_nominatim.append((lat, lon, ua))
        if lat and lat.startswith("-5.0779"):
            return httpx.Response(200, json={"address": {"city": "Teresina"}})
        if lat and lat.startswith("-3.2831"):
            return httpx.Response(200, json={"address": {"municipality": "Luís Correia"}})
        raise AssertionError(f"Nominatim não deveria ser chamado para ponto não-outlier: {lat}, {lon}")

    saida = tmp_path / "postos_pi.json"
    cache = tmp_path / "nominatim_cache.json"
    sleeps: list[float] = []
    tempo = [100.0]

    def clock() -> float:
        return tempo[0]

    def sleep(dt: float) -> None:
        sleeps.append(dt)
        tempo[0] += dt

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        importar_postos_anp.main(
            [
                "--cache-nominatim",
                str(cache),
                "--saida",
                str(saida),
                "--data-referencia",
                "2026-12-05",
            ],
            client=client,
            sleep_fn=sleep,
            clock_fn=clock,
        )

    assert len(chamadas_nominatim) == 2
    assert all("guia-turista-inteligente" in ua for _, _, ua in chamadas_nominatim)
    bruto = json.loads(saida.read_text(encoding="utf-8"))
    cnpjs = [item["cnpj"] for item in bruto]
    assert "10.000.004/0001-23" not in cnpjs
    assert "10.000.008/0001-01" in cnpjs
    assert "10.000.009/0001-56" in cnpjs
    assert len(cnpjs) == 8


def test_respeita_limite_de_requisicoes_e_reutiliza_cache_nominatim(tmp_path: Path) -> None:
    payload = _pagina_api(
        [
            _registro_api(cnpj="10000001000190", municipio="PIRIPIRI", latitude="-4.2810", longitude="-41.7760"),
            _registro_api(cnpj="10000002000134", municipio="PIRIPIRI", latitude="-4.2820", longitude="-41.7770"),
            _registro_api(cnpj="10000003000189", municipio="PIRIPIRI", latitude="-4.2830", longitude="-41.7780"),
            _registro_api(cnpj="10000004000123", municipio="PIRIPIRI", latitude="-5.0779", longitude="-42.7853"),
            _registro_api(cnpj="10000005000178", municipio="LUIS CORREIA", latitude="-2.8790", longitude="-41.6670"),
            _registro_api(cnpj="10000006000112", municipio="LUIS CORREIA", latitude="-2.8800", longitude="-41.6680"),
            _registro_api(cnpj="10000007000167", municipio="LUIS CORREIA", latitude="-2.8810", longitude="-41.6690"),
            _registro_api(cnpj="10000008000101", municipio="LUIS CORREIA", latitude="-3.2831", longitude="-41.4162"),
        ]
    )
    chamadas_nominatim = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal chamadas_nominatim
        if request.url.host == "revendedoresapi.anp.gov.br":
            return httpx.Response(200, json=payload)
        chamadas_nominatim += 1
        lat = request.url.params.get("lat", "")
        if lat.startswith("-5.0779"):
            return httpx.Response(200, json={"address": {"city": "Teresina"}})
        return httpx.Response(200, json={"address": {"municipality": "Luís Correia"}})

    cache = tmp_path / "cache.json"
    saida1 = tmp_path / "saida1.json"
    saida2 = tmp_path / "saida2.json"
    tempo = [0.0]
    sleeps1: list[float] = []
    sleeps2: list[float] = []

    def clock() -> float:
        return tempo[0]

    def sleep1(dt: float) -> None:
        sleeps1.append(dt)
        tempo[0] += dt

    def sleep2(dt: float) -> None:
        sleeps2.append(dt)
        tempo[0] += dt

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        importar_postos_anp.main(
            ["--cache-nominatim", str(cache), "--saida", str(saida1), "--data-referencia", "2026-12-05"],
            client=client,
            sleep_fn=sleep1,
            clock_fn=clock,
        )
        assert chamadas_nominatim == 2
        assert sleeps1 == [1.0]

        importar_postos_anp.main(
            ["--cache-nominatim", str(cache), "--saida", str(saida2), "--data-referencia", "2026-12-05"],
            client=client,
            sleep_fn=sleep2,
            clock_fn=clock,
        )
        assert chamadas_nominatim == 2
        assert sleeps2 == []

    assert saida1.read_text(encoding="utf-8") == saida2.read_text(encoding="utf-8")


def test_geocodificar_faltantes_rejeita_centroide_e_usa_cache(tmp_path: Path) -> None:
    payload = _pagina_api(
        [
            # 1: sem coord, endereço válido -> geocodificado
            _registro_api(
                cnpj="10000001000190",
                municipio="PIRIPIRI",
                endereco="AV ADERSON FERREIRA 100",
                bairro="CENTRO",
                latitude=None,
                longitude=None,
            ),
            # 2: sem coord, Nominatim retorna centroide de município -> descartado
            _registro_api(
                cnpj="10000002000134",
                municipio="PIRIPIRI",
                endereco="RUA CENTROIDE 200",
                bairro="CENTRO",
                latitude=None,
                longitude=None,
            ),
            # 3: sem coord, Nominatim retorna município divergente -> descartado
            _registro_api(
                cnpj="10000003000189",
                municipio="PIRIPIRI",
                endereco="RUA OUTRA CIDADE 300",
                bairro="CENTRO",
                latitude=None,
                longitude=None,
            ),
            # 4: sem coord e sem endereço -> não tenta geocodificar
            _registro_api(
                cnpj="10000004000123",
                municipio="PIRIPIRI",
                endereco="",
                complemento="",
                bairro="",
                latitude=None,
                longitude=None,
            ),
            # 5: coord válida na ANP (garante saída não vazia mesmo sem a flag)
            _registro_api(
                cnpj="10000005000178",
                municipio="PIRIPIRI",
                latitude="-4.2820",
                longitude="-41.7774",
            ),
        ]
    )
    chamadas_search: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "revendedoresapi.anp.gov.br":
            return httpx.Response(200, json=payload)
        assert request.url.path == "/search"
        q = request.url.params.get("q", "")
        chamadas_search.append(q)
        if "AV ADERSON FERREIRA" in q:
            return httpx.Response(
                200,
                json=[
                    {
                        "lat": "-4.2850",
                        "lon": "-41.7750",
                        "addresstype": "amenity",
                        "type": "fuel",
                        "address": {"city": "Piripiri"},
                    }
                ],
            )
        if "RUA CENTROIDE" in q:
            return httpx.Response(
                200,
                json=[
                    {
                        "lat": "-4.2730",
                        "lon": "-41.7760",
                        "addresstype": "municipality",
                        "type": "administrative",
                        "address": {"municipality": "Piripiri"},
                    }
                ],
            )
        return httpx.Response(
            200,
            json=[
                {
                    "lat": "-5.0890",
                    "lon": "-42.8010",
                    "addresstype": "road",
                    "type": "residential",
                    "address": {"city": "Teresina"},
                }
            ],
        )

    cache = tmp_path / "cache_search.json"
    saida_sem_flag = tmp_path / "sem_flag.json"
    saida_com_flag = tmp_path / "com_flag.json"
    saida_cache = tmp_path / "com_cache.json"

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        # Sem --geocodificar-faltantes não faz nenhuma chamada /search
        importar_postos_anp.main(
            ["--cache-nominatim", str(cache), "--saida", str(saida_sem_flag), "--data-referencia", "2026-12-05"],
            client=client,
            sleep_fn=lambda _: None,
            clock_fn=lambda: 0.0,
        )
        assert chamadas_search == []
        assert len(json.loads(saida_sem_flag.read_text(encoding="utf-8"))) == 1

        # Com --geocodificar-faltantes consulta apenas os 3 com endereço
        importar_postos_anp.main(
            [
                "--geocodificar-faltantes",
                "--cache-nominatim",
                str(cache),
                "--saida",
                str(saida_com_flag),
                "--data-referencia",
                "2026-12-05",
            ],
            client=client,
            sleep_fn=lambda _: None,
            clock_fn=lambda: 0.0,
        )
        assert len(chamadas_search) == 3

        # Reexecução usa cache sem chamar /search novamente
        importar_postos_anp.main(
            [
                "--geocodificar-faltantes",
                "--cache-nominatim",
                str(cache),
                "--saida",
                str(saida_cache),
                "--data-referencia",
                "2026-12-05",
            ],
            client=client,
            sleep_fn=lambda _: None,
            clock_fn=lambda: 0.0,
        )
        assert len(chamadas_search) == 3

    bruto = json.loads(saida_com_flag.read_text(encoding="utf-8"))
    assert [(item["cnpj"], item["latitude"], item["longitude"]) for item in bruto] == [
        ("10.000.001/0001-90", -4.285, -41.775),
        ("10.000.005/0001-78", -4.282, -41.7774),
    ]
    assert saida_com_flag.read_text(encoding="utf-8") == saida_cache.read_text(encoding="utf-8")


def test_validar_nominatim_e_prioridade_de_coordenadas_manuais(tmp_path: Path) -> None:
    payload = _pagina_api(
        [
            # 1: em --coordenadas, mesmo longe não chama Nominatim e prevalece
            _registro_api(cnpj="10000001000190", municipio="PIRIPIRI", latitude="-5.0800", longitude="-42.7800"),
            # 2: não manual, Nominatim confirma Piripiri
            _registro_api(cnpj="10000002000134", municipio="PIRIPIRI", latitude="-4.2820", longitude="-41.7770"),
            # 3: não manual, perto (<40km) da mediana, mas Nominatim diz Campo Maior
            _registro_api(cnpj="10000003000189", municipio="PIRIPIRI", latitude="-4.5000", longitude="-42.0000"),
        ]
    )
    arq_coords = tmp_path / "coords.json"
    arq_coords.write_text(json.dumps({"10000001000190": [-4.2910, -41.7710]}), encoding="utf-8")
    chamadas_reverse: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "revendedoresapi.anp.gov.br":
            return httpx.Response(200, json=payload)
        lat = request.url.params.get("lat", "")
        chamadas_reverse.append(lat)
        if lat.startswith("-4.5000"):
            return httpx.Response(200, json={"address": {"city": "Campo Maior"}})
        return httpx.Response(200, json={"address": {"city": "Piripiri"}})

    cache = tmp_path / "cache_full.json"
    saida_no_outliers = tmp_path / "no_outliers.json"
    saida_full = tmp_path / "full.json"

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        # --no-validar-outliers não consulta Nominatim
        importar_postos_anp.main(
            [
                "--no-validar-outliers",
                "--coordenadas",
                str(arq_coords),
                "--cache-nominatim",
                str(cache),
                "--saida",
                str(saida_no_outliers),
                "--data-referencia",
                "2026-12-05",
            ],
            client=client,
            sleep_fn=lambda _: None,
            clock_fn=lambda: 0.0,
        )
        assert chamadas_reverse == []
        assert len(json.loads(saida_no_outliers.read_text(encoding="utf-8"))) == 3

        # --validar-nominatim valida os 2 não manuais, sem tocar o manual
        importar_postos_anp.main(
            [
                "--validar-nominatim",
                "--coordenadas",
                str(arq_coords),
                "--cache-nominatim",
                str(cache),
                "--saida",
                str(saida_full),
                "--data-referencia",
                "2026-12-05",
            ],
            client=client,
            sleep_fn=lambda _: None,
            clock_fn=lambda: 0.0,
        )

    assert len(chamadas_reverse) == 2
    bruto = json.loads(saida_full.read_text(encoding="utf-8"))
    assert [(item["cnpj"], item["latitude"], item["longitude"]) for item in bruto] == [
        ("10.000.001/0001-90", -4.291, -41.771),
        ("10.000.002/0001-34", -4.282, -41.777),
    ]


def test_detecta_outliers_em_pares_e_coordenadas_compartilhadas(tmp_path: Path) -> None:
    payload = _pagina_api(
        [
            # Par n=2 em Capitão de Campos com > 30 km de distância: 1 em Capitão, 1 em Piracuruca
            _registro_api(cnpj="10000001000190", municipio="CAPITAO DE CAMPOS", latitude="-4.4570", longitude="-41.9430"),
            _registro_api(cnpj="10000002000134", municipio="CAPITAO DE CAMPOS", latitude="-3.9357", longitude="-41.7109"),
            # Coordenada idêntica compartilhada entre Padre Marcos e Picos
            _registro_api(cnpj="10000003000189", municipio="PADRE MARCOS", latitude="-7.0786", longitude="-41.4681"),
            _registro_api(cnpj="10000004000123", municipio="PICOS", latitude="-7.0786", longitude="-41.4681"),
        ]
    )
    chamadas_reverse: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "revendedoresapi.anp.gov.br":
            return httpx.Response(200, json=payload)
        lat = request.url.params.get("lat", "")
        chamadas_reverse.append(lat)
        if lat.startswith("-4.4570"):
            return httpx.Response(200, json={"address": {"city": "Capitão de Campos"}})
        if lat.startswith("-3.9357"):
            return httpx.Response(200, json={"address": {"city": "Piracuruca"}})
        if lat.startswith("-7.0786"):
            return httpx.Response(200, json={"address": {"city": "Picos"}})
        raise AssertionError(f"Coordenada inesperada: {lat}")

    saida = tmp_path / "postos_pares.json"
    cache = tmp_path / "cache_pares.json"
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        importar_postos_anp.main(
            ["--cache-nominatim", str(cache), "--saida", str(saida), "--data-referencia", "2026-12-05"],
            client=client,
            sleep_fn=lambda _: None,
            clock_fn=lambda: 0.0,
        )

    # -7.0786,-41.4681 é consultado 1 vez e reaproveitado do cache para Picos
    assert len(chamadas_reverse) == 3
    bruto = json.loads(saida.read_text(encoding="utf-8"))
    assert [item["cnpj"] for item in bruto] == ["10.000.001/0001-90", "10.000.004/0001-23"]


def test_erro_transitorio_no_nominatim_aborta_sem_descartar_silenciosamente(tmp_path: Path) -> None:
    payload = _pagina_api(
        [
            _registro_api(cnpj="10000001000190", municipio="PIRIPIRI", latitude="-4.2810", longitude="-41.7760"),
            _registro_api(cnpj="10000002000134", municipio="PIRIPIRI", latitude="-4.2820", longitude="-41.7770"),
            _registro_api(cnpj="10000003000189", municipio="PIRIPIRI", latitude="-4.2830", longitude="-41.7780"),
            _registro_api(cnpj="10000004000123", municipio="PIRIPIRI", latitude="-5.0779", longitude="-42.7853"),
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "revendedoresapi.anp.gov.br":
            return httpx.Response(200, json=payload)
        return httpx.Response(503, json={"error": "unavailable"})

    saida = tmp_path / "postos_erro.json"
    cache = tmp_path / "cache_erro.json"
    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as client,
        pytest.raises(httpx.HTTPStatusError),
    ):
        importar_postos_anp.main(
            ["--cache-nominatim", str(cache), "--saida", str(saida), "--data-referencia", "2026-12-05"],
            client=client,
            sleep_fn=lambda _: None,
            clock_fn=lambda: 0.0,
        )
    assert not saida.exists()
    assert not cache.exists()


def test_geocodificar_faltantes_ignora_apenas_bairro_e_rejeita_centroide_bairro(
    tmp_path: Path,
) -> None:
    payload = _pagina_api(
        [
            # 1: sem logradouro (apenas bairro preenchido) -> não deve consultar /search
            _registro_api(
                cnpj="10000001000190",
                municipio="PIRIPIRI",
                endereco="",
                complemento="",
                bairro="CENTRO",
                latitude=None,
                longitude=None,
            ),
            # 2: com logradouro, mas Nominatim retorna centróide de bairro (suburb) -> descartado
            _registro_api(
                cnpj="10000002000134",
                municipio="PIRIPIRI",
                endereco="RUA DO BAIRRO 50",
                bairro="CENTRO",
                latitude=None,
                longitude=None,
            ),
            # 3: posto válido garante saída não vazia
            _registro_api(
                cnpj="10000003000189",
                municipio="PIRIPIRI",
                latitude="-4.2820",
                longitude="-41.7774",
            ),
        ]
    )
    chamadas_search: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "revendedoresapi.anp.gov.br":
            return httpx.Response(200, json=payload)
        chamadas_search.append(request.url.params.get("q", ""))
        return httpx.Response(
            200,
            json=[
                {
                    "lat": "-4.2830",
                    "lon": "-41.7780",
                    "addresstype": "suburb",
                    "type": "suburb",
                    "address": {"city": "Piripiri"},
                }
            ],
        )

    saida = tmp_path / "postos_bairro.json"
    cache = tmp_path / "cache_bairro.json"
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        importar_postos_anp.main(
            [
                "--geocodificar-faltantes",
                "--cache-nominatim",
                str(cache),
                "--saida",
                str(saida),
                "--data-referencia",
                "2026-12-05",
            ],
            client=client,
            sleep_fn=lambda _: None,
            clock_fn=lambda: 0.0,
        )

    assert len(chamadas_search) == 1
    assert "RUA DO BAIRRO 50" in chamadas_search[0]
    bruto = json.loads(saida.read_text(encoding="utf-8"))
    assert [item["cnpj"] for item in bruto] == ["10.000.003/0001-89"]
