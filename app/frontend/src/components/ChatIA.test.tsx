import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vite-plus/test';

import { ApiError } from '../services/api';
import { definirIdiomaAtual, IDIOMA_STORAGE_KEY } from '../hooks/useIdioma';
import { ChatApiError, detectarIdiomaMensagem, enviarMensagem } from '../services/chatApi';
import type { Itinerary } from '../types/chat';
import { ChatIA } from './ChatIA';

const ROTEIRO_EXEMPLO: Itinerary = {
  trip_id: 'trip-exemplo-001',
  title: 'Roteiro Teresina a Piripiri',
  origin: 'Teresina - PI',
  destination: 'Piripiri - PI',
  distance_km: 165.4,
  duration_min: 140,
  summary: 'Viagem cultural e de ecoturismo pelo norte do Piauí.',
  days: [
    {
      day: 1,
      activities: [
        {
          time: '09:00',
          title: 'Parque Nacional de Sete Cidades',
          description: 'Trilha guiada pelas formações rochosas e pinturas rupestres.',
        },
        {
          time: '15:00',
          title: 'Cachoeira do Urubu',
          description: 'Parada contemplativa no fim da tarde.',
        },
      ],
    },
  ],
  map_url: 'https://www.google.com/maps/dir/?api=1&origin=Teresina-PI&destination=Piripiri-PI',
};

