# Envio de roteiros por WhatsApp

Este workflow complementa o PR #47. A tela e o endpoint de despacho pertencem ao PR #46 e precisam estar integrados para enviar pela aplicação. Esta branch altera somente o consumidor n8n, seus testes e esta documentação.

## Configuração

1. Importe `turismo-despachar-roteiro.json` no n8n. O arquivo é exportado inativo e sem credenciais reais.
2. Selecione `cred-webhook-header` no Webhook e em Enviar DLQ. Mantenha o workflow `turismo-dlq` disponível na mesma instância.
3. Crie `cred-twilio` como HTTP Basic Auth: usuário Account SID e senha Auth Token. Selecione-a em **Enviar WhatsApp Twilio** e **Consultar status WhatsApp**.
4. Em Config, preencha `twilioAccountSid` (`AC…`), `twilioWhatsappFrom` (`whatsapp:+…`) e `environment`. O e-mail remetente só é obrigatório para o canal e-mail.
5. Escolha `twilioMessageMode=session` para texto livre dentro da janela de atendimento de 24 horas. No sandbox, cada destinatário precisa aderir pelo código `join` e renovar sua adesão quando expirar. O sandbox é apenas para testes e pode sofrer restrições para números brasileiros.
6. Para iniciar uma conversa fora da janela, use `twilioMessageMode=template` e `twilioContentSid=HX…` de um template aprovado. O modelo deve usar **exatamente três variáveis**, nesta ordem: `1` título, `2` origem, `3` destino. Elas são normalizadas para uma linha e limitadas a 100 caracteres. Exemplo de texto a submeter à aprovação: “Seu roteiro {{1}}, de {{2}} para {{3}}, está pronto. Responda para solicitar os detalhes.” Essa notificação não contém a agenda completa. Não há reenvio automático do roteiro após a resposta do usuário; para isso é necessário um consumidor de mensagens recebidas. O sandbox só permite templates previamente disponibilizados pela Twilio; um template com estas três variáveis exige remetente próprio e aprovação.
7. Publique o workflow e configure `N8N_WEBHOOK_BASE_URL` e `N8N_WEBHOOK_SECRET` no backend. Após integrar o PR #46 e confirmar o recebimento real, habilite a propriedade `whatsappDisponivel` no formulário compartilhado nos pontos de uso desejados.

Não coloque o Auth Token no JSON ou no frontend. Antes de reexportar, restaure os marcadores, esvazie `twilioContentSid`, remova dados fixados e mantenha o workflow inativo no arquivo versionado.

## Aceite, entrega e falha

O webhook responde 202 antes do processamento. O POST da Twilio devolve um Message SID, que é validado antes de registrar o aceite. Esse aceite impede novo envio sequencial do mesmo evento na janela dos últimos 50 IDs.

O fluxo consulta o Message SID até seis vezes, com esperas de 10 segundos e timeout de 10 segundos por consulta. Apenas `delivered` e `read` confirmam entrega. `failed`, `undelivered` e `canceled` geram `WhatsAppDeliveryFailed` na DLQ. Status desconhecido, resposta inconsistente, erro de consulta ou esgotamento das consultas geram `WhatsAppDeliveryUnconfirmed`. Os alertas preservam trace e idioma e descartam destinatário, corpo e erro bruto do provedor.

Um alerta de entrega não confirmada **não prova falha**: a mensagem pode ser entregue depois. Consulte o Message SID na Twilio antes de reenviar. Não há reenvio automático nem acompanhamento depois do limite de consultas. Para acompanhamento contínuo, implemente um callback com validação da assinatura Twilio e armazenamento persistente.

A deduplicação por static data permanece limitada: não é atômica entre execuções concorrentes, só persiste ao terminar a execução com sucesso e não protege de timeout ambíguo no POST. Não habilite retentativa automática do nó de envio. Para produção em escala é necessário armazenamento transacional com controle de concorrência e reconciliação dos envios ambíguos. O modo template depende da aprovação externa e não garante entrega.

## Validação

Execute `node --test docs/n8n/turismo-despachar-roteiro.test.mjs`. Os testes executam o código dos nós em contexto simulado; não substituem a importação e execução no n8n real.

No n8n, verifique: mensagem recebida dentro da janela; repetição sequencial do mesmo evento; telefone inválido; credencial inválida; status `undelivered`; consulta indisponível; limite de consultas; template aprovado fora da janela. Confirme que a DLQ não contém contato nem conteúdo. Registre evidências sem dados pessoais. Até isso acontecer, mantenha WhatsApp desabilitado na interface.

Referências: [Sandbox Twilio](https://www.twilio.com/docs/whatsapp/sandbox), [Messages API](https://www.twilio.com/docs/messaging/api/message-resource), [templates](https://www.twilio.com/docs/whatsapp/tutorial/send-whatsapp-notification-messages-templates), [Wait n8n](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.wait/).

## Compatibilidade com o PR #49

O resumo pode conter o guia completo. No texto livre, a agenda vem primeiro; o resumo usa no máximo 400 caracteres no espaço restante e o mapa permanece reservado no sufixo. Rótulos usam pt-BR/en, com fallback pt-BR. Integrar o PR #49 primeiro e atualizar este workflow preservando Montar email e a validação de textos de até 20.000 caracteres. Não importar uma exportação antiga sobre o fluxo de e-mail corrigido.
