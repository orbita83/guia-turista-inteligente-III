/** Mensagem de erro amigável com código de rastreio — issue #3 (T0017). */

import { useEffect, useRef, useState } from 'react';

export interface ErroAmigavelProps {
  /** Código de rastreio (`trace_id` do corpo 500 ou cabeçalho `X-Request-ID`). */
  traceId?: string;
  /** Mensagem curta, sem detalhe técnico. Padrão: "Algo deu errado." */
  mensagem?: string;
  onTentarNovamente?: () => void;
}

const MENSAGEM_PADRAO = 'Algo deu errado.';
const TRACE_ID_SEGURO = /^[A-Za-z0-9._-]{1,64}$/;

type EstadoCopia = 'idle' | 'copiado' | 'falhou';

export function ErroAmigavel({ traceId, mensagem, onTentarNovamente }: ErroAmigavelProps) {
  const [copia, setCopia] = useState<EstadoCopia>('idle');
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const codigo = traceId && TRACE_ID_SEGURO.test(traceId) ? traceId : undefined;

  useEffect(() => () => clearTimeout(timer.current), []);

  async function copiarCodigo(valor: string) {
    try {
      if (!navigator.clipboard?.writeText) throw new Error('clipboard indisponível');
      await navigator.clipboard.writeText(valor);
      setCopia('copiado');
    } catch {
      setCopia('falhou');
    }
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setCopia('idle'), 2500);
  }

  return (
    <div className="erro-amigavel" role="alert">
      <p className="erro-amigavel-mensagem">{mensagem?.trim() || MENSAGEM_PADRAO}</p>
      {codigo && (
        <p className="erro-amigavel-codigo">
          Se o problema continuar, informe o código: <code>{codigo}</code>
        </p>
      )}
      <div className="erro-amigavel-acoes">
        {codigo && (
          <button type="button" className="btn" onClick={() => void copiarCodigo(codigo)}>
            {copia === 'copiado' ? 'Código copiado' : 'Copiar código'}
          </button>
        )}
        {onTentarNovamente && (
          <button type="button" className="btn btn-primary" onClick={onTentarNovamente}>
            Tentar novamente
          </button>
        )}
      </div>
      <span className="sr-only" aria-live="polite">
        {copia === 'copiado'
          ? 'Código copiado.'
          : copia === 'falhou'
            ? 'Não foi possível copiar. Selecione o código manualmente.'
            : ''}
      </span>
    </div>
  );
}
