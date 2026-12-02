# Evidências — Spec 003: Integração EDA com n8n

> **Template e índice oficial da Spec 003 (`T0004` / Issue #22)**  
> Cada integrante edita **somente a sua seção**, conforme `specs/003-integracao-eda-n8n/MATRIZ.md` (§3 e §7).  
> Nenhum print ou log pode exibir credenciais, chaves de acesso, segredos de webhook, endereço de e-mail pessoal completo ou número de telefone completo.

---

## Arquitetura EDA (Backend → n8n → Telegram / E-mail)

1. O **backend FastAPI** processa as rotas de negócio (`/api/v1/chat`, `/api/v1/postos`, `/api/v1/despacho`, `/api/v1/suporte`) e agenda disparos HTTP assíncronos via `BackgroundTasks` (`publicar_evento`), liberando a resposta `202 Accepted` sem bloquear o cliente.
2. O publicador envia eventos JSON validados pelos contratos de `specs/003-integracao-eda-n8n/contracts/` para os webhooks do **n8n** autenticados com o cabeçalho `X-Webhook-Secret`.
3. No **n8n**, os workflows validam o payload, deduplicam `event_id` na janela dos últimos 50 eventos e orquestram a entrega final para os canais externos (**Telegram** e **e-mail SMTP**).
4. Qualquer exceção não tratada no backend (ou falha de entrega no despacho) gera um `DLQEvent` com `trace_id` único enviado ao webhook `/turismo-dlq`, que publica o alerta formatado em `MarkdownV2` no grupo técnico do **Telegram**.
5. Em direção reversa (**ChatOps**), comandos enviados ao bot do Telegram acionam o n8n, que consulta `/api/v1/suporte/*` com `X-Support-Key` (via túnel seguro) para inspecionar saúde, uptime, telemetria e testar a DLQ.

---

## Workflows do n8n (`docs/n8n/`)

| Workflow | Caminho do JSON | Dono | Status em `development` |
| --- | --- | --- | --- |
| **DLQ → Alerta no Telegram** | [`docs/n8n/turismo-dlq.json`](../n8n/turismo-dlq.json) | P2 — Mailson | ☑ Entregue (PR #26) |
| **ChatOps de Suporte no Telegram** | [`docs/n8n/turismo-chatops.json`](../n8n/turismo-chatops.json) | P2 — Mailson | ☑ Entregue (PR #41) |
| **Despacho de Roteiro por E-mail** | [`docs/n8n/turismo-despachar-roteiro.json`](../n8n/turismo-despachar-roteiro.json) | P5 — Cássio | ☑ Entregue (PR #25) |
| **Consulta de Clima (bônus)** | `docs/n8n/turismo-clima.json` | P5 — Cássio | ☐ Opcional (Issue #16 / PR #48 em rascunho) |

---

## Índice de Evidências (`MATRIZ.md` §7)

| Nº | Título | Dono | Arquivo | Status |
| --- | --- | --- | --- | --- |
| **1a** | Workflows ativos no n8n — DLQ e ChatOps (P2) | P2 — Mailson | [`01a-workflows-p2-n8n.png`](01a-workflows-p2-n8n.png) | ☑ Entregue |
| **1b** | Workflows ativos no n8n — Despacho por e-mail (P5) | P5 — Cássio | [`01b-workflows-p5-n8n.png`](01b-workflows-p5-n8n.png) | ☑ Entregue |
| **2** | Alerta da DLQ recebido no grupo técnico do Telegram | P2 — Mailson | [`02-alerta-dlq-telegram.png`](02-alerta-dlq-telegram.png) | ☑ Entregue |
| **3** | ChatOps do bot de suporte no Telegram | P2 — Mailson | [`03-chatops-telegram.png`](03-chatops-telegram.png) | ☑ Entregue |
| **4** | Pop-up acessível de posto ANP no mapa da rota | P3 — Vitor | [`04-popup-posto-anp.png`](04-popup-posto-anp.png) | ☑ Entregue |
| **5** | Chat multilíngue com IA (inglês + idioma de outro alfabeto) | P4 — Alisson | [`05-chat-multilingue.png`](05-chat-multilingue.png) | ☑ Entregue |
| **6** | Roteiro de viagem recebido por e-mail | P5 — Cássio | [`06-roteiro-recebido.png`](06-roteiro-recebido.png) · [`06-roteiro-recebido.md`](06-roteiro-recebido.md) | ☑ Entregue |
| **7** | Logs de execução assíncrona com `BackgroundTasks` | P1 — Mateus | [`07-logs-backgroundtasks.log`](07-logs-backgroundtasks.log) · [`smoke-003-20261202-113414.log`](smoke-003-20261202-113414.log) | ☑ Entregue |
| **8** *(extra)* | Resposta do workflow de clima (bônus) | P5 — Cássio | `08-clima-resposta.png` | ☐ Opcional (Issue #16 / PR #48) |

---

## Detalhamento por Evidência

### Evidência 1a — Workflows ativos no n8n (P2 · DLQ e ChatOps)

- **Dono:** Pessoa 2 — Mailson (`@MailsonSousa88`)
- **O que mostra:** Fluxo do workflow `turismo-dlq` (#6 / `T0008`) importado e configurado no n8n Cloud (`Webhook → Config → Deduplicar event_id → Formatar alerta MarkdownV2 → Enviar alerta Telegram → Registrar event_id`), sem credenciais ou segredos expostos. O segundo workflow de P2 (`turismo-chatops`) foi entregue no PR #41 ([`docs/n8n/turismo-chatops.json`](../n8n/turismo-chatops.json)) e validado na Evidência 3.
- **Como reproduzir (comando ou passos):**
  1. Importar [`docs/n8n/turismo-dlq.json`](../n8n/turismo-dlq.json) no n8n Cloud.
  2. Associar as credenciais `cred-webhook-header` no nó `Webhook` e `cred-telegram` no nó `Enviar alerta Telegram`.
  3. Configurar `chatId` do grupo técnico no nó `Config` e ativar o workflow para disponibilizar `/webhook/turismo-dlq`.
- **Data/hora:** `2026-11-25T23:30:51Z` (PR #26).
- **Arquivo:** [`01a-workflows-p2-n8n.png`](01a-workflows-p2-n8n.png)
- **Observações:** Execução real no n8n Cloud com JSON versionado sanitizado (`<TELEGRAM_SUPPORT_CHAT_ID>` e `pinData: {}`).

![Evidência 1a — Workflow DLQ no n8n](01a-workflows-p2-n8n.png)

---

### Evidência 1b — Workflows ativos no n8n (P5 · Despacho de roteiro)

- **Dono:** Pessoa 5 — Cássio (`@Cassiosampaio2016`)
- **O que mostra:** Captura completa do workflow `turismo-despachar-roteiro` (#14 / `T0013`) no n8n Cloud com indicador `Published` ativo, incluindo validação de contrato, deduplicação de `event_id`, envio SMTP e encaminhamento de falhas para `/webhook/turismo-dlq`, sem segredos visíveis.
- **Como reproduzir (comando ou passos):**
  1. Importar [`docs/n8n/turismo-despachar-roteiro.json`](../n8n/turismo-despachar-roteiro.json) no n8n Cloud.
  2. Selecionar `cred-webhook-header` nos nós `Webhook` e `Enviar DLQ`, e `cred-gmail` (SMTP `smtp.gmail.com:465` SSL/TLS) no nó `Enviar email SMTP`.
  3. Preencher `fromEmail` e `environment` no nó `Config` e publicar o workflow.
  4. Executar a suíte local dos nós Code: `node --test docs/n8n/turismo-despachar-roteiro.test.mjs`.
- **Data/hora:** `2026-11-25` (revisado e republicado em `2026-11-26T11:12-03:00`, PR #25).
- **Arquivo:** [`01b-workflows-p5-n8n.png`](01b-workflows-p5-n8n.png) (detalhes adicionais em [`06-roteiro-recebido.md`](06-roteiro-recebido.md)).
- **Observações:** Instância real publicada no n8n Cloud; exportação no repositório mantém `active: false` e marcadores de credenciais por segurança.

![Evidência 1b — Workflow de despacho publicado no n8n](01b-workflows-p5-n8n.png)

---

### Evidência 2 — Alerta da DLQ no Telegram

- **Dono:** Pessoa 2 — Mailson (`@MailsonSousa88`)
- **O que mostra:** Alertas reais entregues pelo bot no grupo técnico `Guia Turista Inteligente III` no Telegram, comprovando o prefixo `[TESTE] 🚨 Falha no Guia do Turista`, formatação `MarkdownV2` com escape de caracteres especiais (`_ * . [ ] ! \`) e truncamento seguro de `stack_trace` em 4096 caracteres.
- **Como reproduzir (comando ou passos):**
  1. Com o workflow `turismo-dlq` publicado no n8n Cloud, disparar um POST para `<N8N_WEBHOOK_BASE_URL>/turismo-dlq` com cabeçalho `X-Webhook-Secret` e payload seguindo [`specs/003-integracao-eda-n8n/contracts/dlq-event.schema.json`](../../specs/003-integracao-eda-n8n/contracts/dlq-event.schema.json) (ou acionar `POST /api/v1/suporte/testardlq` com `X-Support-Key`).
  2. Verificar resposta imediata `HTTP 202` e entrega da mensagem formatada no grupo do Telegram.
  3. Reenviar o mesmo `event_id` para confirmar descarte por deduplicação.
- **Data/hora:** `2026-11-25T23:30:51Z` (PR #26).
- **Arquivo:** [`02-alerta-dlq-telegram.png`](02-alerta-dlq-telegram.png)
- **Observações:** Testado contra a Production URL do n8n Cloud (`trace-mdv2-especial-01` e `trace-longo-4096`).

![Evidência 2 — Alerta DLQ no Telegram](02-alerta-dlq-telegram.png)

---

### Evidência 3 — ChatOps no Telegram

- **Dono:** Pessoa 2 — Mailson (`@MailsonSousa88`)
- **O que mostra:** Painel consolidado com 6 capturas reais no Telegram (`@GuiaTuristaSuporteBot`) integrado ao n8n Cloud e ao backend FastAPI, comprovando os 4 comandos tratados pelo workflow (`/status`, `/uptime`, `/telemetria` e `/testardlq` com disparo do alerta `[TESTE]` na DLQ), o retorno da mensagem de ajuda para textos fora desses comandos (ex.: `oi`) e o silêncio em chat privado fora do grupo técnico autorizado.
- **Como reproduzir (comando ou passos):**
  1. Importar [`docs/n8n/turismo-chatops.json`](../n8n/turismo-chatops.json) no n8n Cloud, associar `cred-telegram` e `cred-support-key` e configurar `<TELEGRAM_SUPPORT_CHAT_ID>` e `<BACKEND_BASE_URL>` (via túnel seguro `scripts/tunel.ps1`).
  2. Enviar `/status`, `/uptime`, `/telemetria`, `/testardlq` e um texto genérico (`oi`) no grupo técnico autorizado do Telegram.
  3. Enviar `/start` e `/status` em chat privado com o bot para confirmar que origens fora do grupo autorizado são ignoradas sem resposta.
- **Data/hora:** `2026-11-27T17:47Z` (PR #41 mesclado em `2026-12-01T19:36:01Z`).
- **Arquivo:** [`03-chatops-telegram.png`](03-chatops-telegram.png)
- **Observações:** Execução real ponta a ponta (Telegram → n8n Cloud → FastAPI), com `trace_id` `4d30e205701b4940b041b9db184bbcf9` no teste da DLQ e sem exposição de chaves ou IDs sensíveis.

![Evidência 3 — ChatOps no Telegram](03-chatops-telegram.png)

---

### Evidência 4 — Pop-up acessível de posto ANP no mapa

- **Dono:** Pessoa 3 — Vitor (`@vitorlopes-coder`)
- **O que mostra:** Mapa da rota Teresina → Piripiri (BR-343) com camada própria `Postos ANP` e pop-up acessível aberto por clique ou tecla `Enter`, exibindo razão social (`J L CARVALHO DA SILVA LTDA`), CNPJ (`04.661.353/0001-93`), avaliação (`Sem avaliação`), tempo de autorização na ANP (`Autorizado há 12 anos`) e combustíveis (`Diesel S10, Diesel S500, Gasolina comum`), sem dados sensíveis.
- **Como reproduzir (comando ou passos):**
  1. Iniciar a aplicação localmente com `npm run dev` (base local de postos ANP em `app/backend/static/data/postos_pi.json` e endpoint `POST /api/v1/postos/ao-longo-da-rota`).
  2. Planejar a rota Teresina → Piripiri no mapa e clicar (ou focar via `Tab` + `Enter`) em um marcador verde de `Postos ANP`.
  3. Confirmar abertura somente por clique/Enter (hover e Espaço mantêm fechado) e preservação do pop-up ao atualizar outros dados da viagem.
- **Data/hora:** `2026-11-29T18:16:33Z` (PR #34, integrado com PR #32 e PR #33).
- **Arquivo:** [`04-popup-posto-anp.png`](04-popup-posto-anp.png)
- **Observações:** Base local de postos reais da ANP em Piripiri (`app/backend/static/data/postos_pi.json`).

![Evidência 4 — Pop-up acessível de posto ANP no mapa](04-popup-posto-anp.png)

---

### Evidência 5 — Chat multilíngue com IA (inglês + idioma de outro alfabeto)

- **Dono:** Pessoa 4 — Alisson (`@AlissonSena7`)
- **O que mostra:** Diálogo guiado completo no componente `ChatIA` lado a lado em **inglês (`Accept-Language: en`, `dir="ltr"`)** e em **árabe (`Accept-Language: ar`, `العربية`, `dir="rtl"`)**, comprovando o seletor nativo com os 8 idiomas do contrato (`SeletorIdioma`), a tradução da interface do chat (`pt-BR`, `en` e `ar` com layout `dir="rtl"`), a propagação do cabeçalho `Accept-Language` e a preservação sem tradução dos nomes próprios de patrimônios e pratos locais (`Parque Nacional de Sete Cidades`, `Cachoeira do Urubu` e `Maria Isabel`).
- **Como reproduzir (comando ou passos):**
  1. Iniciar a aplicação com `npm run dev` (ou executar a suíte `npm test --workspace @guia/frontend`).
  2. No cabeçalho do card **Chat IA**, selecionar `English` (`en`) ou `العربية` (`ar`) no `SeletorIdioma`.
  3. Conduzir as 3 etapas do diálogo (ritmo, acompanhantes e gastronomia) para a rota `Teresina - PI → Piripiri - PI` e verificar o roteiro estruturado final mantendo os nomes próprios locais sem tradução e `dir="rtl"` ativo no árabe.
- **Data/hora:** `2026-11-29T20:23-03:00` (Issue #13b / `T0005`, branch `feat/003-i18n`).
- **Arquivo:** [`05-chat-multilingue.png`](05-chat-multilingue.png)
- **Observações:** `[LOCAL]` Captura gerada no Chromium (Playwright) com respostas controladas do contrato de `POST /api/v1/chat/mensagens` para validar `en` (`dir="ltr"`) e `ar` (`dir="rtl"`) sem depender de cota externa do Gemini.

![Evidência 5 — Chat multilíngue em inglês e árabe RTL](05-chat-multilingue.png)

---

### Evidência 6 — Roteiro de viagem recebido por e-mail

- **Dono:** Pessoa 5 — Cássio (`@Cassiosampaio2016`)
- **O que mostra:** E-mail real recebido na caixa de entrada do Gmail com roteiro de dois dias (`Teresina PI - Piripiri PI`, `Day 1` e `Day 2`), botão `View on map` e validação de escape HTML (`<script>alert(1)</script>` renderizado como texto puro), sem exibir endereço de e-mail pessoal completo.
- **Como reproduzir (comando ou passos):**
  1. Com o workflow `turismo-despachar-roteiro` publicado no n8n Cloud, enviar `POST <N8N_WEBHOOK_BASE_URL>/turismo-despachar-roteiro` com cabeçalho `X-Webhook-Secret` e payload conforme [`specs/003-integracao-eda-n8n/contracts/dispatch-event.schema.json`](../../specs/003-integracao-eda-n8n/contracts/dispatch-event.schema.json) (ou via `POST /api/v1/despacho/roteiro`).
  2. Confirmar retorno `HTTP 202`, entrega única na caixa de entrada e bloqueio de duplicidade ao repetir o mesmo `event_id`.
- **Data/hora:** `2026-11-25T16:13-03:00` (retestado em `2026-11-26T11:12-03:00`, PR #25).
- **Arquivo:** [`06-roteiro-recebido.png`](06-roteiro-recebido.png) e relatório técnico [`06-roteiro-recebido.md`](06-roteiro-recebido.md).
- **Observações:** Entrega real via Gmail SMTP no n8n Cloud (`event_id` `d0b75fdd-feb0-4583-bbb9-cdeb10272953` e reteste `84dfadb8-fe94-4353-ae77-032ba4a94f96`).

![Evidência 6 — Roteiro recebido por e-mail](06-roteiro-recebido.png)

---

### Evidência 7 — Logs de execução assíncrona com `BackgroundTasks`

- **Dono:** Pessoa 1 — Mateus (`@MateusARJ`)
- **O que mostra:** Log real do FastAPI/Uvicorn gerado pelo smoke test integrado (`scripts/smoke-003.ps1` + túnel ngrok, PR #53), registrando a resposta imediata `POST /api/v1/suporte/testardlq HTTP/1.1 202 Accepted` e a execução assíncrona em `BackgroundTasks` no serviço `app.services.events` (`Iniciando envio de evento ao n8n webhook=turismo-dlq` → `Concluído: evento enviado ao n8n webhook=turismo-dlq status=202`), com `event_id=dfce7a28-31e4-4c77-94ba-cac4e45f6a06` e `trace_id=aeee7e8886e54f458b9ba72e5d138960`, sem expor chaves ou dados sensíveis (IP mascarado como `168.x.x.x`).
- **Como reproduzir (comando ou passos):** Seguir o roteiro em [`docs/evidencias/smoke-checklist.md`](smoke-checklist.md) executando `scripts/smoke-003.ps1` com `-UvicornLog .\uvicorn.log` para gerar `07-logs-backgroundtasks.log`.
- **Data/hora:** `2026-12-02 11:34:14 -03:00` (PR #53 mesclado em `2026-12-02T14:44:50Z`).
- **Arquivo:** [`07-logs-backgroundtasks.log`](07-logs-backgroundtasks.log) (e registro do smoke em [`smoke-003-20261202-113414.log`](smoke-003-20261202-113414.log)).
- **Observações:** Execução real integrada via túnel ngrok com `15` verificações e `0` falhas no smoke test.

---

### Evidência 8 *(Extra / Opcional)* — Resposta do workflow de clima

- **Dono:** Pessoa 5 — Cássio (`@Cassiosampaio2016`)
- **Status:** ☐ Opcional / Bônus (Issue #16 / `T0020`, sujeito à regra de corte da `MATRIZ.md` §9).
- **O que mostra:** *(a preencher caso o workflow bônus `turismo-clima.json` seja incluído).*
- **Como reproduzir (comando ou passos):** *(a preencher pelo responsável).*
- **Data/hora:** *(a preencher pelo responsável).*
- **Arquivo:** `08-clima-resposta.png` *(opcional)*.
- **Observações:** Item bônus (`P3` na matriz de prioridades).
