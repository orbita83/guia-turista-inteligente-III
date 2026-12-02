import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const workflow = JSON.parse(readFileSync(new URL('./turismo-despachar-roteiro.json', import.meta.url)));
const fixture = () => ({
  event_type: 'turismo.roteiro.despachar',
  event_id: '12345678-1234-4234-8234-123456789012',
  occurred_at: '2026-11-25T12:00:00Z',
  trace_id: 'fixture-trace',
  channel: 'email',
  recipient: { name: 'Viajante', email: 'fixture@example.invalid' },
  language: 'pt-BR',
  itinerary: {
    trip_id: 'fixture', title: 'Passeio', origin: 'Teresina', destination: 'Piripiri',
    days: [{ day: 1, activities: [{ title: 'Parque Nacional de Sete Cidades' }] }],
  },
});

function run(name, input, { state = {}, references = {}, runIndex = 0 } = {}) {
  const node = workflow.nodes.find((candidate) => candidate.name === name);
  assert.ok(node, `Nó ausente: ${name}`);
  return vm.runInNewContext(`(function () { ${node.parameters.jsCode}\n})()`, {
    $runIndex: runIndex,
    $input: { first: () => ({ json: input }) },
    $getWorkflowStaticData: () => state,
    $: (nodeName) => ({ first: () => ({ json: references[nodeName] ?? {
      fromEmail: 'sender@example.invalid', environment: 'local',
    } }) }),
  });
}

for (const field of ['summary', 'distance_km', 'duration_min', 'map_url']) {
  test(`aceita itinerary.${field} nulo vindo do modelo Pydantic`, () => {
    const event = fixture();
    event.itinerary[field] = null;
    assert.equal(run('Validar e deduplicar', { body: event })[0].json.valid, true);
  });
}

for (const field of ['time', 'description']) {
  test(`aceita activity.${field} nulo vindo do modelo Pydantic`, () => {
    const event = fixture();
    event.itinerary.days[0].activities[0][field] = null;
    assert.equal(run('Validar e deduplicar', { body: event })[0].json.valid, true);
  });
}

test('aceita todos os opcionais nulos juntos, incluindo telefone não utilizado', () => {
  const event = fixture();
  Object.assign(event.itinerary, { summary: null, distance_km: null, duration_min: null, map_url: null });
  Object.assign(event.itinerary.days[0].activities[0], { time: null, description: null });
  event.recipient.phone = null;
  assert.equal(run('Validar e deduplicar', { body: event })[0].json.valid, true);
  const email = run('Montar email', { event })[0].json;
  assert.doesNotMatch(email.html, /null|undefined/);
  assert.doesNotMatch(email.html, /href=/);
});

test('continua rejeitando tipos inválidos em campos opcionais preenchidos', () => {
  for (const [field, value] of [['summary', 1], ['distance_km', '10'], ['duration_min', -1], ['map_url', 'javascript:alert(1)']]) {
    const event = fixture();
    event.itinerary[field] = value;
    assert.equal(run('Validar e deduplicar', { body: event })[0].json.valid, false);
  }
  for (const field of ['time', 'description']) {
    const event = fixture();
    event.itinerary.days[0].activities[0][field] = {};
    assert.equal(run('Validar e deduplicar', { body: event })[0].json.valid, false);
  }
});

test('e-mail ou telefone do canal escolhido continuam obrigatórios', () => {
  for (const channel of ['email', 'whatsapp']) {
    const event = fixture();
    event.channel = channel;
    event.recipient = { name: 'Viajante', email: null, phone: null };
    assert.equal(run('Validar e deduplicar', { body: event })[0].json.failureType, 'InvalidRecipient');
  }
});

for (const traceId of [undefined, null, '', '   ', '\t\n', 123]) {
  test(`trace inválido ${JSON.stringify(traceId)} produz fallback não vazio na DLQ`, () => {
    const event = fixture();
    event.trace_id = traceId;
    const invalid = run('Validar e deduplicar', { body: event })[0].json;
    assert.equal(invalid.valid, false);
    assert.equal(invalid.event.trace_id, 'unknown');
    const dlq = run('Montar DLQ', invalid)[0].json;
    assert.equal(dlq.trace_id, 'unknown');
  });
}

