// Painel da Auditoria IA. Administrador vê tudo; supervisor vê apenas os setores aos quais tem acesso.
let data, view = 'overview';
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const fmt = n => n == null ? '—' : Number(n).toLocaleString('pt-BR', {maximumFractionDigits: 1});
const mean = a => a.length ? a.reduce((s, n) => s + n, 0) / a.length : null;
const band = n => n == null ? 'Não avaliável' : n >= 8 ? 'Alta performance' : n >= 6 ? 'No caminho' : 'Atenção';
const scoreClass = n => n == null ? 'none' : n >= 8 ? '' : n >= 6 ? 'mid' : 'low';
const initials = name => esc(String(name).split(' ').filter(Boolean).map(s => s[0]).slice(0, 2).join('').toUpperCase());
const when = iso => iso ? new Date(iso).toLocaleTimeString('pt-BR', {hour: '2-digit', minute: '2-digit'}) : '—';
const size = n => !n ? '0 MB' : n < 1e9 ? (n / 1e6).toLocaleString('pt-BR', {maximumFractionDigits: 1}) + ' MB' : (n / 1e9).toLocaleString('pt-BR', {maximumFractionDigits: 2}) + ' GB';
const isAdmin = () => data?.me?.role === 'admin';

const NAV = [
  ['WORKSPACE', [
    ['overview', '◫', 'Visão geral'],
    ['leitura', '◎', 'Leitura do gestor'],
    ['board', '▦', 'Quadro de auditorias'],
    ['team', '♙', 'Equipe e setores'],
    ['analysts', '☆', 'Analistas'],
    ['meetings', '▤', 'Reuniões e auditorias'],
    ['library', '▶', 'Vídeos e transcrições'],
    ['plans', '✧', 'Planos de desenvolvimento'],
  ]],
  ['CONFIGURAÇÕES', [
    ['templates', '☷', 'Modelos e critérios'],
    ['ai', '✦', 'Inteligência artificial', true],
    ['integrations', '⇄', 'Integrações e conexões', true],
    ['drive', '△', 'Google Drive', true],
    ['users', '⚿', 'Gestores e acessos', true],
    ['account', '⚙', 'Minha conta'],
  ]],
];
const TITLES = {
  overview: ['Cada reunião, uma oportunidade.', 'A qualidade das reuniões do time em um só lugar.'],
  leitura: ['Leitura do gestor', 'Ranking, evolução, pontos de melhoria e treinos da equipe, no formato do relatório do squad.'],
  board: ['Quadro de auditorias', 'Arraste os cartões entre as etapas para acompanhar a revisão e o feedback.'],
  team: ['Equipe e setores', 'Crie setores e arraste as pessoas entre eles. As reuniões acompanham a pessoa.'],
  analysts: ['Analistas', 'Nota, cobertura e evolução de cada analista. Abra o espelho para ver o relatório individual completo.'],
  meetings: ['Reuniões e auditorias', 'Abra uma auditoria para ver o parecer, as evidências e o vídeo.'],
  library: ['Vídeos e transcrições', 'Arquivos guardados no servidor, prontos para assistir e baixar.'],
  plans: ['Planos de desenvolvimento', 'Ações de treino sugeridas pela IA, para validar com a supervisão.'],
  templates: ['Modelos e critérios de avaliação', 'Cada modelo é uma aba de auditoria com o prompt da IA, as métricas e os pesos da sua empresa.'],
  ai: ['Inteligência artificial', 'Modelo, nível de análise e contexto da empresa usados pela IA.'],
  integrations: ['Integrações e conexões', 'Conecte sistemas de atendimento, reuniões e ligações, ou envie dados pela API QualivIA para auditoria automática.'],
  drive: ['Google Drive', 'De onde vêm as gravações e transcrições das reuniões do Meet.'],
  users: ['Gestores e acessos', 'Crie administradores e supervisores (gestores) e defina os setores de cada um.'],
  account: ['Minha conta', ''],
};
const FILTER_VIEWS = ['overview', 'leitura', 'board', 'analysts', 'meetings', 'library', 'plans'];

async function api(path, body) {
  const r = await fetch('/api/' + path, body ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)} : {});
  const x = await r.json().catch(() => ({}));
  if (r.status === 404 && x.error === 'Não encontrado') throw Error('Esta função ainda não está ativa no servidor. Reinicie o sistema (reiniciar-sistema.bat) e tente de novo.');
  if (!r.ok) throw Error(x.error || 'Não foi possível concluir.');
  return x;
}
let toastTimer;
function toast(s) { $('#toast').textContent = s; $('#toast').style.display = 'block'; clearTimeout(toastTimer); toastTimer = setTimeout(() => $('#toast').style.display = 'none', 6000); }
function open(html, small) { $('#modal').classList.toggle('small', !!small); $('#modalContent').innerHTML = html; if (!$('#modal').open) $('#modal').showModal(); }
function closeModal() { $('#modal').close(); }

// ---------- Organização: setores, pessoas, supervisores
const sectorById = id => data.sectors.find(s => s.id === id);
const memberOf = name => data.members.find(m => m.name === name);
const sectorOf = name => sectorById(memberOf(name)?.sector_id);
const templateById = id => data.templates.find(t => t.id === id);
const userName = email => (data.users.find(u => u.email === email)?.name) || email;
const sectorColor = name => sectorOf(name)?.color || 'var(--faint)';

function filtered() {
  const q = $('#search').value.toLowerCase(), sector = $('#fSector').value, sup = $('#fSupervisor').value, a = $('#analyst').value,
    t = $('#fTemplate').value, ty = $('#type').value, rv = $('#review').value, from = $('#from').value, to = $('#to').value;
  return data.meetings.filter(m => {
    const s = sectorOf(m.analyst);
    if (sector && (sector === '_none' ? s : s?.id !== sector)) return false;
    if (sup && !s?.supervisors.includes(sup)) return false;
    if (a && m.analyst !== a) return false;
    if (t && m.templateId !== t) return false;
    if (ty && (m.type || '') !== ty) return false;
    const fs = $('#fScore').value;
    if (fs === 'below' && !(m.status === 'Auditada' && m.score < data.attention)) return false;
    if (fs === 'above' && !(m.status === 'Auditada' && m.score >= data.attention)) return false;
    if (fs === 'disregarded' && m.status !== 'Desconsiderada') return false;
    if (rv && (rv === 'done' ? m.review !== 'Revisada' : !(m.status === 'Auditada' && m.review !== 'Revisada'))) return false;
    if (from && m.date < from) return false;
    if (to && m.date > to) return false;
    if (q && ![m.title, m.client, m.analyst].join(' ').toLowerCase().includes(q)) return false;
    return true;
  });
}
function groups(ms) {
  return [...new Set(ms.map(m => m.analyst))].map(name => {
    const all = ms.filter(m => m.analyst === name), audited = all.filter(m => m.status === 'Auditada' && m.score != null);
    return {name, all, n: all.length, score: mean(audited.map(m => m.score)), coverage: mean(audited.map(m => m.coverage))};
  }).sort((a, b) => (b.score ?? -1) - (a.score ?? -1));
}

// ---------- Componentes
function badge(n) { return `<span class="status ${n == null ? 'mid' : n < 6 ? 'attention' : n < 8 ? 'mid' : ''}">${band(n)}</span>`; }
function kpis(ms) {
  const done = ms.filter(m => m.status === 'Auditada'), scored = done.filter(m => m.score != null);
  const cards = [
    ['Nota de qualidade', fmt(mean(scored.map(m => m.score))), 'Escala de 0 a 10 · média por reunião', '✧'],
    ['Reuniões auditadas', done.length, ms.length + ' reuniões na seleção', '▤'],
    ['Analistas acompanhados', groups(ms).length, 'Visão individual e consolidada', '♙'],
    ['Risco e atenção', ms.filter(m => m.stage === 'risco').length, 'Nota abaixo de ' + fmt(data.attention) + ', aguardando a gestão', '⚠'],
    ['Precisam de atenção', scored.filter(m => m.score < 6).length, 'Reuniões com nota inferior a 6', '⚑'],
  ];
  return `<div class="kpis">${cards.map(([a, b, c, d]) => `<div class="card kpi"><div class="top">${a}<span class="icon">${d}</span></div><strong>${b}</strong><small>${c}</small></div>`).join('')}</div>`;
}
function chart(ms) {
  if (typeof weeklySeries === 'function') { const ws = weeklySeries(ms); return bandChart(ws.labels, ws.series, 'Meta de qualidade: 8,0'); }
  const days = [...new Set(ms.filter(m => m.score != null).map(m => m.date))].sort();
  if (!days.length) return '<div class="empty">A evolução aparecerá após as primeiras auditorias.</div>';
  const values = days.map(d => mean(ms.filter(m => m.date === d && m.score != null).map(m => m.score)));
  const x = i => 40 + i * 540 / Math.max(days.length - 1, 1), y = v => 160 - v * 13;
  const points = values.map((v, i) => `${x(i)},${y(v)}`).join(' ');
  return `<svg class="chart" viewBox="0 0 620 195" role="img" aria-label="Evolução da nota média por data">
    ${[0, 2, 4, 6, 8, 10].map(v => `<line class="grid-line" x1="40" x2="590" y1="${y(v)}" y2="${y(v)}"/><text x="14" y="${y(v) + 3}">${v}</text>`).join('')}
    <polygon class="area" points="40,160 ${points} ${x(days.length - 1)},160"/><polyline class="line" points="${points}"/>
    ${values.map((v, i) => `<circle class="pt" cx="${x(i)}" cy="${y(v)}" r="3"><title>${days[i]}: ${fmt(v)}</title></circle>${days.length < 12 || i % Math.ceil(days.length / 8) === 0 ? `<text x="${x(i) - 12}" y="185">${days[i].slice(8)}/${days[i].slice(5, 7)}</text>` : ''}`).join('')}
  </svg><div class="legend"><span>━ Nota média por dia</span><span>Meta de qualidade: 8,0</span></div>`;
}
// Grupos de critérios (ex.: Resultado, Qualidade) com a nota ponderada de cada um, seja qual for o modelo.
function pillars(ms) {
  const acc = {};
  for (const m of ms) for (const c of m.criteria || []) {
    const g = (acc[c.group || 'Geral'] ??= {num: 0, den: 0, weight: 0});
    g.weight += c.weight || 0;
    if (c.score != null) { g.num += c.score / 2 * (c.weight || 1); g.den += (c.weight || 1); }
  }
  const entries = Object.entries(acc);
  if (!entries.length) return '<div class="empty">Os grupos de critérios aparecerão após as primeiras auditorias.</div>';
  const colors = ['var(--c1)', 'var(--c2)', 'var(--c3)', 'var(--c4)', 'var(--c5)'], totalW = entries.reduce((s, [, g]) => s + g.weight, 0) || 1;
  return entries.map(([name, g], i) => {
    const n = g.den ? g.num / g.den * 10 : null;
    return `<div class="barrow"><div><span>${esc(name)} <small style="display:inline">· ${Math.round(g.weight / totalW * 100)}%</small></span><b>${fmt(n)}</b></div><div class="track"><i style="width:${(n || 0) * 10}%;background:${colors[i % colors.length]}"></i></div></div>`;
  }).join('');
}
function ranking(ms) {
  const gs = groups(ms);
  return `<div class="card tablecard"><div class="cardhead"><div><h2>Desenvolvimento dos analistas</h2><p class="desc">Qualidade, cobertura e oportunidades individuais</p></div><span class="tag">${gs.length} analistas</span></div>
  <div class="tablewrap"><table><thead><tr><th>#</th><th>ANALISTA</th><th>SETOR</th><th>NOTA MÉDIA</th><th>REUNIÕES</th><th>COBERTURA</th><th>FAIXA</th><th></th></tr></thead><tbody>
  ${gs.map((g, i) => `<tr><td>${String(i + 1).padStart(2, '0')}</td><td><div class="person">${avatar(g.name)}<div>${esc(g.name)}<small>${esc(memberOf(g.name)?.title || '')}</small></div></div></td>
    <td><span class="dot" style="background:${sectorColor(g.name)}"></span>${esc(sectorOf(g.name)?.name || 'Sem setor')}</td><td><b>${fmt(g.score)}</b> <small style="display:inline">/ 10</small></td><td>${g.n}</td><td>${fmt(g.coverage)}%</td><td>${badge(g.score)}</td>
    <td class="actions"><button class="small primary" data-person="${esc(g.name)}">Ver espelho ↗</button></td></tr>`).join('') || '<tr><td colspan="8" class="empty">Nenhuma reunião encontrada. Inclua uma auditoria ou configure o Google Drive.</td></tr>'}
  </tbody></table></div></div>`;
}
function opportunities(ms) {
  const acc = {};
  for (const m of ms) for (const c of m.criteria || []) if (c.score != null) (acc[c.name || c.id] ??= []).push(c.score);
  const list = Object.entries(acc).sort((a, b) => mean(a[1]) - mean(b[1])).slice(0, 3);
  return list.map(([label, values], i) => `<div class="action"><span class="tag">PRIORIDADE ${i + 1}</span><h3>${esc(label)}</h3><p>${fmt(mean(values))} / 2 · ${values.length} avaliações com evidência</p><small>Treinar com exemplos reais e validar na próxima reunião.</small></div>`).join('')
    || '<div class="empty">As oportunidades serão identificadas nas evidências das auditorias.</div>';
}
function sectorCards(ms) {
  const list = [...data.sectors, {id: '_none', name: 'Sem setor', color: 'var(--faint)', supervisors: []}];
  return `<div class="grid3">${list.map(s => {
    const people = data.members.filter(m => (m.sector_id || '_none') === s.id), mine = ms.filter(m => (sectorOf(m.analyst)?.id || '_none') === s.id);
    if (s.id === '_none' && !people.length) return '';
    const scored = mine.filter(m => m.score != null && m.status === 'Auditada');
    return `<div class="card clickable" data-focus-sector="${esc(s.id)}" title="Ver só este setor"><div class="cardhead"><div><h2><span class="dot" style="background:${s.color}"></span>${esc(s.name)}</h2><p class="desc">${s.supervisors.length ? 'Supervisão: ' + s.supervisors.map(e => esc(userName(e))).join(', ') : 'Sem supervisor definido'}</p></div><span class="score ${scoreClass(mean(scored.map(m => m.score)))}">${fmt(mean(scored.map(m => m.score)))}</span></div>
      <div class="configline"><span>Pessoas</span><b>${people.length}</b></div><div class="configline"><span>Reuniões auditadas</span><b>${scored.length}</b></div><div class="configline"><span>Risco e atenção</span><b>${mine.filter(m => m.stage === 'risco').length}</b></div>
      ${s.template_id ? `<p class="desc" style="margin-top:8px">Modelo: ${esc(templateById(s.template_id)?.name || '—')}</p>` : ''}</div>`;
  }).join('')}</div>`;
}
// Tipos de reunião com quantidade e nota (a "jornada" de cada modelo).
function journey(ms) {
  const types = [...new Set([...ms.map(m => m.type).filter(Boolean), ...data.templates.flatMap(t => t.types || [])])].filter(t => ms.some(m => m.type === t)).slice(0, 6);
  return `<div class="card"><h2>Tipos de reunião</h2><p class="desc">Qualidade por momento da jornada do cliente</p>${types.map((t, i) => { const mm = ms.filter(m => m.type === t), sc = mean(mm.filter(m => m.score != null && m.status === 'Auditada').map(m => m.score));
    return `<div class="action"><div class="cardhead"><div><span class="tag">0${i + 1}</span><h3>${esc(t)}</h3></div><span class="score ${scoreClass(sc)}">${fmt(sc)}</span></div><small>${mm.length} reuniões na seleção</small></div>`; }).join('') || '<div class="empty">Os tipos aparecem depois das primeiras auditorias.</div>'}</div>`;
}
const stageName = id => (data.stages.find(s => s[0] === id) || [, id])[1];

