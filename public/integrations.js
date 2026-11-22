// Configurações › Integrações e conexões: catálogo, QualivIA Integration API, API Personalizada e atividade.
let INT = null, intTab = 'catalog', intCat = '';
const COPY_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"/></svg>';
const copyText = (text, msg) => navigator.clipboard.writeText(text).then(() => toast(msg || 'Copiado.')).catch(() => toast('Não foi possível copiar. Selecione e copie manualmente.'));
const STATUS_TXT = {pronto: ['Disponível para conectar', ''], beta: ['Disponível · validar com conta real', 'mid'], parcial: ['Disponível · com limitações', 'mid'], desenvolvimento: ['Em desenvolvimento', 'gray']};
const JOB_TXT = {na_fila: ['Na fila', 'mid'], processando: ['Processando', 'mid'], auditada: ['Auditada', ''], sem_conteudo: ['Sem conteúdo avaliável', 'gray'], aguardando_ia: ['Aguardando IA', 'mid'],
  aguardando_upload: ['Aguardando envio do arquivo', 'mid'], aguardando_transcricao: ['Aguardando transcrição', 'mid'], erro: ['Erro', 'attention']};
const CONN_TXT = {conectado: ['Conectado', ''], aguardando_teste: ['Aguardando configuração', 'mid'], erro: ['Erro de autenticação/consulta', 'attention']};
const pill = ([t, c]) => `<span class="status ${c === 'gray' ? 'mid' : c}">${esc(t)}</span>`;

async function loadIntegrations() {
  try { INT = await api('integrations'); if (view !== 'integrations') return; renderIntegrations(); }
  catch (e) { $('#content').innerHTML = `<p class="notice error">${esc(e.message)}</p>`; }
}
function renderIntegrations() {
  const tabs = [['catalog', 'Catálogo'], ['custom', `Conexões${INT.connections.length ? ' (' + INT.connections.length + ')' : ''}`], ['api', 'API QualivIA'], ['activity', 'Atividade e consumo']];
  $('#content').innerHTML = `<nav class="tabs">${tabs.map(([id, n]) => `<button data-itab="${id}" class="${id === intTab ? 'active' : ''}">${n}</button>`).join('')}</nav>
    ${intTab === 'api' ? apiTab() : intTab === 'custom' ? customTab() : intTab === 'activity' ? activityTab() : catalogTab()}`;
  $$('[data-itab]').forEach(b => b.onclick = () => { intTab = b.dataset.itab; renderIntegrations(); });
  bindIntegrations();
}
const docLink = id => `<a class="link" href="/docs#${esc(id)}" target="_blank" rel="noopener">Ver documentação ↗</a>`;

// ---------------------------------------------------------------- Catálogo
function providerState(p) {
  if (p.id === 'google-drive') return INT.drive ? ['Conectado', ''] : STATUS_TXT.pronto;
  if (p.id === 'qualivia-api') return INT.keys.some(k => !k.revoked) ? ['Conectado', ''] : STATUS_TXT.pronto;
  if (p.id === 'custom-rest' || INT.connectors[p.id]) { const c = INT.connections.filter(x => x.provider === p.id); return c.some(x => x.status === 'erro') ? CONN_TXT.erro : c.some(x => x.status === 'conectado') ? ['Conectado', ''] : c.length ? CONN_TXT.aguardando_teste : STATUS_TXT[p.status]; }
  return STATUS_TXT[p.status];
}
function catalogTab() {
  const list = INT.catalog.filter(p => !intCat || p.category === intCat);
  return `<div class="notice">Conecte a plataforma usada pela equipe e o QualivIA passa a buscar os atendimentos, ligações e reuniões sozinho, auditando com <b>os critérios e o prompt de IA da sua empresa</b>. Conectores marcados <b>validar com conta real</b> foram feitos conforme a documentação oficial do fornecedor e ainda não foram testados com uma conta real: use “Testar conexão” antes de importar. Para qualquer outro sistema, use a <b>API QualivIA</b> ou a <b>API Personalizada</b>.</div>
    <div class="chips cat-chips"><button class="small chip ${intCat ? '' : 'primary'}" data-cat="">Todas</button>${INT.categories.map(([id, n]) => `<button class="small chip ${intCat === id ? 'primary' : ''}" data-cat="${id}">${esc(n)}</button>`).join('')}</div>
    <div class="int-grid">${list.map(p => { const st = providerState(p), dev = p.status === 'desenvolvimento';
      return `<div class="int-card ${dev ? 'dev' : ''}"><div class="int-head">${brandIcon(p.id, p.name)}<div class="grow"><b>${esc(p.name)}</b><small>${esc((INT.categories.find(c => c[0] === p.category) || [, ''])[1])} · ${esc(p.auth)}</small></div></div>
        <p class="desc">${esc(p.description)}</p><div class="int-foot">${pill(st)}<div class="btn-group">${docLink(p.id)}${dev ? '<button class="small" disabled>Em desenvolvimento</button>' : `<button class="small primary" data-connect="${p.id}">${st[0] === 'Conectado' ? 'Configurar' : 'Conectar'}</button>`}</div></div></div>`; }).join('')}</div>`;
}

