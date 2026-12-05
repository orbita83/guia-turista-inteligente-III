# Diagnóstico das integrações — issue #63

Inspeção local em 04/12/2026, no fuso America/Sao_Paulo. Branch
`fix/63-integracoes-indisponiveis`. Não foram alteradas credenciais nem contratados
provedores. As consultas reais usaram coordenadas públicas de Teresina–Piripiri;
nenhum corpo de resposta, histórico pessoal ou segredo foi publicado.

## Evidência real

| Integração | Antes da correção | Validação após a correção | Conclusão |
| --- | --- | --- | --- |
| Open-Elevation | HTTP 429 em 0,77 s, sem Retry-After | Duas chamadas de serviço: ambas cota_excedida, zero pontos e apenas uma requisição HTTP | Quota/limite do provedor ainda impede a elevação. A segunda chamada respeita a espera padrão de 60 s. |
| Overpass, Piripiri/PI | ReadTimeout após 12,47 s em consulta diagnóstica | HTTP 502; duas chamadas retornaram indisponivel com apenas uma requisição HTTP | Falha externa permanece. O cache temporário evita repetição imediata, sem declarar catálogo vazio. |
| Pedágios | Total parcial no planejamento | Inspeção da orquestração e testes do domínio | Não há consulta a um provedor de tarifas na chamada de calcular_custos_viagem. Não é evidência de rota sem pedágios nem de falha HTTP. |

As consultas anteriores não demonstram que o Overpass estará sempre fora do ar,
nem que a quota do Open-Elevation foi esgotada pela aplicação. São os estados
observados naquele momento. Recuperação externa não foi certificada.

## Causas e correções verificáveis no código

### Elevação

- A orquestração consulta a rota principal e suas alternativas. Antes, cada novo
  planejamento repetia a consulta, inclusive após HTTP 429.
- O cliente compartilhado agora mantém espera por provedor/credencial. Respeita
  Retry-After em segundos ou data HTTP; sem cabeçalho válido, espera 60 s.
- Consultas concorrentes ao mesmo provedor/credencial são serializadas. Amostras
  válidas da mesma geometria são reutilizadas por uma hora, em cache de até 128
  entradas. A geometria e a credencial fazem parte da identidade da consulta;
  a credencial é representada por hash e não é registrada.
- O estado termina com o cliente da aplicação e não é uma quota distribuída entre
  múltiplos processos. Não há espera ativa: durante o bloqueio retorna-se o estado
  seguro, sem pontos inventados. Após a expiração, a próxima chamada tenta novamente.
- Timeout ou resposta inválida não entram no cache de sucesso. Autonomia nominal
  continua disponível; ajuste por relevo depende de perfil real válido.

### Atrativos

- A consulta Overpass declara timeout de 5 s, mas o HTTP antes esperava somente
  4 s. O HTTP passou a esperar 10 s, incluindo margem para rede. Isso corrige a
  configuração contraditória; não garante recuperação de um provedor lento.
- HTTP 200 com remark de erro/timeout passa a ser indisponibilidade, mesmo quando
  houver elementos parciais. Não deve virar sem_resultados ou área não identificada.
- Cache de sucesso: uma hora; falha comum: 120 s. HTTP 429 respeita Retry-After e
  impede consultas de outras cidades ao mesmo endpoint durante a espera, no cliente
  compartilhado. O cache municipal fica limitado a 128 entradas.
- Falha na complementação OSM não apaga o catálogo local nem é ocultada por ele:
  a viagem preserva os locais existentes e o estado de indisponibilidade.
- A apresentação coerente de resultados parciais e categorias sem dados é tratada
  pela issue #61 / PR #68; alinhar sua integração com esta alteração.

### Custos, rateio, impressão e envio

- O domínio já diferencia pedágios indisponíveis, parciais e ausência declarada
  de pedágio. A chamada de planejamento não fornece praças/tarifas verificadas;
  portanto, mantém total_completo=false. Não é correto transformar isso em zero.
- A divisão por passageiro agora identifica explicitamente o rateio parcial.
  O aviso faz parte da seção do mapa e do conteúdo usado na impressão.
- O resumo convertido para envio acrescenta um aviso de custo/rateio parcial
  quando total_completo=false. O aviso é preservado mesmo no limite de 20.000
  caracteres. Não foram adicionadas tarifas, praças nem estimativas fictícias.

## Operação e limites pendentes

1. Open-Elevation: aguardar a janela indicada pelo provedor ou verificar a quota
   da credencial configurada com seu responsável. Novo planejamento é necessário
   para atualizar uma viagem salva sem perfil. Não alterar a chave às cegas.
2. Overpass: após a expiração do cache de falha, repetir uma consulta municipal e
   registrar status e quantidade de locais. Aumentar timeout não corrige HTTP 502.
3. Pedágios: integrar uma fonte de tarifas/cobertura verificável antes de apresentar
   total completo. A configuração atual não tem um provedor para simplesmente reativar.
4. Não fechar a issue como recuperação integral: 429/502 externos e ausência de fonte
   de pedágios seguem pendentes. Vincular este PR às melhorias verificadas e manter
   os impedimentos registrados para acompanhamento.

## Validação determinística

`tests/test_provider_recovery.py` cobre Retry-After, concorrência, isolamento de
credencial, expiração do cache, recuperação de timeout/429, respostas Overpass com
remark e preservação do aviso no despacho. Testes de planejamento preservam os
atrativos locais e o status de falha; o teste do mapa verifica o aviso no rateio.

Os resultados finais dos comandos completos devem ser registrados no PR.