// Ícones de linha do menu (usam a cor do texto do item).
const NAV_ICONS = {
  overview: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5.5 9v11a1 1 0 0 0 1 1H10v-6h4v6h3.5a1 1 0 0 0 1-1V9"/>',
  leitura: '<path d="M5 20v-3"/><path d="M10 20v-7"/><path d="M15 20V9"/><path d="M20 20V5"/>',
  board: '<path d="m12 3 9 4.8-9 4.8-9-4.8z"/><path d="m3 12.2 9 4.8 9-4.8"/><path d="m3 16.4 9 4.8 9-4.8"/>',
  team: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20.5a6.5 6.5 0 0 1 13 0"/><path d="M16 4.7a3.5 3.5 0 0 1 0 6.6"/><path d="M18.2 14.4a6.5 6.5 0 0 1 3.3 6.1"/>',
  analysts: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  meetings: '<rect x="3" y="5" width="18" height="16" rx="2.5"/><path d="M3 10h18"/><path d="M8 3v4"/><path d="M16 3v4"/>',
  library: '<path d="M7 4.6v14.8a.8.8 0 0 0 1.2.7l11.8-7.4a.8.8 0 0 0 0-1.4L8.2 3.9A.8.8 0 0 0 7 4.6z"/>',
  plans: '<path d="M5 20c0-8.5 5.5-14.5 15-16-1 10-6.5 16-15 16z"/><path d="M5 20 13.5 11.5"/>',
  templates: '<path d="M4 6h9"/><path d="M17 6h3"/><path d="M4 12h3"/><path d="M11 12h9"/><path d="M4 18h11"/><path d="M19 18h1"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>',
  ai: '<path d="M11 3.5 12.9 8.6 18 10.5l-5.1 1.9L11 17.5l-1.9-5.1L4 10.5l5.1-1.9z"/><path d="M18.5 15.5l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8z"/>',
  integrations: '<path d="M8 7h11"/><path d="m16 4 3 3-3 3"/><path d="M16 17H5"/><path d="m8 14-3 3 3 3"/>',
  drive: '<path d="M8.8 3.5h6.4l6.3 11-3.2 5.5H5.7L2.5 14.5z"/><path d="M8.8 3.5 15 14.5h6.5"/><path d="M15.2 3.5 8.6 14.5"/><path d="M2.5 14.5h6.1L5.7 20"/>',
  users: '<path d="M12 3 4.5 6v5.6c0 4.6 3.2 8.4 7.5 9.4 4.3-1 7.5-4.8 7.5-9.4V6z"/><path d="m8.8 12 2.2 2.2 4.4-4.4"/>',
  account: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
};
const navIcon = (id, fallback) => NAV_ICONS[id] ? `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${NAV_ICONS[id]}</svg>` : fallback;
// ---------- Navegação e filtros
function renderNav() {
  $('#nav').innerHTML = NAV.map(([label, items]) => {
    const visible = items.filter(i => !i[3] || isAdmin());
    return `<label class="navlabel">${label}</label><nav>${visible.map(([id, icon, name]) => `<button data-view="${id}" class="${id === view ? 'active' : ''}"><i>${navIcon(id, icon)}</i><span>${name}</span></button>`).join('')}</nav>`;
  }).join('');
  $$('#nav [data-view]').forEach(b => b.onclick = () => go(b.dataset.view));
}
function go(v) {
  view = v; history.replaceState(null, '', '#' + v); document.body.classList.remove('menu-open');
  const c = $('#content'); c.classList.add('enter'); render(); setTimeout(() => c.classList.remove('enter'), 700);
}
function updateFooter() {
  const st = data.state;
  $('#syncTime').textContent = st.running ? 'Sincronização em andamento… ' + (st.step || '') : st.lastSync ? 'Última verificação do Drive: ' + when(st.lastSync) + (st.nextCheck ? ' · próxima: ' + when(st.nextCheck) : '') : '';
}
// Quadros largos: barra de rolagem discreta no topo (sincronizada) e rolagem automática ao arrastar perto das bordas.
function boardScrollbars(saved) {
  $$('#content .board').forEach((board, i) => {
    if (saved && saved[i] != null) board.scrollLeft = saved[i];
    const bar = document.createElement('div'); bar.className = 'hscroll'; bar.innerHTML = '<div></div>';
    board.before(bar);
    const size = () => { bar.firstChild.style.width = board.scrollWidth + 'px'; bar.hidden = board.scrollWidth <= board.clientWidth + 2; bar.scrollLeft = board.scrollLeft; };
    size(); setTimeout(size, 50);
    let lock = false;
    bar.onscroll = () => { if (lock) return; lock = true; board.scrollLeft = bar.scrollLeft; lock = false; };
    board.onscroll = () => { if (lock) return; lock = true; bar.scrollLeft = board.scrollLeft; lock = false; };
    board.addEventListener('dragover', e => { const r = board.getBoundingClientRect(); if (e.clientX < r.left + 70) board.scrollLeft -= 18; else if (e.clientX > r.right - 70) board.scrollLeft += 18; });
  });
}
window.addEventListener('resize', () => $$('#content .hscroll').forEach(bar => { const b = bar.nextElementSibling; if (b) { bar.firstChild.style.width = b.scrollWidth + 'px'; bar.hidden = b.scrollWidth <= b.clientWidth + 2; } }));
function fillSelect(sel, first, options) {
  const el = $(sel), current = el.value;
  el.innerHTML = `<option value="">${first}</option>` + options.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join('');
  el.value = options.some(o => o[0] === current) ? current : '';
}
function updateFilters() {
  fillSelect('#fSector', 'Todos os setores', [...data.sectors.map(s => [s.id, s.name]), ...(data.members.some(m => !m.sector_id) ? [['_none', 'Sem setor']] : [])]);
  fillSelect('#fSupervisor', 'Todos os supervisores', data.users.filter(u => u.role === 'supervisor').map(u => [u.email, u.name || u.email]));
  $('#fSupervisor').hidden = !isAdmin();
  fillSelect('#analyst', 'Todos os analistas', [...new Set(data.meetings.map(m => m.analyst))].sort().map(n => [n, n]));
  fillSelect('#fTemplate', 'Todos os modelos', data.templates.map(t => [t.id, t.name]));
  fillSelect('#fScore', 'Todas as notas', [['below', 'Abaixo da média de atenção (' + fmt(data.attention) + ')'], ['above', 'Na média ou acima'], ['disregarded', 'Notas desconsideradas']]);
  fillSelect('#type', 'Todos os tipos', [...new Set([...data.templates.flatMap(t => t.types || []), ...data.meetings.map(m => m.type).filter(Boolean)])].map(x => [x, x]));
}

