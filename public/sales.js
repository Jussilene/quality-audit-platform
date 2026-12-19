const form = document.querySelector('#salesRequest');
const demoDialog = document.querySelector('#demonstracao-cadastro');
const demoForm = document.querySelector('#demoRequest');
const estimateForm = document.querySelector('#salesEstimate');
const estimateResult = document.querySelector('#estimateResult');
const estimateProposal = document.querySelector('#estimateProposal');
let quote;
let quoteRequest = 0;
let quoteTimer;
const estimateStorage = 'qualivia-sales-estimate';

const quantity = value => value.toLocaleString('pt-BR');
const currency = value => value.toLocaleString('pt-BR', {style: 'currency', currency: 'BRL'});

let lastEstimate = null;
function showEstimate(result) {
  lastEstimate = result;
  if (result.version !== null) {
    const box = document.createElement('div');
    box.innerHTML = `<div class="est-cards">
        <div class="est-card"><small>1º mês</small><strong>${currency(result.initial)}</strong><span>plano + implantação + licenças</span></div>
        <div class="est-card main"><small>Próximas parcelas</small><strong>${currency(result.recurring ?? result.monthlyPlan)}<span style="font-size:15px;font-weight:600">/mês</span></strong><span>sem implantação e sem licenças</span></div>
      </div>
      <div class="est-break">
        <div><span>Plano mensal</span><b>${currency(result.monthlyPlan)}</b></div>
        <div><span>Implantação e integração (1º mês)</span><b>${currency(result.setup)}</b></div>
        <div><span>Licenças de supervisor · ${quantity(result.license.quantity)} × ${currency(result.license.unitPrice)} (1º mês)</span><b>${currency(result.license.amount)}</b></div>
        <div class="tot"><span>Total do 1º mês</span><b>${currency(result.initial)}</b></div>
      </div>
      <div class="est-vol">
        <div><b>${quantity(result.volume.chats)}</b><span>chats auditados/mês</span></div>
        <div><b>${quantity(result.volume.meetings)}</b><span>reuniões · ${quantity(result.volume.videoMinutes)} min</span></div>
        <div><b>${quantity(result.volume.calls)}</b><span>ligações · ${quantity(result.volume.audioMinutes)} min</span></div>
      </div>
      <p class="est-note">Franquia do plano: ${quantity(result.included.supervisors)} supervisores, ${quantity(result.included.includedChats)} chats, ${quantity(result.included.includedVideo)} min de reunião e ${quantity(result.included.includedAudio)} min de ligação. Valores aproximados, sujeitos à validação comercial.</p>`;
    estimateResult.replaceChildren(box);
    estimateProposal.hidden = false;
    return;
  }
  const rows = [];
  if (result.version !== null) rows.push(
    ['Mensalidade total aproximada', currency(result.monthly) + '/mês'],
    ['Mensalidade do plano', currency(result.monthlyPlan) + '/mês'],
    ['Implantação aproximada', currency(result.setup)],
    ['Licenças aproximadas', `${currency(result.license.amount)} ${result.license.cycle === 'monthly' ? 'por mês' : 'em cobrança única'} · ${quantity(result.license.quantity)} × ${currency(result.license.unitPrice)} por ${result.license.unit === 'employees' ? 'funcionário' : 'supervisor'}`],
    ['Total aproximado no primeiro mês', currency(result.initial)],
  );
  rows.push(
    ['Chats auditados por mês', quantity(result.volume.chats)],
    ['Reuniões auditadas', `${quantity(result.volume.meetings)} · ${quantity(result.volume.videoMinutes)} min`],
    ['Ligações auditadas', `${quantity(result.volume.calls)} · ${quantity(result.volume.audioMinutes)} min`],
  );
  if (result.version !== null) rows.push(
    ['Franquia', `${quantity(result.included.supervisors)} supervisores · ${quantity(result.included.includedChats)} chats · ${quantity(result.included.includedVideo)} min de reunião · ${quantity(result.included.includedAudio)} min de ligação`],
    ['Excedentes estimados', `${quantity(result.extra.supervisors)} supervisores · ${quantity(result.extra.chats)} chats · ${quantity(result.extra.videoMinutes)} min de reunião · ${quantity(result.extra.audioMinutes)} min de ligação`],
  );
  const list = document.createElement('dl');
  for (const [label, value] of rows) {
    const term = document.createElement('dt');
    const detail = document.createElement('dd');
    term.textContent = label;
    detail.textContent = value;
    list.append(term, detail);
  }
  const note = document.createElement('p');
  note.textContent = result.version === null ? 'Preço sob consulta. Envie esta simulação à JVR para receber uma proposta.'
    : 'Valores aproximados, sujeitos à validação comercial. Quando a licença é mensal, ela já está incluída na mensalidade total.';
  estimateResult.replaceChildren(list, note);
  estimateProposal.hidden = false;
}

