/** Hook e estado compartilhado de idioma (Accept-Language + RTL) — implementado por P4 na issue #13b (T0005). */

import { useCallback, useEffect, useState } from 'react';

import arMessages from '../i18n/ar.json';
import enMessages from '../i18n/en.json';
import ptBrMessages from '../i18n/pt-BR.json';

export const IDIOMAS_SUPORTADOS = ['pt-BR', 'en', 'es', 'fr', 'zh-CN', 'hi', 'ar', 'ru'] as const;

export type IdiomaSuportado = (typeof IDIOMAS_SUPORTADOS)[number];

export type MensagensI18nChat = typeof ptBrMessages;

export const IDIOMA_STORAGE_KEY = 'guia_turista_idioma';
const IDIOMA_CHANGE_EVENT = 'guia:idioma-alterado';

const CONJUNTO_IDIOMAS = new Set<string>(IDIOMAS_SUPORTADOS);

const DICIONARIOS_INTERFACE: Record<'pt-BR' | 'en' | 'ar', MensagensI18nChat> = {
  'pt-BR': ptBrMessages,
  en: enMessages,
  ar: arMessages,
};

export function isIdiomaSuportado(valor: unknown): valor is IdiomaSuportado {
  return typeof valor === 'string' && CONJUNTO_IDIOMAS.has(valor);
}

/**
 * Resolve o idioma ativo:
 * 1. Valor salvo em `localStorage` se pertencer aos 8 códigos de `contracts/i18n.md`;
 * 2. `navigator.language` se estiver na lista dos 8 códigos;
 * 3. Caso contrário, `pt-BR`.
 */
export function obterIdiomaAtual(): IdiomaSuportado {
  if (typeof window !== 'undefined') {
    try {
      const salvo = window.localStorage.getItem(IDIOMA_STORAGE_KEY);
      if (isIdiomaSuportado(salvo)) {
        return salvo;
      }
    } catch {
      // Ignora indisponibilidade de localStorage (ex.: modo restrito).
    }

    const navLang = window.navigator?.language;
    if (isIdiomaSuportado(navLang)) {
      return navLang;
    }
  }
  return 'pt-BR';
}

export function obterDirecaoIdioma(idioma: IdiomaSuportado): 'ltr' | 'rtl' {
  return idioma === 'ar' ? 'rtl' : 'ltr';
}

export function aplicarAtributosDocumento(idioma: IdiomaSuportado): void {
  if (typeof document === 'undefined' || !document.documentElement) {
    return;
  }
  document.documentElement.lang = idioma;
  document.documentElement.dir = obterDirecaoIdioma(idioma);
}

/**
 * Traduz apenas os textos novos da interface (`pt-BR`, `en` e `ar`).
 * Para os demais 5 idiomas (`es`, `fr`, `zh-CN`, `hi`, `ru`), a interface fica em `en`
 * conforme `specs/003-integracao-eda-n8n/contracts/i18n.md` e Issue #13.
 */
export function obterMensagensInterface(idioma: IdiomaSuportado): MensagensI18nChat {
  if (idioma === 'pt-BR') return DICIONARIOS_INTERFACE['pt-BR'];
  if (idioma === 'ar') return DICIONARIOS_INTERFACE.ar;
  return DICIONARIOS_INTERFACE.en;
}

export function definirIdiomaAtual(novoIdioma: string): IdiomaSuportado {
  const resolvido: IdiomaSuportado = isIdiomaSuportado(novoIdioma) ? novoIdioma : 'pt-BR';
  if (typeof window !== 'undefined') {
    try {
      window.localStorage.setItem(IDIOMA_STORAGE_KEY, resolvido);
    } catch {
      // Ignora erro de escrita em localStorage.
    }
  }
  aplicarAtributosDocumento(resolvido);
  if (typeof window !== 'undefined') {
    window.dispatchEvent(
      new CustomEvent<IdiomaSuportado>(IDIOMA_CHANGE_EVENT, { detail: resolvido }),
    );
  }
  return resolvido;
}

export interface UseIdiomaResult {
  idioma: IdiomaSuportado;
  direcao: 'ltr' | 'rtl';
  t: MensagensI18nChat;
  setIdioma: (novoIdioma: IdiomaSuportado) => void;
}

export function useIdioma(): UseIdiomaResult {
  const [idioma, setIdiomaState] = useState<IdiomaSuportado>(() => obterIdiomaAtual());

  useEffect(() => {
    aplicarAtributosDocumento(idioma);
  }, [idioma]);

  useEffect(() => {
    if (typeof window === 'undefined') {
      return undefined;
    }
    const aoAlterarIdioma = (event: Event) => {
      const custom = event as CustomEvent<IdiomaSuportado>;
      if (isIdiomaSuportado(custom.detail)) {
        setIdiomaState(custom.detail);
      } else {
        setIdiomaState(obterIdiomaAtual());
      }
    };
    window.addEventListener(IDIOMA_CHANGE_EVENT, aoAlterarIdioma);
    return () => {
      window.removeEventListener(IDIOMA_CHANGE_EVENT, aoAlterarIdioma);
    };
  }, []);

  const setIdioma = useCallback((novoIdioma: IdiomaSuportado) => {
    const atualizado = definirIdiomaAtual(novoIdioma);
    setIdiomaState(atualizado);
  }, []);

  return {
    idioma,
    direcao: obterDirecaoIdioma(idioma),
    t: obterMensagensInterface(idioma),
    setIdioma,
  };
}