function render() {
  if (!data) return;
  if (!NAV.flatMap(n => n[1]).some(i => i[0] === view && (!i[3] || isAdmin()))) view = 'overview';
  renderNav();
  const [title, sub] = TITLES[view];
  $('#breadcrumb').textContent = NAV.flatMap(n => n[1]).find(i => i[0] === view)[2];
  $('#pageTitle').textContent = title; $('#subtitle').textContent = sub; $('#subtitle').hidden = !sub;
  $('#filters').hidden = !FILTER_VIEWS.includes(view);
  const notices = [];
  if (isAdmin() && !data.configured.ai) notices.push('Para ativar a IA, configure OPENAI_API_KEY no .env do servidor e reinicie o sistema.');
  if (isAdmin() && !data.configured.google) notices.push('Conecte o Google Drive em Configurações › Google Drive ou inclua reuniões manualmente em Nova auditoria.');
  if (!isAdmin() && !data.sectors.length) notices.push('Você ainda não tem setores. Crie um em Equipe e setores ou peça acesso ao administrador.');
  $('#notice').hidden = !notices.length || !FILTER_VIEWS.concat('team').includes(view);
  $('#notice').innerHTML = notices.map(esc).join('<br>');
  updateFooter();
  const ms = filtered(), c = $('#content'), savedScroll = $$('#content .board').map(b => b.scrollLeft);
  if (view === 'overview') c.innerHTML = kpis(ms) + `<div class="grid"><div class="card"><div class="cardhead"><div><h2>Evolução da qualidade</h2><p class="desc">Aprendizado contínuo, reunião após reunião</p></div><span class="tag">Nota geral</span></div>${chart(ms)}</div>
    <div class="card"><h2>Grupos de critérios</h2><p class="desc">Nota ponderada de cada grupo de métricas dos seus modelos</p>${pillars(ms)}<div class="insight">✧ A nota considera apenas critérios com evidência literal. Confira a cobertura antes de comparar pessoas.</div></div></div>
    <h3>Setores</h3>${sectorCards(ms)}<br>${ranking(ms)}<div class="grid"><div class="card"><h2>Onde concentrar o desenvolvimento</h2><p class="desc">Critérios com as menores notas na seleção</p>${opportunities(ms)}</div>${journey(ms)}</div>`;
  if (view === 'leitura') c.innerHTML = leituraView(ms);
  if (view === 'board') c.innerHTML = boardView(ms);
  if (view === 'team') c.innerHTML = teamView();
  if (view === 'analysts') c.innerHTML = kpis(ms) + ranking(ms);
  if (view === 'meetings') c.innerHTML = meetingsTable(ms);
  if (view === 'plans') c.innerHTML = plansView(ms);
  if (view === 'templates') c.innerHTML = templatesView();
  if (view === 'ai') c.innerHTML = aiView();
  if (view === 'drive') c.innerHTML = driveView();
  if (view === 'integrations') { c.innerHTML = '<div class="card"><p>Carregando integrações…</p></div>'; loadIntegrations(); }
  if (view === 'library') { c.innerHTML = '<div class="card"><p>Carregando arquivos…</p></div>'; loadLibrary(); }
  if (view === 'users') { c.innerHTML = '<div class="card"><p>Carregando usuários…</p></div>'; loadUsers(); }
  if (view === 'account') c.innerHTML = accountView();
  bind();
  boardScrollbars(savedScroll);
}
function bind() {
  $$('[data-person]').forEach(b => b.onclick = () => person(b.dataset.person));
  $$('[data-pdf]').forEach(b => b.onclick = e => { e.stopPropagation(); person(b.dataset.pdf); setTimeout(() => printHtml($('#modalContent').innerHTML, 'Relatório Espelho - ' + b.dataset.pdf), 150); });
  $$('[data-meeting]').forEach(b => b.onclick = e => { e.stopPropagation(); detail(b.dataset.meeting); });
  $$('[data-focus-sector]').forEach(el => el.onclick = () => { teamFocus = el.dataset.focusSector === '_none' ? '' : el.dataset.focusSector; go('team'); });
  if (view === 'board') bindBoard();
  if (view === 'leitura') bindLeitura();
  if (view === 'team') bindTeam();
  if (view === 'templates') bindTemplates();
  if (view === 'ai') bindAi();
  if (view === 'drive') bindDrive();
  if (view === 'account') bindAccount();
}

