# Postos ANP no mapa

## Campos do pop-up

| Campo | Tipo | Fonte |
| --- | --- | --- |
| `cnpj` | string formatada `00.000.000/0000-00` | Dados abertos da ANP |
| `legal_name` (Razão Social) | string | Dados abertos da ANP |
| `rating` (avaliação) | number 0–5 ou `null` | **A decidir na reunião** (a ANP não fornece) |
| `authorized_since` | date | Dados abertos da ANP |
| `authorization_years` | integer | Calculado a partir de `authorized_since` |
| `fuels` | string[] (ex.: `["gasolina_comum", "etanol", "diesel_s10"]`) | Dados abertos da ANP |
| `latitude` / `longitude` | number | Geocodificação do endereço ou base de referência |
| `distance_from_route_km` | number | Calculado |

## Regras

- O pop-up abre **somente** por clique no marcador (sem hover).
- Ranqueamento: postos até 2 km da rota, ordenados por `rating` (desc), depois `authorization_years` (desc), depois `distance_from_route_km` (asc). Critérios a confirmar.
- Caso de validação: trecho da BR-343 em Piripiri (PI).
- A Pessoa 3 escreve o OpenAPI do endpoint de postos (`postos-api.yaml`) a partir deste arquivo até 1h30 de trabalho.

## Fonte

- Dados cadastrais e produtos obtidos da [API de revendedores da ANP](https://revendedoresapi.anp.gov.br/v1/combustivel) (`uf=PI`), em coleta realizada em 2026-12-05: 1.244 registros consultados no estado e 857 **Postos ANP** automotivos incluídos em 183 municípios do Piauí (incluindo 14 em Piripiri e cobertura integral ao longo da BR-343).
- `authorized_since` usa a data de **publicação da autorização** (`dataPublicacao` / `DATAPUBLICACAO`) conforme descrito nos [metadados da ANP](https://www.gov.br/anp/pt-br/centrais-de-conteudo/dados-abertos/arquivos/arquivos-dados-cadastrais-dos-revendedores-varejistas-de-combustiveis-automotivos/metadados-revendedores-varejistas-combustiveis-automoveis.pdf). Não representa necessariamente a data de concessão. `authorization_years` é calculado em anos completos até a data de referência da coleta (`2026-12-05`).
- Combustíveis automotivos normalizados (11 no total, incluindo `etanol_aditivado`, `diesel_s500_aditivado`, `gasolina_premium` e `gasolina_premium_aditivada`); produtos de aviação (`GASOLINA DE AVIAÇÃO`, `QUEROSENE DE AVIAÇÃO (JET A-1)`) são ignorados e os 4 estabelecimentos exclusivos de aviação foram excluídos. Produtos fora dessas listas causam erro explícito.
- A ANP fornece coordenadas marcadas como "Posição Geográfica não validada"; portanto, representam aproximações sujeitas a revisão antes de uso que exija precisão cadastral. Registros sem coordenada (373 no estado) ou fora do recorte geográfico do Piauí (3 pontos deslocados para fora do estado) foram descartados sem substituir por centroides de município ou ruas.
- Coordenadas dentro do Piauí com distância superior a 30 km da mediana do município (ou entre pares de municípios com 2 registros) ou compartilhadas entre municípios distintos passaram por validação reversa no Nominatim/OpenStreetMap (≤ 1 req/s, sem dados pessoais): 11 registros legítimos no mesmo município foram mantidos e 9 pontos divergentes (entre eles um de Piripiri em Teresina e um de Capitão de Campos em Piracuruca) foram descartados. Dados de mapa © colaboradores do OpenStreetMap.
- Para reproduzir, execute `uv run --with-requirements app/backend/requirements.lock python app/backend/scripts/importar_postos_anp.py --uf PI` (opcionalmente `--municipios ...`, `--geocodificar-faltantes`, `--validar-nominatim` ou entradas offline `--api-json`, `--csv` e `--coordenadas`). O importador rejeita paginação inconsistente, CNPJ inválido ou duplicado, razão social vazia, produto não classificado e data inconsistente. Os arquivos de entrada manuais e o cache local do Nominatim não são versionados.

## Origem da avaliação

Nenhuma avaliação foi coletada nesta entrega: `rating`, `rating_source` e `rating_collected_at` são `null`. O uso do Google Places com armazenamento no repositório permanece pendente de revisão pela equipe conforme as [políticas do serviço](https://developers.google.com/maps/documentation/places/web-service/policies). A aplicação deve apresentar o valor nulo como ausência de avaliação.