async function calculateEstimate() {
  const request = ++quoteRequest;
  quote = null;
  estimateProposal.hidden = true;
  if (!estimateForm.checkValidity()) {
    estimateResult.textContent = 'Confira as quantidades e durações.';
    return;
  }
  const fields = new FormData(estimateForm);
  const input = Object.fromEntries([...fields].filter(([name]) => name !== 'setup').map(([name, value]) => [name, Number(value)]));
  input.setup = estimateForm.elements.setup.checked;
  estimateResult.textContent = 'Calculando estimativa…';
  try {
    const response = await fetch('/api/sales/estimate', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(input),
    });
    const result = await response.json();
    if (request !== quoteRequest) return;
    if (!response.ok) throw Error(result.error || 'Não foi possível calcular a estimativa.');
    quote = {inputs: input, priceVersion: result.version};
    sessionStorage.setItem(estimateStorage, JSON.stringify(input));
    showEstimate(result);
    return quote;
  } catch (error) {
    if (request === quoteRequest) estimateResult.textContent = error.message;
  }
}

estimateForm.addEventListener('submit', event => {
  event.preventDefault();
  clearTimeout(quoteTimer);
  calculateEstimate();
});
estimateForm.addEventListener('input', () => {
  quote = null;
  sessionStorage.removeItem(estimateStorage);
  quoteRequest++;
  estimateProposal.hidden = true;
  clearTimeout(quoteTimer);
  if (estimateForm.checkValidity() || estimateResult.hasChildNodes()) {
    quoteTimer = setTimeout(calculateEstimate, 300);
  }
});

