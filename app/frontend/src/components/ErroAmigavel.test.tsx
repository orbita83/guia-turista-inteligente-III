import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vite-plus/test';

import { ApiError, carregarSessao } from '../services/api';
import { ErroAmigavel } from './ErroAmigavel';

describe('ErroAmigavel', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('mostra mensagem amigável e o trace_id de um 500 real, sem detalhe técnico', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        Response.json(
          { detail: 'Algo deu errado. Informe o código ao suporte.', trace_id: 'f3a9c1d2e4b5' },
          { status: 500 },
        ),
      ),
    );
    const error = await carregarSessao().catch((reason: unknown) => reason);
    expect(error).toBeInstanceOf(ApiError);

    render(<ErroAmigavel traceId={(error as ApiError).traceId} />);

    const alerta = screen.getByRole('alert');
    expect(alerta).toHaveTextContent('Algo deu errado.');
    expect(alerta).toHaveTextContent('Se o problema continuar, informe o código: f3a9c1d2e4b5');
    expect(alerta.textContent).not.toMatch(/stack|Traceback|RuntimeError|ms\b|latência/i);
  });

  it('copia o código e permite tentar novamente', async () => {
    const user = userEvent.setup();
    const writeText = vi.fn(async () => undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    const onTentarNovamente = vi.fn();

    render(
      <ErroAmigavel
        mensagem="Algo deu errado ao gerar o roteiro."
        traceId="trace-123"
        onTentarNovamente={onTentarNovamente}
      />,
    );

    await user.click(screen.getByRole('button', { name: 'Copiar código' }));
    expect(writeText).toHaveBeenCalledWith('trace-123');
    expect(await screen.findByRole('button', { name: 'Código copiado' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Tentar novamente' }));
    expect(onTentarNovamente).toHaveBeenCalledTimes(1);
  });

  it('não exibe código inseguro nem botões sem ação', () => {
    render(<ErroAmigavel traceId={'<script>alert(1)</script>'} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Algo deu errado.');
    expect(screen.queryByText(/informe o código/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });
});