// ---------------------------------------------------------------- QualivIA Integration API
function apiTab() {
  const base = location.origin + '/api/v1';
  const curl = `curl -X POST ${base}/ingestion/conversations \\\n  -H "Authorization: Bearer SUA_CHAVE" \\\n  -H "Content-Type: application/json" \\\n  -d '{"external_id":"atendimento-123","type":"chat","employee_external_id":"func-10","employee_name":"Carla","started_at":"2026-11-22T09:00:00-03:00","messages":[{"sender_type":"customer","timestamp":"2026-11-22T09:00:00-03:00","text":"Preciso de ajuda"},{"sender_type":"employee","timestamp":"2026-11-22T09:00:18-03:00","text":"Olá! Vou verificar."}]}'`;
  return `<div class="grid"><div class="card"><h2>Chaves de integração</h2><p class="desc">Cada chave identifica a sua empresa. O segredo aparece <b>uma única vez</b> ao criar; guarde-o no sistema que vai enviar os dados.</p>
      <form class="form" id="keyForm" style="max-width:none"><div class="detailgrid"><label>Nome da chave<input name="name" required maxlength="60" placeholder="Ex.: Sistema de atendimento"></label>
      <label>Validade<select name="days"><option value="90">90 dias</option><option value="30">30 dias</option><option value="365">1 ano</option><option value="0">Sem vencimento</option></select></label></div>
      <label>Permissões<div class="checks">${Object.entries(INT.scopes).map(([s, n]) => `<label><input type="checkbox" name="scopes" value="${s}" ${s !== 'records:delete' ? 'checked' : ''}>${esc(n)}</label>`).join('')}</div></label>
      <button class="primary">＋ Criar chave</button></form></div>
    <div class="card"><h2>Como usar</h2><div class="configline"><span>URL base</span><b class="copy-cell"><code id="apiBase">${esc(base)}</code><button class="icon-btn" id="copyBase" title="Copiar URL" aria-label="Copiar URL">${COPY_ICON}</button></b></div>
      <div class="configline"><span>Autenticação</span><b>Authorization: Bearer SUA_CHAVE</b></div><div class="configline"><span>Limite</span><b>120 requisições/minuto por chave</b></div>
      <p class="desc">Envie atendimentos (<code>/ingestion/conversations</code>), reuniões com transcrição (<code>/ingestion/meetings</code>), ligações (<code>/ingestion/calls</code>) ou arquivos de áudio/vídeo/transcrição (<code>/ingestion/files</code>, com link de envio assinado). Reenvios com o mesmo <code>external_id</code> e o mesmo conteúdo não geram auditoria duplicada.</p>
      <div class="row">${docLink('qualivia-api')}<a class="link" href="/docs/integrations/openapi.yaml" target="_blank" rel="noopener">OpenAPI 3.1 ↗</a></div></div></div>
    <div class="card tablecard"><div class="cardhead"><div><h2>Chaves criadas</h2><p class="desc">Por segurança, o QualivIA guarda só a impressão criptográfica: a chave completa só pode ser copiada no momento em que é criada. Perdeu a chave? Crie outra e revogue a antiga.</p></div></div><div class="tablewrap"><table class="pro-table"><thead><tr><th>NOME</th><th>CHAVE</th><th>PERMISSÕES</th><th>CRIADA</th><th>ÚLTIMO USO</th><th>VENCE</th><th>SITUAÇÃO</th><th></th></tr></thead><tbody>
    ${INT.keys.map(k => `<tr><td><div class="cell-title">${esc(k.name)}</div><div class="cell-sub">por ${esc(k.created_by || '—')}</div></td><td><span class="copy-cell"><code>${esc(k.prefix)}</code><button class="icon-btn" data-copy="${esc(k.prefix)}" title="Copiar identificador da chave" aria-label="Copiar identificador da chave">${COPY_ICON}</button></span></td><td class="muted">${k.scopes.map(esc).join(', ')}</td><td class="nowrap">${brDate(k.created)}</td>
      <td class="nowrap">${k.last_used ? new Date(k.last_used).toLocaleString('pt-BR') : '—'}<div class="cell-sub">${k.uses || 0} usos</div></td><td class="nowrap">${k.expires ? brDate(k.expires) : 'sem vencimento'}</td>
      <td>${k.revoked ? '<span class="status attention">Revogada</span>' : k.expires && k.expires < new Date().toISOString() ? '<span class="status mid">Vencida</span>' : '<span class="status">Ativa</span>'}</td>
      <td class="r">${k.revoked ? '' : `<button class="small danger" data-revoke="${esc(k.id)}">Revogar</button>`}</td></tr>`).join('') || '<tr><td colspan="8" class="empty">Nenhuma chave criada.</td></tr>'}</tbody></table></div></div>
    <div class="card"><h2>Exemplo de envio (cURL)</h2><pre class="mono code-block">${esc(curl)}</pre><p class="desc">Exemplos em Python e JavaScript/TypeScript estão na documentação.</p></div>`;
}

