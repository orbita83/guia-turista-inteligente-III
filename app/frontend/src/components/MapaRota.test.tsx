import { act, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import L from 'leaflet';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test';

import { buscarPostosAoLongoDaRota } from '../services/postosApi';
import type { RotaAlternativa, RoteiroFormData, Viagem } from '../types/domain';
import type { PostoAnp, ResultadoPostosAnp } from '../types/postos';
import { MapaRota } from './MapaRota';

vi.mock('../services/postosApi');

const buscarPostos = vi.mocked(buscarPostosAoLongoDaRota);
const data_referencia = '2026-01-01';

beforeEach(() => {
  buscarPostos.mockReset().mockResolvedValue({ postos: [], data_reference_date: data_referencia });
});

afterEach(() => vi.restoreAllMocks());

const trip: Viagem = {
  id: 'trip-1',
  origem: 'Recife - PE',
  destino: 'Olinda - PE',
  clima: { temperatura: '28 °C', umidade: '70%', vento: '12 km/h' },
  percurso: { distancia: '8 km', tempo: '20 min' },
  dicas_destino: '',
};

const principal: RotaAlternativa = {
  id: 'principal',
  titulo: 'Rota principal',
  tipoRotulo: 'Principal',
  descricao: 'Via principal',
  resumoDestaque: 'Rota recebida',
  distanciaKm: 8,
  tempoFormatado: '20 min',
  pedagios: 0,
  autonomiaKm: 300,
  coordenadas: [
    [-8.05, -34.88],
    [-8.02, -34.85],
  ],
  paradas: [],
  topografia: {
    altitudeMaximaM: 10,
    desnivelSubidaM: 2,
    desnivelDescidaM: 1,
    desnivelLiquidoM: 1,
    cotaMinimaM: 2,
    cotaMaximaM: 10,
    penalizacaoConsumoPct: 0,
  },
  custos: { combustivelOuEnergia: 5, pedagios: 0, total: 5, passageiros: 1, valorPorPassageiro: 5 },
};

describe('F02 — geometria confirmada', () => {
  it('mostra indisponibilidade e preserva distância e duração textuais sem geometria', () => {
    render(<MapaRota viagem={trip} />);
    expect(
      screen.getByText('Traçado rodoviário indisponível para esta viagem.'),
    ).toBeInTheDocument();
    expect(screen.getByText('Distância informada: 8 km.')).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: /Traçado de/i })).not.toBeInTheDocument();
  });

  it('desenha a geometria recebida sem inventar alternativa', () => {
    render(
      <MapaRota
        viagem={{ ...trip, percurso: { ...trip.percurso, geometria: principal.coordenadas } }}
      />,
    );
    expect(screen.getByRole('region', { name: /Traçado de Recife/i })).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'Rotas disponíveis' })).not.toBeInTheDocument();
  });

  it('seleciona apenas alternativas recebidas', async () => {
    const user = userEvent.setup();
    const economica: RotaAlternativa = {
      ...principal,
      id: 'economica',
      titulo: 'Rota econômica',
      distanciaKm: 9,
      tempoFormatado: '25 min',
      custos: { ...principal.custos, total: 7 },
      coordenadas: [
        [-8.05, -34.88],
        [-8.01, -34.85],
      ],
    };
    const onRotaChange = vi.fn();
    const { rerender } = render(
      <MapaRota viagem={{ ...trip, rotas: [principal, economica] }} onRotaChange={onRotaChange} />,
    );
    await user.click(screen.getByRole('button', { name: 'Rota econômica' }));
    expect(onRotaChange).toHaveBeenLastCalledWith(economica);
    rerender(
      <MapaRota
        viagem={{ ...trip, rotas: [principal, economica] }}
        rotaAtivaId="economica"
        onRotaChange={onRotaChange}
      />,
    );
    expect(screen.getByRole('region', { name: 'Descrição textual da rota' })).toHaveTextContent(
      '9 km',
    );
    expect(screen.getByLabelText('Custos da rota selecionada')).toHaveTextContent(/R\$\s*7,00/);
  });

  it('mostra alternativa OSRM sem inventar custos ou relevo', async () => {
    const user = userEvent.setup();
    const alternativa = {
      distancia: '9 km',
      tempo: '25 min',
      geometria: [
        [-8.05, -34.88],
        [-8.01, -34.85],
      ] as [number, number][],
    };
    const onChange = vi.fn();
    const viagem = {
      ...trip,
      percurso: { ...trip.percurso, geometria: principal.coordenadas, alternativas: [alternativa] },
    };
    const { rerender } = render(<MapaRota viagem={viagem} onAlternativaChange={onChange} />);
    await user.click(screen.getByRole('button', { name: 'Alternativa 1 (9 km)' }));
    expect(onChange).toHaveBeenCalledWith(0);
    rerender(<MapaRota viagem={viagem} alternativaAtiva={0} onAlternativaChange={onChange} />);
    expect(screen.getByRole('region', { name: 'Descrição textual da rota' })).toHaveTextContent(
      '9 km',
    );
    expect(screen.queryByText(/Custo total:/)).not.toBeInTheDocument();
    expect(
      screen.getByText('Perfil de elevação indisponível para esta viagem.'),
    ).toBeInTheDocument();
  });

  it('explica quota de elevação na rota afetada sem esconder o perfil de outra alternativa', () => {
    const viagem: Viagem = {
      ...trip,
      percurso: {
        ...trip.percurso,
        geometria: principal.coordenadas,
        statusAltimetria: 'cota_excedida',
        alternativas: [
          {
            distancia: '9 km',
            tempo: '25 min',
            geometria: principal.coordenadas,
            perfilElevacao: [
              { distanciaKm: 0, altitudeM: 42 },
              { distanciaKm: 9, altitudeM: 84 },
            ],
          },
        ],
      },
    };
    const { rerender } = render(<MapaRota viagem={viagem} />);
    expect(screen.getByText(/atingiu o limite de uso do Open-Elevation/)).toBeInTheDocument();
    expect(screen.queryByRole('img', { name: /Perfil de elevação de/ })).not.toBeInTheDocument();
    rerender(<MapaRota viagem={viagem} alternativaAtiva={0} />);
    expect(
      screen.getByRole('img', { name: /Perfil de elevação de 42 a 84 metros/ }),
    ).toBeInTheDocument();
    expect(screen.queryByText(/atingiu o limite de uso do Open-Elevation/)).not.toBeInTheDocument();
  });

  it('identifica pontos projetados e não os atribui a outra alternativa', () => {
    const parada = {
      id: 'p1',
      nome: 'Ponto projetado',
      km: 90,
      tipo: 'combustivel' as const,
      nivelBateriaOuTanquePct: 22,
      coordenadas: [-8.03, -34.86] as [number, number],
      origem: 'projetado' as const,
    };
    const viagem = {
      ...trip,
      percurso: {
        ...trip.percurso,
        geometria: principal.coordenadas,
        autonomia: {
          sucesso: true,
          solucaoSegura: true,
          autonomiaMaximaKm: 120,
          paradas: [parada],
        },
        alternativas: [{ distancia: '9 km', tempo: '25 min', geometria: principal.coordenadas }],
      },
    };
    const { rerender } = render(<MapaRota viagem={viagem} />);
    expect(screen.getByText(/ponto projetado, não confirmado/)).toBeInTheDocument();
    rerender(<MapaRota viagem={viagem} alternativaAtiva={0} />);
    expect(screen.queryByText(/ponto projetado, não confirmado/)).not.toBeInTheDocument();
  });

  it('mostra o perfil da rota selecionada sem misturar alternativas', () => {
    const viagem = {
      ...trip,
      percurso: {
        ...trip.percurso,
        geometria: principal.coordenadas,
        perfilElevacao: [
          { distanciaKm: 0, altitudeM: 1 },
          { distanciaKm: 8, altitudeM: 5 },
        ],
        alternativas: [
          {
            distancia: '9 km',
            tempo: '25 min',
            geometria: principal.coordenadas,
            perfilElevacao: [
              { distanciaKm: 0, altitudeM: 42 },
              { distanciaKm: 9, altitudeM: 84 },
            ],
          },
        ],
      },
    };
    const { rerender } = render(<MapaRota viagem={viagem} />);
    expect(
      screen.getByRole('img', { name: /Perfil de elevação de 1 a 5 metros/ }),
    ).toBeInTheDocument();
    rerender(<MapaRota viagem={viagem} alternativaAtiva={0} />);
    expect(
      screen.getByRole('img', { name: /Perfil de elevação de 42 a 84 metros/ }),
    ).toBeInTheDocument();
  });

  it('apresenta custos e rateio parciais sem declarar pedágio zero', () => {
    const custos = {
      custoPropulsao: '100.00',
      custoTotal: '100.00',
      totalCompleto: false,
      cotas: [
        { passageiro: 1, valor: '33.34' },
        { passageiro: 2, valor: '33.33' },
        { passageiro: 3, valor: '33.33' },
      ],
    };
    render(
      <MapaRota
        viagem={{
          ...trip,
          percurso: { ...trip.percurso, geometria: principal.coordenadas, custos },
        }}
      />,
    );
    expect(screen.getByLabelText('Custos da rota selecionada')).toHaveTextContent(
      'Custo parcial: pedágios indisponíveis',
    );
    expect(screen.getByLabelText('Custos da rota selecionada')).toHaveTextContent('100,00');
    expect(screen.getByText(/Passageiro 1:/)).toHaveTextContent('33,34');
    expect(screen.getByText(/Passageiro 2:/)).toHaveTextContent('33,33');
    expect(screen.getByText(/não é o custo final/)).toBeInTheDocument();
    expect(
      screen.getByRole('region', { name: 'Divisão de custos entre passageiros' }),
    ).toHaveTextContent('Rateio parcial: os valores por passageiro não incluem todos os pedágios.');
  });

  it('desenha somente séries altimétricas recebidas e mantém estado vazio sem dados', () => {
    const withElevation: Viagem = {
      ...trip,
      percurso: {
        ...trip.percurso,
        perfilElevacao: [
          { distanciaKm: 0, altitudeM: 2 },
          { distanciaKm: 8, altitudeM: 20 },
        ],
      },
    };
    const { rerender } = render(<MapaRota viagem={withElevation} />);
    expect(
      screen.getByRole('img', { name: /Perfil de elevação de 2 a 20 metros/ }),
    ).toBeInTheDocument();
    rerender(<MapaRota viagem={trip} />);
    expect(
      screen.getByText('Perfil de elevação indisponível para esta viagem.'),
    ).toBeInTheDocument();
  });

  it('renderiza a seção Topografia & Relevo da Rota conforme o wireframe da seção 3.3', async () => {
    const user = userEvent.setup();
    const viagemComAltimetria: Viagem = {
      ...trip,
      percurso: {
        ...trip.percurso,
        geometria: principal.coordenadas,
        topografia: {
          altitudeMaximaM: 675,
          cotaMinimaM: 5,
          cotaMaximaM: 675,
          desnivelSubidaM: 918,
          desnivelDescidaM: 1055,
          desnivelLiquidoM: -137,
          subidasAcumuladasM: 918,
          descidasAcumuladasM: 1055,
          penalizacaoConsumoPct: 6.9,
          fatorTerreno: 'ondulado',
          rendimentoRealKmL: 11.2,
        },
        perfilElevacao: [
          { distanciaKm: 0, altitudeM: 5 },
          { distanciaKm: 4, altitudeM: 675 },
          { distanciaKm: 8, altitudeM: 50 },
        ],
      },
    };

    render(
      <MapaRota
        viagem={viagemComAltimetria}
        formParams={{
          origem_cidade: 'Recife',
          origem_uf: 'PE',
          destino_cidade: 'Olinda',
          destino_uf: 'PE',
          propulsao: 'combustao',
          consumo_km_l: 12.0,
        }}
      />,
    );

    // Cabeçalho e badge da topografia
    expect(screen.getByText('Topografia & Relevo da Rota')).toBeInTheDocument();
    expect(screen.getByText(/Terreno Ondulado \(\+6\.9%\)/)).toBeInTheDocument();

    // Métricas de consumo
    expect(screen.getByText('Consumo nominal:')).toBeInTheDocument();
    expect(screen.getByText('12.0 km/l')).toBeInTheDocument();
    expect(screen.getByText(/Rendimento Real:/)).toBeInTheDocument();

    // Desníveis e inclinações
    expect(screen.getByText(/Subidas acumuladas:/)).toHaveTextContent('+918m');
    expect(screen.getByText(/Descidas acumuladas:/)).toHaveTextContent('-1055m');
    expect(screen.getByText(/Desnível líquido:/)).toHaveTextContent('-137m');

    // Badges do perfil topográfico
    expect(screen.getByText('Cota Mín: 5m')).toBeInTheDocument();
    expect(screen.getByText(/Perfil Topográfico de Elevação/)).toBeInTheDocument();
    expect(screen.getByText('Cota Máx: 675m')).toBeInTheDocument();

    // Toggle de exibição do gráfico
    const toggleButton = screen.getByRole('button', { name: 'Ocultar perfil ▴' });
    expect(toggleButton).toBeInTheDocument();
    expect(
      screen.getByRole('img', { name: /Perfil de elevação de 5 a 675 metros/ }),
    ).toBeInTheDocument();

    // Clica para ocultar
    await user.click(toggleButton);
    expect(screen.getByRole('button', { name: 'Ver perfil ▾' })).toBeInTheDocument();
    expect(screen.queryByRole('img', { name: /Perfil de elevação/ })).not.toBeInTheDocument();

    // Clica para expandir novamente
    await user.click(screen.getByRole('button', { name: 'Ver perfil ▾' }));
    expect(
      screen.getByRole('img', { name: /Perfil de elevação de 5 a 675 metros/ }),
    ).toBeInTheDocument();
  });

  it('apresenta controles de propulsão, grade de 6 métricas com ícones e painel de sugestões conforme o wireframe 03-mapa-e-autonomia', async () => {
    const user = userEvent.setup();
    const viagemCompleta: Viagem = {
      ...trip,
      percurso: {
        ...trip.percurso,
        distancia: '932.5 km',
        tempo: '14h 2min de carro',
        geometria: principal.coordenadas,
        autonomia: {
          sucesso: true,
          solucaoSegura: true,
          autonomiaMaximaKm: 562,
          paradas: [
            {
              id: 'p1',
              nome: 'Posto de Teste',
              km: 450,
              nivelBateriaOuTanquePct: 20,
              coordenadas: [-8.03, -34.86],
              tipo: 'combustivel',
              origem: 'verificado',
            },
          ],
        },
        topografia: {
          altitudeMaximaM: 675,
          cotaMinimaM: 5,
          cotaMaximaM: 675,
          desnivelSubidaM: 918,
          desnivelDescidaM: 1055,
          desnivelLiquidoM: -137,
          subidasAcumuladasM: 918,
          descidasAcumuladasM: 1055,
          penalizacaoConsumoPct: 6.9,
          fatorTerreno: 'ondulado',
        },
        alternativas: [
          {
            distancia: '1081.1 km',
            tempo: '16h 1min de carro',
            geometria: principal.coordenadas,
            topografia: {
              altitudeMaximaM: 1200,
              cotaMinimaM: 10,
              cotaMaximaM: 1200,
              desnivelSubidaM: 1180,
              desnivelDescidaM: 950,
              desnivelLiquidoM: 230,
              subidasAcumuladasM: 1180,
              descidasAcumuladasM: 950,
              penalizacaoConsumoPct: 8.5,
              fatorTerreno: 'montanhoso',
            },
          },
        ],
      },
    };

    const onAlternativaChange = vi.fn();
    render(
      <MapaRota
        viagem={viagemCompleta}
        formParams={{
          origem_cidade: 'Recife',
          origem_uf: 'PE',
          destino_cidade: 'Olinda',
          destino_uf: 'PE',
          propulsao: 'combustao',
          consumo_km_l: 12.0,
          eficiencia_km_kwh: 6.0,
        }}
        onAlternativaChange={onAlternativaChange}
      />,
    );

    // A propulsão identifica o cálculo recebido; alterá-la exige novo planejamento.
    expect(screen.getByRole('group', { name: 'Veículo do planejamento' })).toHaveTextContent(
      'Combustão',
    );
    expect(screen.queryByRole('button', { name: /Elétrico/ })).not.toBeInTheDocument();
    expect(screen.getByText('12.0 km/l')).toBeInTheDocument();

    // Trecho 1: Grade de 6 métricas com ícones e valores estilizados
    expect(screen.getByText('DISTÂNCIA')).toBeInTheDocument();
    expect(screen.getByText('932.5 km')).toBeInTheDocument();

    expect(screen.getByText('DURAÇÃO')).toBeInTheDocument();
    expect(screen.getByText('14h 2min')).toBeInTheDocument();

    expect(screen.getByText('PARADAS')).toBeInTheDocument();
    expect(screen.getByText('1 parada(s)')).toBeInTheDocument();

    expect(screen.getByText('AUTONOMIA')).toBeInTheDocument();
    expect(screen.getByText('~562 km')).toBeInTheDocument();

    expect(screen.getByText('SUGESTÃO DE ROTA')).toBeInTheDocument();
    expect(screen.getByText('Mais ágil')).toBeInTheDocument();

    expect(screen.getByText('TOPOGRAFIA')).toBeInTheDocument();
    expect(screen.getByText('Terreno Ondulado')).toBeInTheDocument();

    // Trecho 2: Painel de Sugestões de Trajeto Rodoviário
    expect(screen.getByText(/Sugestões de Trajeto Rodoviário/)).toBeInTheDocument();
    expect(screen.getByText(/trajeto principal mais ágil/)).toBeInTheDocument();

    // Linha 1 (Sugestão 01) e badge "Em exibição"
    expect(screen.getAllByText('Sugestão 01').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/Menor tempo e despesas de viagem/)).toBeInTheDocument();
    expect(screen.getByText(/Em exibição/)).toBeInTheDocument();

    // Linha 2 (Sugestão 02)
    expect(screen.getAllByText('Sugestão 02').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/1081.1 km · 16h 1min · ⛰️ \+1180m/)).toBeInTheDocument();

    // Clica na Sugestão 02
    await user.click(screen.getByRole('button', { name: /Alternativa 1/i }));
    expect(onAlternativaChange).toHaveBeenCalledWith(0);
  });
});