test('falha com trace válido mantém o código de rastreio', () => {
  const event = fixture();
  event.channel = 'invalid';
  assert.equal(run('Validar e deduplicar', { body: event })[0].json.event.trace_id, event.trace_id);
});

test('atividade sem horário ou descrição não gera espaço ou quebra extras', () => {
  const email = run('Montar email', { event: fixture() })[0].json;
  assert.match(email.html, /<strong>Parque Nacional de Sete Cidades<\/strong><\/p>/);
});

test('horário e descrição preenchidos continuam presentes e escapados', () => {
  const event = fixture();
  Object.assign(event.itinerary.days[0].activities[0], { time: '09:00', description: '<script>&"\'</script>' });
  const email = run('Montar email', { event })[0].json;
  assert.match(email.html, /<strong>09:00 Parque Nacional de Sete Cidades<\/strong><br>/);
  assert.ok(email.html.includes('&lt;script&gt;&amp;&quot;&#39;&lt;/script&gt;'));
  assert.doesNotMatch(email.html, /<script>/);
});

test('eventos só entram na janela dos últimos 50 após entrega bem-sucedida', () => {
  const event = fixture();
  const state = {};
  assert.equal(run('Validar e deduplicar', { body: event }, { state })[0].json.valid, true);
  assert.equal(state.sentEventIds, undefined);
  run('Registrar entrega', {}, { state, references: { 'Montar email': { event } } });
  assert.equal(run('Validar e deduplicar', { body: event }, { state }).length, 0);
  for (let i = 0; i < 60; i++) {
    run('Registrar entrega', {}, { state, references: { 'Montar email': { event: { ...event, event_id: String(i) } } } });
  }
  assert.equal(state.sentEventIds.length, 50);
  assert.equal(state.sentEventIds[0], '10');
});

test('resumo e descrição longos da IA são aceitos e preservados com escape HTML', () => {
  const event = fixture();
  const content = 'a'.repeat(5000) + '<script>&';
  event.itinerary.summary = content;
  event.itinerary.days[0].activities[0].description = content;
  assert.equal(run('Validar e deduplicar', { body: event })[0].json.valid, true);
  const email = run('Montar email', { event })[0].json;
  assert.equal(email.html.split('a'.repeat(5000) + '&lt;script&gt;&amp;').length - 1, 2);
  assert.doesNotMatch(email.html, /<script>/);
});

test('falhas de validação preservam o idioma suportado e usam fallback para idioma inválido', () => {
  for (const [language, expected] of [['en', 'en'], ['pt-BR', 'pt-BR'], [null, 'pt-BR'], ['invalid', 'pt-BR']]) {
    const event = fixture();
    event.language = language;
    event.recipient.email = 'invalid';
    const failure = run('Validar e deduplicar', { body: event })[0].json;
    assert.equal(failure.valid, false);
    assert.equal(run('Montar DLQ', failure)[0].json.request.language, expected);
  }
});

test('resumo ausente, nulo, vazio ou só espaços não gera parágrafo vazio', () => {
  for (const summary of [undefined, null, '', '   ']) {
    const event = fixture();
    event.itinerary.summary = summary;
    assert.doesNotMatch(run('Montar email', { event })[0].json.html, /<p style="line-height:1\.6">\s*<\/p>/);
  }
});

test('erro SMTP segue para DLQ sem expor erro bruto nem impedir retentativa', () => {
  const event = fixture();
  event.language = 'en';
  const state = {};
  const smtp = workflow.nodes.find((node) => node.name === 'Enviar email SMTP');
  assert.equal(smtp.onError, 'continueErrorOutput');
  assert.equal(workflow.connections[smtp.name].main[1][0].node, 'Falha email');
  assert.equal(workflow.connections['Falha email'].main[0][0].node, 'Montar DLQ');
  const failure = run('Falha email', { error: 'provider-secret fixture@example.invalid' }, {
    state, references: { 'Montar email': { event } },
  })[0].json;
  const dlq = run('Montar DLQ', failure, { state })[0].json;
  assert.equal(dlq.error.type, 'EmailDeliveryFailed');
  assert.equal(dlq.trace_id, event.trace_id);
  assert.equal(dlq.request.language, 'en');
  assert.doesNotMatch(JSON.stringify(dlq), /provider-secret|fixture@example\.invalid/);
  assert.equal(state.sentEventIds, undefined);
  assert.equal(run('Validar e deduplicar', { body: event }, { state })[0].json.valid, true);
});