// ---------- Quadro kanban de auditorias
function boardView(ms) {
  const cols = data.stages.map(([id, name]) => {
    const cards = ms.filter(m => m.stage === id).sort((a, b) => (b.date || '').localeCompare(a.date || ''));
    return `<div class="column" data-stage="${id}"><header><div><b>${esc(name)}</b><small>${STAGE_HINT[id] || ''}</small></div><span class="count">${cards.length}</span></header>
      ${cards.map(card).join('') || '<div class="empty">Nada aqui</div>'}</div>`;
  }).join('');
  return `<div class="boardbar"><div class="attention-box"><span>⚠ Média de atenção</span>${isAdmin() ? `<input id="attScore" type="number" min="0" max="10" step="0.5" value="${data.attention}" aria-label="Nota de atenção"><button class="small primary" id="attSave">Salvar</button>` : `<b>${fmt(data.attention)}</b>`}<small>Auditorias com nota abaixo disso vão para “Risco e atenção”.</small></div>
    <span class="desc">Arraste o cartão entre as etapas ou use o seletor. “Feedback aplicado” exige um feedback registrado.</span></div><div class="board stages">${cols}</div>`;
}
function card(m) {
  const s = sectorOf(m.analyst);
  return `<div class="kcard" draggable="true" data-card="${esc(m.id)}" style="--c:${s?.color || 'var(--faint)'}">
    <div class="title" title="${esc(m.title)}">${esc(titleOf(m))}</div>
    <div class="meta"><span>♙ ${esc(m.analyst)}</span><span>${esc(m.date || '')}</span>${s ? `<span>${esc(s.name)}</span>` : ''}</div>
    <div class="meta"><span>${esc(m.templateName || '')}${m.type ? ' · ' + esc(m.type) : ''}</span>${m.video ? '<span>▶ vídeo</span>' : ''}</div>
    ${m.status !== 'Auditada' && !m.disregarded ? `<div class="meta" style="color:var(--warn)">${esc(m.status)}</div>` : ''}
    ${m.disregarded ? `<div class="meta">⊘ ${esc(m.disregarded.reason)}</div>` : ''}
    <div class="meta">${m.review === 'Revisada' ? '<span class="tag">✓ revisada</span>' : ''}${(m.feedbacks || []).length ? `<span class="tag gray">✎ ${(m.feedbacks || []).length} feedback</span>` : ''}</div>
    <div class="foot"><span class="score ${scoreClass(m.status === 'Auditada' ? m.score : null)}">${fmt(m.score)}</span>
      ${m.status === 'Auditada' ? `<select data-move="${esc(m.id)}" aria-label="Mover para">${movableStages().map(([id, n]) => `<option value="${id}" ${id === m.stage ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select>` : ''}</div></div>`;
}
async function moveCard(id, stage) {
  const m = data.meetings.find(x => x.id === id);
  if (!m || m.stage === stage) return;
  if (stage === 'desconsiderada') return disregardModal(id, () => { closeModal(); render(); });
  if (stage === 'feedback' && !(m.feedbacks || []).length) return feedbackModal(id, () => { closeModal(); render(); });
  try { const r = await api('meetings/stage', {id, stage}); Object.assign(m, r); render(); toast('Movida para "' + stageName(stage) + '".'); }
  catch (e) { toast(e.message); render(); }
}
function bindBoard() {
  $$('.kcard').forEach(el => {
    el.onclick = e => { if (!e.target.closest('select')) detail(el.dataset.card); };
    el.ondragstart = e => { e.dataTransfer.setData('text/plain', el.dataset.card); el.classList.add('dragging'); };
    el.ondragend = () => el.classList.remove('dragging');
  });
  $$('[data-move]').forEach(s => s.onchange = () => moveCard(s.dataset.move, s.value));
  if ($('#attSave')) $('#attSave').onclick = async () => { try { await api('settings/attention', {score: $('#attScore').value}); await load(); toast('Média de atenção atualizada.'); } catch (e) { toast(e.message); } };
  $$('.column[data-stage]').forEach(col => {
    col.ondragover = e => { e.preventDefault(); col.classList.add('over'); };
    col.ondragleave = () => col.classList.remove('over');
    col.ondrop = e => { e.preventDefault(); col.classList.remove('over'); moveCard(e.dataTransfer.getData('text/plain'), col.dataset.stage); };
  });
}

// ---------- Equipe e setores (kanban de pessoas)
let teamFocus = '';
function teamView() {
  const stats = name => { const ms = data.meetings.filter(m => m.analyst === name), sc = ms.filter(m => m.score != null && m.status === 'Auditada'); return {n: ms.length, score: mean(sc.map(m => m.score))}; };
  const column = (id, name, color, sub, people, editable) => `<div class="column" data-sector="${id}"><header ${editable ? `data-sector-handle="${id}" title="Segure e arraste para os lados para mudar a ordem"` : ''}><div>${editable ? '<span class="grip" title="Arraste para mudar a ordem dos setores">⠿</span>' : ''}<b class="sector-name" data-focus="${id}" title="Ver só este setor"><span class="dot" style="background:${color}"></span>${esc(name)}</b><small>${sub}</small></div>
      <div class="row"><span class="count">${people.length}</span>${editable ? `<button class="small icon-sm" data-edit-sector="${id}" title="Editar setor">✎</button>` : ''}</div></header>
      ${people.map(p => { const s = stats(p.name); return `<div class="kcard" draggable="true" data-member="${esc(p.name)}" style="--c:${color}"><div class="person">${avatar(p.name)}<div><div class="title">${esc(p.name)}</div><div class="meta">${esc(p.title || 'Sem cargo')}</div></div></div>
        <div class="foot"><span class="meta">${s.n} reuniões</span><span class="score ${scoreClass(s.score)}">${fmt(s.score)}</span></div></div>`; }).join('') || '<div class="empty">Arraste pessoas para cá</div>'}</div>`;
  const pool = data.members.filter(m => !m.sector_id);
  if (teamFocus && !sectorById(teamFocus)) teamFocus = '';
  const shown = teamFocus ? data.sectors.filter(s => s.id === teamFocus) : data.sectors;
  const focusBar = teamFocus ? (() => { const s = sectorById(teamFocus), ms = data.meetings.filter(m => memberOf(m.analyst)?.sector_id === s.id), done = ms.filter(m => m.status === 'Auditada' && m.score != null);
    return `<div class="focusbar" style="--c:${s.color}"><button class="small" id="allSectors">← Todos os setores</button><h2><span class="dot" style="background:${s.color}"></span>${esc(s.name)}</h2>
      <span class="tag gray">${data.members.filter(m => m.sector_id === s.id).length} analistas</span><span class="tag gray">${done.length} auditadas</span><span class="score ${scoreClass(mean(done.map(m => m.score)))}">nota ${fmt(mean(done.map(m => m.score)))}</span>
      <span class="tag gray">⚠ ${ms.filter(m => m.stage === 'risco').length} em risco</span><button class="small" id="focusBoard">Ver auditorias deste setor ↗</button></div>`; })() : '';
  return `<div class="boardbar"><button class="primary" id="newSector">＋ Novo setor</button><button id="newMember">＋ Adicionar pessoa</button><span class="desc">Arraste pessoas para mudar de setor ou a ordem na coluna. Segure o cabeçalho do setor e arraste para os lados para mudar a ordem. Clique no nome do setor para ver só ele.</span></div>
    ${focusBar}${pool.length && !teamFocus ? `<div class="pool-strip"><span>Analistas ainda sem setor · arraste para um setor:</span>${pool.map(p => `<div class="pool-chip kcard" draggable="true" data-member="${esc(p.name)}">${avatar(p.name, 'sm')}<b>${esc(p.name)}</b></div>`).join('')}</div>` : ''}<div class="board">${shown.map(s => column(s.id, s.name, s.color, (s.supervisors.length ? s.supervisors.map(userName).map(esc).join(', ') : 'Sem supervisor') + ' · ' + esc(templateById(s.template_id)?.name || 'Modelo padrão'), data.members.filter(m => m.sector_id === s.id), true)).join('')}
    </div>`;
}
let dragKind = '';
function bindTeam() {
  const clearMarks = () => $$('.drop-before,.drop-after,.sector-target,.sector-target-after').forEach(x => x.classList.remove('drop-before', 'drop-after', 'sector-target', 'sector-target-after'));
  // Posição de soltura: antes do primeiro cartão cujo meio fica abaixo do mouse.
  const dropIndex = (col, y) => { const cards = [...col.querySelectorAll('[data-member]:not(.dragging)')]; const i = cards.findIndex(c => { const r = c.getBoundingClientRect(); return y < r.top + r.height / 2; }); return {cards, i: i < 0 ? cards.length : i}; };
  $$('[data-member]').forEach(el => {
    el.onclick = () => memberModal(el.dataset.member);
    el.ondragstart = e => { dragKind = 'member'; e.dataTransfer.setData('text/plain', el.dataset.member); el.classList.add('dragging'); e.stopPropagation(); };
    el.ondragend = () => { el.classList.remove('dragging'); clearMarks(); dragKind = ''; };
  });
  $$('[data-sector-drag]').forEach(h => {
    h.ondragstart = e => { dragKind = 'sector'; e.dataTransfer.setData('text/plain', h.dataset.sectorDrag); h.closest('.column').classList.add('dragging'); };
    h.ondragend = () => { h.closest('.column').classList.remove('dragging'); clearMarks(); dragKind = ''; };
  });
  $$('.column[data-sector]').forEach(col => {
    col.ondragover = e => {
      e.preventDefault(); col.classList.add('over'); clearMarks();
      if (dragKind === 'sector' && col.dataset.sector) { const r = col.getBoundingClientRect(); col.classList.add(e.clientX > r.left + r.width / 2 ? 'sector-target-after' : 'sector-target'); }
      if (dragKind === 'member') { const {cards, i} = dropIndex(col, e.clientY); if (cards[i]) cards[i].classList.add('drop-before'); else if (cards.length) cards[cards.length - 1].classList.add('drop-after'); }
    };
    col.ondragleave = () => col.classList.remove('over');
    col.ondrop = async e => {
      e.preventDefault(); col.classList.remove('over'); clearMarks();
      const value = e.dataTransfer.getData('text/plain');
      try {
        if (dragKind === 'sector') {
          if (!col.dataset.sector || col.dataset.sector === value) return;
          const r = col.getBoundingClientRect(), after = e.clientX > r.left + r.width / 2;
          const ids = data.sectors.map(s => s.id).filter(id => id !== value); ids.splice(ids.indexOf(col.dataset.sector) + (after ? 1 : 0), 0, value);
          await api('sectors/order', {ids}); await load(); return toast('Ordem dos setores atualizada.');
        }
        const m = memberOf(value); if (!m) return;
        const {cards, i} = dropIndex(col, e.clientY), names = cards.map(c => c.dataset.member).filter(n => n !== value);
        names.splice(Math.min(i, names.length), 0, value);
        await api('members/order', {sectorId: col.dataset.sector || null, names}); await load();
        toast((m.sector_id || '') === col.dataset.sector ? 'Ordem atualizada.' : value + ' mudou de setor.');
      } catch (err) { toast(err.message); }
    };
  });
  $$('[data-move-sector]').forEach(b => b.onclick = async e => {
    e.stopPropagation();
    const ids = data.sectors.map(s => s.id), i = ids.indexOf(b.dataset.moveSector), j = i + Number(b.dataset.dir);
    if (j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    try { await api('sectors/order', {ids}); await load(); toast('Ordem dos setores atualizada.'); } catch (err) { toast(err.message); }
  });
  $$('[data-focus]').forEach(b => b.onclick = e => { e.stopPropagation(); if (b.dataset.focus) { teamFocus = b.dataset.focus; render(); } });
  if ($('#allSectors')) $('#allSectors').onclick = () => { teamFocus = ''; render(); };
  if ($('#focusBoard')) $('#focusBoard').onclick = () => { $('#fSector').value = teamFocus; go('board'); };
  bindSectorDrag();
  $$('[data-edit-sector]').forEach(b => b.onclick = () => sectorModal(b.dataset.editSector));
  $('#newSector').onclick = () => sectorModal();
  $('#newMember').onclick = () => memberModal();
}
function sectorModal(id) {
  const s = id ? sectorById(id) : {name: '', color: data.colors[data.sectors.length % data.colors.length], template_id: '', supervisors: []};
  const sups = data.users.filter(u => u.role === 'supervisor');
  open(`<span class="eyebrow">${id ? 'EDITAR SETOR' : 'NOVO SETOR'}</span><h1>${id ? esc(s.name) : 'Criar setor'}</h1>
    <form class="form" id="sectorForm"><label>Nome do setor<input name="name" required maxlength="60" value="${esc(s.name)}" placeholder="Ex.: Implantação, Vendas, Suporte"></label>
    <label>Cor<div class="swatches">${data.colors.map(c => `<label><input type="radio" name="color" value="${c}" ${c === s.color ? 'checked' : ''}><span style="background:${c}"></span></label>`).join('')}</div></label>
    <label>Modelo de auditoria usado nas reuniões deste setor<select name="templateId"><option value="">Modelo padrão</option>${data.templates.map(t => `<option value="${t.id}" ${t.id === s.template_id ? 'selected' : ''}>${esc(t.name)}</option>`).join('')}</select></label>
    ${isAdmin() ? `<label>Supervisores com acesso<div class="checks">${sups.map(u => `<label><input type="checkbox" name="sup" value="${esc(u.email)}" ${s.supervisors.includes(u.email) ? 'checked' : ''}>${esc(u.name || u.email)}</label>`).join('') || '<span class="hint">Nenhum supervisor cadastrado. Crie em Usuários e acessos.</span>'}</div></label>` : `<p class="desc">${id ? '' : 'Você terá acesso a este setor automaticamente.'}</p>`}
    ${isAdmin() ? `<label class="checks"><label><input type="checkbox" name="isDefault" ${id && data.configured.defaultSector === id ? 'checked' : ''}>Setor padrão: analistas novos que chegarem do Drive entram aqui</label></label>` : ''}
    <div class="row"><button class="primary">${id ? 'Salvar alterações' : 'Criar setor'}</button>${id ? '<span class="spacer"></span><button type="button" class="danger" id="delSector">Excluir setor</button>' : ''}</div></form>`, true);
  $('#sectorForm').onsubmit = async e => {
    e.preventDefault(); const f = e.target;
    const body = {id, name: f.name.value, color: f.color.value, templateId: f.templateId.value || null};
    if (isAdmin()) { body.supervisors = [...f.querySelectorAll('[name=sup]:checked')].map(x => x.value); body.isDefault = f.isDefault.checked; }
    try { await api(id ? 'sectors/update' : 'sectors', body); closeModal(); await load(); toast(id ? 'Setor atualizado.' : 'Setor criado.'); } catch (err) { toast(err.message); }
  };
  if ($('#delSector')) $('#delSector').onclick = async () => {
    if (!confirmTwice($('#delSector'), 'Confirmar exclusão?')) return;
    try { await api('sectors/delete', {id}); closeModal(); await load(); toast('Setor excluído. As pessoas foram para "Sem setor".'); } catch (err) { toast(err.message); }
  };
}
// Confirmação dentro da página: o primeiro clique pede confirmação, o segundo executa.
function confirmTwice(btn, label) {
  if (btn.dataset.armed) return true;
  btn.dataset.armed = '1'; const old = btn.textContent; btn.textContent = label;
  setTimeout(() => { delete btn.dataset.armed; btn.textContent = old; }, 4000);
  return false;
}
function memberModal(name) {
  const m = name ? memberOf(name) : {name: '', title: '', sector_id: ''};
  const options = `<option value="">Sem setor</option>${data.sectors.map(s => `<option value="${s.id}" ${s.id === m.sector_id ? 'selected' : ''}>${esc(s.name)}</option>`).join('')}`;
  open(`<span class="eyebrow">${name ? 'PESSOA DA EQUIPE' : 'ADICIONAR PESSOA'}</span><h1>${name ? esc(name) : 'Nova pessoa'}</h1>
    ${name ? '' : '<p class="desc">Use o mesmo nome da pasta da pessoa no Google Drive para que as reuniões dela entrem automaticamente.</p>'}
    <form class="form" id="memberForm">${name ? '' : '<label>Nome<input name="name" required maxlength="120"></label>'}
    <label>Cargo ou função <span class="hint">opcional</span><input name="title" maxlength="80" value="${esc(m.title || '')}" placeholder="Ex.: Analista de implantação"></label>
    <label>Setor<select name="sector">${options}</select></label>
    <div class="field"><span>Foto do analista <span class="hint">opcional · JPG, PNG ou WEBP de até 10 MB</span></span><div class="photo-edit"><span id="photoPreview">${name ? avatar(name, 'xl') : '<span class="avatar xl">＋</span>'}</span><div><label class="btn small">${CAM_ICON}Escolher foto<input type="file" id="photoFile" accept="image/png,image/jpeg,image/webp" hidden></label>${name && m.photo ? ' <button type="button" class="small danger" id="photoDel">Remover</button>' : ''}<p class="desc" id="photoHint">${name ? 'A foto é salva assim que você escolhe o arquivo.' : 'A foto é enviada junto ao salvar.'} Aparece no painel, no espelho e no Excel.</p></div></div></div>
    <div class="row"><button class="primary">Salvar</button>${name ? `<button type="button" id="openMirror">Ver espelho individual ↗</button><span class="spacer"></span><button type="button" class="danger" id="delMember">Remover</button>` : ''}</div></form>`, true);
  $('#memberForm').onsubmit = async e => {
    e.preventDefault(); const f = e.target;
    try {
      if (name) {
        await api('members/update', {name, title: f.title.value});
        if ((m.sector_id || '') !== f.sector.value) await api('members/move', {name, sectorId: f.sector.value || null});
      } else {
        await api('members', {name: f.name.value, title: f.title.value, sectorId: f.sector.value || null});
        if (pendingPhoto) await uploadPhoto(f.name.value.trim().replace(/\s+/g, ' '), pendingPhoto);
      }
      closeModal(); await load(); toast('Equipe atualizada.');
    } catch (err) { toast(err.message); }
  };
  if ($('#openMirror')) $('#openMirror').onclick = () => person(name);
  let pendingPhoto = null;
  $('#photoFile').onchange = async e => {
    const file = e.target.files[0]; if (!file) return;
    if ((file.type && !file.type.startsWith('image/')) || file.size > 10 * 1024 * 1024) return toast('Use uma imagem (JPG, PNG ou WEBP) de até 10 MB.');
    $('#photoPreview').innerHTML = `<img class="avatar xl" src="${URL.createObjectURL(file)}" alt="">`;
    if (!name) { pendingPhoto = file; $('#photoHint').textContent = 'Foto escolhida. Ela será enviada ao clicar em Salvar.'; return; }
    try { await uploadPhoto(name, file); await load(); memberModal(name); toast('Foto atualizada.'); }
    catch (err) { toast(err.message); memberModal(name); }
  };
  if ($('#photoDel')) $('#photoDel').onclick = async () => { try { await api('members/photo/delete', {name}); await load(); memberModal(name); toast('Foto removida.'); } catch (err) { toast(err.message); } };
  if ($('#delMember')) $('#delMember').onclick = async () => {
    if (!confirmTwice($('#delMember'), 'Confirmar remoção?')) return;
    try { await api('members/delete', {name}); closeModal(); await load(); toast('Pessoa removida.'); } catch (err) { toast(err.message); }
  };
}

async function uploadPhoto(name, file) {
  const r = await fetch('/api/members/photo', {method: 'POST', headers: {'X-Member': encodeURIComponent(name), 'Content-Type': file.type || 'application/octet-stream'}, body: file});
  const x = await r.json().catch(() => ({}));
  if (r.status === 404 || r.status === 413 && !x.error) throw Error('O envio de fotos ainda não está ativo no servidor. Reinicie o sistema (reiniciar-sistema.bat) e tente de novo.');
  if (!r.ok) throw Error(x.error || 'Não foi possível enviar a foto.');
  return x;
}

// ---------- Espelho individual e auditoria detalhada
const list = (a, icon) => (a || []).map(x => `<p>${icon} ${esc(x)}</p>`).join('');
function reportCard(name) {
  const r = data.reports?.[name];
  if (!r) return `<div class="card"><h2>Análise consolidada da IA</h2><p class="desc">Será gerada automaticamente assim que esta pessoa tiver reuniões auditadas.</p></div>`;
  const head = `<div class="cardhead"><div><h2>Análise consolidada da IA</h2><p class="desc">Leitura de ${r.meetings} reuniões auditadas, somente desta pessoa · ${new Date(r.generatedAt).toLocaleString('pt-BR')}</p></div><div class="row">${r.trend ? `<span class="tag">${esc(r.trend)}</span>` : ''}<button class="small" id="refreshReport">↻ Atualizar análise</button></div></div>`;
  if (r.error) return `<div class="card">${head}<p class="notice error">${esc(r.error)}</p></div>`;
  return `<div class="card">${head}<p>${esc(r.summary)}</p><div class="detailgrid"><div><h3>Pontos fortes recorrentes</h3>${list(r.strengths, '✓')}</div><div><h3>Pontos de melhoria recorrentes</h3>${list(r.improvements, '⚑')}</div></div>
    ${r.patterns?.length ? `<h3>Padrões entre as reuniões</h3>${list(r.patterns, '•')}` : ''}${r.byType?.length ? `<h3>Por tipo de reunião</h3>${r.byType.map(x => `<p><b>${esc(x.type)}:</b> ${esc(x.comment)}</p>`).join('')}` : ''}
    <h3>Plano de desenvolvimento</h3>${(r.plan || []).map(p => `<div class="action"><span class="tag">PRIORIDADE ${esc(p.priority)}</span><h3>${esc(p.action)}</h3><p>${esc(p.how)}</p><small>Como medir: ${esc(p.indicator)}</small></div>`).join('')}
    ${r.highlight ? `<div class="insight">✧ Destaque: ${esc(r.highlight)}</div>` : ''}${r.managerNotes?.length ? `<h3>Orientações para a supervisão</h3>${list(r.managerNotes, '→')}` : ''}</div>`;
}
function person(name) {
  open(espelho(name));
  $$('#modal [data-meeting]').forEach(b => b.onclick = () => detail(b.dataset.meeting));
  $('#printEspelho').onclick = () => printHtml($('#modalContent').innerHTML, 'Relatório Espelho - ' + name);
  bindQuality($('#modalContent'), () => person(name));
  if ($('#refreshReport')) $('#refreshReport').onclick = async e => {
    e.target.disabled = true; e.target.textContent = 'A IA está relendo as reuniões…';
    try { await api('consolidate', {analyst: name}); await load(); person(name); toast('Leitura atualizada.'); }
    catch (err) { toast(err.message); e.target.disabled = false; e.target.textContent = 'Tentar novamente'; }
  };
}
async function detail(id) {
  let m;
  try { m = await api('meeting?id=' + encodeURIComponent(id)); } catch (e) { return toast(e.message); }
  const video = m.video && (m.files || []).find(f => f.id === m.video.id && f.stored), tfile = m.transcriptFile && (m.files || []).find(f => f.id === m.transcriptFile.id && f.stored);
  const jb = (pos, ts) => `class="jump" data-pos="${pos ? pos.join(',') : ''}" data-ts="${esc(ts || '')}"`;
  open(`<span class="eyebrow">AUDITORIA COM EVIDÊNCIAS${m.templateName ? ' · ' + esc(m.templateName) : ''}</span><h1 title="${esc(m.title)}">${esc(titleOf(m))}</h1>
  <p class="desc">${esc(m.analyst)} · ${esc(m.client || 'Cliente não identificado')} · ${esc(m.date)} · ${esc(m.type || 'Tipo a classificar')}${m.participants?.length ? ' · Participantes: ' + m.participants.map(esc).join(', ') : ''}</p>
  ${m.error ? `<div class="notice error">${esc(m.error)}</div>` : ''}
  ${m.analyst === 'Sem responsável identificado' && isAdmin() ? `<div class="notice assign">A origem não identificou o funcionário desta auditoria. Associe manualmente:
    <select id="assignSel">${data.members.map(x => `<option>${esc(x.name)}</option>`).join('')}</select><button class="small primary" id="assignBtn">Associar</button></div>` : ''}
  ${m.disregarded ? `<div class="notice error">⊘ Nota desconsiderada por ${esc(userName(m.disregarded.by))} em ${new Date(m.disregarded.at).toLocaleDateString('pt-BR')}: ${esc(m.disregarded.reason)}. Ela não entra nas médias.</div>` : ''}
  <div class="notice">Nota ${fmt(m.score)} / 10 · Cobertura ${fmt(m.coverage)}% · Etapa: ${esc(stageName(m.stage))}${m.reviewedBy ? ' · revisada por ' + esc(userName(m.reviewedBy)) : ''}</div>
  ${qualityActions(m, {noReaudit: true})}
  <div class="row">${m.status === 'Auditada' ? `<label style="display:flex;flex-direction:row;align-items:center;gap:6px">Etapa <select id="stageSel">${movableStages().map(([sid, n]) => `<option value="${sid}" ${sid === m.stage ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select></label>` : ''}
    ${m.transcript && m.transcript.length >= 400 ? `<label style="display:flex;flex-direction:row;align-items:center;gap:6px">Reauditar com <select id="reTpl">${data.templates.map(t => `<option value="${t.id}" ${t.id === m.templateId ? 'selected' : ''}>${esc(t.name)}</option>`).join('')}</select></label><button class="small" id="reaudit">✧ Refazer auditoria com IA</button>` : ''}</div>
  <div class="filesbar">${video ? `<a class="link" href="/media/${esc(video.id)}?download=1">↓ Baixar vídeo</a>` : ''}${m.video?.url ? `<a class="link" href="${esc(m.video.url)}" target="_blank" rel="noopener">▶ Vídeo no Drive ↗</a>` : ''}${tfile ? `<a class="link" href="/media/${esc(tfile.id)}?download=1">↓ Baixar transcrição</a>` : ''}${m.transcriptFile?.url ? `<a class="link" href="${esc(m.transcriptFile.url)}" target="_blank" rel="noopener">▤ Transcrição no Drive ↗</a>` : ''}</div>
  <div class="viewer${video ? '' : ' single'}" id="viewer">${video ? `<video id="player" controls preload="metadata" src="/media/${esc(video.id)}"></video>` : ''}<pre class="mono transcript" id="tx">${esc(m.transcript || (m.media ? 'O vídeo não tem transcrição. Ative a transcrição no Google Meet ou adicione o arquivo na mesma pasta do Drive.' : 'Transcrição indisponível.'))}</pre></div>
  ${m.topics?.length ? `<h3>Assuntos da reunião</h3><p class="desc">Clique em um assunto para abrir a transcrição${video ? ' e o vídeo' : ''} no ponto exato.</p><div class="topics">${m.topics.map(t => `<button ${jb(t.pos, t.timestamp)}><span>${esc(t.timestamp || '—')}</span>${esc(t.title)}</button>`).join('')}</div>` : ''}
  <h3>Parecer da reunião</h3><p>${esc(m.summary || 'Análise ainda indisponível.')}</p>
  <div class="detailgrid"><div><h3>Pontos fortes</h3>${list(m.strengths, '✓')}</div><div><h3>O que precisa melhorar</h3>${list(m.risks, '⚑')}</div></div>
  <h3>Repita isso · Da próxima vez, diga assim</h3>${meetingCoaching(m)}
  <h3>Análise por critério</h3>${(m.criteria || []).map(c => `<div class="action"><div class="cardhead"><div><h3>${esc(c.name || c.id)}</h3><small>${esc(c.group || '')}${c.weight ? ' · peso ' + c.weight : ''}</small></div><span class="tag">${c.score == null ? 'N/A' : c.score + ' / 2'}</span></div><p>${esc(c.reason)}</p>
    ${c.evidence ? `<button ${jb(c.pos, c.timestamp)} title="Ver no vídeo e na transcrição"><span class="quote">${esc(c.timestamp)} · “${esc(c.evidence)}” <b>↗</b></span></button>` : ''}${c.suggestion ? `<p><b>Na próxima vez:</b> ${esc(c.suggestion)}</p>` : ''}</div>`).join('')}
  ${m.plan?.length ? `<h3>Plano de treino</h3>${list(m.plan, '→')}` : ''}
  <h3>Feedbacks registrados</h3>${feedbackHistory([m])}`);
  bindQuality($('#modalContent'), () => detail(id));
  if ($('#assignBtn')) $('#assignBtn').onclick = async () => { try { await api('meetings/assign', {id: m.id, analyst: $('#assignSel').value}); await load(); detail(id); toast('Responsável associado. Os próximos registros desse funcionário já entram associados.'); } catch (e) { toast(e.message); } };
  $$('#modal .jump').forEach(b => b.onclick = () => jump(m.transcript || '', b.dataset.pos, b.dataset.ts));
  if ($('#stageSel')) $('#stageSel').onchange = async e => { try { await api('meetings/stage', {id: m.id, stage: e.target.value}); await load(); toast('Etapa atualizada.'); } catch (err) { toast(err.message); } };
  if ($('#reaudit')) $('#reaudit').onclick = async e => {
    e.target.disabled = true; e.target.textContent = 'A IA está auditando…';
    try { await api('meetings/reaudit', {id: m.id, templateId: $('#reTpl').value}); await load(); detail(id); toast('Reunião auditada novamente.'); }
    catch (err) { toast(err.message); e.target.disabled = false; e.target.textContent = '✧ Reauditar'; }
  };
}
function seconds(ts) { const p = String(ts || '').match(/\d+/g); return p ? p.slice(-3).map(Number).reduce((a, n) => a * 60 + n, 0) : null; }
function jump(text, pos, ts) {
  const tx = $('#tx'); if (!tx) return;
  $('#viewer').scrollIntoView({behavior: 'smooth', block: 'start'});
  if (pos) { const [a, b] = pos.split(',').map(Number); tx.innerHTML = esc(text.slice(0, a)) + '<mark id="hl">' + esc(text.slice(a, b)) + '</mark>' + esc(text.slice(b)); tx.scrollTop = $('#hl').offsetTop - 120; }
  const p = $('#player'), s = seconds(ts);
  if (p && s != null) { p.currentTime = Math.max(0, s - 3); p.play().catch(() => {}); }
}

// ---------- Nova auditoria manual
$('#import').onclick = () => {
  const known = data.members.filter(m => isAdmin() || m.sector_id).map(m => m.name).sort();
  open(`<span class="eyebrow">NOVA AUDITORIA</span><h1>Incluir reunião manualmente</h1><p class="desc">Envie a transcrição (arquivo ou texto colado) e, se tiver, o vídeo da reunião. Os arquivos ficam salvos no servidor junto com a auditoria.</p><br>
  <form class="form" id="auditForm" style="max-width:none"><div class="detailgrid"><label>Pessoa auditada<input name="analyst" required maxlength="120" list="analystList" placeholder="Nome da pessoa"><datalist id="analystList">${known.map(n => `<option value="${esc(n)}">`).join('')}</datalist></label>
  <label>Setor <span class="hint">para pessoa nova</span><select name="sectorId">${isAdmin() ? '<option value="">Sem setor</option>' : ''}${data.sectors.map(s => `<option value="${s.id}">${esc(s.name)}</option>`).join('')}</select></label></div>
  <div class="detailgrid"><label>Título da reunião<input name="title" required maxlength="200" placeholder="Ex.: Treinamento · Cliente X"></label><label>Data da reunião<input name="date" type="date" required></label></div>
  <label>Modelo de auditoria<select name="templateId"><option value="">Automático (modelo do setor da pessoa)</option>${data.templates.map(t => `<option value="${t.id}">${esc(t.name)}</option>`).join('')}</select></label>
  <label>Arquivo da transcrição <span class="hint">TXT, DOCX, PDF, VTT ou SRT</span><input name="tfile" type="file" accept=".txt,.docx,.pdf,.vtt,.srt"></label>
  <details><summary>Ou colar o texto da transcrição</summary><textarea name="transcript" placeholder="Cole aqui a transcrição, de preferência com nomes dos participantes e horários."></textarea></details>
  <label>Vídeo da reunião <span class="hint">opcional · MP4, MKV, MOV, WEBM, MP3, WAV ou M4A</span><input name="vfile" type="file" accept=".mp4,.mkv,.mov,.webm,.mp3,.wav,.m4a,video/*,audio/*"></label>
  <div class="progress" id="uploadBar" hidden><i></i></div><button class="primary">✧ Salvar e auditar com IA</button><p id="formStatus" role="status" class="desc"></p></form>`);
  $('#auditForm').onsubmit = async e => {
    e.preventDefault();
    const f = e.target, btn = f.querySelector('button.primary'), st = $('#formStatus'), tfile = f.tfile.files[0], vfile = f.vfile.files[0], analyst = f.analyst.value.trim();
    if (!tfile && f.transcript.value.trim().length < 400) return st.textContent = 'Envie o arquivo da transcrição ou cole o texto (mínimo de 400 caracteres).';
    btn.disabled = true;
    try {
      const body = {analyst, title: f.title.value, date: f.date.value, transcript: f.transcript.value, sectorId: f.sectorId.value || null, templateId: f.templateId.value || null};
      if (tfile) { st.textContent = 'Enviando a transcrição…'; const r = await upload(tfile, analyst); if (!r.chars && !body.transcript.trim()) throw Error('Não foi possível ler texto desse arquivo (PDF digitalizado precisa de OCR).'); body.transcriptFile = r.id; }
      if (vfile) { const r = await upload(vfile, analyst, p => st.textContent = `Enviando o vídeo… ${p}%`); body.videoFile = r.id; }
      st.textContent = 'A IA está lendo a transcrição, avaliando os critérios e localizando os assuntos… (pode levar alguns minutos)'; $('#uploadBar').hidden = true;
      const m = await api('audit', body); await load(); detail(m.id); toast('Reunião auditada e salva.');
    } catch (err) { st.textContent = err.message; } finally { btn.disabled = false; }
  };
};
function upload(file, analyst, progress) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest(), bar = $('#uploadBar');
    x.open('POST', '/api/upload'); x.setRequestHeader('X-File-Name', encodeURIComponent(file.name)); x.setRequestHeader('X-Analyst', encodeURIComponent(analyst));
    x.upload.onprogress = e => { if (!e.lengthComputable) return; const p = Math.round(e.loaded / e.total * 100); bar.hidden = false; bar.firstChild.style.width = p + '%'; progress && progress(p); };
    x.onload = () => { let r = {}; try { r = JSON.parse(x.responseText); } catch {} x.status === 200 ? resolve(r) : reject(Error(r.error || 'Falha no envio do arquivo.')); };
    x.onerror = () => reject(Error('Falha de conexão durante o envio.'));
    x.send(file);
  });
}

