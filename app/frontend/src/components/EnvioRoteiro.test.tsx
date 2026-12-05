import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vite-plus/test';
import { enviarRoteiro } from '../services/despachoApi';
import type { Itinerary } from '../types/chat';
import { ChatIA } from './ChatIA';
import { EnvioRoteiro } from './EnvioRoteiro';
import { TripNavigationTabs } from './TripNavigationTabs';
import type { Viagem } from '../types/domain';

const itinerary: Itinerary = {
  trip_id: 'chat-1',
  title: 'Piripiri',
  origin: 'Teresina',
  destination: 'Piripiri',
  days: [{ day: 1, activities: [{ title: 'Sete Cidades' }] }],
};

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

async function preencher() {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText('Nome do destinatário'), 'Ana');
  await user.type(screen.getByLabelText('E-mail do destinatário'), 'ana@example.com');
  return user;
}

describe('despacho de roteiro', () => {
  it('envia trip_id pela API com sessão e mantém a espera sem duplicar', async () => {
    let finish!: (value: Response) => void;
    const fetchMock = vi.fn(
      () =>
        new Promise<Response>((resolve) => {
          finish = resolve;
        }),
    );
    vi.stubGlobal('fetch', fetchMock);
    const onSent = vi.fn();
    render(<EnvioRoteiro tripId="trip-1" onSent={onSent} />);
    const user = await preencher();
    await user.click(screen.getByRole('button', { name: 'Enviar roteiro' }));
    expect(screen.getByRole('button', { name: 'Enviando…' })).toBeDisabled();
    fireEvent.submit(screen.getByRole('form'));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0]).toEqual([
      expect.stringContaining('/api/v1/despacho/roteiro'),
      expect.objectContaining({
        method: 'POST',
        credentials: 'include',
        body: JSON.stringify({
          channel: 'email',
          recipient: { name: 'Ana', email: 'ana@example.com' },
          trip_id: 'trip-1',
        }),
      }),
    ]);
    finish(Response.json({ trace_id: 'trace-1', scheduled: true }, { status: 202 }));
    expect(await screen.findByRole('status')).toHaveTextContent('Envio do roteiro agendado');
    expect(onSent).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: 'Concluir' }));
    expect(onSent).toHaveBeenCalledOnce();
  });

  it('envia itinerary pelo cliente sem incluir trip_id', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(Response.json({ trace_id: 'x', scheduled: true }, { status: 202 }));
    vi.stubGlobal('fetch', fetchMock);
    await enviarRoteiro({
      channel: 'email',
      recipient: { name: 'Ana', email: 'ana@example.com' },
      itinerary,
    });
    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body.itinerary).toEqual(itinerary);
    expect(body).not.toHaveProperty('trip_id');
  });

  it('valida telefone internacional e limpa o contato ao mudar o canal', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(Response.json({ trace_id: 'x', scheduled: true }, { status: 202 }));
    vi.stubGlobal('fetch', fetchMock);
    render(<EnvioRoteiro itinerary={itinerary} whatsappDisponivel />);
    const user = await preencher();
    await user.click(screen.getByRole('button', { name: 'Enviar por WhatsApp' }));
    const phone = screen.getByLabelText('Telefone com código do país');
    expect(phone).toHaveFocus();
    expect(phone).toHaveValue('');
    await user.type(phone, '86999999999');
    await user.click(screen.getByRole('button', { name: 'Enviar roteiro' }));
    expect(fetchMock).not.toHaveBeenCalled();
    await user.clear(phone);
    await user.type(phone, '+5586999999999');
    await user.click(screen.getByRole('button', { name: 'Enviar roteiro' }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({
      channel: 'whatsapp',
      recipient: { name: 'Ana', phone: '+5586999999999' },
      itinerary,
    });
  });

  it.each([401, 404, 422, 429, 500])(
    'exibe mensagem segura e rastreio em HTTP %s, com recuperação',
    async (status) => {
      const fetchMock = vi
        .fn()
        .mockResolvedValue(
          Response.json(
            { detail: 'Traceback: segredo interno', trace_id: 'rastreio-123' },
            { status },
          ),
        );
      vi.stubGlobal('fetch', fetchMock);
      render(<EnvioRoteiro tripId="trip-1" />);
      const user = await preencher();
      await user.click(screen.getByRole('button', { name: 'Enviar roteiro' }));
      const error = await screen.findByRole('alert');
      expect(error).toHaveTextContent('rastreio-123');
      expect(error).not.toHaveTextContent('Traceback');
      if (status === 429) expect(error).toHaveTextContent('cinco envios');
      await user.click(screen.getByRole('button', { name: 'Tentar novamente' }));
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
      expect(screen.getByLabelText('E-mail do destinatário')).toHaveFocus();
    },
  );

  it('recupera de falha de rede mantendo destinatário', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('network stack')));
    render(<EnvioRoteiro tripId="trip-1" />);
    const user = await preencher();
    await user.click(screen.getByRole('button', { name: 'Enviar roteiro' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Verifique sua conexão');
    expect(screen.getByLabelText('E-mail do destinatário')).toHaveValue('ana@example.com');
  });

  it('não envia sem uma única fonte de roteiro nem com e-mail inválido', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    const { rerender } = render(<EnvioRoteiro />);
    const user = await preencher();
    expect(screen.getByRole('button', { name: 'Enviar roteiro' })).toBeDisabled();
    rerender(<EnvioRoteiro tripId="trip-1" itinerary={itinerary} />);
    expect(screen.getByRole('button', { name: 'Enviar roteiro' })).toBeDisabled();
    rerender(<EnvioRoteiro tripId="trip-1" />);
    await user.clear(screen.getByLabelText('E-mail do destinatário'));
    await user.type(screen.getByLabelText('E-mail do destinatário'), 'invalido');
    await user.click(screen.getByRole('button', { name: 'Enviar roteiro' }));
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('encaminha o id da viagem ativa nas abas', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(Response.json({ trace_id: 'x', scheduled: true }, { status: 202 }));
    vi.stubGlobal('fetch', fetchMock);
    const viagem = {
      id: 'viagem-ativa',
      origem: 'Teresina',
      destino: 'Piripiri',
      percurso: { distancia: '165 km', tempo: '2h' },
      clima: {},
      dicas_destino: '',
    } as Viagem;
    render(<TripNavigationTabs viagem={viagem} abaAtiva="mapa" onAbaChange={vi.fn()} />);
    const user = await preencher();
    await user.click(screen.getByRole('button', { name: 'Enviar roteiro' }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).trip_id).toBe('viagem-ativa');
  });

  it('abre o envio no chat implementado e publica o roteiro da conversa', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ reply: 'Roteiro pronto', done: true, itinerary }))
      .mockResolvedValueOnce(Response.json({ trace_id: 'x', scheduled: true }, { status: 202 }));
    vi.stubGlobal('fetch', fetchMock);
    render(<ChatIA />);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText('Mensagem para o assistente'), 'Quero viajar{Enter}');
    await user.click(await screen.findByRole('button', { name: 'Enviar por e-mail / WhatsApp' }));
    await preencher();
    await user.click(screen.getByRole('button', { name: 'Enviar roteiro' }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(JSON.parse(fetchMock.mock.calls[1][1].body).itinerary).toEqual(itinerary);
  });
});