test('WhatsApp exige configuracao Twilio valida e valida telefone', () => {
  const event = fixture();
  event.channel = 'whatsapp';
  event.recipient = { name: 'Viajante', phone: '+5586999999999', email: null };
  assert.equal(run('Validar e deduplicar', { body: event })[0].json.failureType, 'InvalidConfiguration');
  const config = { fromEmail: 'sender@example.invalid', environment: 'local', twilioAccountSid: 'AC' + 'a'.repeat(32), twilioWhatsappFrom: 'whatsapp:+14155238886' };
  assert.equal(run('Validar e deduplicar', { body: event }, { references: { Config: config } })[0].json.valid, true);
  event.recipient.phone = '123';
  assert.equal(run('Validar e deduplicar', { body: event }, { references: { Config: config } })[0].json.failureType, 'InvalidRecipient');
});

test('monta mensagem WhatsApp limitada e inclui dias, destino, mapa e telefone', () => {
  const event = fixture();
  event.channel = 'whatsapp';
  event.recipient.phone = '+5586999999999';
  event.itinerary.map_url = 'https://example.com/map';
  event.itinerary.summary = 'x'.repeat(4000);
  const result = run('Montar WhatsApp', { event })[0].json;
  assert.equal(result.to, 'whatsapp:+5586999999999');
  assert.ok(Array.from(result.text).length <= 1500);
  assert.match(result.text, /Trajeto: Teresina → Piripiri/);
  assert.match(result.text, /Mapa: https:\/\/example.com\/map/);
  assert.match(result.text, /Dia 1/);
  assert.match(result.text, /Parque Nacional de Sete Cidades/);
  event.itinerary.summary = null;
  const short = run('Montar WhatsApp', { event })[0].json.text;
  assert.match(short, /Dia 1/);
  assert.match(short, /Parque Nacional de Sete Cidades/);
  assert.doesNotMatch(short, /null|undefined/);
});

test('aceite Twilio e erro seguem ramos separados e erro nao expoe contato nem segredos', () => {
  const event = fixture();
  event.channel = 'whatsapp';
  event.recipient.phone = '+5586999999999';
  const sender = workflow.nodes.find(n => n.name === 'Enviar WhatsApp Twilio');
  assert.equal(sender.onError, 'continueErrorOutput');
  assert.equal(sender.parameters.genericAuthType, 'httpBasicAuth');
  assert.equal(sender.credentials.httpBasicAuth.name, 'cred-twilio');
  assert.equal(workflow.connections[sender.name].main[0][0].node, 'Registrar aceite WhatsApp');
  assert.equal(workflow.connections[sender.name].main[1][0].node, 'Falha WhatsApp');
  const state = {};
  const references = { 'Montar WhatsApp': { event } };
  const failure = run('Falha WhatsApp', { error: 'provider-secret +5586999999999' }, { state, references })[0].json;
  const dlq = run('Montar DLQ', failure, { state })[0].json;
  assert.equal(dlq.error.type, 'WhatsAppDeliveryFailed');
  assert.doesNotMatch(JSON.stringify(dlq), /provider-secret|5586999999999/);
  assert.equal(state.sentEventIds, undefined);
  const accepted = run('Registrar aceite WhatsApp', { sid: 'SM' + 'a'.repeat(32) }, { state, references })[0].json;
  assert.equal(accepted.accepted, true);
  assert.equal(state.sentEventIds[0], event.event_id);
});

const sid = 'SM' + 'a'.repeat(32);
const whatsappConfig = {
  environment: 'local', twilioAccountSid: 'AC' + 'a'.repeat(32),
  twilioWhatsappFrom: 'whatsapp:+14155238886', twilioMessageMode: 'session',
};
function whatsappEvent() {
  return { ...fixture(), channel: 'whatsapp', recipient: { name: 'Viajante', phone: '+5586999999999' } };
}