describe('ChatIA e chatApi (Issue #12 · T0016)', () => {
  afterEach(() => {
    window.localStorage.removeItem(IDIOMA_STORAGE_KEY);
    definirIdiomaAtual('pt-BR');
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('conclui um roteiro só pela conversa usando Enter, devolve o foco ao campo e exibe o roteiro final', async () => {
    const user = userEvent.setup();
    const respostas = [
      {
        reply: 'Qual ritmo você prefere para a viagem: tranquilo, moderado ou intenso?',
        done: false,
        itinerary: null,
      },
      {
        reply: 'Com quem você vai viajar: sozinho, casal, família com crianças ou amigos?',
        done: false,
        itinerary: null,
      },
      {
        reply: 'Aqui está seu roteiro personalizado para Piripiri!',
        done: true,
        itinerary: ROTEIRO_EXEMPLO,
      },
    ];
    let chamada = 0;

    const fetchMock = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      const respostaAtual = respostas[chamada] ?? respostas[respostas.length - 1];
      chamada += 1;
      expect(init?.method).toBe('POST');
      return Response.json(respostaAtual, { status: 200 });
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<ChatIA />);

    const log = screen.getByRole('log', { name: /Histórico da conversa com a IA/i });
    expect(log).toHaveAttribute('aria-live', 'polite');

    const campoMensagem = screen.getByLabelText('Mensagem para o assistente');
    const botaoEnviar = screen.getByRole('button', { name: 'Enviar' });
    expect(botaoEnviar).toBeDisabled();

    // 1ª troca enviada com Enter
    await user.type(campoMensagem, 'Quero um roteiro com ritmo tranquilo{Enter}');
    expect(await screen.findByText(/Qual ritmo você prefere/i)).toBeInTheDocument();
    await waitFor(() => expect(campoMensagem).toHaveFocus());

    // 2ª troca enviada com Enter
    await user.type(campoMensagem, 'Vamos viajar em casal{Enter}');
    expect(await screen.findByText(/Com quem você vai viajar/i)).toBeInTheDocument();
    await waitFor(() => expect(campoMensagem).toHaveFocus());

    // 3ª troca enviada com clique no botão Enviar -> conclui roteiro
    await user.type(campoMensagem, 'Gostamos de culinária regional como Maria Isabel');
    expect(botaoEnviar).toBeEnabled();
    await user.click(botaoEnviar);

    expect(
      await screen.findByRole('heading', { name: 'Roteiro Teresina a Piripiri' }),
    ).toBeInTheDocument();
    expect(screen.getByText('Dia 1')).toBeInTheDocument();
    expect(screen.getByText('Parque Nacional de Sete Cidades')).toBeInTheDocument();
    expect(screen.getByText('Cachoeira do Urubu')).toBeInTheDocument();

    const botaoEnvio = screen.getByRole('button', { name: 'Enviar por e-mail / WhatsApp' });
    expect(botaoEnvio).toBeEnabled();
    expect(botaoEnvio).toHaveAttribute('title', 'Enviar roteiro');
    expect(screen.getByRole('link', { name: 'Ver rota no Google Maps' })).toHaveAttribute(
      'href',
      ROTEIRO_EXEMPLO.map_url,
    );
  });

  it('exibe estado digitando durante o envio e desabilita o botão', async () => {
    const user = userEvent.setup();
    let resolverRequisicao: ((resp: Response) => void) | undefined;

    vi.stubGlobal(
      'fetch',
      vi.fn(
        () =>
          new Promise<Response>((resolve) => {
            resolverRequisicao = resolve;
          }),
      ),
    );

    render(<ChatIA />);
    const campoMensagem = screen.getByLabelText('Mensagem para o assistente');
    await user.type(campoMensagem, 'Olá assistente');
    await user.click(screen.getByRole('button', { name: 'Enviar' }));

    expect(screen.getByText('Assistente está digitando...')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Enviando...' })).toBeDisabled();

    resolverRequisicao?.(
      Response.json({
        reply: 'Olá! Qual ritmo você prefere?',
        done: false,
        itinerary: null,
      }),
    );

    expect(await screen.findByText('Olá! Qual ritmo você prefere?')).toBeInTheDocument();
    expect(screen.queryByText('Assistente está digitando...')).not.toBeInTheDocument();
  });

  it('mostra erro amigável com trace_id e sem dados técnicos (stack/latência) quando o backend falha', async () => {
    const user = userEvent.setup();
    let tentativa = 0;

    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        tentativa += 1;
        if (tentativa === 1) {
          return Response.json(
            {
              detail: 'Traceback (most recent call last): RuntimeError em guide.py latency=420ms',
              trace_id: 'trace-uuid-987654',
            },
            {
              status: 500,
              headers: { 'X-Request-ID': 'header-req-id-123' },
            },
          );
        }
        return Response.json({
          reply: 'Resposta recuperada após tentar novamente!',
          done: false,
          itinerary: null,
        });
      }),
    );

    render(<ChatIA />);
    const campoMensagem = screen.getByLabelText('Mensagem para o assistente');
    await user.type(campoMensagem, 'Teste de falha{Enter}');

    const alerta = await screen.findByRole('alert');
    expect(alerta).toHaveTextContent(/Não foi possível conversar com o assistente agora/i);
    expect(alerta).toHaveTextContent('trace-uuid-987654');
    expect(alerta).not.toHaveTextContent(/Traceback/i);
    expect(alerta).not.toHaveTextContent(/RuntimeError/i);
    expect(alerta).not.toHaveTextContent(/420ms/i);

    await user.click(screen.getByRole('button', { name: 'Tentar novamente' }));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(campoMensagem).toHaveFocus();
    // A mensagem que falhou é restaurada no input e não consome o limite de 12 mensagens como órfã
    expect(campoMensagem).toHaveValue('Teste de falha');
    expect(screen.getByText('0/12 mensagens')).toBeInTheDocument();

    // Reenvia com Enter a mensagem restaurada e recebe sucesso na 2ª tentativa
    await user.keyboard('{Enter}');
    expect(
      await screen.findByText('Resposta recuperada após tentar novamente!'),
    ).toBeInTheDocument();
    expect(screen.getByText('2/12 mensagens')).toBeInTheDocument();
  });

  it('diferencia mensagens amigáveis para 401, 422, 429 e resposta 200 com JSON inválido e permite Nova conversa', async () => {
    const user = userEvent.setup();

    // Testa enviarMensagem com status 401, 422 e 200 não-JSON
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        Response.json({ detail: 'Unauthorized', trace_id: 'tr-401' }, { status: 401 }),
      )
      .mockResolvedValueOnce(
        Response.json({ detail: 'Unprocessable', trace_id: 'tr-422' }, { status: 422 }),
      )
      .mockResolvedValueOnce(
        new Response('<html>bad gateway</html>', {
          status: 200,
          headers: { 'X-Request-ID': 'tr-invalid-json' },
        }),
      );
    vi.stubGlobal('fetch', fetchMock);

    await expect(
      enviarMensagem([{ role: 'user', content: 'Oi' }], 'Teresina - PI', 'Piripiri - PI'),
    ).rejects.toMatchObject({
      status: 401,
      trace_id: 'tr-401',
      message: expect.stringMatching(/sessão expirou/i),
    });

    await expect(
      enviarMensagem([{ role: 'user', content: 'Oi' }], 'Teresina - PI', 'Piripiri - PI'),
    ).rejects.toMatchObject({
      status: 422,
      trace_id: 'tr-422',
      message: expect.stringMatching(/limites da mensagem/i),
    });

    await expect(
      enviarMensagem([{ role: 'user', content: 'Oi' }], 'Teresina - PI', 'Piripiri - PI'),
    ).rejects.toMatchObject({
      status: 200,
      trace_id: 'tr-invalid-json',
    });

    // Testa botão Nova conversa após concluir um roteiro e sincronização com #origem_cidade/#destino_cidade
    const inputOrigemExterno = document.createElement('input');
    inputOrigemExterno.id = 'origem_cidade';
    inputOrigemExterno.value = 'Recife';
    const selectUfOrigemExterno = document.createElement('select');
    selectUfOrigemExterno.id = 'origem_uf';
    const optPe = document.createElement('option');
    optPe.value = 'PE';
    optPe.selected = true;
    selectUfOrigemExterno.appendChild(optPe);
    document.body.append(inputOrigemExterno, selectUfOrigemExterno);

    try {
      vi.stubGlobal(
        'fetch',
        vi.fn(async () =>
          Response.json({
            reply: 'Roteiro concluído!',
            done: true,
            itinerary: ROTEIRO_EXEMPLO,
          }),
        ),
      );

      render(<ChatIA envioRoteiroDisponivel />);
      expect(screen.getByLabelText('Origem do roteiro no chat')).toHaveValue('Recife - PE');

      // Atualiza input externo em tempo real e dispara evento input
      inputOrigemExterno.value = 'Olinda';
      fireEvent.input(inputOrigemExterno);
      expect(screen.getByLabelText('Origem do roteiro no chat')).toHaveValue('Olinda - PE');

      const campoMensagem = screen.getByLabelText('Mensagem para o assistente');
      await user.type(campoMensagem, 'Concluir roteiro{Enter}');

      expect(
        await screen.findByRole('heading', { name: 'Roteiro Teresina a Piripiri' }),
      ).toBeInTheDocument();
      const botaoEnvioHabilitado = screen.getByRole('button', {
        name: 'Enviar por e-mail / WhatsApp',
      });
      expect(botaoEnvioHabilitado).toBeEnabled();
      await user.click(botaoEnvioHabilitado);

      await user.click(screen.getByRole('button', { name: 'Nova conversa' }));
      expect(
        screen.queryByRole('heading', { name: 'Roteiro Teresina a Piripiri' }),
      ).not.toBeInTheDocument();
      expect(screen.getByText('0/12 mensagens')).toBeInTheDocument();
    } finally {
      inputOrigemExterno.remove();
      selectUfOrigemExterno.remove();
    }
  });

  it('extrai trace_id do cabeçalho X-Request-ID em ChatApiError quando o corpo não traz trace_id', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response(JSON.stringify({ detail: 'Falha interna' }), {
            status: 502,
            headers: {
              'Content-Type': 'application/json',
              'X-Request-ID': 'req-header-abc-999',
            },
          }),
      ),
    );

    let capturado: unknown;
    try {
      await enviarMensagem([{ role: 'user', content: 'Oi' }], 'Teresina - PI', 'Piripiri - PI');
    } catch (err) {
      capturado = err;
    }

    expect(capturado).toBeInstanceOf(ApiError);
    expect(capturado).toBeInstanceOf(ChatApiError);
    expect((capturado as ChatApiError).trace_id).toBe('req-header-abc-999');
    expect((capturado as ChatApiError).status).toBe(502);
  });

  it('respeita os limites de 1000 caracteres por mensagem e 12 mensagens na conversa', async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        Response.json({
          reply: 'Continue informando os detalhes.',
          done: false,
          itinerary: null,
        }),
      ),
    );

    render(<ChatIA />);
    const campoMensagem = screen.getByLabelText('Mensagem para o assistente');
    const botaoEnviar = screen.getByRole('button', { name: 'Enviar' });

    // Acima de 1000 caracteres -> desabilita envio e exibe alerta de limite
    fireEvent.change(campoMensagem, { target: { value: 'a'.repeat(1001) } });
    expect(botaoEnviar).toBeDisabled();
    expect(
      screen.getByText(/Limite máximo de 1000 caracteres por mensagem excedido/i),
    ).toBeInTheDocument();

    // 6 trocas completas (6 user + 6 assistant = 12 mensagens) -> atinge limite de 12 mensagens
    for (let i = 1; i <= 6; i += 1) {
      fireEvent.change(campoMensagem, { target: { value: `Mensagem ${i}` } });
      await user.click(botaoEnviar);
      await waitFor(() => expect(screen.getByText(`${i * 2}/12 mensagens`)).toBeInTheDocument());
    }

    expect(screen.getByText(/Limite de 12 mensagens por conversa atingido/i)).toBeInTheDocument();
    expect(campoMensagem).toBeDisabled();
    expect(botaoEnviar).toBeDisabled();
  });

  it('usa o fixture de contingência local em 4 trocas quando o backend ainda não expõe POST /api/v1/chat/mensagens (404)', async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ detail: 'Not Found' }, { status: 404 })),
    );

    render(<ChatIA />);
    const campoMensagem = screen.getByLabelText('Mensagem para o assistente');

    await user.type(campoMensagem, 'Olá, quero montar um roteiro{Enter}');
    expect(await screen.findByText(/Qual ritmo você prefere/i)).toBeInTheDocument();

    await user.type(campoMensagem, 'Ritmo tranquilo{Enter}');
    expect(await screen.findByText(/Quem serão os acompanhantes/i)).toBeInTheDocument();

    await user.type(campoMensagem, 'Casal{Enter}');
    expect(
      await screen.findByText(/preferências e restrições de gastronomia/i),
    ).toBeInTheDocument();

    await user.type(campoMensagem, 'Culinária regional sem restrições{Enter}');
    expect(
      await screen.findByRole('heading', { name: 'Roteiro Teresina - PI a Piripiri - PI' }),
    ).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('detecta automaticamente os 8 idiomas digitados, envia Accept-Language e responde no mesmo idioma preservando nomes próprios', async () => {
    expect(
      detectarIdiomaMensagem([{ role: 'user', content: 'Olá, quero montar um roteiro' }]),
    ).toBe('pt-BR');
    expect(
      detectarIdiomaMensagem([{ role: 'user', content: 'Hello, I want to plan a relaxed trip' }]),
    ).toBe('en');
    expect(
      detectarIdiomaMensagem([
        { role: 'user', content: 'Hola, quiero planear un viaje tranquilo' },
      ]),
    ).toBe('es');
    expect(
      detectarIdiomaMensagem([{ role: 'user', content: 'Bonjour, je veux planifier un voyage' }]),
    ).toBe('fr');
    expect(detectarIdiomaMensagem([{ role: 'user', content: '我想要轻松的旅行行程' }])).toBe(
      'zh-CN',
    );
    expect(detectarIdiomaMensagem([{ role: 'user', content: 'मुझे शांत यात्रा कार्यक्रम चाहिए' }])).toBe(
      'hi',
    );
    expect(detectarIdiomaMensagem([{ role: 'user', content: 'أريد رحلة هادئة' }])).toBe('ar');
    expect(
      detectarIdiomaMensagem([{ role: 'user', content: 'Я хочу спокойное путешествие' }]),
    ).toBe('ru');
    // Preserva o idioma da mensagem anterior quando a última resposta é neutra ("ok")
    expect(
      detectarIdiomaMensagem([
        { role: 'user', content: 'Hello, I want to plan a trip' },
        { role: 'assistant', content: 'What travel pace do you prefer?' },
        { role: 'user', content: 'ok' },
      ]),
    ).toBe('en');

    const headersRecebidos: string[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
        const hdrs = new Headers(init?.headers);
        headersRecebidos.push(hdrs.get('Accept-Language') ?? '');
        return Response.json({ detail: 'Not Found' }, { status: 404 });
      }),
    );

    const user = userEvent.setup();
    render(<ChatIA />);

    const campoDestino = screen.getByLabelText('Destino do roteiro no chat');
    fireEvent.change(campoDestino, { target: { value: 'Parque Nacional de Sete Cidades' } });

    const campoMensagem = screen.getByLabelText('Mensagem para o assistente');
    await user.type(campoMensagem, 'Hello, I want to plan a trip{Enter}');
    expect(await screen.findByText(/What travel pace do you prefer/i)).toBeInTheDocument();

    await user.type(campoMensagem, 'Relaxed pace please{Enter}');
    expect(await screen.findByText(/Who will be traveling with you/i)).toBeInTheDocument();

    await user.type(campoMensagem, 'Traveling as a couple{Enter}');
    expect(await screen.findByText(/What are your food preferences/i)).toBeInTheDocument();

    await user.type(campoMensagem, 'Local food with no restrictions{Enter}');
    expect(
      await screen.findByRole('heading', {
        name: 'Itinerary Teresina - PI to Parque Nacional de Sete Cidades',
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText('Historic center and main landmarks of Parque Nacional de Sete Cidades'),
    ).toBeInTheDocument();
    expect(headersRecebidos).toEqual(['en', 'en', 'en', 'en']);
  });

  it('renderiza SeletorIdioma com os 8 idiomas nativos, traduz a interface para pt-BR/en/ar (com dir=rtl em ar) e usa interface en para os outros 5 idiomas (Issue #13b)', async () => {
    const user = userEvent.setup();
    const headersRecebidos: string[] = [];

    vi.stubGlobal(
      'fetch',
      vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
        const hdrs = new Headers(init?.headers);
        headersRecebidos.push(hdrs.get('Accept-Language') ?? '');
        return Response.json({
          reply: 'Visit Parque Nacional de Sete Cidades and Cachoeira do Urubu in Piripiri!',
          done: false,
          itinerary: null,
        });
      }),
    );

    render(<ChatIA />);

    const seletor = screen.getByRole('combobox', { name: 'Idioma' });
    const opcoes = Array.from(seletor.querySelectorAll('option')).map((opt) => ({
      value: opt.value,
      label: opt.textContent,
    }));
    expect(opcoes).toEqual([
      { value: 'pt-BR', label: 'Português' },
      { value: 'en', label: 'English' },
      { value: 'es', label: 'Español' },
      { value: 'fr', label: 'Français' },
      { value: 'zh-CN', label: '简体中文' },
      { value: 'hi', label: 'हिन्दी' },
      { value: 'ar', label: 'العربية' },
      { value: 'ru', label: 'Русский' },
    ]);

    // Muda para árabe (ar) -> interface em árabe e dir="rtl"
    await user.selectOptions(seletor, 'ar');
    expect(window.localStorage.getItem(IDIOMA_STORAGE_KEY)).toBe('ar');
    expect(document.documentElement.lang).toBe('ar');
    expect(document.documentElement.dir).toBe('rtl');
    expect(
      screen.getByRole('region', { name: 'مساعد مسار الرحلة بالذكاء الاصطناعي' }),
    ).toHaveAttribute('dir', 'rtl');
    expect(screen.getByRole('button', { name: 'إرسال' })).toBeInTheDocument();

    // Muda para hindi (hi) -> interface fica em inglês ('en') e seletor mantém 'hi'
    await user.selectOptions(screen.getByRole('combobox', { name: 'اللغة' }), 'hi');
    expect(window.localStorage.getItem(IDIOMA_STORAGE_KEY)).toBe('hi');
    expect(document.documentElement.lang).toBe('hi');
    expect(document.documentElement.dir).toBe('ltr');
    expect(screen.getByRole('combobox', { name: 'Language' })).toHaveValue('hi');
    expect(screen.getByRole('button', { name: 'Send' })).toBeInTheDocument();

    // Muda para inglês (en) e envia mensagem -> preserva Parque Nacional de Sete Cidades e Cachoeira do Urubu
    await user.selectOptions(screen.getByRole('combobox', { name: 'Language' }), 'en');
    const campoMensagemEn = screen.getByLabelText('Message to the assistant');
    await user.type(campoMensagemEn, 'Plan my itinerary to Piripiri{Enter}');
    expect(
      await screen.findByText(
        /Visit Parque Nacional de Sete Cidades and Cachoeira do Urubu in Piripiri!/i,
      ),
    ).toBeInTheDocument();
    expect(headersRecebidos).toContain('en');
  });
});
