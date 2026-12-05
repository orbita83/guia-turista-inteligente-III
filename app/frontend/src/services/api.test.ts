import { afterEach, describe, expect, it, vi } from 'vite-plus/test';

import {
  ApiContractError,
  ApiError,
  atualizarVisitaAtrativo,
  criarViagem,
  listarViagens,
  parseTrip,
  requestHeaders,
  verificarSaudeApi,
  carregarSessao,
  baixarGpxViagem,
} from './api';
import { definirIdiomaAtual, IDIOMA_STORAGE_KEY } from '../hooks/useIdioma';
import { streamGuiaTuristico } from './streamingGuide';

describe('saúde da API', () => {
  afterEach(() => vi.restoreAllMocks());

  it('confirma ONLINE somente com resposta ok de /healthz', async () => {
    const fetchMock = vi.fn(async () => Response.json({ status: 'ok' }));
    vi.stubGlobal('fetch', fetchMock);
    await expect(verificarSaudeApi()).resolves.toBe(true);
    expect(fetchMock).toHaveBeenCalledWith(expect.stringMatching(/\/healthz$/), expect.any(Object));

    fetchMock.mockResolvedValueOnce(Response.json({ status: 'degraded' }));
    await expect(verificarSaudeApi()).resolves.toBe(false);
  });
});

describe('download GPX protegido por sessão', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('solicita o GPX da alternativa e baixa o arquivo recebido', async () => {
    const fetchMock = vi.fn(
      async () =>
        new Response('<gpx/>', {
          status: 200,
          headers: { 'Content-Type': 'application/gpx+xml' },
        }),
    );
    vi.stubGlobal('fetch', fetchMock);
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:test');
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => undefined);

    await baixarGpxViagem('trip/1', 0);

    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringMatching(/\/roteiros\/trip%2F1\/exportar\/gpx\?alternative=0$/),
      expect.objectContaining({ credentials: 'include' }),
    );
    expect(click).toHaveBeenCalledOnce();
  });
});

describe('sessão sem telemetria interna (#3)', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('devolve a sessão sem consultar nem expor métricas operacionais', async () => {
    const fetchMock = vi.fn(async () =>
      Response.json({
        usuario: { id: 'visitor-1', nome: 'Visitante', tipo: 'visitante' },
        google_client_id: '',
        ufs: ['PE'],
      }),
    );
    vi.stubGlobal('fetch', fetchMock);
    const session = await carregarSessao();
    expect(session.usuario?.id).toBe('visitor-1');
    expect(session).not.toHaveProperty('operationalTelemetry');
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).not.toHaveBeenCalledWith(
      expect.stringMatching(/\/operacao\/telemetria$/),
      expect.anything(),
    );
  });
});

describe('código de rastreio nos erros (#3)', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('lê o trace_id do corpo 500 do handler global', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        Response.json(
          { detail: 'Algo deu errado. Informe o código ao suporte.', trace_id: 'abc123def456' },
          { status: 500, headers: { 'X-Request-ID': 'outro-id' } },
        ),
      ),
    );
    const error = await carregarSessao().catch((reason: unknown) => reason);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(500);
    expect((error as ApiError).traceId).toBe('abc123def456');
  });

  it('usa o X-Request-ID quando o corpo não traz trace_id', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () => new Response('falha', { status: 502, headers: { 'X-Request-ID': 'req-777' } }),
      ),
    );
    const error = await carregarSessao().catch((reason: unknown) => reason);
    expect((error as ApiError).traceId).toBe('req-777');
  });
});

describe('visitas persistidas', () => {
  afterEach(() => vi.restoreAllMocks());
  it('valida a confirmação e trata 404 como roteiro inexistente', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      Response.json({
        roteiro_id: 't',
        atrativo_id: 'a',
        visitado: true,
        atrativos_visitados_ids: ['a', 'b'],
      }),
    );
    await expect(atualizarVisitaAtrativo('t', 'a', true)).resolves.toEqual(['a', 'b']);
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 404 }));
    await expect(atualizarVisitaAtrativo('t', 'a', true)).rejects.toMatchObject({ status: 404 });
    fetchMock.mockResolvedValueOnce(
      Response.json({
        roteiro_id: 'outro',
        atrativo_id: 'a',
        visitado: true,
        atrativos_visitados_ids: [],
      }),
    );
    await expect(atualizarVisitaAtrativo('t', 'a', true)).rejects.toBeInstanceOf(ApiContractError);
  });
});