test('WhatsApp funciona sem remetente SMTP, mas rejeita modo ou template inválido', () => {
  const event = whatsappEvent();
  const validate = config => run('Validar e deduplicar', { body: event }, { references: { Config: config } })[0].json;
  assert.equal(validate(whatsappConfig).valid, true);
  assert.equal(validate({ ...whatsappConfig, twilioMessageMode: 'other' }).failureType, 'InvalidConfiguration');
  assert.equal(validate({ ...whatsappConfig, twilioMessageMode: 'template' }).failureType, 'InvalidConfiguration');
  assert.equal(validate({ ...whatsappConfig, twilioMessageMode: 'template', twilioContentSid: 'HX' + 'b'.repeat(32) }).valid, true);
  assert.equal(validate({ ...whatsappConfig, environment: 'invalid' }).failureType, 'InvalidConfiguration');
});

test('texto livre e template geram formulários mutuamente exclusivos e preservam quebras reais', () => {
  const event = whatsappEvent();
  event.itinerary.title = 'Passeio\n especial';
  const make = config => run('Montar WhatsApp', { event }, { references: { Config: config } })[0].json;
  const session = make(whatsappConfig);
  assert.equal(session.form.Body, session.text);
  assert.ok(session.text.includes('\nDia 1\n'));
  assert.ok(!session.text.includes('\\n'));
  assert.equal(session.form.To, 'whatsapp:+5586999999999');
  assert.equal(session.form.ContentSid, undefined);
  const template = make({ ...whatsappConfig, twilioMessageMode: 'template', twilioContentSid: 'HX' + 'b'.repeat(32) });
  assert.equal(template.form.Body, undefined);
  assert.deepEqual(JSON.parse(template.form.ContentVariables), { '1': 'Passeio especial', '2': 'Teresina', '3': 'Piripiri' });
  assert.equal(template.form.ContentSid, 'HX' + 'b'.repeat(32));
});

test('aceite exige Message SID antes de deduplicar; resposta inválida não marca enviado', () => {
  const state = {};
  assert.throws(() => run('Registrar aceite WhatsApp', { sid: '../../bad' }, { state }), /Resposta Twilio inválida/);
  assert.equal(state.sentEventIds, undefined);
  const accepted = run('Registrar aceite WhatsApp', { sid }, { state, references: { 'Montar WhatsApp': { event: whatsappEvent() } } })[0].json;
  assert.equal(accepted.message_sid, sid);
  assert.equal(accepted.delivered, undefined);
});

function statusResult(status, runIndex = 0, responseSid = sid) {
  return run('Avaliar status WhatsApp', { sid: responseSid, status, to: '+5586999999999', body: 'private' }, {
    runIndex,
    references: { 'Registrar aceite WhatsApp': { message_sid: sid }, 'Montar WhatsApp': { event: whatsappEvent() } },
  })[0].json;
}

test('apenas delivered/read confirmam entrega; falhas posteriores vão à DLQ sem dados pessoais', () => {
  for (const status of ['delivered', 'read']) {
    assert.equal(statusResult(status).delivered, true);
    assert.equal(statusResult(status).pending, false);
  }
  for (const status of ['failed', 'undelivered', 'canceled']) {
    const result = statusResult(status);
    assert.equal(result.failureType, 'WhatsAppDeliveryFailed');
    const dlq = run('Montar DLQ', result)[0].json;
    assert.equal(dlq.error.type, 'WhatsAppDeliveryFailed');
    assert.doesNotMatch(JSON.stringify(dlq), /5586999999999|private/);
  }
});

test('consultas pendentes são limitadas e inconsistência não vira confirmação de entrega', () => {
  for (const status of ['accepted', 'queued', 'sending', 'sent', 'scheduled']) {
    assert.equal(statusResult(status, 4).pending, true);
    assert.equal(statusResult(status, 5).failureType, 'WhatsAppDeliveryUnconfirmed');
  }
  assert.equal(statusResult('unknown').failureType, 'WhatsAppDeliveryUnconfirmed');
  assert.equal(statusResult('delivered', 0, 'SM' + 'b'.repeat(32)).failureType, 'WhatsAppDeliveryUnconfirmed');
  const failure = run('Status WhatsApp indisponivel', { error: 'secret' }, { references: { 'Montar WhatsApp': { event: whatsappEvent() } } })[0].json;
  assert.equal(run('Montar DLQ', failure)[0].json.error.type, 'WhatsAppDeliveryUnconfirmed');
});

