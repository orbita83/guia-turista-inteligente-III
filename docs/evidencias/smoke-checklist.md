# Smoke test integrado da spec 003 (#20 / T0019)

Roteiro único que prova que backend, n8n, Telegram, e-mail, mapa e chat funcionam juntos
e que gera as evidências de `docs/evidencias/`. Dono: P1 (Mateus). Revisor: P2 (Mailson).

Marque um item só depois de executá-lo e conferir o resultado (MATRIZ §11). A prova vai
como comentário na issue #20.

## 1. Antes de rodar (todos confirmam no grupo)

- [ ] #2, #3, #4 (4a e 4b) e #19 mesclados em `development`.
- [ ] Túnel no ar (`scripts/tunel.ps1`) e `BACKEND_BASE_URL` repassada a P2 por canal privado.
- [ ] Workflows **ativos** no n8n (URL de produção, nunca `/webhook-test`): `turismo-dlq`,
      `turismo-chatops`, `turismo-despachar-roteiro` (e `turismo-clima`, se existir).
- [ ] Backend demo rodando com `N8N_WEBHOOK_BASE_URL` (produção), `N8N_WEBHOOK_SECRET`,
      `SUPPORT_API_KEY` e `APP_ENV=local`, com o log do uvicorn redirecionado para um arquivo
      (por exemplo, `npm run dev --workspace @guia/backend *> uvicorn.log`).
- [ ] Gmail reautenticado no n8n; `join` do Twilio refeito, se o WhatsApp for usado.

## 2. Comando

Na raiz do repositório (a chave só por parâmetro ou `$env:SUPPORT_API_KEY`, nunca no arquivo):

```powershell
pwsh scripts/smoke-003.ps1 -BaseUrl https://<tunel> -SupportKey <chave> -AppUrl http://localhost:8001 -Email <seu-email> -UvicornLog .\uvicorn.log
```

Funciona também no Windows PowerShell 5.1 (`powershell -File scripts/smoke-003.ps1 ...`).

| Parâmetro | Para quê |
| --- | --- |
| `-BaseUrl` | URL do túnel (passos 1 a 4). |
| `-AppUrl` | Backend direto, sem túnel (passos 6 e 7). O túnel só deixa passar `/healthz` e `/api/v1/suporte/*`. |
| `-Email` | Caixa que recebe o roteiro no passo 6. |
| `-TripId` + `-SessionCookie` | Despacha uma viagem real: `trip_id` e o cookie da sessão dona dela (`nome=valor`, copiado do navegador). Sem eles, o script cria uma sessão de visitante e envia um roteiro rotulado `[TESTE]`. |
| `-FalhaPath`, `-FalhaMetodo`, `-FalhaCorpoJson` | Rota que provoca uma falha real no ambiente local (passo 7). |
| `-UvicornLog` | Arquivo do log do uvicorn; o script recorta as linhas do `/testardlq` para `07-logs-backgroundtasks.log`. |
| `-Local` | Execução sem n8n real (`N8N_WEBHOOK_BASE_URL` vazia): tudo sai com o rótulo `[LOCAL]`. |
| `-SkipManual` | Não pergunta nada; os passos manuais ficam `PENDENTE`. |

Cada passo imprime `OK`, `FALHOU`, `PENDENTE`, `PULADO` ou `AVISO`. O log vai para
`docs/evidencias/smoke-003-<data>.log`, com a chave, a URL do túnel, o cookie e os e-mails
mascarados. O script sai com código `1` se algum passo falhar.

## 3. Passos e evidências

| Passo | O que o script confere | Confirmação manual | Evidência (MATRIZ §7) |
| --- | --- | --- | --- |
| 1 | `GET /healthz` pelo túnel → `200` | — | log do smoke |
| 2 | `/metrics`, `/circuits`, `/docs`, `/openapi.json`, `/api/v1/operacao/telemetria` pelo túnel → bloqueados | — | log do smoke |
| 3 | `POST /api/v1/suporte/testardlq` com chave → `202 {trace_id, scheduled}` e `X-Request-ID` igual ao `trace_id` | alerta no Telegram com o mesmo `trace_id` | `02-alerta-dlq-telegram.png` (P2), `07-logs-backgroundtasks.log` (P1) |
| 4 | `GET /api/v1/suporte/status` sem chave → `401`; com chave → `200` com `weather` e `guide` | — | log do smoke |
| 5 | — | `/status` e `/telemetria` respondem no Telegram | `03-chatops-telegram.png` (P2) |
| 6 | `POST /api/v1/despacho/roteiro` → `202 {trace_id}` | e-mail na caixa | `06-roteiro-recebido.png` (P5) |
| 7 | falha real → `500` só com `{detail, trace_id}`, sem stack | alerta da DLQ no Telegram | log do smoke |

Atenção: a coluna "Passo" usa a numeração dos passos do script; a lista abaixo usa a
numeração das **evidências** da MATRIZ §7 (arquivos `01-...` a `07-...`), que é outra.

Evidências tiradas pelos donos, **com o mesmo roteiro de teste** (número da evidência → dono):
evidência 1 (P2 e P5), evidência 2 (P2), evidência 3 (P2), evidência 4 (P3), evidência 5 (P4),
evidência 6 (P5), evidência 7 (P1).

## 4. Regras

- Nenhum print ou log mostra token, chave, URL do túnel, e-mail completo ou telefone completo.
- Sem n8n (fora do ar ou sem cota): rode o backend com `N8N_WEBHOOK_BASE_URL` vazia e o script
  com `-Local`. A evidência sai com `[LOCAL]` e é rotulada assim no README; não é entrega real.
  Atenção: no Windows PowerShell, `$env:N8N_WEBHOOK_BASE_URL = ''` **apaga** a variável e o
  backend volta a ler a URL real do `.env`. Confira no log do uvicorn a frase
  `Modo local (N8N_WEBHOOK_BASE_URL vazia)` antes de rodar com `-Local`.
- No passo 2, sem túnel, `/metrics` e `/docs` respondem `200` em `APP_ENV=local`: o script marca
  `AVISO`, não `OK`. O passo só vale pela URL do túnel. Só `401`, `403` e `404` contam como
  bloqueio; sem resposta (túnel caído, URL errada) ou `5xx` é `FALHOU`, porque não prova nada.
- Defeito achado aqui vira issue/PR do dono do arquivo (MATRIZ §3), não correção no smoke.
- Grave um vídeo curto (≤ 3 min) do fluxo todo como plano B.
- Se faltar tempo: passos 3, 5 e 6 (evidências 2, 3 e 6).
- Congelamento: depois do smoke, só entram em `development` correções de defeitos achados aqui.

## 5. Resultado

- [ ] Os 7 passos passam (ou têm defeito aberto com dono).
- [ ] As 7 evidências existem em `docs/evidencias/` com os nomes da MATRIZ.
- [ ] Nenhuma evidência mostra token, chave ou dado pessoal.
- [ ] Vídeo de backup gravado.
- [ ] Código congelado.
