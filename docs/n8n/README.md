# Entrega de roteiros por e-mail

O workflow versionado em `turismo-despachar-roteiro.json` recebe o evento do backend
e monta o HTML enviado por SMTP. O nó **Montar email** contém a apresentação do e-mail.

O guia completo de viagens salvas é enviado somente em `itinerary.summary`, sem
corte de 500 caracteres e sem cópia nas atividades. O HTML separa as seções do guia
e os turnos Manhã, Tarde e Noite, preservando parágrafos e escapando conteúdo HTML.
Dias sem atividades não geram blocos vazios. Eventos legados com o mesmo resumo em
“Orientações do roteiro” também são deduplicados na renderização.

## Validação local

Na raiz do repositório:

```powershell
npm run test:email
```

No backend:

```powershell
uv run --with-requirements requirements.lock python -m pytest tests/test_despacho.py
```

Os testes não fazem entregas SMTP. O teste do renderer também faz parte de `npm test`.

## Aplicar no n8n

Atualizar somente o backend não altera o HTML de um workflow já importado.
Antes de ativar a correção, atualize o workflow **turismo-despachar-roteiro** no n8n
usando o JSON deste diretório, ou substitua o código do nó **Montar email** pelo
conteúdo versionado. Preserve as credenciais e as configurações de remetente e
ambiente da instalação existente. Valide o nó com um evento de teste antes de
reativar a entrega por SMTP.

E-mails já entregues não são alterados. Uma nova entrega, depois de atualizar o
backend e o workflow, utiliza a apresentação corrigida.

## Limites e integração

Resumo e descrição aceitam até 20.000 caracteres Unicode no contrato, backend e n8n. Viagens salvas maiores são limitadas durante a conversão; payloads diretos acima do teto são rejeitados. Os demais textos mantêm os limites existentes. Cabeçalhos só são reconhecidos no início de linha; agendas com atividades usam sempre Dia N, inclusive sem horário.

Ordem sugerida: integrar este PR de e-mail primeiro e atualizar depois a branch do WhatsApp, resolvendo o JSON e preservando os testes de ambos. Não substituir o workflow publicado por uma exportação antiga. A validação SMTP real continua pendente; registrar o e-mail recebido com dados pessoais mascarados antes de liberar.