test('formulário HTTP codifica caracteres especiais sem criar parâmetros adicionais', () => {
  const node = workflow.nodes.find(n => n.name === 'Enviar WhatsApp Twilio');
  const expression = node.parameters.body.slice(3, -2).trim();
  const form = { From: 'whatsapp:+14155238886', To: 'whatsapp:+5586999999999', Body: 'Olá & Body=outra\n+ = ?' };
  const encoded = vm.runInNewContext(expression, { $json: { form }, encodeURIComponent });
  assert.deepEqual(Object.fromEntries(new URLSearchParams(encoded)), form);
});

test('acompanhamento não retorna ao POST e exportação permanece sem dados salvos', () => {
  const next = (name, output = 0) => workflow.connections[name].main[output][0]?.node;
  assert.equal(next('Registrar aceite WhatsApp'), 'Aguardar status WhatsApp');
  assert.equal(next('Registrar aceite WhatsApp', 1), 'Status WhatsApp indisponivel');
  assert.equal(next('Consultar status WhatsApp', 1), 'Status WhatsApp indisponivel');
  assert.equal(next('Status WhatsApp pendente'), 'Aguardar status WhatsApp');
  assert.equal(next('WhatsApp entregue', 1), 'Montar DLQ');
  const visited = new Set();
  function visit(name) {
    if (visited.has(name)) return;
    visited.add(name);
    for (const output of workflow.connections[name]?.main ?? []) for (const edge of output) visit(edge.node);
  }
  visit('Registrar aceite WhatsApp');
  assert.ok(!visited.has('Enviar WhatsApp Twilio'));
  assert.equal(workflow.active, false);
  assert.equal(workflow.settings.saveDataSuccessExecution, 'none');
  assert.equal(workflow.settings.saveDataErrorExecution, 'none');
  assert.equal(Object.keys(workflow.pinData).length, 0);
});

test('texto em inglês preserva Unicode, remove controles e mantém mapa no limite', () => {
  const event = whatsappEvent();
  event.language = 'en';
  event.itinerary.title = 'Trip\u0000 😀';
  event.itinerary.summary = '😀'.repeat(2000);
  event.itinerary.map_url = 'https://example.com/map?q=a&b=c';
  const result = run('Montar WhatsApp', { event }, { references: { Config: whatsappConfig } })[0].json;
  assert.ok(Array.from(result.text).length <= 1500);
  assert.match(result.text, /Route: Teresina → Piripiri/);
  assert.ok(result.text.endsWith('\nMap: https://example.com/map?q=a&b=c'));
  assert.ok(!result.text.includes('\u0000'));
  assert.ok(!result.text.includes('\ufffd'));
});

test('grafo só aponta para nós existentes e todos os códigos compilam', () => {
  const names = new Set(workflow.nodes.map(n => n.name));
  assert.equal(names.size, workflow.nodes.length);
  for (const [name, connection] of Object.entries(workflow.connections)) {
    assert.ok(names.has(name));
    for (const output of connection.main) for (const edge of output) assert.ok(names.has(edge.node), edge.node);
  }
  for (const node of workflow.nodes) if (node.type === 'n8n-nodes-base.code') new vm.Script(`(function(){${node.parameters.jsCode}\n})()`);
});


test('guia completo não elimina atividades em pt-BR ou en e resumo ocupa no máximo 400 caracteres', () => {
  for (const [language, label] of [['pt-BR','Dia 1'],['en','Day 1'],['es','Dia 1']]) {
    const event = whatsappEvent();
    event.language = language;
    event.itinerary.summary = 'x'.repeat(20000);
    const {text} = run('Montar WhatsApp', {event}, {references:{Config:whatsappConfig}})[0].json;
    assert.ok(text.includes(label));
    assert.ok(text.includes('Parque Nacional de Sete Cidades'));
    assert.equal(text.match(/x/g)?.length,400);
    assert.ok(Array.from(text).length <= 1500);
  }
});