const form = {
  origem_cidade: 'Recife',
  origem_uf: 'PE',
  destino_cidade: 'Olinda',
  destino_uf: 'PE',
};

const trip = {
  id: 'trip-1',
  origem: 'Recife - PE',
  destino: 'Olinda - PE',
  clima: { temperatura: '28 °C', umidade: '70%', vento: '12 km/h' },
  percurso: { distancia: '8 km', tempo: '20 min' },
  dicas_destino: 'Centro histórico',
};

describe('F01 — campos opcionais da viagem', () => {
  it('preserva a origem do catálogo de atrativos retornado pelo backend', () => {
    expect(parseTrip({ ...trip, atrativos: [], atrativos_fonte: 'catalogo_local' })).toMatchObject({
      atrativos: [],
      atrativosFonte: 'catalogo_local',
    });
  });
  it('recupera parâmetros válidos de um roteiro persistido', () => {
    const parametros = {
      ...form,
      duracao_dias: 3,
      perfis: ['cultural'],
      propulsao: 'combustao',
      consumo_km_l: 12,
      capacidade_tanque_l: 50,
    };
    expect(parseTrip({ ...trip, parametros })?.parametros).toEqual(parametros);
    expect(
      parseTrip({ ...trip, parametros: { ...parametros, duracao_dias: -1, perfis: ['inválido'] } })
        ?.parametros,
    ).not.toHaveProperty('duracao_dias');
  });
  it('lê visitas persistidas no formato do backend', () => {
    expect(
      parseTrip({ ...trip, atrativos_visitados_ids: ['poi-1'] })?.atrativosVisitadosIds,
    ).toEqual(['poi-1']);
    expect(parseTrip({ ...trip, atrativos_visitados_ids: [] })?.atrativosVisitadosIds).toEqual([]);
    expect(
      parseTrip({ ...trip, atrativos_visitados_ids: [1] })?.atrativosVisitadosIds,
    ).toBeUndefined();
  });
  it('valida a telemetria do backend por campo', () => {
    const parsed = parseTrip({
      ...trip,
      telemetria: {
        duracoes_etapas_ms: { geocodificacao_origem_ms: 10, clima_ms: -1, guia_ms: '20' },
        provedores: { osrm: 'disponivel', gemini: 'inventado' },
      },
    });
    expect(parsed?.telemetria).toEqual({
      duracoes_etapas_ms: { geocodificacao_origem_ms: 10 },
      provedores: { osrm: 'disponivel' },
    });
  });
  it('normaliza a sensação térmica do backend e preserva o formato antigo', () => {
    expect(parseTrip({ ...trip, clima: { sensacao_termica: ' 29 °C ' } })?.clima.sensacao).toBe(
      '29 °C',
    );
    expect(
      parseTrip({ ...trip, clima: { sensacao_termica: 'N/D', sensacao: '28 °C' } })?.clima.sensacao,
    ).toBe('28 °C');
    expect(parseTrip({ ...trip, clima: { sensacao_termica: 29 } })?.clima.sensacao).toBeUndefined();
  });
  const route = {
    id: 'principal',
    titulo: 'Rota principal',
    tipoRotulo: 'Mais rápida',
    descricao: 'Via PE-001',
    resumoDestaque: 'Trajeto principal',
    distanciaKm: 8,
    tempoFormatado: '20 min',
    pedagios: 0,
    autonomiaKm: 300,
    coordenadas: [
      [-8.05, -34.88],
      [-8.02, -34.85],
    ],
    topografia: {
      altitudeMaximaM: 30,
      desnivelSubidaM: 10,
      desnivelDescidaM: 5,
      desnivelLiquidoM: 5,
      cotaMinimaM: 2,
      cotaMaximaM: 30,
      penalizacaoConsumoPct: 1,
    },
    paradas: [],
    custos: {
      combustivelOuEnergia: 5,
      pedagios: 0,
      total: 5,
      passageiros: 1,
      valorPorPassageiro: 5,
    },
  };

  it('preserva dados opcionais válidos no planejamento completo', () => {
    const parsed = parseTrip({
      ...trip,
      clima: { ...trip.clima, sensacao: '29 °C', condicao: 'Chuva', icone: 'rain' },
      percurso: { ...trip.percurso, geometria: route.coordenadas },
      rotas: [route],
      atrativos: [
        {
          id: 'marco-1',
          nome: 'Marco Zero',
          categoria: 'historico',
          descricao: 'Praça histórica',
          linkMaps: 'https://maps.google.com/?q=marco',
          visitado: true,
        },
      ],
      atrativosVisitadosIds: ['marco-1'],
    });
    expect(parsed?.clima).toMatchObject({ sensacao: '29 °C', condicao: 'Chuva', icone: 'rain' });
    expect(parsed?.percurso.geometria).toEqual(route.coordenadas);
    expect(parsed?.rotas?.[0]).toMatchObject(route);
    expect(parsed?.atrativos?.[0]).toMatchObject({ id: 'marco-1', visitado: true });
    expect(parsed?.atrativosVisitadosIds).toEqual(['marco-1']);
  });

  it('mantém viagens antigas e descarta apenas extras inválidos', () => {
    const parsed = parseTrip({
      ...trip,
      clima: { ...trip.clima, sensacao: 30, condicao: 'N/D' },
      percurso: {
        ...trip.percurso,
        geometria: [
          [-8, -34],
          [100, -34],
        ],
      },
      rotas: [
        {
          ...route,
          coordenadas: [
            [-8, -34],
            [Number.NaN, -34],
          ],
        },
      ],
      atrativos: [{ id: 'x', nome: 'Local', categoria: 'inventada', descricao: 'Texto' }],
      atrativosVisitadosIds: ['x', 42],
    });
    expect(parsed).toMatchObject({ id: 'trip-1', origem: 'Recife - PE' });
    expect(parsed?.clima.sensacao).toBeUndefined();
    expect(parsed?.clima.condicao).toBeUndefined();
    expect(parsed?.percurso.geometria).toBeUndefined();
    expect(parsed?.rotas).toEqual([]);
    expect(parsed?.atrativos).toEqual([]);
    expect(parsed?.atrativosVisitadosIds).toBeUndefined();
    expect(parseTrip(trip)?.rotas).toBeUndefined();
  });

  it('valida a ordem e os limites da série de elevação', () => {
    const valid = parseTrip({
      ...trip,
      percurso: {
        ...trip.percurso,
        perfilElevacao: [
          { distanciaKm: 0, altitudeM: 2 },
          { distanciaKm: 8, altitudeM: 20 },
        ],
      },
    });
    expect(valid?.percurso.perfilElevacao).toHaveLength(2);

    const invalid = parseTrip({
      ...trip,
      percurso: {
        ...trip.percurso,
        perfilElevacao: [
          { distanciaKm: 4, altitudeM: 2 },
          { distanciaKm: 3, altitudeM: 20 },
        ],
      },
    });
    expect(invalid?.percurso.perfilElevacao).toBeUndefined();
  });
});

