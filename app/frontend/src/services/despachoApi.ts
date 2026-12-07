import { request } from './api';
import type { PedidoDespacho, RespostaDespacho } from '../types/despacho';

export function enviarRoteiro(pedido: PedidoDespacho): Promise<RespostaDespacho> {
  return request('/despacho/roteiro', {
    method: 'POST',
    body: JSON.stringify({
      channel: pedido.channel,
      recipient: pedido.recipient,
      ...(pedido.tripId !== undefined
        ? { trip_id: pedido.tripId }
        : { itinerary: pedido.itinerary }),
    }),
  });
}
