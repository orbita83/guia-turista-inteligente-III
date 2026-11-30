import { useId, useRef, useState, type FormEvent } from 'react';
import { ApiError } from '../services/api';
import { enviarRoteiro } from '../services/despachoApi';
import type { Itinerary } from '../types/chat';
import type { CanalDespacho, PedidoDespacho } from '../types/despacho';
import { ErroAmigavel } from './ErroAmigavel';
import '../styles/despacho.css';

export interface EnvioRoteiroProps {
  tripId?: string;
  itinerary?: Itinerary;
  onSent?: () => void;
  /** Habilitar somente após disponibilizar o consumidor WhatsApp no n8n. */
  whatsappDisponivel?: boolean;
}

export function EnvioRoteiro({
  tripId,
  itinerary,
  onSent,
  whatsappDisponivel = false,
}: EnvioRoteiroProps) {
  const id = useId();
  const [channel, setChannel] = useState<CanalDespacho>('email');
  const [name, setName] = useState('');
  const [contact, setContact] = useState('');
  const [state, setState] = useState<'idle' | 'sending' | 'sent' | 'error'>('idle');
  const [error, setError] = useState<{ message: string; traceId?: string }>();
  const contactRef = useRef<HTMLInputElement>(null);
  const sending = useRef(false);
  const hasSource = Boolean(tripId) !== Boolean(itinerary);

  function mudarCanal(value: CanalDespacho) {
    setChannel(value);
    setContact('');
    setState('idle');
    setError(undefined);
    contactRef.current?.focus();
  }

  async function enviar(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending.current || !hasSource) return;
    sending.current = true;
    setState('sending');
    setError(undefined);
    const source = tripId ? { tripId } : { itinerary: itinerary! };
    const pedido: PedidoDespacho = {
      ...source,
      channel,
      recipient: {
        name: name.trim(),
        ...(channel === 'email' ? { email: contact.trim() } : { phone: contact.trim() }),
      },
    };
    try {
      await enviarRoteiro(pedido);
      setState('sent');
    } catch (cause) {
      const messages: Record<number, string> = {
        401: 'Sua sessão expirou. Entre novamente para enviar o roteiro.',
        404: 'Este roteiro não está disponível. Atualize suas viagens.',
        422: 'Confira o destinatário e os dados do roteiro antes de enviar.',
        429: 'Limite de cinco envios por hora. Tente novamente mais tarde.',
      };
      setError({
        message:
          cause instanceof ApiError
            ? (messages[cause.status] ?? 'Não foi possível enviar o roteiro. Tente novamente.')
            : 'Não foi possível enviar o roteiro. Verifique sua conexão e tente novamente.',
        traceId: cause instanceof ApiError ? cause.traceId : undefined,
      });
      setState('error');
    } finally {
      sending.current = false;
    }
  }

  return (
    <form className="envio-roteiro" aria-label="Enviar roteiro" onSubmit={enviar}>
      <fieldset disabled={state === 'sending'}>
        <legend>Receber roteiro</legend>
        <div className="envio-roteiro-canais">
          <button
            type="button"
            aria-pressed={channel === 'email'}
            onClick={() => mudarCanal('email')}
          >
            Enviar por e-mail
          </button>
          <button
            type="button"
            aria-pressed={channel === 'whatsapp'}
            disabled={!whatsappDisponivel}
            aria-describedby={!whatsappDisponivel ? `${id}-aviso` : undefined}
            onClick={() => mudarCanal('whatsapp')}
          >
            Enviar por WhatsApp
          </button>
        </div>
        {!whatsappDisponivel && (
          <p id={`${id}-aviso`}>WhatsApp indisponível no momento. Receba seu roteiro por e-mail.</p>
        )}
        <label htmlFor={`${id}-nome`}>Nome do destinatário</label>
        <input
          id={`${id}-nome`}
          autoComplete="name"
          required
          maxLength={80}
          value={name}
          onChange={(event) => {
            setName(event.target.value);
            setState('idle');
          }}
        />
        <label htmlFor={`${id}-contato`}>
          {channel === 'email' ? 'E-mail do destinatário' : 'Telefone com código do país'}
        </label>
        <input
          ref={contactRef}
          id={`${id}-contato`}
          type={channel === 'email' ? 'email' : 'tel'}
          autoComplete={channel === 'email' ? 'email' : 'tel'}
          required
          maxLength={254}
          pattern={channel === 'whatsapp' ? '\\+[1-9][0-9]{7,14}' : undefined}
          placeholder={channel === 'whatsapp' ? '+5586999999999' : 'voce@exemplo.com'}
          aria-describedby={channel === 'whatsapp' ? `${id}-aviso` : undefined}
          value={contact}
          onChange={(event) => {
            setContact(event.target.value);
            setState('idle');
          }}
        />
        <button type="submit" disabled={!hasSource || !name.trim() || !contact.trim()}>
          {state === 'sending' ? 'Enviando…' : 'Enviar roteiro'}
        </button>
      </fieldset>
      <p role="status" aria-live="polite">
        {state === 'sent'
          ? 'Envio do roteiro agendado. Confira o canal escolhido.'
          : state === 'sending'
            ? 'Agendando envio…'
            : ''}
      </p>
      {state === 'sent' && onSent && (
        <button type="button" onClick={onSent}>
          Concluir
        </button>
      )}
      {state === 'error' && error && (
        <ErroAmigavel
          mensagem={error.message}
          traceId={error.traceId}
          onTentarNovamente={() => {
            setState('idle');
            contactRef.current?.focus();
          }}
        />
      )}
    </form>
  );
}
