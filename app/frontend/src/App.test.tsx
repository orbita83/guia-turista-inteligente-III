import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test';

import { App } from './App';

describe('App', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response(
            JSON.stringify({ usuario: null, google_client_id: 'client-id', ufs: ['PE', 'BA'] }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          ),
      ),
    );
  });

  it('persiste o tema escuro e permite voltar ao claro', async () => {
    const user = userEvent.setup();
    const { unmount } = render(<App />);
    await user.click(screen.getByRole('button', { name: 'Ativar tema escuro' }));
    expect(document.documentElement).toHaveAttribute('data-theme', 'dark');
    expect(localStorage.getItem('guia_turista_theme')).toBe('dark');

    unmount();
    render(<App />);
    await user.click(screen.getByRole('button', { name: 'Ativar tema claro' }));
    expect(document.documentElement).toHaveAttribute('data-theme', 'light');
    expect(localStorage.getItem('guia_turista_theme')).toBe('light');
  });

  afterEach(() => vi.unstubAllGlobals());

  it('identifica a aplicação e apresenta a entrada de visitante', async () => {
    render(<App />);

    expect(screen.getByRole('heading', { name: 'Guia do Turista Brasil' })).toBeInTheDocument();
    expect(
      await screen.findByRole('button', { name: '👤 Entrar como Visitante' }),
    ).toBeInTheDocument();
  });

  it('cancela a requisição de planejamento e mantém os campos preenchidos', async () => {
    const user = userEvent.setup();
    let planningSignal: AbortSignal | undefined;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url =
          typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
        if (url.endsWith('/auth/session'))
          return Response.json({
            usuario: { id: 'visitor-1', nome: 'Visitante', email: '', foto: '', tipo: 'visitante' },
            google_client_id: '',
            ufs: ['PE'],
          });
        if (url.endsWith('/roteiros/minhas-viagens')) return Response.json({ viagens: [] });
        if (url.endsWith('/healthz')) return Response.json({ status: 'ok' });
        if (url.endsWith('/roteiros/planejar')) {
          planningSignal = init?.signal ?? undefined;
          return new Promise<Response>((_, reject) => {
            planningSignal?.addEventListener('abort', () =>
              reject(new DOMException('Aborted', 'AbortError')),
            );
          });
        }
        return Response.json({ detail: 'Not found' }, { status: 404 });
      }),
    );

    render(<App />);
    await screen.findByRole('heading', { name: 'Planejador de Viagens' });
    await user.type(screen.getByLabelText('Cidade de origem'), 'Recife');
    await user.selectOptions(screen.getByLabelText('UF de origem'), 'PE');
    await user.type(screen.getByLabelText('Cidade de destino'), 'Olinda');
    await user.selectOptions(screen.getByLabelText('UF de destino'), 'PE');
    await user.click(screen.getByRole('button', { name: /Cultural/i }));
    await user.click(screen.getByText(/Personalizar parâmetros/i));
    await user.type(screen.getByLabelText('Preço por litro'), '6.10');
    await user.click(screen.getByRole('button', { name: /Planejar viagem/i }));
    await user.click(await screen.findByRole('button', { name: /Cancelar/i }));
    expect(planningSignal?.aborted).toBe(true);
    expect(screen.getByLabelText('Cidade de origem')).toHaveValue('Recife');
    expect(screen.getByLabelText('Cidade de destino')).toHaveValue('Olinda');
    expect(screen.getByRole('button', { name: /Planejar viagem/i })).toBeEnabled();
  });

  it('500 no planejamento mostra erro amigável com trace_id e mantém o formulário usável (#3)', async () => {
    const user = userEvent.setup();
    let chamadasPlanejar = 0;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url =
          typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
        if (url.endsWith('/auth/session'))
          return Response.json({
            usuario: { id: 'visitor-1', nome: 'Visitante', email: '', foto: '', tipo: 'visitante' },
            google_client_id: '',
            ufs: ['PE'],
          });
        if (url.endsWith('/roteiros/minhas-viagens')) return Response.json({ viagens: [] });
        if (url.endsWith('/healthz')) return Response.json({ status: 'ok' });
        if (url.endsWith('/roteiros/planejar')) {
          chamadasPlanejar += 1;
          return Response.json(
            { detail: 'Algo deu errado. Informe o código ao suporte.', trace_id: 'a1b2c3d4e5f6' },
            { status: 500, headers: { 'X-Request-ID': 'a1b2c3d4e5f6' } },
          );
        }
        return Response.json({ detail: 'Not found' }, { status: 404 });
      }),
    );

    render(<App />);
    await screen.findByRole('heading', { name: 'Planejador de Viagens' });
    await user.type(screen.getByLabelText('Cidade de origem'), 'Recife');
    await user.selectOptions(screen.getByLabelText('UF de origem'), 'PE');
    await user.type(screen.getByLabelText('Cidade de destino'), 'Olinda');
    await user.selectOptions(screen.getByLabelText('UF de destino'), 'PE');
    await user.click(screen.getByRole('button', { name: /Cultural/i }));
    await user.click(screen.getByText(/Personalizar parâmetros/i));
    await user.type(screen.getByLabelText('Preço por litro'), '6.10');
    await user.click(screen.getByRole('button', { name: /Planejar viagem/i }));
    await vi.waitFor(() => expect(chamadasPlanejar).toBe(1));

    const bloco = await vi.waitFor(() => {
      const achado = screen
        .getAllByRole('alert')
        .find((el) => el.textContent?.includes('a1b2c3d4e5f6'));
      if (!achado) throw new Error('erro amigável com o trace_id ainda não apareceu');
      return achado;
    });
    expect(bloco).toHaveTextContent('Algo deu errado ao gerar o roteiro.');
    expect(bloco).toHaveTextContent('informe o código: a1b2c3d4e5f6');
    expect(bloco.textContent).not.toMatch(/stack|Traceback|RuntimeError|latência|X-Process-Time/i);

    // Só o bloco do planejamento falhou: a tela continua utilizável.
    expect(screen.getByLabelText('Cidade de origem')).toHaveValue('Recife');
    expect(screen.getByLabelText('Cidade de destino')).toHaveValue('Olinda');
    expect(screen.getByRole('button', { name: /Planejar viagem/i })).toBeEnabled();

    await user.click(screen.getByRole('button', { name: 'Tentar novamente' }));
    await vi.waitFor(() => expect(chamadasPlanejar).toBe(2));
  });

  it('mostra o painel desde a sessão e atualiza seus dados após planejamento', async () => {
    const user = userEvent.setup();
    let loggedIn = true;
    const usuario = {
      id: 'user-1',
      nome: 'Pessoa Teste',
      email: 'person@example.invalid',
      foto: '',
      tipo: 'visitante',
    };
    const viagem = {
      id: 'trip-1',
      origem: 'Recife - PE',
      destino: 'Olinda - PE',
      clima: { temperatura: '28 °C', umidade: '70%', vento: '12 km/h' },
      percurso: { distancia: '8 km', tempo: '20 min' },
      dicas_destino: 'Centro histórico',
      diagnostico_ia: { status: 'fallback', fallback_utilizado: true },
    };
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url =
          typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
        if (url.endsWith('/auth/session')) {
          return Response.json({
            usuario: loggedIn ? usuario : null,
            google_client_id: '',
            ufs: ['PE'],
          });
        }
        if (url.endsWith('/roteiros/minhas-viagens')) {
          return Response.json({ viagens: [] });
        }
        if (url.endsWith('/healthz')) {
          return Response.json({ status: 'ok' });
        }
        if (url.endsWith('/roteiros/planejar')) {
          return Response.json({ viagem }, { headers: { 'X-Request-ID': 'request-1234567890' } });
        }
        if (url.endsWith('/auth/logout') && init?.method === 'POST') {
          loggedIn = false;
          return new Response(null, { status: 204 });
        }
        return Response.json({ detail: 'Not found' }, { status: 404 });
      }),
    );

    render(<App />);
    await screen.findByRole('heading', { name: 'Planejador de Viagens' });
    expect(
      screen.queryByRole('region', { name: 'Telemetria & Desempenho' }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole('complementary', { name: 'Painéis da viagem' })).toBeInTheDocument();
    expect(document.querySelector('.planning-layout')).toHaveClass('planning-layout-with-sidebar');

    await user.type(screen.getByLabelText('Cidade de origem'), 'Recife');
    await user.selectOptions(screen.getByLabelText('UF de origem'), 'PE');
    await user.type(screen.getByLabelText('Cidade de destino'), 'Olinda');
    await user.selectOptions(screen.getByLabelText('UF de destino'), 'PE');
    await user.click(screen.getByRole('button', { name: /Cultural/i }));
    await user.click(screen.getByText(/Personalizar parâmetros/i));
    await user.type(screen.getByLabelText('Preço por litro'), '6.10');
    await user.click(screen.getByRole('button', { name: /Planejar viagem/i }));

    expect(await screen.findByRole('heading', { name: /Guia do Viajante/i })).toBeInTheDocument();
    const planner = screen.getByRole('region', { name: 'Planejamento da viagem' });
    const telemetryAside = screen.getByRole('complementary', { name: 'Painéis da viagem' });
    const planningLayout = document.querySelector('.planning-layout');
    expect(planningLayout).toHaveClass('planning-layout-with-sidebar');
    expect(planningLayout?.firstElementChild).toBe(planner);
    expect(planningLayout?.lastElementChild).toBe(telemetryAside);
    expect(telemetryAside.firstElementChild).toHaveClass('history-panel');
    expect(telemetryAside.querySelector('.telemetry-panel')).toBeNull();
    expect(screen.queryByText(/X-Process-Time|latência|uptime/i)).not.toBeInTheDocument();
    expect(await screen.findByRole('heading', { name: /Guia do Viajante/i })).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { name: /Pontos Turísticos & Atrativos/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { name: /Restaurantes & Gastronomia/i }),
    ).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /Clima em Olinda/i })).toBeInTheDocument();

    const overviewTab = screen.getByRole('tab', { name: 'Visão Geral' });
    expect(overviewTab).toHaveAttribute('aria-controls', 'panel-mapa panel-guia');
    expect(screen.getAllByRole('tabpanel')).toHaveLength(2);
    overviewTab.focus();
    await user.keyboard('{ArrowRight}');
    expect(screen.getByRole('tab', { name: 'Mapa & Paradas' })).toHaveFocus();
    expect(screen.getByRole('tabpanel').id).toBe('panel-mapa');

    await user.click(screen.getByRole('button', { name: 'Pessoa' }));
    await user.click(screen.getByRole('button', { name: '🚪 Sair do Modo Visitante' }));
    expect(
      await screen.findByRole('button', { name: '👤 Entrar como Visitante' }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('region', { name: 'Telemetria e desempenho' }),
    ).not.toBeInTheDocument();
  });
});