// ---------- Exportação em Excel
$('#export').onclick = async () => {
  const rows = filtered();
  if (!rows.length) return toast('Nenhuma reunião na seleção para exportar.');
  const btn = $('#export'); btn.disabled = true; btn.textContent = 'Gerando…';
  try {
    const r = await fetch('/api/export', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ids: rows.map(m => m.id)})});
    if (!r.ok) throw Error((await r.json().catch(() => ({}))).error || 'Não foi possível gerar o Excel.');
    const blob = await r.blob(), a = document.createElement('a');
    a.href = URL.createObjectURL(blob); a.download = (r.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/)?.[1] || 'auditoria.xlsx';
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    toast('Relatório em Excel gerado com ' + rows.length + ' reuniões.');
  } catch (e) { toast(e.message); } finally { btn.disabled = false; btn.textContent = '↓ Excel'; }
};


// ---------- Modelos de auditoria (prompt e métricas)
function templatesView() {
  const def = data.configured.defaultTemplate;
  return `${isAdmin() ? '<div class="boardbar"><button class="primary" id="newTemplate">＋ Novo modelo</button><span class="desc">Cada setor pode usar um modelo. Ao mudar um modelo, as próximas auditorias já usam a nova versão; para reavaliar uma reunião antiga, use "Reauditar" na auditoria.</span></div>' : '<div class="notice">Os modelos são definidos pelo administrador. Você pode escolher o modelo de cada setor em Equipe e setores.</div>'}
  <div class="card"><h2>Como a nota é calculada</h2><p>Cada critério recebe <b>0</b> (falha observada), <b>1</b> (parcial), <b>2</b> (completo) ou <b>N/A</b> (sem evidência suficiente), sempre com um trecho literal da transcrição como prova. Trecho que não existe na transcrição anula a nota do critério.</p>
    <p><b>Nota = 10 × soma(peso × nota ÷ 2) ÷ soma dos pesos avaliáveis.</b> A cobertura mostra quanto do peso total pôde ser avaliado. Sem critérios avaliáveis, não há nota.</p>
    <p>Faixas: <span class="status">8,0 a 10 · Alta performance</span> <span class="status mid">6,0 a 7,9 · No caminho</span> <span class="status attention">até 5,9 · Atenção</span>. Os grupos de critérios funcionam como os pilares do relatório (ex.: Resultado, Qualidade, Disciplina).</p></div>
  <div class="grid3">${data.templates.map(t => {
    const total = t.criteria.reduce((s, c) => s + c.weight, 0);
    return `<div class="card"><div class="cardhead"><div><h2>${esc(t.name)}</h2><p class="desc">${esc(t.description)}</p></div>${t.id === def ? '<span class="tag">Padrão</span>' : ''}</div>
      ${t.types?.length ? `<p class="desc">Tipos: ${t.types.map(esc).join(' · ')}</p>` : ''}
      ${[...new Set(t.criteria.map(c => c.group))].map(g => `<span class="tag gray">${esc(g)} · ${Math.round(t.criteria.filter(c => c.group === g).reduce((s, c) => s + c.weight, 0) / total * 100)}%</span>`).join(' ')}
      ${t.criteria.map(c => `<div class="barrow"><div><span>${esc(c.name)} <small style="display:inline">· ${esc(c.group)}</small></span><b>${Math.round(c.weight / total * 100)}%</b></div><div class="track"><i style="width:${c.weight / total * 100}%"></i></div></div>`).join('')}
      <p class="desc">Usado em: ${data.sectors.filter(s => s.template_id === t.id).map(s => esc(s.name)).join(', ') || (t.id === def ? 'setores sem modelo próprio' : 'nenhum setor')}</p>
      ${isAdmin() ? `<div class="row"><button class="small primary" data-edit-tpl="${t.id}">✎ Editar prompt e métricas</button><button class="small" data-copy-tpl="${t.id}">Duplicar</button>${t.id === def ? '' : `<button class="small" data-default-tpl="${t.id}">Tornar padrão</button>`}</div>` : `<details><summary>Ver instruções da IA</summary><pre class="mono" style="white-space:pre-wrap">${esc(t.prompt)}</pre></details>`}</div>`;
  }).join('')}</div>`;
}
function bindTemplates() {
  if (!isAdmin()) return;
  $('#newTemplate').onclick = () => templateEditor({name: '', description: '', types: [], prompt: '', criteria: [{name: '', group: '', weight: 10, guide: ''}]});
  $$('[data-edit-tpl]').forEach(b => b.onclick = () => templateEditor(structuredClone(templateById(b.dataset.editTpl))));
  $$('[data-copy-tpl]').forEach(b => b.onclick = () => { const t = structuredClone(templateById(b.dataset.copyTpl)); delete t.id; t.name += ' (cópia)'; templateEditor(t); });
  $$('[data-default-tpl]').forEach(b => b.onclick = async () => { try { await api('templates/default', {id: b.dataset.defaultTpl}); await load(); toast('Modelo padrão atualizado.'); } catch (e) { toast(e.message); } });
}
function templateEditor(t) {
  const row = c => `<tr><td><input data-k="name" value="${esc(c.name)}" placeholder="Ex.: Descoberta de necessidades" maxlength="80"><input data-k="id" type="hidden" value="${esc(c.id || '')}"></td>
    <td><input data-k="group" value="${esc(c.group)}" placeholder="Ex.: Diagnóstico" maxlength="40"></td><td style="width:90px"><input data-k="weight" type="number" min="1" max="100" value="${c.weight}"></td>
    <td><textarea data-k="guide" placeholder="2: completo… 1: parcial… 0: ausente…">${esc(c.guide)}</textarea></td><td><button type="button" class="small danger" data-del-row>×</button></td></tr>`;
  open(`<span class="eyebrow">MODELO DE AUDITORIA</span><h1>${t.id ? esc(t.name) : 'Novo modelo'}</h1>
  <form class="form" id="tplForm" style="max-width:none">
    <div class="detailgrid"><label>Nome do modelo (aba)<input name="name" required maxlength="80" value="${esc(t.name)}" placeholder="Ex.: Vendas consultivas"></label>
    <label>Tipos de reunião <span class="hint">separados por vírgula · opcional</span><input name="types" value="${esc((t.types || []).join(', '))}" placeholder="Ex.: Diagnóstico, Apresentação, Fechamento"></label></div>
    <label>Descrição<input name="description" maxlength="400" value="${esc(t.description)}"></label>
    <label>Prompt da IA para este modelo <span class="hint">o que avaliar, o contexto das reuniões e o tom do feedback. As regras de evidência literal e o formato da resposta são aplicados automaticamente.</span>
      <textarea name="prompt" style="min-height:180px" maxlength="20000">${esc(t.prompt)}</textarea></label>
    <h3>Métricas (critérios)</h3><p class="desc">Cada critério recebe nota 0, 1 ou 2 com um trecho literal da transcrição como evidência. O peso define quanto ele vale na nota final de 0 a 10. O guia diz à IA o que é 2, 1 e 0.</p>
    <div class="tablewrap"><table class="crit-table"><thead><tr><th>CRITÉRIO</th><th>GRUPO</th><th>PESO</th><th>GUIA DE PONTUAÇÃO</th><th></th></tr></thead><tbody id="critRows">${t.criteria.map(row).join('')}</tbody></table></div>
    <div class="row"><button type="button" id="addCrit">＋ Adicionar critério</button><span class="weights" id="weights"></span></div>
    <div class="row"><button class="primary">Salvar modelo</button>${t.id ? '<span class="spacer"></span><button type="button" class="danger" id="delTpl">Excluir modelo</button>' : ''}</div><p id="tplStatus" class="desc"></p>
  </form>`);
  const sumWeights = () => { const w = $$('#critRows [data-k=weight]').reduce((s, i) => s + (+i.value || 0), 0); $('#weights').textContent = `Soma dos pesos: ${w} (os pesos são proporcionais; não precisam somar 100)`; };
  const bindRows = () => { $$('[data-del-row]').forEach(b => b.onclick = () => { b.closest('tr').remove(); sumWeights(); }); $$('#critRows [data-k=weight]').forEach(i => i.oninput = sumWeights); sumWeights(); };
  bindRows();
  $('#addCrit').onclick = () => { $('#critRows').insertAdjacentHTML('beforeend', row({name: '', group: '', weight: 10, guide: ''})); bindRows(); };
  $('#tplForm').onsubmit = async e => {
    e.preventDefault(); const f = e.target;
    const criteria = $$('#critRows tr').map(tr => Object.fromEntries([...tr.querySelectorAll('[data-k]')].map(i => [i.dataset.k, i.value])));
    const body = {id: t.id, name: f.name.value, description: f.description.value, prompt: f.prompt.value, types: f.types.value.split(',').map(s => s.trim()).filter(Boolean), criteria};
    try { await api('templates', {template: body}); closeModal(); await load(); toast('Modelo salvo.'); } catch (err) { $('#tplStatus').textContent = err.message; }
  };
  if ($('#delTpl')) $('#delTpl').onclick = async () => {
    if (!confirmTwice($('#delTpl'), 'Confirmar exclusão?')) return;
    try { await api('templates/delete', {id: t.id}); closeModal(); await load(); toast('Modelo excluído.'); } catch (err) { toast(err.message); }
  };
}

