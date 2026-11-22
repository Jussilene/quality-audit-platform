// Painel do dono do software: clientes e planos, CRM (contrato, usuários, acessos, suporte) e histórico de acessos.
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const money = v => v == null || v === '' ? '—' : Number(v).toLocaleString('pt-BR', {style: 'currency', currency: 'BRL'});
const when = t => t ? new Date(t * 1000).toLocaleString('pt-BR', {dateStyle: 'short', timeStyle: 'short'}) : '—';
const day = d => d ? new Date(String(d).slice(0, 10) + 'T12:00').toLocaleDateString('pt-BR') : '—';
const initials = n => esc(String(n || '?').split(/[\s@.]+/).filter(Boolean).map(s => s[0]).slice(0, 2).join('').toUpperCase());
const KIND = {login: ['Login', ''], falha: ['Tentativa recusada', 'attention'], suporte: ['Acesso de suporte', 'mid'], senha: ['Senha temporária', 'mid'], acesso: ['Acesso alterado', 'mid']};
let state, tab = 'clients', selected = null;

async function api(path, body) {
  const r = await fetch('/api/' + path, body ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)} : {});
  const x = await r.json().catch(() => ({}));
  if (r.status === 401) { location.replace('/login'); throw Error('Sessão encerrada.'); }
  if (!r.ok) throw Error(x.error || 'Não foi possível concluir.');
  return x;
}
let toastTimer;
function toast(s) { const t = $('#toast'); t.textContent = s; t.style.display = 'block'; clearTimeout(toastTimer); toastTimer = setTimeout(() => t.style.display = 'none', 6000); }
function open(html) { $('#modalContent').innerHTML = html; if (!$('#modal').open) $('#modal').showModal(); }
function closeModal() { $('#modal').close(); }
const tenantName = id => id === 'owner' ? 'Painel do dono' : (state.tenants.find(t => t.id === id)?.name || id || '—');

async function load() {
  state = await api('owner/data');
  $('#ownerName').textContent = state.owner.name || state.owner.email;
  if (state.mustChange) return passwordModal(true);
  if (!selected || !state.tenants.some(t => t.id === selected)) selected = state.tenants[0]?.id;
  render();
}
function render() {
  $$('[data-tab]').forEach(b => b.classList.toggle('active', b.dataset.tab === tab));
  $('#content').innerHTML = tab === 'crm' ? crmView() : tab === 'access' ? accessView() : clientsView();
  bind();
}
function bind() {
  if ($('#newTenant')) $('#newTenant').onclick = () => tenantModal();
  $$('[data-edit]').forEach(b => b.onclick = () => tenantModal(state.tenants.find(t => t.id === b.dataset.edit)));
  $$('[data-crm]').forEach(b => b.onclick = () => { selected = b.dataset.crm; tab = 'crm'; render(); });
  $$('[data-enter]').forEach(b => b.onclick = () => enter(b.dataset.enter, b.dataset.as || ''));
  $$('[data-pass]').forEach(b => b.onclick = () => tempPassword(b.dataset.tenant, b.dataset.pass, b));
  $$('[data-active]').forEach(b => b.onclick = () => setActive(b.dataset.tenant, b.dataset.active, b.dataset.on === '1', b));
  if ($('#accTenant')) [$('#accTenant'), $('#accKind'), $('#accSearch')].forEach(el => el.oninput = () => { $('#accRows').innerHTML = accessRows(); });
}