describe('criarViagem telemetry metadata', () => {
  afterEach(() => vi.restoreAllMocks());

  it.each([0, 12.345, undefined, -1, '12ms', Infinity, NaN])(
    'valida processamento interno sem inferir valores ausentes: %s',
    (duration) => {
      const parsed = parseTrip({
        ...trip,
        telemetria: { duracoes_etapas_ms: { processamento_interno_ms: duration } },
      });
      const expected =
        typeof duration === 'number' && Number.isFinite(duration) && duration >= 0
          ? duration
          : undefined;
      expect(parsed?.telemetria?.duracoes_etapas_ms.processamento_interno_ms).toBe(expected);
    },
  );

  it('reads valid operational headers and measures monotonic total time', async () => {
    vi.spyOn(performance, 'now').mockReturnValueOnce(100).mockReturnValueOnce(355.5);
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response(JSON.stringify({ viagem: trip }), {
            status: 200,
            headers: {
              'Content-Type': 'application/json',
              'X-Request-ID': ' request-abc-123 ',
            },
          }),
      ),
    );

    const result = await criarViagem(form);

    expect(result.metadata).not.toHaveProperty('apiTimeMs');
    expect(result.metadata.totalTimeMs).toEqual({ available: true, value: 255.5 });
    expect(result.metadata.requestId).toEqual({ available: true, value: 'request-abc-123' });
  });

  it('preserves the existing HTTP error and status', async () => {
    vi.spyOn(performance, 'now').mockReturnValueOnce(10).mockReturnValueOnce(20);
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response(JSON.stringify({ detail: 'Roteiro em processamento.' }), {
            status: 409,
            headers: { 'Content-Type': 'application/json' },
          }),
      ),
    );

    await expect(criarViagem(form)).rejects.toMatchObject({
      name: 'ApiError',
      message: 'Roteiro em processamento.',
      status: 409,
    });
  });

  it('preserva erros 422 estruturados por campo', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        Response.json(
          {
            detail: [
              { loc: ['body', 'origem_cidade'], msg: 'Cidade inválida', type: 'value_error' },
              { loc: ['body', 'preco_combustivel_l'], msg: 'Preço inválido', type: 'value_error' },
              { loc: ['body', 'segredo'], msg: 'Não expor', type: 'value_error' },
            ],
          },
          { status: 422 },
        ),
      ),
    );
    await expect(criarViagem(form)).rejects.toMatchObject({
      status: 422,
      fieldErrors: { origem_cidade: 'Cidade inválida', preco_combustivel_l: 'Preço inválido' },
    });
  });
});