// ---------- Inteligência artificial
function aiView() {
  const k = data.configured;
  return `<div class="card"><div class="cardhead"><div><h2>Inteligência artificial</h2><p class="desc">A IA já vem configurada no sistema. Você só escreve o prompt: o contexto da empresa aqui e as instruções de cada aba em Modelos e critérios.</p></div><span class="status ${k.ai ? '' : 'attention'}">${k.ai ? '● Ativa' : 'Sem chave'}</span></div>
    ${k.ai ? '' : `<div class="notice error">Preencha <code>OPENAI_API_KEY</code> no <code>.env</code> do servidor e reinicie o sistema.</div>`}
    <p class="desc">Vídeos do Meet: a IA lê a transcrição gerada pelo Google Meet (ou pelo transcritor local, quando instalado) e liga cada evidência ao minuto do vídeo.</p>
    <div class="row"><button id="testAi" ${k.ai ? '' : 'disabled'}>✧ Testar com uma reunião de exemplo</button></div><div id="aiResult"></div></div>
  <div class="card"><h2>Prompt geral da empresa</h2><p class="desc">Vale para todas as auditorias: o que a empresa vende, o perfil dos clientes, termos internos e o que é uma boa reunião aqui.</p><form class="form" id="aiForm" style="max-width:none">
    <textarea name="context" maxlength="10000" style="min-height:200px" placeholder="Ex.: Somos uma empresa de software de gestão para clínicas. Nossos clientes são donos de clínicas pequenas…">${esc(k.aiContext || '')}</textarea>
    <div class="row"><button class="primary">Salvar prompt</button><span class="desc">O prompt e as métricas de cada aba de auditoria ficam em <a class="link" href="#templates" data-goto="templates">Modelos e critérios</a>.</span></div></form></div>`;
}
function bindAi() {
  $('[data-goto]').onclick = e => { e.preventDefault(); go('templates'); };
  $('#aiForm').onsubmit = async e => { e.preventDefault(); try { await api('settings/ai', Object.fromEntries(new FormData(e.target))); await load(); toast('Prompt salvo.'); } catch (err) { toast(err.message); } };
  $('#testAi').onclick = async e => {
    e.target.disabled = true; $('#aiResult').innerHTML = '<p class="desc">A IA está auditando a reunião de exemplo…</p>';
    try { const r = await api('ai/test', {}); $('#aiResult').innerHTML = `<div class="notice ok">✓ IA funcionando · modelo de auditoria "${esc(r.template)}" · nota ${fmt(r.score)} · cobertura ${fmt(r.coverage)}%${r.type ? ' · tipo ' + esc(r.type) : ''}<br>${esc(r.summary)}</div>`; }
    catch (err) { $('#aiResult').innerHTML = `<p class="notice error">${esc(err.message)}</p>`; } finally { e.target.disabled = false; }
  };
}

