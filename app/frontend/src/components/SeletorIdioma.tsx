/** Seletor de idioma com os 8 idiomas do contrato — implementado por P4 na issue #13b (T0005). */

import { useId } from 'react';

import type { IdiomaSuportado } from '../hooks/useIdioma';
import { useIdioma } from '../hooks/useIdioma';

export interface OpcaoIdioma {
  codigo: IdiomaSuportado;
  rotuloNativo: string;
}

export const OPCOES_IDIOMA: readonly OpcaoIdioma[] = [
  { codigo: 'pt-BR', rotuloNativo: 'Português' },
  { codigo: 'en', rotuloNativo: 'English' },
  { codigo: 'es', rotuloNativo: 'Español' },
  { codigo: 'fr', rotuloNativo: 'Français' },
  { codigo: 'zh-CN', rotuloNativo: '简体中文' },
  { codigo: 'hi', rotuloNativo: 'हिन्दी' },
  { codigo: 'ar', rotuloNativo: 'العربية' },
  { codigo: 'ru', rotuloNativo: 'Русский' },
] as const;

export interface SeletorIdiomaProps {
  disabled?: boolean;
}

export function SeletorIdioma({ disabled = false }: SeletorIdiomaProps) {
  const selectId = useId();
  const { idioma, t, setIdioma } = useIdioma();

  return (
    <div className="chat-ia-language-selector">
      <label htmlFor={selectId} className="chat-ia-label chat-ia-language-label">
        {t.languageSelectorLabel}
      </label>
      <select
        id={selectId}
        className="chat-ia-input chat-ia-language-select"
        aria-label={t.languageSelectorLabel}
        value={idioma}
        disabled={disabled}
        onChange={(e) => setIdioma(e.target.value as IdiomaSuportado)}
      >
        {OPCOES_IDIOMA.map((opcao) => (
          <option key={opcao.codigo} value={opcao.codigo}>
            {opcao.rotuloNativo}
          </option>
        ))}
      </select>
    </div>
  );
}
