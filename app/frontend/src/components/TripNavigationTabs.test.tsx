import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test';

import type { Viagem } from '../types/domain';
import { TripNavigationTabs } from './TripNavigationTabs';

const MOCK_VIAGEM: Viagem = {
  id: 'viagem-1',
  origem: 'Recife - PE',
  destino: 'Salvador - BA',
  clima: {
    temperatura: '28 °C',
    umidade: '75%',
    vento: '12 km/h',
  },
  percurso: {
    distancia: '800 km',
    tempo: '11h 20min',
    geometria: [
      [-8.05, -34.88],
      [-12.97, -38.5],
    ],
  },
  dicas_destino: 'Dicas sobre Salvador',
};

describe('TripNavigationTabs (Issue #11: Abas e Ações da Viagem)', () => {
  afterEach(() => vi.restoreAllMocks());

  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renderiza as 3 abas de navegação com destaque na aba ativa', () => {
    const onAbaChange = vi.fn();
    render(
      <TripNavigationTabs viagem={MOCK_VIAGEM} abaAtiva="visao-geral" onAbaChange={onAbaChange} />,
    );

    const tabVisaoGeral = screen.getByRole('tab', { name: /Visão Geral/i });
    const tabMapa = screen.getByRole('tab', { name: /Mapa & Paradas/i });
    const tabGuia = screen.getByRole('tab', { name: /Guia & Clima/i });

    expect(tabVisaoGeral).toBeInTheDocument();
    expect(tabMapa).toBeInTheDocument();
    expect(tabGuia).toBeInTheDocument();

    expect(tabVisaoGeral).toHaveAttribute('aria-selected', 'true');
    expect(tabMapa).toHaveAttribute('aria-selected', 'false');
    expect(tabGuia).toHaveAttribute('aria-selected', 'false');
  });

  it('permite alternar de aba disparando onAbaChange', async () => {
    const user = userEvent.setup();
    const onAbaChange = vi.fn();
    render(
      <TripNavigationTabs viagem={MOCK_VIAGEM} abaAtiva="visao-geral" onAbaChange={onAbaChange} />,
    );

    const tabMapa = screen.getByRole('tab', { name: /Mapa & Paradas/i });
    await user.click(tabMapa);

    expect(onAbaChange).toHaveBeenCalledWith('mapa');
  });

  it('permite navegar entre abas com setas e mantém associação aos painéis', async () => {
    const user = userEvent.setup();
    const onAbaChange = vi.fn();
    render(
      <TripNavigationTabs viagem={MOCK_VIAGEM} abaAtiva="visao-geral" onAbaChange={onAbaChange} />,
    );
    const overview = screen.getByRole('tab', { name: /Visão Geral/i });
    overview.focus();
    await user.keyboard('{ArrowRight}');
    expect(onAbaChange).toHaveBeenCalledWith('mapa');
    expect(screen.getByRole('tab', { name: /Mapa & Paradas/i })).toHaveFocus();
    expect(overview).toHaveAttribute('aria-controls', 'panel-mapa panel-guia');
  });

  it('apresenta a linha de ações com links externos corretos e botões funcionais', async () => {
    const user = userEvent.setup();
    const onExcluir = vi.fn();
    const onGpxDownload = vi.fn();
    const printSpy = vi.spyOn(window, 'print').mockImplementation(() => {});

    render(
      <TripNavigationTabs
        viagem={MOCK_VIAGEM}
        abaAtiva="mapa"
        onAbaChange={vi.fn()}
        onExcluir={onExcluir}
        onGpxDownload={onGpxDownload}
      />,
    );

    // Link para Google Maps
    const linkMaps = screen.getByRole('link', { name: /Abrir no Maps/i });
    expect(linkMaps).toHaveAttribute(
      'href',
      expect.stringContaining('https://www.google.com/maps/dir/'),
    );
    expect(linkMaps).toHaveAttribute('target', '_blank');

    expect(screen.queryByRole('link', { name: /WhatsApp/i })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Enviar por e-mail' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Enviar por WhatsApp' })).toBeDisabled();
    expect(screen.queryByRole('button', { name: /Baixar GPX/i })).not.toBeInTheDocument();

    // Ação Imprimir
    const btnPrint = screen.getByRole('button', { name: /Imprimir/i });
    await user.click(btnPrint);
    expect(printSpy).toHaveBeenCalled();

    // Ação Excluir
    const btnDelete = screen.getByRole('button', { name: /Excluir/i });
    await user.click(btnDelete);
    expect(onExcluir).toHaveBeenCalled();

    expect(onGpxDownload).not.toHaveBeenCalled();
  });

  it('permite solicitar envio mesmo quando a viagem não tem geometria', () => {
    render(
      <TripNavigationTabs
        viagem={{ ...MOCK_VIAGEM, percurso: { distancia: '800 km', tempo: '11h' } }}
        abaAtiva="mapa"
        onAbaChange={vi.fn()}
      />,
    );
    expect(screen.getByRole('form', { name: 'Enviar roteiro' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Baixar GPX/i })).not.toBeInTheDocument();
  });
});