describe('histórico na fronteira HTTP', () => {
  afterEach(() => vi.restoreAllMocks());

  it('normaliza campos ausentes sem rejeitar a viagem identificada', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ viagens: [{ id: 'partial', origem: 'Recife - PE' }] })),
    );

    const result = await listarViagens();

    expect(result.viagens).toEqual([
      expect.objectContaining({
        id: 'partial',
        origem: 'Recife - PE',
        destino: 'Aguardando dados',
        clima: expect.objectContaining({ temperatura: 'Aguardando dados' }),
        percurso: { distancia: 'Aguardando dados', tempo: 'Aguardando dados' },
      }),
    ]);
  });

  it('descarta itens sem identificador seguro e preserva os válidos', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ viagens: [{ origem: 'Sem id' }, trip] })),
    );

    await expect(listarViagens()).resolves.toMatchObject({
      viagens: [expect.objectContaining({ id: 'trip-1' })],
    });
  });

  it('rejeita envelope de listagem inválido', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ viagens: 'não é lista' })),
    );

    await expect(listarViagens()).rejects.toBeInstanceOf(ApiContractError);
  });
});

describe('propagação de Accept-Language em chamadas à API e SSE (Issue #13b · T0005)', () => {
  afterEach(() => {
    window.localStorage.removeItem(IDIOMA_STORAGE_KEY);
    definirIdiomaAtual('pt-BR');
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('envia Accept-Language em toda chamada via requestHeaders, request, criarViagem e streamGuiaTuristico', async () => {
    expect(requestHeaders().get('Accept-Language')).toBe('pt-BR');

    definirIdiomaAtual('ar');
    expect(requestHeaders().get('Accept-Language')).toBe('ar');
    expect(document.documentElement.lang).toBe('ar');
    expect(document.documentElement.dir).toBe('rtl');

    const headersRecebidos: Array<string | null> = [];
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      const hdrs = new Headers(init?.headers);
      headersRecebidos.push(hdrs.get('Accept-Language'));
      return Response.json({
        usuario: { id: 'v1', nome: 'Visitante', tipo: 'visitante' },
        google_client_id: '',
        ufs: ['PI'],
        viagem: trip,
      });
    });
    vi.stubGlobal('fetch', fetchMock);

    await carregarSessao();
    definirIdiomaAtual('en');
    await criarViagem(form);

    definirIdiomaAtual('hi');
    await streamGuiaTuristico(
      {
        destino: 'Piripiri - PI',
        dias_estadia: 2,
      },
      {
        onChunk: () => undefined,
        onDone: () => undefined,
        onError: () => undefined,
      },
    );

    expect(headersRecebidos).toEqual(['ar', 'en', 'hi']);
  });
});
