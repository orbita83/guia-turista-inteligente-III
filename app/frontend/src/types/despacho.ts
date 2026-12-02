import type { Itinerary } from './chat';

export type CanalDespacho = 'email' | 'whatsapp';
export interface DestinatarioDespacho {
  name: string;
  email?: string;
  phone?: string;
}
export type PedidoDespacho = {
  channel: CanalDespacho;
  recipient: DestinatarioDespacho;
} & ({ tripId: string; itinerary?: never } | { tripId?: never; itinerary: Itinerary });

export interface RespostaDespacho {
  trace_id: string;
  scheduled: true;
}