// ---------- Google Drive
function step(n, title, done, body, optional) { return `<div class="card stepcard"><div class="cardhead"><div class="steptitle"><span class="stepnum ${done ? 'done' : ''}">${done ? '✓' : n}</span><h2>${title}</h2></div><span class="status ${done ? '' : optional ? 'mid' : 'attention'}">${done ? 'Configurado' : optional ? 'Opcional' : 'Pendente'}</span></div>${body}</div>`; }
function driveView() {
  const k = data.configured, st = data.state;
  return `<div class="notice">Siga as etapas na ordem. As credenciais ficam somente neste servidor e não aparecem no navegador depois de salvas.</div>` +
  step(1, 'Conexão com o Google Drive', k.google, `${k.oauthEmail ? `<div class="notice ok">✓ Conectado como <b>${esc(k.oauthEmail)}</b>${k.oauthBy ? ` · autorizado por ${esc(k.oauthBy)}` : ''}${k.oauthAt ? ` em ${new Date(k.oauthAt).toLocaleString('pt-BR')}` : ''}.</div><div class="row"><a class="btn" href="/oauth/start">Reconectar</a><button id="disconnect">Desconectar</button></div>`
    : k.oauthClient ? `<p>Clique no botão e autorize <b>uma única vez</b> com uma conta Google que tenha acesso à pasta das gravações. A partir daí o servidor busca as reuniões sozinho.</p><a class="btn primary" href="/oauth/start">Conectar com Google</a><p class="desc">Faça a conexão no próprio servidor, pelo endereço http://localhost (exigência do Google). Prefira uma conta da equipe em vez de pessoal.</p>`
    : '<p class="notice error">Credencial OAuth do Google não encontrada: coloque o arquivo google-oauth-client.json na pasta do sistema ou preencha GOOGLE_OAUTH_CLIENT_ID e GOOGLE_OAUTH_CLIENT_SECRET no .env.</p>'}
    ${k.serviceAccount && !k.oauthEmail ? `<p>Usando a conta de serviço <code>${esc(k.serviceAccount)}</code>.</p>` : ''}
    <details><summary>Alternativa: conta de serviço do Google Cloud</summary><p class="desc">Envie a chave JSON e compartilhe a pasta com o e-mail da conta de serviço, como Leitor.</p><form class="form" id="credForm"><label>Arquivo JSON da conta de serviço<input type="file" name="file" accept=".json,application/json" required></label><button class="primary">Enviar credencial</button></form></details>`) +
  step(2, 'Pasta principal das reuniões', !!k.folderId, `<p>${k.folderId ? `Pasta configurada: <a class="link" href="https://drive.google.com/drive/folders/${esc(k.folderId)}" target="_blank" rel="noopener">abrir no Drive ↗</a>` : 'Informe a pasta onde ficam as gravações do Meet.'}</p>
    <p class="desc">Cada subpasta é uma pessoa auditada, e o nome da pasta vira o nome da pessoa no sistema (ela aparece em Equipe e setores › Sem setor até ser distribuída). Uma subpasta chamada <b>Auditoria</b> também é lida, inclusive com <b>atalhos</b> para pastas de outras pessoas.</p>
    <pre class="mono">Reuniões gravadas\n├── Ana Souza                    ← pessoa\n│   ├── Reunião X (2026-10-30 10:00).mp4\n│   └── Reunião X (2026-10-30 10:00) - Transcrição\n├── Bruno Lima                   ← pessoa\n└── Auditoria\n    └── Outra pessoa (pasta ou atalho)</pre>
    <form class="form" id="folderForm"><label>Link da pasta principal<input name="url" required placeholder="https://drive.google.com/drive/folders/..."></label><button class="primary">Salvar pasta</button></form>`) +
  step(3, 'Cópia organizada para supervisores', !!k.mirrorUrl, `<p class="desc">Opcional: o sistema copia cada reunião para outra pasta, separada por pessoa (exige conexão com permissão de edição). Deixe em branco para desligar.</p>
    ${k.mirrorUrl ? `<div class="configline"><span>Pasta de cópias <a class="link" href="${esc(k.mirrorUrl)}" target="_blank" rel="noopener">abrir ↗</a></span><b>${st.mirrorError ? esc(st.mirrorError) : k.mirrorWrite ? 'Ativa · ' + k.mirrored + ' arquivos copiados' : 'Aguardando reconexão do Drive'}</b></div>` : ''}
    <form class="form" id="mirrorForm"><label>Link da pasta de cópias<input name="url" placeholder="https://drive.google.com/drive/folders/... (vazio = desligado)"></label><button>Salvar</button></form>`, true) +
  step(4, 'Testar e sincronizar', !!st.lastSync && !st.error, `<p class="desc">O teste confirma o acesso à pasta e lista as pessoas, sem custo de IA. Depois disso tudo é automático enquanto o servidor estiver ligado.</p>
    <div class="row"><button id="testDrive" ${k.google ? '' : 'disabled'}>Testar conexão</button><button class="primary" id="syncNow" ${k.google ? '' : 'disabled'}>↻ Sincronizar agora</button></div><div id="testResult"></div>
    ${st.running ? `<div class="notice">⟳ ${esc(st.step || 'Sincronizando…')}</div>` : ''}${st.error ? `<p class="notice error">${esc(st.error)}</p>` : ''}
    <div class="configline"><span>Arquivos encontrados na última varredura</span><b>${st.files}</b></div>
    <div class="configline"><span>Sincronização</span><b>${st.running ? 'Em andamento…' : st.lastSync ? 'Concluída em ' + new Date(st.lastSync).toLocaleString('pt-BR') : 'Ainda não executada'}</b></div>
    <div class="configline"><span>Vídeos e transcrições guardados no servidor</span><b>${size(k.storage)}</b></div>
    <div class="configline"><span>Atualização automática</span><b>Varredura a cada ${k.interval} min · alterações conferidas a cada minuto</b></div>
    <div class="configline"><span>Transcrição local de vídeos sem transcrição</span><b>${k.transcriber ? 'Ativa' : 'Não instalada (pip install faster-whisper)'}</b></div>`);
}
function bindDrive() {
  const run = async (form, fn) => { const b = form.querySelector('button'); b.disabled = true; try { await fn(); await load(); toast('Salvo com sucesso.'); } catch (e) { toast(e.message); } finally { b.disabled = false; } };
  $('#credForm').onsubmit = e => { e.preventDefault(); run(e.target, async () => api('drive/credentials', {json: await e.target.file.files[0].text()})); };
  $('#folderForm').onsubmit = e => { e.preventDefault(); run(e.target, () => api('drive/folder', {url: e.target.url.value})); };
  $('#mirrorForm').onsubmit = e => { e.preventDefault(); run(e.target, () => api('drive/mirror', {url: e.target.url.value})); };
  $('#testDrive').onclick = async e => {
    e.target.disabled = true; $('#testResult').innerHTML = '<p class="desc">Conectando ao Drive…</p>';
    try { const r = await api('drive/test', {}); $('#testResult').innerHTML = `<div class="notice ok">✓ ${esc(r.account)} acessou a pasta <a class="link" href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.folder)} ↗</a>. ${r.analysts.length} pasta(s) de pessoas: ${r.analysts.map(esc).join(', ') || 'nenhuma ainda'}.${r.looseFiles ? ` ${r.looseFiles} arquivo(s) fora das pastas serão marcados como “Sem pasta de analista”.` : ''}</div>`; }
    catch (err) { $('#testResult').innerHTML = `<p class="notice error">${esc(err.message)}</p>`; } finally { e.target.disabled = false; }
  };
  if ($('#disconnect')) $('#disconnect').onclick = async e => {
    if (!confirmTwice(e.target, 'Confirmar desconexão?')) return;
    try { await api('drive/disconnect', {}); await load(); toast('Google Drive desconectado.'); } catch (err) { toast(err.message); }
  };
  $('#syncNow').onclick = async () => { try { await api('sync', {}); toast('Sincronização iniciada.'); setTimeout(load, 1500); } catch (e) { toast(e.message); } };
}

// ---------- Usuários e acessos (administrador)
async function loadUsers() {
  try {
    const r = await api('users'); if (view !== 'users') return;
    const secName = id => sectorById(id)?.name || '';
    const sectorChecks = (selected = []) => `<div class="checks">${data.sectors.map(s => `<label><input type="checkbox" name="sectors" value="${s.id}" ${selected.includes(s.id) ? 'checked' : ''}><span class="dot" style="background:${s.color}"></span>${esc(s.name)}</label>`).join('') || '<span class="hint">Nenhum setor criado ainda (crie em Equipe e setores).</span>'}</div>`;
    $('#content').innerHTML = `<div class="card tablecard"><div class="cardhead"><div><h2>Pessoas com acesso ao painel</h2>${data.plan ? `<div class="plan-usage"><span>Plano <b>${esc(data.plan.plan || 'contratado')}</b></span><span>Supervisores <b>${data.plan.supervisors} de ${data.plan.maxSupervisors}</b></span><span>Administradores <b>${data.plan.admins} de ${data.plan.maxAdmins}</b></span></div>` : ''}<p class="desc">Administradores veem e configuram tudo. Supervisores veem apenas os setores marcados e podem criar setores e movimentar a equipe deles.</p></div><span class="tag">${r.users.length} usuários</span></div>
      <div class="tablewrap"><table><thead><tr><th>NOME / E-MAIL</th><th>PERFIL</th><th>SETORES</th><th>SITUAÇÃO</th><th></th></tr></thead><tbody>
      ${r.users.map(u => `<tr><td><div class="person">${staffAvatar(u)}<div>${esc(u.name || '—')}${u.email === r.me ? ' <span class="tag">você</span>' : ''}<small>${esc(u.email)}</small></div></div></td><td>${u.role === 'admin' ? 'Administrador' : 'Supervisor'}</td>
        <td>${u.role === 'admin' ? '<span class="desc">Todos</span>' : u.sectors.map(id => `<span class="tag gray">${esc(secName(id))}</span>`).join(' ') || '<span class="desc">Nenhum</span>'}</td>
        <td><span class="status ${u.active ? '' : 'attention'}">${u.active ? (u.pending ? 'Aguardando 1º acesso' : 'Ativo') : 'Desativado'}</span></td><td><button class="small" data-user="${esc(u.email)}">Gerenciar</button></td></tr>`).join('')}
      </tbody></table></div></div>
      <div class="card"><h2>Cadastrar usuário</h2><p class="desc">Defina uma senha inicial (mínimo de 12 caracteres) e repasse por um canal seguro: no primeiro acesso o sistema obriga a pessoa a criar a senha pessoal.</p>
      <form class="form" id="userForm"><div class="detailgrid"><label>Nome<input name="name" required maxlength="120"></label><label>E-mail<input name="email" type="email" required maxlength="254"></label></div>
      <label>Perfil<select name="role"><option value="supervisor">Supervisor (acesso aos setores marcados)</option><option value="admin">Administrador (acesso total)</option></select></label>
      <label>Setores do supervisor${sectorChecks()}</label>
      <div class="detailgrid"><label>Senha inicial<input name="password" type="password" required minlength="12" maxlength="256" autocomplete="new-password"></label><label>Confirme a senha<input name="confirm" type="password" required minlength="12" maxlength="256" autocomplete="new-password"></label></div>
      <button class="primary">＋ Cadastrar usuário</button></form></div>`;
    $('#userForm').onsubmit = async e => {
      e.preventDefault(); const f = e.target, body = Object.fromEntries(new FormData(f)); body.sectors = [...f.querySelectorAll('[name=sectors]:checked')].map(x => x.value);
      try { await api('users', body); toast('Usuário cadastrado.'); await load(); } catch (err) { toast(err.message); }
    };
    $$('[data-user]').forEach(b => b.onclick = () => {
      const u = r.users.find(x => x.email === b.dataset.user), self = u.email === r.me;
      open(`<span class="eyebrow">GERENCIAR ACESSO</span><div class="photo-edit">${staffAvatar(u, 'xl')}<div><h1>${esc(u.name || u.email)}</h1><p class="desc">${esc(u.email)}</p><label class="btn small">${CAM_ICON}Trocar foto<input type="file" id="userPhotoFile" accept="image/png,image/jpeg,image/webp" hidden></label></div></div><br>
        <form class="form" id="editUser"><label>Nome<input name="name" maxlength="120" value="${esc(u.name)}"></label>
        <label>Perfil<select name="role" ${self ? 'disabled' : ''}><option value="supervisor" ${u.role === 'supervisor' ? 'selected' : ''}>Supervisor</option><option value="admin" ${u.role === 'admin' ? 'selected' : ''}>Administrador</option></select></label>
        <label>Setores (para supervisor)${sectorChecks(u.sectors)}</label>
        <label class="checks"><label><input type="checkbox" name="active" ${u.active ? 'checked' : ''} ${self ? 'disabled' : ''}>Acesso ativo</label></label>
        <button class="primary">Salvar</button></form>
        <h3>Redefinir senha</h3><form class="form" id="resetUser"><div class="detailgrid"><label>Nova senha temporária<input name="password" type="password" required minlength="12" maxlength="256" autocomplete="new-password"></label><label>Confirme<input name="confirm" type="password" required minlength="12" maxlength="256" autocomplete="new-password"></label></div><button>Redefinir e exigir troca no próximo acesso</button></form>
        ${self ? '' : '<br><button class="danger" id="delUser">Remover usuário</button>'}`, true);
      $('#userPhotoFile').onchange = async e => { const f = e.target.files[0]; if (!f) return; try { await uploadMyPhoto(f, u.email); toast('Foto atualizada.'); closeModal(); await load(); loadUsers(); } catch (err) { toast(err.message); } };
      $('#editUser').onsubmit = async e => {
        e.preventDefault(); const f = e.target;
        const body = {email: u.email, name: f.name.value, sectors: [...f.querySelectorAll('[name=sectors]:checked')].map(x => x.value)};
        if (!self) { body.role = f.role.value; body.active = f.active.checked; }
        try { await api('users/update', body); closeModal(); await load(); toast('Acesso atualizado.'); } catch (err) { toast(err.message); }
      };
      $('#resetUser').onsubmit = async e => { e.preventDefault(); try { await api('users/reset', dict(e.target, {email: u.email})); closeModal(); toast('Senha redefinida.'); } catch (err) { toast(err.message); } };
      if ($('#delUser')) $('#delUser').onclick = async e => {
        if (!confirmTwice(e.target, 'Confirmar remoção?')) return;
        try { await api('users/delete', {email: u.email}); closeModal(); await load(); toast('Usuário removido.'); } catch (err) { toast(err.message); }
      };
    });
  } catch (e) { $('#content').innerHTML = `<p class="notice error">${esc(e.message)}</p>`; }
}
const dict = (form, extra) => Object.assign(Object.fromEntries(new FormData(form)), extra || {});

// ---------- Minha conta
function accountView() {
  return `<div class="card"><h2>Foto de perfil</h2><p class="desc">Aparece no topo do sistema, ao lado do seu nome.</p>
    <div class="photo-edit">${staffAvatar(data.me, 'xl')}<div><label class="btn small">${CAM_ICON}Escolher foto<input type="file" id="myPhoto" accept="image/png,image/jpeg,image/webp" hidden></label>${data.me.photo ? ' <button class="small danger" id="myPhotoDel">Remover</button>' : ''}<p class="desc">JPG, PNG ou WEBP de até 10 MB.</p></div></div></div>
  <div class="card"><h2>Alterar minha senha</h2><p class="desc">Após a alteração, todas as suas sessões são encerradas e você entra novamente.</p>
  <form class="form inline" id="passwordForm"><label>Senha atual<input name="current" type="password" required autocomplete="current-password"></label><label>Nova senha<input name="new" type="password" required minlength="12" maxlength="256" autocomplete="new-password"></label><label>Confirme a nova senha<input name="confirm" type="password" required minlength="12" maxlength="256" autocomplete="new-password"></label><button class="primary">Alterar senha</button></form></div>
  ${isAdmin() ? `<div class="card"><h2>Identidade do sistema</h2><p class="desc">Nome e frase exibidos no menu, na tela de login e no relatório em Excel.</p>
  <form class="form" id="brandForm"><label>Nome<input name="name" maxlength="60" value="${esc(data.brand.name)}"></label><label>Frase<input name="tagline" maxlength="120" value="${esc(data.brand.tagline)}"></label><button class="primary">Salvar identidade</button></form></div>` : ''}`;
}
function bindAccount() {
  $('#myPhoto').onchange = async e => { const f = e.target.files[0]; if (!f) return; try { await uploadMyPhoto(f); await load(); toast('Foto de perfil atualizada.'); } catch (err) { toast(err.message); } };
  if ($('#myPhotoDel')) $('#myPhotoDel').onclick = async () => { try { await api('me/photo/delete', {}); await load(); toast('Foto removida.'); } catch (err) { toast(err.message); } };
  $('#passwordForm').onsubmit = async e => { e.preventDefault(); try { const r = await api('password', dict(e.target)); toast(r.message); setTimeout(() => location.replace('/login'), 1500); } catch (err) { toast(err.message); } };
  if ($('#brandForm')) $('#brandForm').onsubmit = async e => { e.preventDefault(); try { await api('settings/brand', dict(e.target)); await load(); toast('Identidade atualizada.'); } catch (err) { toast(err.message); } };
}

// ---------- Vídeos e transcrições

// ---------- Inicialização
let dataSignature = '';
const signatureOf = d => JSON.stringify({...d, state: {...d.state, nextCheck: 0, lastSync: 0, step: 0, lastChange: 0}});
async function load(opts = {}) {
  const before = data && new Set(data.meetings.map(m => m.id));
  const fresh = await api('data'), sig = signatureOf(fresh);
  if (opts.silent && data) {
    // Nada mudou (ou a pessoa está arrastando/digitando): não redesenha a tela, só o rodapé.
    const busy = dragKind || document.activeElement?.matches?.('input,textarea,select');
    if (sig === dataSignature || busy) { data.state = fresh.state; updateFooter(); return; }
  }
  data = fresh; dataSignature = sig;
  $('#brandName').textContent = data.brand.name; $('#brandTagline').textContent = data.brand.tagline; document.title = data.brand.name;
  $('#userName').textContent = data.me.name || data.me.email; $('.userchip').dataset.initials = String(data.me.name || data.me.email).split(/[\s@.]+/).filter(Boolean).map(s => s[0]).slice(0, 2).join('').toUpperCase(); $('#userRole').textContent = data.me.role === 'admin' ? 'Administrador' : 'Supervisor';
  renderUserChip(); renderSupportBar(); updateFilters(); render();
  if (before) { const n = data.meetings.filter(m => !before.has(m.id)).length; if (n) toast(n === 1 ? '1 nova reunião chegou.' : n + ' novas reuniões chegaram.'); }
}
$$('#search,#fSector,#fSupervisor,#analyst,#fTemplate,#type,#fScore,#review,#from,#to').forEach(el => el.addEventListener('input', render));
$('#close').onclick = closeModal;
$('#themeToggle').onclick = () => window.toggleTheme();
$('#menu').onclick = () => document.body.classList.toggle('menu-open');
$('#logout').onclick = async () => { try { await api('logout', {}); location.replace('/login'); } catch (e) { toast(e.message); } };
if (location.hash.slice(1) in TITLES) view = location.hash.slice(1);
function forcePassword() {
  open(`<span class="eyebrow">PRIMEIRO ACESSO</span><h1>Crie a sua senha</h1><p class="desc">Você entrou com uma senha temporária. Defina uma senha pessoal (mínimo de 12 caracteres) e entre novamente.</p><br>
  <form class="form" id="firstPassword"><label>Senha temporária<input name="current" type="password" required autocomplete="current-password"></label><label>Nova senha<input name="new" type="password" required minlength="12" maxlength="256" autocomplete="new-password"></label><label>Confirme a nova senha<input name="confirm" type="password" required minlength="12" maxlength="256" autocomplete="new-password"></label><button class="primary">Salvar nova senha</button><p id="firstStatus" role="status" class="desc"></p></form>`, true);
  $('#close').hidden = true; $('#modal').oncancel = e => e.preventDefault();
  $('#firstPassword').onsubmit = async e => { e.preventDefault(); try { const r = await api('password', dict(e.target)); $('#firstStatus').textContent = r.message; setTimeout(() => location.replace('/login'), 1500); } catch (err) { $('#firstStatus').textContent = err.message; } };
}
api('me').then(u => {
  if (!u.email) return location.replace('/login');
  if (u.mustChange) return forcePassword();
  load().catch(e => { $('#notice').hidden = false; $('#notice').textContent = 'Não foi possível carregar o servidor: ' + e.message; });
  let tick = 0;
  // Atualiza sozinho: rápido durante a sincronização, a cada ~30 s no restante (sem atrapalhar quem está editando).
  setInterval(() => { tick++; if (!data || $('#modal').open || document.hidden) return; if (data.state.running || (tick % 8 === 0 && FILTER_VIEWS.concat('team').includes(view))) load({silent: true}).catch(() => {}); }, 4000);
}).catch(() => location.replace('/login'));