// ---------------------------------------------------------------- Clientes e planos
function clientsView() {
  const ts = state.tenants, active = ts.filter(t => t.status === 'ativo');
  const mrr = active.reduce((s, t) => s + (Number(t.price) || 0), 0);
  const seats = active.reduce((s, t) => s + t.usage.supervisors, 0), limit = active.filter(t => t.id !== 'principal').reduce((s, t) => s + t.max_supervisors, 0);
  return `<div class="kpis">${[
      ['Clientes ativos', active.length, `${ts.length - active.length} suspenso(s)`],
      ['Mensalidades (ativos)', money(mrr), 'soma dos planos ativos'],
      ['Supervisores em uso', seats, limit ? `de ${limit} contratados` : 'nos clientes'],
      ['Reuniões auditadas', ts.reduce((s, t) => s + t.usage.meetings, 0), 'em todos os clientes'],
    ].map(([a, b, c]) => `<div class="card kpi"><div class="top">${a}</div><strong>${b}</strong><small>${c}</small></div>`).join('')}</div>
    <div class="card tablecard"><div class="cardhead"><div><h2>Clientes</h2><p class="desc">Cada cliente tem o próprio ambiente (dados, usuários, Drive e prompts separados). O limite do plano trava os acessos que o administrador do cliente consegue criar.</p></div>
      <button class="primary" id="newTenant">＋ Novo cliente</button></div>
    <div class="tablewrap"><table class="pro-table"><thead><tr><th>CLIENTE</th><th>PLANO</th><th>SUPERVISORES</th><th>ADMINISTRADORES</th><th class="c">ANALISTAS</th><th class="c">REUNIÕES</th><th>MENSALIDADE</th><th>SITUAÇÃO</th><th class="r"></th></tr></thead><tbody>
    ${ts.map(t => { const pct = t.max_supervisors ? Math.min(100, t.usage.supervisors / t.max_supervisors * 100) : 0, full = t.usage.supervisors >= t.max_supervisors;
      return `<tr><td><div class="cell-title">${esc(t.name)}</div><div class="cell-sub">${esc(t.usage.users.filter(u => u.role === 'admin').map(u => u.email).join(', ') || 'sem administrador')}</div></td>
      <td>${esc(t.plan || '—')}</td>
      <td><div class="seat"><b>${t.usage.supervisors} / ${t.max_supervisors}</b><div class="track"><i style="width:${pct}%;${full ? 'background:var(--warn)' : ''}"></i></div></div></td>
      <td>${t.usage.admins} / ${t.max_admins}</td><td class="c">${t.usage.analysts}</td><td class="c">${t.usage.meetings}</td><td class="nowrap">${money(t.price)}</td>
      <td><span class="status ${t.status === 'ativo' ? '' : 'attention'}">${t.status === 'ativo' ? 'Ativo' : 'Suspenso'}</span></td>
      <td class="r"><div class="btn-group"><button class="small" data-crm="${esc(t.id)}">CRM</button><button class="small btn-open" data-edit="${esc(t.id)}">Plano e contrato <span aria-hidden="true">→</span></button></div></td></tr>`; }).join('')}
    </tbody></table></div></div>`;
}