async function sendSalesRequest(body) {
  const response = await fetch('/api/sales/request', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw Error(result.error || 'Não foi possível enviar. Tente novamente.');
  return result;
}

function bindContactForm(contactForm, statusLine, intent) {
  const button = contactForm.querySelector('button[type=submit]');
  contactForm.addEventListener('submit', async event => {
    event.preventDefault();
    button.disabled = true;
    statusLine.textContent = 'Enviando solicitação…';
    const fields = Object.fromEntries(new FormData(contactForm));
    try {
      const result = await sendSalesRequest({...fields, intent, consent:fields.consent === 'on'});
      if (intent === 'demo') {
        if (!result.demoPath) throw Error('A demonstração não pôde ser aberta. Tente novamente.');
        statusLine.textContent = 'Abrindo o painel de demonstração…';
        return location.assign(result.demoPath);
      }
      statusLine.textContent = result.proposalId
        ? `Solicitação #${result.proposalId} recebida. A JVR vai entrar em contato pelo WhatsApp informado.`
        : 'Solicitação recebida.';
      contactForm.reset();
    } catch (error) {
      statusLine.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
  button.disabled = false;
}

bindContactForm(form, document.querySelector('#salesStatus'), 'proposal');
bindContactForm(demoForm, document.querySelector('#demoRequestStatus'), 'demo');
const openDemoRequest = () => { if (!demoDialog.open) demoDialog.showModal(); };
document.querySelectorAll('[data-demo-request]').forEach(link => link.addEventListener('click', event => {
  if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  openDemoRequest();
}));
document.querySelector('#closeDemoRequest').onclick = () => demoDialog.close();
demoDialog.addEventListener('click', event => { if (event.target === demoDialog) demoDialog.close(); });
if (new URLSearchParams(location.search).get('interesse') === 'demonstracao') openDemoRequest();

estimateForm.querySelector('button[type=submit]').disabled = false;

const saved = JSON.parse(sessionStorage.getItem(estimateStorage) || 'null');
if (saved) {
  for (const field of estimateForm.elements) {
    if (!Object.hasOwn(saved, field.name) || field.type === 'hidden') continue;   // 100% auditado é fixo
    if (field.type === 'checkbox') field.checked = saved[field.name] === true;
    else field.value = saved[field.name];
  }
  calculateEstimate();
}
// ---------------------------------------------------------------- Proposta na mesma tela (simulação e personalizada)
const leadModal = document.querySelector('#leadModal');
if (leadModal) {
  const leadForm = document.querySelector('#leadForm'), lmStatus = document.querySelector('#lmStatus'), lmSend = document.querySelector('#lmSend');
  const $l = s => leadModal.querySelector(s);
  let leadMode = 'proposal';
  const channelBoxes = [...leadModal.querySelectorAll('[data-ch]')];
  channelBoxes.forEach(box => box.onchange = () => { const input = leadForm.elements[box.dataset.ch]; input.disabled = !box.checked; input.required = box.checked; if (box.checked) input.focus(); });
  function summary() {
    const r = lastEstimate;
    $l('#lmSummary').innerHTML = r && r.version !== null ? `<div><small>1º mês</small><b>${currency(r.initial)}</b></div>
      <div class="main"><small>Próximas parcelas</small><b>${currency(r.recurring ?? r.monthlyPlan)}/mês</b></div>` : '';
  }
  async function openLead(mode) {
    leadMode = mode;
    const custom = mode === 'custom';
    $l('#lmCustom').hidden = $l('#lmBudget').hidden = !custom;
    $l('#lmSummary').hidden = custom;
    $l('#lmKicker').textContent = custom ? 'Proposta personalizada' : 'Contratar plano';
    $l('#lmTitle').textContent = custom ? 'Monte a proposta ideal para a sua empresa' : 'Quero contratar este plano';
    $l('#lmSub').textContent = custom ? 'Conte o que precisa e quanto pode investir. Um analista retorna com as melhores condições.'
      : 'Confira os valores, preencha seus dados e um analista da JVR entra em contato com a proposta.';
    lmSend.textContent = custom ? 'Enviar minha proposta' : 'Enviar proposta';
    ['supervisors', 'employees', 'budget', 'message'].forEach(n => leadForm.elements[n].required = custom);
    if (custom) {   // aproveita o que a pessoa já preencheu no simulador
      const f = estimateForm.elements;
      for (const n of ['supervisors', 'employees', 'chats', 'meetings', 'calls']) if (f[n] && f[n].value && !leadForm.elements[n].value) leadForm.elements[n].value = f[n].value;
      channelBoxes.forEach(box => { const has = Number(leadForm.elements[box.dataset.ch].value) > 0; if (has) { box.checked = true; leadForm.elements[box.dataset.ch].disabled = false; } });
    } else if (!quote) await calculateEstimate();
    summary();
    leadForm.hidden = false; $l('#lmThanks').hidden = true; lmStatus.textContent = '';
    if (!leadModal.open) leadModal.showModal();
  }
  document.querySelector('#openProposal')?.addEventListener('click', () => openLead('proposal'));
  document.querySelector('#openCustom')?.addEventListener('click', () => openLead('custom'));
  const closeLead = () => leadModal.close();
  $l('#lmClose').onclick = closeLead; $l('#lmDone').onclick = closeLead;
  leadModal.addEventListener('click', e => { if (e.target === leadModal) closeLead(); });
  leadForm.addEventListener('submit', async event => {
    event.preventDefault();
    lmStatus.textContent = '';
    if (!leadForm.reportValidity()) return;
    channelBoxes.forEach(box => { const input = leadForm.elements[box.dataset.ch]; input.required = leadMode === 'custom' && box.checked; input.min = input.required ? 1 : 0; });
    if (!leadForm.reportValidity()) return;
    const data = Object.fromEntries(new FormData(leadForm));
    const body = {intent: leadMode === 'custom' ? 'custom' : 'proposal', name: data.name, company: data.company, email: data.email,
                  whatsapp: data.whatsapp, cnpj: data.cnpj, consent: leadForm.elements.consent.checked};
    if (leadMode === 'custom') {
      const offer = {supervisors: Number(data.supervisors), budget: Number(data.budget), message: data.message || ''};
      offer.employees = Number(data.employees);
      channelBoxes.filter(box => box.checked).forEach(box => offer[box.dataset.ch] = Number(leadForm.elements[box.dataset.ch].value || 0));
      if (!channelBoxes.some(box => box.checked && Number(leadForm.elements[box.dataset.ch].value) > 0))
        return lmStatus.textContent = 'Marque pelo menos um canal e informe a quantidade por mês.';
      body.offer = offer;
    } else {
      const proposal = quote || await calculateEstimate();
      if (!proposal) return lmStatus.textContent = 'Preencha e calcule a simulação antes de enviar a proposta.';
      Object.assign(body, proposal);
    }
    lmSend.disabled = true; lmSend.textContent = 'Enviando…';
    try {
      const result = await sendSalesRequest(body);
      $l('#lmProto').textContent = result.proposalId ? `Protocolo #${result.proposalId}` : 'Solicitação recebida';
      $l('#lmThanksText').textContent = leadMode === 'custom'
        ? 'Obrigado! Recebemos a sua proposta. Um analista da JVR vai avaliar o valor informado e entrar em contato pelo WhatsApp com as melhores condições para a sua empresa.'
        : 'Obrigado pelo interesse no QualivIA! Um analista da JVR vai entrar em contato pelo WhatsApp informado com a proposta e as demais informações.';
      leadForm.hidden = true; $l('#lmThanks').hidden = false; leadForm.reset();
      channelBoxes.forEach(box => { box.checked = box.dataset.ch === 'chats'; leadForm.elements[box.dataset.ch].disabled = !box.checked; });
    } catch (error) { lmStatus.textContent = error.message; }
    finally { lmSend.disabled = false; lmSend.textContent = leadMode === 'custom' ? 'Enviar minha proposta' : 'Enviar proposta'; }
  });
}

// ---------------------------------------------------------------- Máscaras de contato: CNPJ, CPF e WhatsApp
// Ao digitar ou colar, o campo remove o que não serve, limita o tamanho e aplica o padrão.
const QMask = (() => {
  const fill = (chars, pattern) => {
    let out = '', i = 0;
    for (const p of pattern) {
      if (i >= chars.length) break;
      out += p === '#' ? chars[i++] : p;
    }
    return out;
  };
  // CNPJ: 12 posições alfanuméricas (CNPJ alfanumérico da Receita, desde 2026) + 2 dígitos verificadores numéricos.
  const cnpjChars = raw => {
    const out = [];
    for (const c of String(raw).toUpperCase().replace(/[^0-9A-Z]/g, '')) {
      if (out.length >= 14) break;
      if (out.length < 12 ? /[0-9A-Z]/.test(c) : /[0-9]/.test(c)) out.push(c);
    }
    return out.join('');
  };
  const cnpjValid = v => {
    if (!/^[0-9A-Z]{12}[0-9]{2}$/.test(v) || new Set(v).size === 1) return false;
    const base = [...v.slice(0, 12)].map(c => c.charCodeAt(0) - 48);
    for (const [pos, weights] of [[12, [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]], [13, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]]]) {
      const r = base.reduce((s, n, i) => s + n * weights[i], 0) % 11;
      const d = r < 2 ? 0 : 11 - r;
      if (Number(v[pos]) !== d) return false;
      base.push(d);
    }
    return true;
  };
  const cpfValid = v => {
    if (!/^\d{11}$/.test(v) || new Set(v).size === 1) return false;
    for (const n of [9, 10]) {
      const s = [...v.slice(0, n)].reduce((a, c, i) => a + Number(c) * (n + 1 - i), 0);
      if ((s * 10 % 11) % 10 !== Number(v[n])) return false;
    }
    return true;
  };
  const phone = raw => {
    const text = String(raw).trim();
    let d = text.replace(/\D/g, '');
    if (text.startsWith('+') && d.length <= 2 && '55'.startsWith(d)) return '+' + d;          // ainda digitando o +55
    if (text.startsWith('+') && !d.startsWith('55')) return '+' + d.slice(0, 15);             // número de outro país
    if (d.startsWith('55') && d.length > 11) d = d.slice(2);                                  // tira o +55 colado
    d = d.replace(/^0+/, '').slice(0, 11);
    return d.length > 10 ? fill(d, '(##) #####-####') : fill(d, '(##) ####-####');
  };
  const rules = {
    cnpj: {format: v => fill(cnpjChars(v), '##.###.###/####-##'), clean: cnpjChars, valid: cnpjValid, size: 14,
           msg: 'CNPJ inválido: confira os 14 caracteres (00.000.000/0000-00).'},
    cpf: {format: v => fill(String(v).replace(/\D/g, '').slice(0, 11), '###.###.###-##'), clean: v => String(v).replace(/\D/g, '').slice(0, 11),
          valid: cpfValid, size: 11, msg: 'CPF inválido: confira os 11 números (000.000.000-00).'},
    whatsapp: {format: phone, clean: v => v.replace(/\D/g, ''), valid: v => v.length >= 10, size: 10,
               msg: 'Informe o WhatsApp com DDD, ex.: (11) 91234-5678.'},
  };
  function bind(root) {
    for (const [name, rule] of Object.entries(rules)) {
      root.querySelectorAll(`input[name="${name}"]`).forEach(input => {
        if (input.dataset.qmask) return;
        input.dataset.qmask = '1';
        if (name !== 'cnpj') input.inputMode = name === 'whatsapp' ? 'tel' : 'numeric';
        input.autocapitalize = 'characters';
        input.maxLength = name === 'cnpj' ? 18 : name === 'cpf' ? 14 : 20;
        const check = final => {
          const clean = rule.clean(input.value);
          const bad = clean && (final ? !rule.valid(clean) : clean.length >= rule.size && !rule.valid(clean) && name !== 'whatsapp');
          input.setCustomValidity(bad ? rule.msg : '');
        };
        input.addEventListener('input', () => {
          const before = input.value, at = input.selectionStart;
          input.value = rule.format(before);
          if (at === before.length) input.setSelectionRange(input.value.length, input.value.length);
          check(false);
        });
        input.addEventListener('blur', () => { input.value = rule.format(input.value); check(true); });
        if (input.value) input.value = rule.format(input.value);
      });
    }
  }
  return {bind, format: (name, v) => rules[name].format(v)};
})();

QMask.bind(document);