// ---------------------------------------------------------------- API Personalizada
const provName = id => (INT.catalog.find(p => p.id === id) || {name: id}).name;
function connDesc(c) {
  const freq = c.config.frequency ? 'a cada ' + (c.config.frequency >= 1440 ? 'dia' : c.config.frequency >= 60 ? 'hora' : c.config.frequency + ' min') : 'importação manual';
  if (c.provider === 'custom-rest') return `<code>${esc(c.config.url)}</code> · ${esc(c.config.auth)} · ${freq}`;
  const tpl = data.templates.find(t => t.id === c.config.template_id);
  return `${esc(provName(c.provider))} · ${freq} · modelo: ${esc(tpl ? tpl.name : 'padrão do canal')}${c.config.transcribe ? ' · transcrição de áudio ativa' : ''}`;
}
function customTab() {
  const conns = INT.connections;
  return `<div class="notice">Cada conexão busca os registros na plataforma de origem, identifica o atendente e envia para auditoria com o <b>modelo de critérios</b> escolhido e o <b>prompt de IA</b> configurado em Modelos de auditoria. Reenvios do mesmo registro não geram auditoria duplicada.</div>
    <div class="boardbar"><button class="primary" id="newCustom">＋ API personalizada</button><button id="goCatalog">Conectar plataforma do catálogo</button><span class="desc">${INT.aiReady ? '' : '<b>Atenção:</b> OPENAI_API_KEY não está configurada no servidor; os registros ficam aguardando IA.'}</span></div>
    ${conns.map(c => `<div class="card conn-card"><div class="cardhead"><div class="int-head">${brandIcon(c.provider, c.name)}<div><h2>${esc(c.name)}</h2><p class="desc">${connDesc(c)}</p></div></div>${pill(CONN_TXT[c.status] || CONN_TXT.aguardando_teste)}</div>
      <div class="configline"><span>Última importação</span><b>${c.last_sync ? new Date(c.last_sync).toLocaleString('pt-BR') : '—'}</b></div><div class="configline"><span>Registros importados</span><b>${c.imported || 0}</b></div>
      ${c.last_error ? `<p class="notice error">${esc(c.last_error)}</p>` : ''}
      <div class="row"><button class="small" data-ctest="${esc(c.id)}">Testar conexão</button><button class="small primary" data-cimport="${esc(c.id)}">Importar agora</button><button class="small" data-cedit="${esc(c.id)}">Editar</button><span class="spacer"></span><button class="small danger" data-cdel="${esc(c.id)}">Desconectar</button></div>
      <div id="preview-${esc(c.id)}"></div></div>`).join('') || '<div class="card empty">Nenhuma conexão ainda. Escolha uma plataforma no Catálogo.</div>'}`;
}
function connectorModal(pid, c) {
  const def = INT.connectors[pid], cfg = c?.config || {};
  const val = f => cfg[f.key] !== undefined ? cfg[f.key] : (f.default !== undefined ? f.default : '');
  const field = f => {
    const hint = f.secret ? `<span class="hint">${c ? 'deixe em branco para manter' : 'guardado criptografado'}</span>` : f.hint ? `<span class="hint">${esc(f.hint)}</span>` : (f.required ? '' : '<span class="hint">opcional</span>');
    if (f.type === 'checkbox') return `<label class="check-line"><input type="checkbox" name="${f.key}" ${val(f) ? 'checked' : ''}> ${esc(f.label)}</label>`;
    if (f.type === 'textarea') return `<label class="wide">${esc(f.label)} ${hint}<textarea name="${f.key}" rows="3">${esc(val(f))}</textarea></label>`;
    if (f.options) return `<label>${esc(f.label)}<select name="${f.key}">${f.options.map(([v, n]) => `<option value="${v}" ${String(val(f)) === String(v) ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select></label>`;
    return `<label>${esc(f.label)} ${hint}<input name="${f.key}" ${f.secret ? 'type="password" autocomplete="new-password"' : ''} value="${f.secret ? '' : esc(val(f))}" ${f.required && !(f.secret && c) ? 'required' : ''}></label>`;
  };
  const p = INT.catalog.find(x => x.id === pid);
  open(`<span class="eyebrow">CONECTAR</span><div class="int-head">${brandIcon(pid, p.name)}<h1>${esc(p.name)}</h1></div>
    <p class="notice">${esc(def.help)} <a class="link" href="/docs#${pid}" target="_blank" rel="noopener">Passo a passo completo ↗</a></p>${p.status === 'beta' ? '<p class="desc">Feito conforme a documentação oficial; ainda não testado com conta real. Clique em “Salvar e testar” e confira a prévia antes de importar.</p>' : ''}
    <form class="form" id="connForm" style="max-width:none"><div class="detailgrid"><label>Nome da conexão<input name="name" maxlength="60" value="${esc(c?.name || p.name)}"></label>
      <label>Modelo de auditoria (critérios + prompt)<select name="template_id"><option value="">Padrão do canal (${def.kind === 'call' ? 'Ligações' : def.kind === 'chat' ? 'Atendimento' : 'modelo do setor do analista'})</option>${data.templates.map(t => `<option value="${t.id}" ${cfg.template_id === t.id ? 'selected' : ''}>${esc(t.name)}</option>`).join('')}</select></label></div>
      <div class="detailgrid">${def.fields.filter(f => f.type !== 'checkbox' && f.type !== 'textarea').map(field).join('')}</div>
      ${pid === 'dropbox' ? `<p class="desc" id="dbxAuth"></p>` : ''}
      ${def.fields.filter(f => f.type === 'textarea').map(field).join('')}
      <div class="checks">${def.fields.filter(f => f.type === 'checkbox').map(field).join('')}</div>
      <button class="primary">Salvar e testar</button><p class="desc" id="connMsg"></p></form>`);
  if (pid === 'dropbox') {
    const upd = () => { const k = $('#connForm [name=app_key]').value.trim(); $('#dbxAuth').innerHTML = k ? `Passo 2: <a class="link" target="_blank" rel="noopener" href="https://www.dropbox.com/oauth2/authorize?client_id=${encodeURIComponent(k)}&response_type=code&token_access_type=offline">abrir o link de autorização do Dropbox ↗</a>, permitir o acesso e colar o código no campo “Código de autorização”.` : 'Informe a App key para gerar o link de autorização.'; };
    $('#connForm [name=app_key]').oninput = upd; upd();
  }
  $('#connForm').onsubmit = async e => {
    e.preventDefault(); const f = e.target, body = {provider: pid, id: c?.id};
    def.fields.forEach(x => body[x.key] = x.type === 'checkbox' ? f[x.key].checked : f[x.key].value);
    body.name = f.name.value; body.template_id = f.template_id.value;
    try {
      const r = await api('integrations/connector/save', body); $('#connMsg').textContent = 'Salvo. Testando a conexão com a plataforma…';
      const t = await api('integrations/custom/test', {id: r.id}).catch(err => ({error: err.message}));
      closeModal(); intTab = 'custom'; await loadIntegrations();
      if (t.error) toast('Salvo, mas o teste falhou: ' + t.error); else { showPreview(r.id, t); toast('Conexão OK. Confira a prévia e clique em “Importar agora”.'); }
    } catch (err) { $('#connMsg').textContent = err.message; }
  };
}
function customModal(c) {
  const cfg = c?.config || {mapping: {}}, m = cfg.mapping || {};
  const f = (k, label, ph, req) => `<label>${label}${req ? '' : ' <span class="hint">opcional</span>'}<input name="m_${k}" value="${esc(m[k] || '')}" placeholder="${esc(ph)}" ${req ? 'required' : ''}></label>`;
  open(`<span class="eyebrow">API PERSONALIZADA</span><h1>${c ? esc(c.name) : 'Nova conexão'}</h1><p class="desc"><a class="link" href="/docs#custom-rest" target="_blank" rel="noopener">Como preencher o mapeamento ↗</a></p>
    <form class="form" id="customForm" style="max-width:none"><div class="detailgrid"><label>Nome da conexão<input name="name" required maxlength="60" value="${esc(c?.name || '')}" placeholder="Ex.: Sistema de atendimento"></label>
      <label>Tipo de conteúdo<select name="kind"><option value="chat" ${cfg.kind !== 'whatsapp' ? 'selected' : ''}>Chat</option><option value="whatsapp" ${cfg.kind === 'whatsapp' ? 'selected' : ''}>WhatsApp</option></select></label></div>
      <label>URL do endpoint que lista os atendimentos<input name="url" required value="${esc(cfg.url || '')}" placeholder="https://api.seusistema.com.br/v1/atendimentos?status=encerrado"></label>
      <div class="detailgrid"><label>Autenticação<select name="auth">${[['none', 'Nenhuma'], ['api_key', 'Chave no cabeçalho (API Key)'], ['bearer', 'Bearer Token'], ['basic', 'Basic (usuário e senha, só HTTPS)']].map(([v, n]) => `<option value="${v}" ${cfg.auth === v ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
      <label>Nome do cabeçalho <span class="hint">para API Key</span><input name="header" value="${esc(cfg.header || 'X-API-Key')}"></label></div>
      <div class="detailgrid"><label>Usuário <span class="hint">só para Basic</span><input name="user" autocomplete="off"></label><label>Token / chave / senha <span class="hint">${c ? 'deixe em branco para manter a atual' : 'guardado criptografado'}</span><input name="token" type="password" autocomplete="new-password"></label></div>
      <h3>Mapeamento de campos</h3><p class="desc">Informe o caminho de cada campo na resposta da sua API (ex.: <code>data.items</code>, <code>agent.id</code>). Apenas caminhos simples; nenhum código é executado.</p>
      <div class="detailgrid">${f('items_path', 'Lista de atendimentos', 'data.items')}${f('external_id', 'ID do atendimento', 'id', true)}</div>
      <div class="detailgrid">${f('employee_external_id', 'ID do atendente', 'agent.id')}${f('employee_name', 'Nome do atendente', 'agent.name')}</div>
      <div class="detailgrid">${f('department', 'Setor', 'department.name')}${f('started_at', 'Início (ISO 8601)', 'created_at')}</div>
      <div class="detailgrid">${f('messages_path', 'Lista de mensagens', 'messages', true)}${f('message_text', 'Texto da mensagem', 'body', true)}</div>
      <div class="detailgrid">${f('message_sender', 'Quem enviou', 'from', true)}${f('message_timestamp', 'Horário da mensagem', 'created_at')}</div>
      <div class="detailgrid">${f('customer_values', 'Valores que indicam CLIENTE', 'customer,contact')}${f('employee_values', 'Valores que indicam ATENDENTE', 'agent,user')}</div>
      <div class="detailgrid"><label>Importação automática<select name="frequency">${[[0, 'Manual'], [15, 'A cada 15 min'], [60, 'A cada hora'], [1440, 'Diária']].map(([v, n]) => `<option value="${v}" ${Number(cfg.frequency || 0) === v ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
      <label>Modelo de auditoria<select name="templateId"><option value="">Atendimento (padrão do canal)</option>${data.templates.map(t => `<option value="${t.id}" ${cfg.template_id === t.id ? 'selected' : ''}>${esc(t.name)}</option>`).join('')}</select></label></div>
      <button class="primary">Salvar e testar</button><p class="desc" id="customMsg"></p></form>`);
  $('#customForm').onsubmit = async e => {
    e.preventDefault(); const fd = Object.fromEntries(new FormData(e.target)), mapping = {};
    Object.keys(fd).filter(k => k.startsWith('m_')).forEach(k => mapping[k.slice(2)] = fd[k]);
    try {
      const r = await api('integrations/custom/save', {id: c?.id, name: fd.name, kind: fd.kind, url: fd.url, auth: fd.auth, header: fd.header, user: fd.user, token: fd.token, frequency: fd.frequency, templateId: fd.templateId, autoAudit: true, mapping});
      $('#customMsg').textContent = 'Salvo. Testando a conexão…';
      const t = await api('integrations/custom/test', {id: r.id}).catch(err => ({error: err.message}));
      closeModal(); await loadIntegrations(); if (t.error) toast('Salvo, mas o teste falhou: ' + t.error); else showPreview(r.id, t);
    } catch (err) { $('#customMsg').textContent = err.message; }
  };
}
function showPreview(id, t) {
  const box = $('#preview-' + id); if (!box) return;
  box.innerHTML = `<div class="notice ok">✓ ${t.found} registro(s) encontrados · ${t.valid} válidos${t.queued != null ? ` · ${t.queued} enviados para auditoria` : ''}</div>
    ${t.errors?.length ? `<p class="notice error">${t.errors.map(esc).join('<br>')}</p>` : ''}
    ${t.sample?.length ? `<div class="tablewrap"><table class="pro-table"><thead><tr><th>ID</th><th>ATENDENTE</th><th>PRÉVIA DA CONVERSA NORMALIZADA</th></tr></thead><tbody>${t.sample.map(s => `<tr><td><code>${esc(s.external_id)}</code></td><td>${esc(s.employee)}</td><td><pre class="mono preview-text">${esc(s.preview)}</pre></td></tr>`).join('')}</tbody></table></div>` : ''}`;
}

// ---------------------------------------------------------------- Atividade e consumo
function activityTab() {
  const u = INT.usage, n = k => u[k]?.events || 0, units = k => Math.round(u[k]?.units || 0);
  return `<div class="kpis">${[
      ['Registros recebidos', ['ingestao_chat', 'ingestao_whatsapp', 'ingestao_meeting', 'ingestao_call'].reduce((s, k) => s + n(k), 0), 'últimos 30 dias'],
      ['Auditorias por integração', ['auditoria_chat', 'auditoria_whatsapp', 'auditoria_meeting', 'auditoria_call'].reduce((s, k) => s + n(k), 0), 'últimos 30 dias'],
      ['Tokens de IA', units('tokens_ia').toLocaleString('pt-BR'), 'todas as auditorias e relatórios'],
      ['Falhas', n('falha'), 'processamentos com erro'],
    ].map(([a, b, c]) => `<div class="card kpi"><div class="top">${a}</div><strong>${b}</strong><small>${c}</small></div>`).join('')}</div>
    <div class="card tablecard"><div class="cardhead"><div><h2>Registros recebidos</h2><p class="desc">Últimos 100 envios (API QualivIA, API personalizada e arquivos), com o resultado do processamento.</p></div>
      <div class="row">${Object.entries(INT.jobCounts).map(([s, c]) => `<span class="tag gray">${esc((JOB_TXT[s] || [s])[0])}: ${c}</span>`).join('')}</div></div>
    <div class="tablewrap"><table class="pro-table"><thead><tr><th>RECEBIDO</th><th>ORIGEM</th><th>TIPO</th><th>ID EXTERNO</th><th>SITUAÇÃO</th><th></th></tr></thead><tbody>
    ${INT.jobs.map(j => `<tr><td class="nowrap">${new Date(j.updated).toLocaleString('pt-BR')}</td><td>${esc(j.source)}</td><td>${esc({chat: 'Chat', whatsapp: 'WhatsApp', meeting: 'Reunião', call: 'Ligação'}[j.kind] || j.kind)}</td><td><code>${esc(j.external_id)}</code></td>
      <td>${pill(JOB_TXT[j.status] || [j.status, 'mid'])}${j.error ? `<div class="cell-sub err">${esc(j.error)}</div>` : ''}</td><td class="r">${j.meeting_id ? `<button class="small btn-open" data-meeting="${esc(j.meeting_id)}">Abrir <span aria-hidden="true">→</span></button>` : ''}</td></tr>`).join('') || '<tr><td colspan="6" class="empty">Nenhum registro recebido ainda.</td></tr>'}
    </tbody></table></div></div>`;
}

function bindIntegrations() {
  $$('[data-cat]').forEach(b => b.onclick = () => { intCat = b.dataset.cat; renderIntegrations(); });
  $$('[data-connect]').forEach(b => b.onclick = () => {
    const id = b.dataset.connect;
    if (id === 'google-drive' || id === 'google-meet') return go('drive');
    if (id === 'upload') return $('#import').click();
    if (INT.connectors[id]) { const c = INT.connections.find(x => x.provider === id); return c ? (intTab = 'custom', renderIntegrations()) : connectorModal(id); }
    intTab = id === 'custom-rest' ? 'custom' : 'api'; renderIntegrations();
  });
  $$('[data-meeting]').forEach(b => b.onclick = () => detail(b.dataset.meeting));
  if ($('#copyBase')) $('#copyBase').onclick = () => copyText($('#apiBase').textContent, 'URL copiada.');
  $$('[data-copy]').forEach(b => b.onclick = () => copyText(b.dataset.copy, 'Identificador copiado. A chave completa só aparece na criação.'));
  if ($('#keyForm')) $('#keyForm').onsubmit = async e => {
    e.preventDefault(); const f = e.target;
    try {
      const k = await api('integrations/keys', {name: f.name.value, days: f.days.value, scopes: [...f.querySelectorAll('[name=scopes]:checked')].map(x => x.value)});
      open(`<span class="eyebrow">CHAVE CRIADA</span><h1>${esc(f.name.value)}</h1><p class="desc">Copie agora: por segurança, o segredo <b>não será mostrado de novo</b> (o QualivIA guarda só uma impressão criptográfica).</p>
        <div class="secret"><code id="secret">${esc(k.secret)}</code><button class="small primary copy-btn" id="copySecret">${COPY_ICON} Copiar chave</button></div><br><button id="testKey">Testar conexão com esta chave</button><div id="testOut"></div>`, true);
      $('#copySecret').onclick = () => copyText(k.secret, 'Chave copiada. Cole no sistema que vai enviar os dados.');
      $('#testKey').onclick = async () => {
        const r = await fetch('/api/v1/integrations/status', {headers: {Authorization: 'Bearer ' + k.secret}}); const x = await r.json().catch(() => ({}));
        $('#testOut').innerHTML = r.ok ? `<div class="notice ok">✓ Conexão OK · empresa: ${esc(x.company)} · permissões: ${x.key.scopes.map(esc).join(', ')}</div>` : `<p class="notice error">${esc(x.error?.message || 'Falhou')}</p>`;
      };
      await loadIntegrations();
    } catch (err) { toast(err.message); }
  };
  $$('[data-revoke]').forEach(b => b.onclick = async () => { if (!confirmTwice(b, 'Confirmar revogação?')) return; try { await api('integrations/keys/revoke', {id: b.dataset.revoke}); await loadIntegrations(); toast('Chave revogada: ela para de funcionar imediatamente.'); } catch (e) { toast(e.message); } });
  if ($('#newCustom')) $('#newCustom').onclick = () => customModal();
  $$('[data-cedit]').forEach(b => b.onclick = () => { const c = INT.connections.find(x => x.id === b.dataset.cedit); c.provider === 'custom-rest' ? customModal(c) : connectorModal(c.provider, c); });
  if ($('#goCatalog')) $('#goCatalog').onclick = () => { intTab = 'catalog'; renderIntegrations(); };
  $$('[data-ctest],[data-cimport]').forEach(b => b.onclick = async () => {
    const id = b.dataset.ctest || b.dataset.cimport, old = b.textContent; b.disabled = true; b.textContent = 'Consultando…';
    try { const r = await api(b.dataset.ctest ? 'integrations/custom/test' : 'integrations/custom/import', {id}); await loadIntegrations(); showPreview(id, r); if (b.dataset.cimport) toast(`${r.queued} registro(s) novos enviados para auditoria${r.errors?.length ? ` · ${r.errors.length} com erro` : ''}.`); }
    catch (e) { toast(e.message); await loadIntegrations(); } finally { b.disabled = false; b.textContent = old; }
  });
  $$('[data-cdel]').forEach(b => b.onclick = async () => { if (!confirmTwice(b, 'Confirmar?')) return; try { await api('integrations/disconnect', {id: b.dataset.cdel}); await loadIntegrations(); toast('Integração desconectada e credencial apagada.'); } catch (e) { toast(e.message); } });
}