// ---------------------------------------------------------------- CRM
function crmView() {
  const t = state.tenants.find(x => x.id === selected);
  if (!t) return '<div class="card empty">Cadastre o primeiro cliente em “Clientes e planos”.</div>';
  const last = state.access.filter(a => a.tenant_id === t.id && a.kind === 'login')[0];
  const events = state.access.filter(a => a.tenant_id === t.id).slice(0, 40);
  return `<div class="crm">
    <aside class="crm-list">${state.tenants.map(x => `<button class="crm-item ${x.id === t.id ? 'active' : ''}" data-crm="${esc(x.id)}"><span class="avatar sm">${initials(x.name)}</span><span class="grow"><b>${esc(x.name)}</b><small>${esc(x.plan || 'sem plano')} · ${x.usage.supervisors}/${x.max_supervisors} sup.</small></span><span class="dot-status ${x.status === 'ativo' ? 'on' : 'off'}" title="${x.status}"></span></button>`).join('')}</aside>
    <section class="crm-main">
      <div class="crm-head card"><div class="grow"><span class="eyebrow">CLIENTE</span><h2>${esc(t.name)}</h2>
        <p class="desc">${t.status === 'ativo' ? '<span class="status">Ativo</span>' : '<span class="status attention">Suspenso</span>'} · cliente desde ${day(t.contract_start || t.created)} · último login ${last ? when(last.at) + ' (' + esc(last.email) + ')' : 'nenhum ainda'}</p></div>
        <div class="btn-group"><button class="small" data-edit="${esc(t.id)}">Editar plano e contrato</button><button class="primary" data-enter="${esc(t.id)}" ${t.status === 'ativo' ? '' : 'disabled'}>Acessar ambiente do cliente →</button></div></div>
      <div class="crm-grid">
        <div class="card"><h2>Contrato</h2>
          ${[['Plano', esc(t.plan || '—')], ['Mensalidade', money(t.price)], ['Vencimento', t.billing_day ? 'todo dia ' + t.billing_day : '—'], ['Início do contrato', day(t.contract_start || t.created)],
             ['CNPJ / CPF', esc(t.doc || '—')], ['Contato', esc(t.contact || '—')], ['Supervisores', `${t.usage.supervisors} de ${t.max_supervisors}`], ['Administradores', `${t.usage.admins} de ${t.max_admins}`],
             ['Analistas', t.usage.analysts], ['Reuniões', t.usage.meetings]].map(([a, b]) => `<div class="configline"><span>${a}</span><b>${b}</b></div>`).join('')}
          ${t.notes ? `<div class="insight">${esc(t.notes)}</div>` : ''}</div>
        <div class="card"><h2>Acessos recentes deste cliente</h2>${events.length ? `<div class="timeline">${events.map(a => `<div class="tl-item"><span class="status ${KIND[a.kind]?.[1] || ''}">${KIND[a.kind]?.[0] || esc(a.kind)}</span><div><b>${esc(a.email || '—')}</b><small>${when(a.at)}${a.ip ? ' · IP ' + esc(a.ip) : ''}${a.detail ? ' · ' + esc(a.detail) : ''}</small></div></div>`).join('')}</div>` : '<p class="desc">Nenhum acesso registrado ainda.</p>'}</div>
      </div>
      <div class="card tablecard"><div class="cardhead"><div><h2>Usuários criados pelo cliente</h2><p class="desc">Senhas não ficam guardadas no sistema (só uma versão criptografada), por isso não dá para vê-las. Use “Gerar senha temporária”: a senha aparece só para você e a pessoa troca no próximo acesso.</p></div></div>
        <div class="tablewrap"><table class="pro-table"><thead><tr><th>USUÁRIO</th><th>PERFIL</th><th>SITUAÇÃO</th><th>ÚLTIMO ACESSO</th><th class="r">AÇÕES</th></tr></thead><tbody>
        ${t.usage.users.map(u => `<tr><td><div class="person"><span class="avatar sm">${initials(u.name || u.email)}</span><div><div class="cell-title">${esc(u.name || '—')}</div><div class="cell-sub">${esc(u.email)}</div></div></div></td>
          <td>${u.role === 'admin' ? 'Administrador' : 'Supervisor'}</td><td><span class="status ${u.active ? '' : 'attention'}">${u.active ? (u.pending ? 'Aguardando 1º acesso' : 'Ativo') : 'Desativado'}</span></td><td class="nowrap">${when(u.lastLogin)}</td>
          <td class="r"><div class="btn-group">${u.active && t.status === 'ativo' ? `<button class="small" data-enter="${esc(t.id)}" data-as="${esc(u.email)}">Entrar como</button>` : ''}<button class="small" data-pass="${esc(u.email)}" data-tenant="${esc(t.id)}">Gerar senha temporária</button>
          <button class="small ${u.active ? 'danger' : ''}" data-active="${esc(u.email)}" data-tenant="${esc(t.id)}" data-on="${u.active ? '0' : '1'}">${u.active ? 'Desativar' : 'Ativar'}</button></div></td></tr>`).join('') || '<tr><td colspan="5" class="empty">Nenhum usuário.</td></tr>'}
        </tbody></table></div></div>
    </section></div>`;
}
async function enter(id, email) {
  try { await api('owner/impersonate', {id, email}); location.href = '/'; } catch (e) { toast(e.message); }
}
async function tempPassword(id, email, btn) {
  if (!btn.dataset.armed) { btn.dataset.armed = '1'; const old = btn.textContent; btn.textContent = 'Confirmar: gerar?'; setTimeout(() => { delete btn.dataset.armed; btn.textContent = old; }, 4000); return; }
  try {
    const r = await api('owner/users/password', {id, email});
    open(`<span class="eyebrow">SENHA TEMPORÁRIA</span><h1>${esc(email)}</h1><p class="desc">Copie e envie à pessoa por um canal seguro. Ela aparece <b>só agora</b>; no próximo acesso, o sistema obriga a criar uma senha pessoal.</p>
      <div class="secret"><code id="secret">${esc(r.password)}</code><button class="small primary" id="copySecret">Copiar</button></div>`);
    $('#copySecret').onclick = () => navigator.clipboard.writeText(r.password).then(() => toast('Senha copiada.'));
    await load();
  } catch (e) { toast(e.message); }
}
async function setActive(id, email, active, btn) {
  if (!active && !btn.dataset.armed) { btn.dataset.armed = '1'; btn.textContent = 'Confirmar?'; setTimeout(() => { delete btn.dataset.armed; btn.textContent = 'Desativar'; }, 4000); return; }
  try { await api('owner/users/active', {id, email, active}); await load(); toast(active ? 'Acesso ativado.' : 'Acesso desativado.'); } catch (e) { toast(e.message); }
}