describe('issue #60 — propulsão vinculada à viagem calculada', () => {
  const combustao: RoteiroFormData = {
    origem_cidade: 'Recife',
    origem_uf: 'PE',
    destino_cidade: 'Olinda',
    destino_uf: 'PE',
    propulsao: 'combustao',
    consumo_km_l: 12,
    capacidade_tanque_l: 50,
    preco_combustivel_l: 6,
  };
  const eletrico: RoteiroFormData = {
    ...combustao,
    propulsao: 'eletrico',
    eficiencia_km_kwh: 6,
    capacidade_bateria_kwh: 60,
    preco_energia_kwh: 1.5,
  };
  const viagemCombustao: Viagem = {
    ...trip,
    parametros: combustao,
    percurso: {
      distancia: '163.9 km',
      tempo: '2h 12min',
      geometria: principal.coordenadas,
      autonomia: { sucesso: true, solucaoSegura: true, autonomiaMaximaKm: 600, paradas: [] },
      custos: {
        custoPropulsao: '81.96',
        custoTotal: '81.96',
        totalCompleto: false,
        cotas: [{ passageiro: 1, valor: '81.96' }],
      },
    },
  };
  const viagemEletrica: Viagem = {
    ...trip,
    id: 'trip-eletrica',
    parametros: eletrico,
    rotas: [{ ...principal, autonomiaKm: 360 }],
  };

  it('preserva custos e autonomia de combustão sem oferecer troca visual para elétrico', () => {
    render(<MapaRota viagem={viagemCombustao} formParams={eletrico} />);
    expect(screen.getByRole('group', { name: 'Veículo do planejamento' })).toHaveTextContent(
      'Veículo calculado: Combustão',
    );
    expect(
      screen.getByText(/Para mudar o veículo, altere o tipo no formulário/),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Combustão|Elétrico/ })).not.toBeInTheDocument();
    const custos = screen.getByLabelText('Custos da rota selecionada');
    expect(custos).toHaveTextContent(/Combustível:\s*R\$\s*81,96/);
    expect(custos).not.toHaveTextContent('Energia');
    expect(screen.getByText('~600 km')).toBeInTheDocument();
    expect(screen.getByText('12.0 km/l')).toBeInTheDocument();
    expect(
      screen.getByRole('region', { name: 'Divisão de custos entre passageiros' }),
    ).toHaveTextContent(/R\$\s*81,96/);
  });

  it('recupera propulsão e parâmetros da viagem selecionada sem herdar os da anterior', () => {
    const { rerender } = render(<MapaRota viagem={viagemCombustao} formParams={combustao} />);
    rerender(<MapaRota viagem={viagemEletrica} formParams={combustao} />);
    expect(screen.getByRole('group', { name: 'Veículo do planejamento' })).toHaveTextContent(
      'Elétrico (EV)',
    );
    expect(screen.getByText('Consumo nominal:').parentElement).toHaveTextContent('6.0 km/kWh');
    expect(screen.getByText('~360 km')).toBeInTheDocument();
    expect(screen.getByLabelText('Custos da rota selecionada')).toHaveTextContent(
      /Energia:\s*R\$\s*5,00/,
    );
    expect(screen.queryByText('12.0 km/l')).not.toBeInTheDocument();
    rerender(<MapaRota viagem={viagemCombustao} />);
    expect(screen.getByText('12.0 km/l')).toBeInTheDocument();
    expect(screen.getByLabelText('Custos da rota selecionada')).toHaveTextContent('Combustível:');
  });

  it('não inventa propulsão nem consumo para uma viagem antiga sem parâmetros', () => {
    const { rerender } = render(<MapaRota viagem={viagemEletrica} />);
    rerender(<MapaRota viagem={{ ...trip, rotas: [principal] }} formParams={null} />);
    expect(screen.getByRole('group', { name: 'Veículo do planejamento' })).toHaveTextContent(
      'Não informado',
    );
    expect(screen.queryByText(/\d\.\d km\/(l|kWh)/)).not.toBeInTheDocument();
    expect(screen.getByLabelText('Custos da rota selecionada')).toHaveTextContent('Propulsão:');
  });

  it('não reutiliza rendimento de combustão quando faltam parâmetros elétricos', () => {
    render(
      <MapaRota
        viagem={{
          ...viagemEletrica,
          parametros: { ...eletrico, eficiencia_km_kwh: undefined },
          rotas: [{ ...principal, topografia: { ...principal.topografia, rendimentoRealKmL: 12 } }],
        }}
      />,
    );
    expect(screen.queryByText(/\d\.\d km\/(l|kWh)/)).not.toBeInTheDocument();
  });
});