// ---------------------------------------------------------------- Últimos acessos (todos os clientes)
function accessView() {
  return `<div class="card tablecard"><div class="cardhead"><div><h2>Últimos acessos</h2><p class="desc">Logins, tentativas recusadas, acessos de suporte e senhas temporárias, de todos os clientes.</p></div>
    <div class="row"><input id="accSearch" placeholder="Buscar e-mail ou IP…"><select id="accTenant"><option value="">Todos os clientes</option>${state.tenants.map(t => `<option value="${esc(t.id)}">${esc(t.name)}</option>`).join('')}<option value="owner">Painel do dono</option></select>
    <select id="accKind"><option value="">Todos os tipos</option>${Object.entries(KIND).map(([k, [n]]) => `<option value="${k}">${n}</option>`).join('')}</select></div></div>
    <div class="tablewrap"><table class="pro-table"><thead><tr><th>DATA E HORA</th><th>CLIENTE</th><th>USUÁRIO</th><th>TIPO</th><th>DETALHE</th><th>IP</th></tr></thead><tbody id="accRows">${accessRows()}</tbody></table></div></div>`;
}
function accessRows() {
  const t = $('#accTenant')?.value || '', k = $('#accKind')?.value || '', q = ($('#accSearch')?.value || '').toLowerCase();
  const rows = state.access.filter(a => (!t || a.tenant_id === t) && (!k || a.kind === k) && (!q || `${a.email} ${a.ip}`.toLowerCase().includes(q)));
  return rows.map(a => `<tr><td class="nowrap">${when(a.at)}</td><td>${esc(tenantName(a.tenant_id))}</td><td>${esc(a.email || '—')}</td><td><span class="status ${KIND[a.kind]?.[1] || ''}">${KIND[a.kind]?.[0] || esc(a.kind)}</span></td><td class="muted">${esc(a.detail || '')}</td><td class="nowrap muted">${esc(a.ip || '')}</td></tr>`).join('')
    || '<tr><td colspan="6" class="empty">Nenhum acesso registrado.</td></tr>';
}