describe('postos ANP no mapa', () => {
  const viagem = { ...trip, percurso: { ...trip.percurso, geometria: principal.coordenadas } };
  const posto: PostoAnp = {
    cnpj: '00.000.000/0000-01',
    legal_name: 'FIXTURE - posto ANP',
    authorized_since: '2014-01-01',
    authorization_years: 12,
    rating: null,
    fuels: ['gasolina_comum', 'etanol', 'diesel_s10'],
    latitude: -8.03,
    longitude: -34.86,
    distance_from_route_km: 0.1,
    rank: 1,
  };

  function responderCom(...postos: PostoAnp[]) {
    buscarPostos.mockResolvedValue({ postos, data_reference_date: data_referencia });
  }

  it('remove postos de combustível na viagem elétrica e ignora a consulta anterior atrasada', async () => {
    let resolver: (resultado: ResultadoPostosAnp) => void = () => undefined;
    buscarPostos.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolver = resolve;
        }),
    );
    const { rerender } = render(<MapaRota viagem={viagem} />);
    const sinal = buscarPostos.mock.calls[0][1];
    rerender(
      <MapaRota
        viagem={{
          ...viagem,
          id: 'eletrica',
          parametros: {
            origem_cidade: 'Recife',
            origem_uf: 'PE',
            destino_cidade: 'Olinda',
            destino_uf: 'PE',
            propulsao: 'eletrico',
            eficiencia_km_kwh: 6,
          },
        }}
      />,
    );
    expect(sinal.aborted).toBe(true);
    await act(async () => {
      resolver({ postos: [posto], data_reference_date: data_referencia });
    });
    expect(buscarPostos).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('button', { name: /Posto ANP:/ })).not.toBeInTheDocument();
    expect(
      screen.queryByText(/Carregando postos ANP|Nenhum posto no trecho|Postos ANP/),
    ).not.toBeInTheDocument();
    expect(screen.getByRole('region', { name: /Traçado de Recife/ })).toBeInTheDocument();
  });

  it('limpa marcadores de combustível ao selecionar viagem elétrica com a mesma geometria', async () => {
    responderCom(posto);
    const { rerender } = render(<MapaRota viagem={viagem} />);
    await screen.findByRole('button', { name: 'Posto ANP: FIXTURE - posto ANP' });
    rerender(
      <MapaRota
        viagem={viagem}
        formParams={{
          origem_cidade: 'Recife',
          origem_uf: 'PE',
          destino_cidade: 'Olinda',
          destino_uf: 'PE',
          propulsao: 'eletrico',
          eficiencia_km_kwh: 6,
        }}
      />,
    );
    expect(screen.queryByRole('button', { name: /Posto ANP:/ })).not.toBeInTheDocument();
    expect(screen.queryByText('Postos ANP')).not.toBeInTheDocument();
    rerender(<MapaRota viagem={viagem} />);
    await screen.findByRole('button', { name: 'Posto ANP: FIXTURE - posto ANP' });
  });

  it('abre só por clique e mostra os cinco campos com texto seguro', async () => {
    const nome = '<img src=x onerror="alert(1)"> FIXTURE';
    responderCom({ ...posto, legal_name: nome });
    const criarMarcador = vi.spyOn(L, 'marker');
    render(<MapaRota viagem={viagem} />);
    await screen.findByRole('button', { name: `Posto ANP: ${nome}` });
    const marcador = criarMarcador.mock.results[0].value as L.Marker;

    expect(marcador.isPopupOpen()).toBe(false);
    marcador.fire('mouseover');
    expect(marcador.isPopupOpen()).toBe(false);
    marcador.fire('click', { latlng: marcador.getLatLng() });
    expect(marcador.isPopupOpen()).toBe(true);

    const campos = within(screen.getByText('Razão social').closest('dl')!);
    expect(campos.getByText(nome)).toBeInTheDocument();
    expect(campos.getByText('00.000.000/0000-01')).toBeInTheDocument();
    expect(campos.getByText('Sem avaliação')).toBeInTheDocument();
    expect(campos.getByText('Autorizado há 12 anos')).toBeInTheDocument();
    expect(campos.getByText('Gasolina comum, Etanol, Diesel S10')).toBeInTheDocument();
    expect(campos.queryByRole('img')).not.toBeInTheDocument();
  });

  it('abre com Enter no marcador focado e preserva o pop-up ao atualizar outros dados', async () => {
    responderCom({ ...posto, rating: 0, authorization_years: 1 });
    const { rerender } = render(<MapaRota viagem={viagem} />);
    const marcador = await screen.findByRole('button', { name: 'Posto ANP: FIXTURE - posto ANP' });
    expect(marcador).toHaveAttribute('tabindex', '0');
    marcador.focus();
    expect(marcador).toHaveFocus();
    fireEvent.keyPress(marcador, { key: ' ', code: 'Space', charCode: 32, keyCode: 32 });
    expect(screen.queryByText('0 / 5')).not.toBeInTheDocument();
    fireEvent.keyPress(marcador, { key: 'Enter', code: 'Enter', charCode: 13, keyCode: 13 });
    expect(screen.getByText('0 / 5')).toBeInTheDocument();
    expect(screen.getByText('Autorizado há 1 ano')).toBeInTheDocument();

    rerender(
      <MapaRota
        viagem={{
          ...viagem,
          percurso: {
            ...viagem.percurso,
            geometria: principal.coordenadas.map(([lat, lon]) => [lat, lon]),
            autonomia: {
              sucesso: true,
              solucaoSegura: true,
              paradas: [],
            },
          },
        }}
      />,
    );
    expect(screen.getByRole('button', { name: 'Posto ANP: FIXTURE - posto ANP' })).toBe(marcador);
    expect(screen.getByText('0 / 5')).toBeInTheDocument();
    expect(buscarPostos).toHaveBeenCalledTimes(1);
  });

  it('cancela a consulta da rota anterior e ignora uma resposta atrasada', async () => {
    let resolverAnterior: (resultado: ResultadoPostosAnp) => void = () => undefined;
    buscarPostos.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolverAnterior = resolve;
        }),
    );
    const { rerender } = render(<MapaRota viagem={viagem} />);
    expect(screen.getByText('Carregando postos ANP…')).toBeInTheDocument();
    expect(buscarPostos.mock.calls[0][1].aborted).toBe(false);

    rerender(
      <MapaRota
        viagem={{
          ...viagem,
          percurso: {
            ...viagem.percurso,
            geometria: [
              [-8.04, -34.87],
              [-8.01, -34.85],
            ],
          },
        }}
      />,
    );
    expect(buscarPostos.mock.calls[0][1].aborted).toBe(true);
    expect(await screen.findByText('Nenhum posto no trecho')).toBeInTheDocument();
    await act(async () => {
      resolverAnterior({ postos: [posto], data_reference_date: data_referencia });
    });
    expect(screen.queryByRole('button', { name: /Posto ANP:/ })).not.toBeInTheDocument();
  });

  it('mostra a falha da consulta sem esconder a rota', async () => {
    buscarPostos.mockRejectedValueOnce(new Error('Falha de rede'));
    render(<MapaRota viagem={viagem} />);
    expect(
      await screen.findByText('Não foi possível carregar os postos ANP para esta rota.'),
    ).toBeInTheDocument();
    expect(screen.getByRole('region', { name: /Traçado de Recife/i })).toBeInTheDocument();
  });
});