// ---------------------------------------------------------------- Cadastro e edição de cliente
function planFields(t) {
  return `<div class="detailgrid"><label>Nome do plano<input name="plan" maxlength="60" value="${esc(t?.plan || '')}" placeholder="Ex.: Essencial, Profissional"></label>
    <label>Mensalidade (R$)<input name="price" inputmode="decimal" value="${t?.price ?? ''}" placeholder="Ex.: 490,00"></label></div>
    <div class="detailgrid"><label>Supervisores permitidos <span class="hint">trava do plano</span><input name="maxSupervisors" type="number" min="0" max="999" required value="${t?.max_supervisors ?? 3}"></label>
    <label>Administradores permitidos<input name="maxAdmins" type="number" min="1" max="99" required value="${t?.max_admins ?? 1}"></label></div>
    <div class="detailgrid"><label>CNPJ / CPF<input name="doc" maxlength="20" value="${esc(t?.doc || '')}"></label><label>Início do contrato<input name="contractStart" type="date" value="${esc((t?.contract_start || '').slice(0, 10))}"></label></div>
    <div class="detailgrid"><label>Dia de vencimento<input name="billingDay" type="number" min="1" max="31" value="${t?.billing_day ?? ''}" placeholder="Ex.: 10"></label><label>Contato do cliente<input name="contact" maxlength="200" value="${esc(t?.contact || '')}" placeholder="Nome, telefone ou e-mail financeiro"></label></div>
    <label>Observações<input name="notes" maxlength="1000" value="${esc(t?.notes || '')}"></label>`;
}
function tenantModal(t) {
  if (!t) {
    open(`<span class="eyebrow">NOVO CLIENTE</span><h1>Cadastrar cliente</h1><p class="desc">Cria um ambiente separado para a empresa e o primeiro administrador dela. No primeiro acesso, ele troca a senha e cria os setores e supervisores, até o limite do plano.</p>
    <form class="form" id="tenantForm" style="max-width:none"><label>Empresa<input name="name" required maxlength="80" placeholder="Nome do cliente"></label>
      ${planFields()}
      <h3>Administrador do cliente</h3>
      <div class="detailgrid"><label>Nome<input name="adminName" required maxlength="120"></label><label>E-mail<input name="adminEmail" type="email" required maxlength="254"></label></div>
      <div class="detailgrid"><label>Senha inicial<input name="password" type="password" required minlength="12" maxlength="256" autocomplete="new-password"></label><label>Confirme a senha<input name="confirm" type="password" required minlength="12" maxlength="256" autocomplete="new-password"></label></div>
      <button class="primary">Criar cliente</button><p class="desc" id="tenantMsg"></p></form>`);
    $('#tenantForm').onsubmit = async e => { e.preventDefault(); try { const r = await api('owner/tenants', Object.fromEntries(new FormData(e.target))); closeModal(); selected = r.id; await load(); toast('Cliente criado. Envie ao administrador o link do sistema, o e-mail e a senha inicial.'); } catch (err) { $('#tenantMsg').textContent = err.message; } };
    return;
  }
  open(`<span class="eyebrow">PLANO E CONTRATO</span><h1>${esc(t.name)}</h1><p class="desc">${t.usage.supervisors} de ${t.max_supervisors} supervisores · ${t.usage.admins} de ${t.max_admins} administradores em uso</p>
    <form class="form" id="tenantForm" style="max-width:none"><input type="hidden" name="id" value="${esc(t.id)}"><label>Empresa<input name="name" required maxlength="80" value="${esc(t.name)}"></label>
      ${planFields(t)}
      <label>Situação<select name="status" ${t.id === 'principal' ? 'disabled' : ''}><option value="ativo" ${t.status === 'ativo' ? 'selected' : ''}>Ativo · acesso liberado</option><option value="suspenso" ${t.status !== 'ativo' ? 'selected' : ''}>Suspenso · ninguém da empresa consegue entrar (os dados ficam guardados)</option></select></label>
      <button class="primary">Salvar</button><p class="desc" id="tenantMsg"></p></form>`);
  $('#tenantForm').onsubmit = async e => { e.preventDefault(); const body = Object.fromEntries(new FormData(e.target)); if (t.id === 'principal') body.status = 'ativo';
    try { await api('owner/tenants/update', body); closeModal(); await load(); toast('Cliente atualizado.'); } catch (err) { $('#tenantMsg').textContent = err.message; } };
}
function passwordModal(first) {
  open(`<span class="eyebrow">${first ? 'PRIMEIRO ACESSO' : 'MINHA SENHA'}</span><h1>${first ? 'Crie a sua senha' : 'Alterar senha'}</h1><p class="desc">Mínimo de 12 caracteres. Depois, entre novamente.</p>
    <form class="form" id="pwForm"><label>Senha atual<input name="current" type="password" required autocomplete="current-password"></label><label>Nova senha<input name="new" type="password" required minlength="12" maxlength="256" autocomplete="new-password"></label><label>Confirme a nova senha<input name="confirm" type="password" required minlength="12" maxlength="256" autocomplete="new-password"></label><button class="primary">Salvar nova senha</button><p class="desc" id="pwMsg"></p></form>`);
  if (first) { $('#close').hidden = true; $('#modal').oncancel = e => e.preventDefault(); }
  $('#pwForm').onsubmit = async e => { e.preventDefault(); try { const r = await api('password', Object.fromEntries(new FormData(e.target))); $('#pwMsg').textContent = r.message; setTimeout(() => location.replace('/login'), 1500); } catch (err) { $('#pwMsg').textContent = err.message; } };
}
$$('[data-tab]').forEach(b => b.onclick = () => { tab = b.dataset.tab; render(); });
$('#close').onclick = closeModal;
$('#themeToggle').onclick = () => window.toggleTheme();
$('#myPassword').onclick = () => passwordModal(false);
$('#logout').onclick = async () => { try { await api('logout', {}); } finally { location.replace('/login'); } };
load().catch(e => { $('#content').innerHTML = `<p class="notice error">${esc(e.message)}</p>`; });
