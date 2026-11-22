// Relatórios no padrão "Relatório Espelho" (individual) e "Leitura do gestor" (equipe).
// Tudo é calculado a partir das auditorias salvas; os textos de leitura e treino vêm da IA.
const DAY = 86400000;
// Foto do analista (ou iniciais, quando não há foto).
function avatar(name, cls = '') {
  const m = memberOf(name);
  return m?.photo ? `<img class="avatar ${cls}" src="/photos/${encodeURIComponent(m.photo)}" alt="Foto de ${esc(name)}">` : `<span class="avatar ${cls}">${initials(name)}</span>`;
}
// Excel individual do analista, no período e agrupamento escolhidos.
async function exportPerson(name, from, to, grain, btn) {
  const old = btn?.textContent; if (btn) { btn.disabled = true; btn.textContent = 'Gerando…'; }
  try {
    const r = await fetch('/api/export/analyst', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({name, from, to, grain})});
    if (!r.ok) throw Error((await r.json().catch(() => ({}))).error || 'Não foi possível gerar o Excel.');
    const blob = await r.blob(), a = document.createElement('a');
    a.href = URL.createObjectURL(blob); a.download = (r.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/)?.[1] || 'espelho.xlsx';
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    toast('Excel de ' + name + ' gerado.');
  } catch (e) { toast(e.message); } finally { if (btn) { btn.disabled = false; btn.textContent = old; } }
}
function periodRange(preset) {
  const iso = d => d.toISOString().slice(0, 10), now = new Date(), ago = n => iso(new Date(now.getTime() - n * DAY));
  return {all: ['', ''], d7: [ago(6), iso(now)], d30: [ago(29), iso(now)], d90: [ago(89), iso(now)], month: [iso(now).slice(0, 8) + '01', iso(now)], year: [iso(now).slice(0, 5) + '01-01', iso(now)]}[preset] || null;
}
function bindPersonExport(name) {
  const sel = $('#pxPeriod'), custom = () => { const c = sel.value === 'custom'; $('#pxFrom').hidden = !c; $('#pxTo').hidden = !c; };
  sel.onchange = custom; custom();
  $('#pxExcel').onclick = e => {
    const range = sel.value === 'custom' ? [$('#pxFrom').value, $('#pxTo').value] : periodRange(sel.value);
    exportPerson(name, range[0], range[1], $('#pxGrain').value, e.target);
  };
}
const BANDS = [[8, 'Alta performance', ''], [6, 'No caminho', 'mid'], [0, 'Atenção', 'attention']];
const bandOf = n => n == null ? ['Não avaliável', 'mid'] : (BANDS.find(b => n >= b[0]) || BANDS[2]).slice(1);
const bandTag = n => `<span class="status ${bandOf(n)[1]}">${bandOf(n)[0]}</span>`;
const pct = n => n == null ? '—' : Math.round(n) + '%';
const num2 = n => n == null ? '—' : Number(n).toLocaleString('pt-BR', {minimumFractionDigits: 2, maximumFractionDigits: 2});
const audited = ms => ms.filter(m => m.status === 'Auditada' && m.score != null);
const cname = c => c.name || c.id;
const dayOf = d => new Date(d + 'T12:00:00').getTime();
const shortDate = d => d ? d.slice(8, 10) + '/' + d.slice(5, 7) : '—';
const monthName = k => ['Jan', 'Fev', 'Mar', 'Abr', 'Mai', 'Jun', 'Jul', 'Ago', 'Set', 'Out', 'Nov', 'Dez'][+k.slice(5, 7) - 1] + '/' + k.slice(2, 4);

// Nota ponderada de um conjunto de critérios (com um critério opcionalmente forçado para 2).
function weighted(criteria, force) {
  let n = 0, d = 0;
  for (const c of criteria || []) { const s = force && cname(c) === force ? 2 : c.score; if (s != null) { n += s / 2 * (c.weight || 1); d += c.weight || 1; } }
  return d ? n / d * 10 : null;
}
// Grupos de critérios ("pilares"): peso, nota 0-10, pontos ganhos e perdidos, critério que mais pesou.
function pillarStats(ms) {
  const list = audited(ms).filter(m => m.criteria?.length), g = {};
  for (const m of list) {
    const total = m.criteria.reduce((s, c) => s + (c.weight || 0), 0) || 1;
    for (const c of m.criteria) {
      const x = (g[c.group || 'Geral'] ??= {name: c.group || 'Geral', share: 0, num: 0, den: 0, crit: {}});
      x.share += (c.weight || 0) / total;
      if (c.score != null) { x.num += c.score / 2 * (c.weight || 1); x.den += c.weight || 1; }
      (x.crit[cname(c)] ??= []).push(c);
    }
  }
  return Object.values(g).map(x => {
    const share = x.share / list.length, score = x.den ? x.num / x.den * 10 : null, max = share * 10, gained = score == null ? null : score * share;
    const worst = Object.entries(x.crit).map(([name, cs]) => ({name, avg: mean(cs.filter(c => c.score != null).map(c => c.score)), last: [...cs].reverse().find(c => c.reason)}))
      .filter(w => w.avg != null).sort((a, b) => a.avg - b.avg)[0];
    return {name: x.name, share, score, max, gained, lost: gained == null ? null : max - gained, worst};
  });
}
function criteriaAvg(ms) {
  const acc = {};
  for (const m of audited(ms)) for (const c of m.criteria || []) if (c.score != null) (acc[cname(c)] ??= []).push(c.score);
  return Object.entries(acc).map(([name, v]) => ({name, avg: mean(v), n: v.length})).sort((a, b) => a.avg - b.avg);
}
function potential(ms) {
  const weakest = criteriaAvg(ms)[0];
  if (!weakest || weakest.avg >= 2) return null;
  return {score: mean(audited(ms).map(m => weighted(m.criteria, weakest.name)).filter(v => v != null)), criterion: weakest.name, avg: weakest.avg};
}
function lastDate(ms) { return ms.map(m => m.date).filter(Boolean).sort().pop(); }
function windowOf(ms, end, from, to) { const e = dayOf(end); return ms.filter(m => m.date && e - dayOf(m.date) >= from * DAY && e - dayOf(m.date) < to * DAY); }
const weekScore = (ms, end, back = 0) => mean(audited(windowOf(ms, end, back * 7, back * 7 + 7)).map(m => m.score));
function weekStart(d) { const t = new Date(d + 'T12:00:00'); t.setDate(t.getDate() - ((t.getDay() + 6) % 7)); return t.toISOString().slice(0, 10); }
function startHour(m) { const x = String(m.title + ' ' + (m.path || '')).match(/\d{4}[-\/_.]\d{2}[-\/_.]\d{2}[ _T]+(\d{2})[:h_]\d{2}/); return x ? +x[1] : null; }
function delta(now, before) {
  if (now == null || before == null) return '<span class="delta">■ —</span>';
  const d = now - before, cls = d > 0.05 ? 'up' : d < -0.05 ? 'down' : '';
  return `<span class="delta ${cls}">${d > 0.05 ? '▲' : d < -0.05 ? '▼' : '■'} ${fmt(Math.abs(d))}</span>`;
}

// Gráfico com as faixas (Atenção / No caminho / Alta performance) e várias séries.
function bandChart(labels, series, note) {
  if (!labels.length) return '<div class="empty">A evolução aparecerá após as primeiras auditorias.</div>';
  const W = 620, x = i => 40 + i * 550 / Math.max(labels.length - 1, 1), y = v => 170 - v * 15;
  const line = s => s.values.map((v, i) => v == null ? null : `${x(i)},${y(v)}`).filter(Boolean).join(' ');
  return `<svg class="chart" viewBox="0 0 ${W} 205" role="img" aria-label="Evolução da nota">
    <rect class="zone-bad" x="40" y="${y(6)}" width="550" height="${y(0) - y(6)}"/><rect class="zone-mid" x="40" y="${y(8)}" width="550" height="${y(6) - y(8)}"/><rect class="zone-ok" x="40" y="${y(10)}" width="550" height="${y(8) - y(10)}"/>
    <text class="zone-label" x="586" y="${y(10) + 12}" text-anchor="end">Alta performance</text><text class="zone-label" x="586" y="${y(8) + 12}" text-anchor="end">No caminho</text><text class="zone-label" x="586" y="${y(0) - 5}" text-anchor="end">Atenção</text>
    ${[0, 2, 4, 6, 8, 10].map(v => `<text x="14" y="${y(v) + 4}">${v}</text>`).join('')}
    ${series.map(s => `<polyline class="${s.cls}" points="${line(s)}"/>${s.dots ? s.values.map((v, i) => v == null ? '' : `<circle class="pt" cx="${x(i)}" cy="${y(v)}" r="3.5"><title>${labels[i]}: ${fmt(v)}</title></circle>`).join('') : ''}`).join('')}
    ${labels.map((l, i) => labels.length <= 10 || i % Math.ceil(labels.length / 9) === 0 ? `<text x="${x(i) - 13}" y="198">${l}</text>` : '').join('')}
  </svg><div class="legend">${series.map(s => `<span><i class="sw ${s.cls}"></i>${esc(s.name)}</span>`).join('')}${note ? `<span>${note}</span>` : ''}</div>`;
}
function weeklySeries(ms, people) {
  const weeks = [...new Set(audited(ms).map(m => weekStart(m.date)))].sort();
  const team = weeks.map(w => mean(audited(ms).filter(m => weekStart(m.date) === w).map(m => m.score)));
  if (!people) return {labels: weeks.map(shortDate), series: [{name: 'Nota da semana', cls: 'line', values: team, dots: true}]};
  const per = weeks.map(w => (people.map(p => mean(audited(ms).filter(m => m.analyst === p && weekStart(m.date) === w).map(m => m.score))).filter(v => v != null)));
  return {labels: weeks.map(shortDate), series: [
    {name: 'Nota da semana (média)', cls: 'line', values: team, dots: true},
    {name: 'Melhor analista', cls: 'best', values: per.map(v => v.length ? Math.max(...v) : null)},
    {name: 'Pior analista', cls: 'worst', values: per.map(v => v.length ? Math.min(...v) : null)}]};
}
function monthRows(ms) {
  const months = [...new Set(ms.filter(m => m.date).map(m => m.date.slice(0, 7)))].sort();
  return months.map(k => { const mm = ms.filter(m => (m.date || '').startsWith(k)); return {k, all: mm, done: audited(mm), score: mean(audited(mm).map(m => m.score))}; });
}
// PDF: abre a impressão do navegador só com o relatório (escolha "Salvar como PDF"). O título vira o nome do arquivo.
function printHtml(html, title) {
  const old = document.title; if (title) document.title = title;
  $('#printArea').innerHTML = `<div class="print-brand"><b>${esc(data.brand.name)}</b><span>${esc(data.brand.tagline)} · gerado em ${new Date().toLocaleString('pt-BR')}</span></div>` + html;
  document.body.classList.add('printing');
  setTimeout(() => { window.print(); document.body.classList.remove('printing'); document.title = old; }, 80);
}

// ---------------------------------------------------------------- Relatório Espelho individual
function coachingRows(ms) {
  const good = [], bad = [], seenG = new Set(), seenB = new Set();
  for (const m of audited(ms).sort((a, b) => (b.date || '').localeCompare(a.date || ''))) for (const c of m.criteria || []) {
    const where = m.client || m.title;
    if (c.score === 2 && c.evidence && !seenG.has(cname(c))) { seenG.add(cname(c)); good.push({c, m, where}); }
    if ((c.score === 0 || c.score === 1) && (c.evidence || c.suggestion) && !seenB.has(cname(c))) { seenB.add(cname(c)); bad.push({c, m, where}); }
  }
  return {good: good.slice(0, 8), bad: bad.slice(0, 8)};
}
const sayText = s => String(s || '').replace(/^\s*diga:\s*/i, '');
function pillarTable(stats, label) {
  const total = stats.reduce((s, x) => s + (x.gained || 0), 0), max = stats.reduce((s, x) => s + x.max, 0);
  return `<div class="tablewrap"><table class="report"><thead><tr><th>GRUPO</th><th>PESO</th><th>NOTA (0–10)</th><th>PONTOS GANHOS</th><th>PERDIDOS</th><th>${label}</th></tr></thead><tbody>
    ${stats.map(x => `<tr><td><b>${esc(x.name)}</b></td><td>${pct(x.share * 100)}</td><td><b>${fmt(x.score)}</b></td><td>${num2(x.gained)} / ${num2(x.max)}</td><td class="lost">${num2(x.lost)}</td>
      <td>${x.worst ? `Mais perdeu em <b>${esc(x.worst.name)}</b> (${num2(x.worst.avg)}/2)${x.worst.last?.reason ? ': ' + esc(x.worst.last.reason) : ''}` : 'Sem critérios avaliáveis'}</td></tr>`).join('')}
    <tr class="total"><td>Total</td><td></td><td></td><td><b>${num2(total)} / ${num2(max)}</b></td><td class="lost">${num2(max - total)}</td><td></td></tr></tbody></table></div>`;
}
function matrix(ms) {
  const done = audited(ms);
  const counts = {}; done.forEach(m => counts[m.templateId] = (counts[m.templateId] || 0) + 1);
  const tid = Object.entries(counts).sort((a, b) => b[1] - a[1])[0]?.[0];
  const cols = done.filter(m => m.templateId === tid).sort((a, b) => (b.date || '').localeCompare(a.date || '')).slice(0, 6).reverse();
  if (!cols.length) return '';
  const names = [...new Set(cols.flatMap(m => m.criteria.map(cname)))];
  const cell = (m, n) => m.criteria.find(c => cname(c) === n)?.score;
  const foot = m => { const ev = m.criteria.filter(c => c.score != null), pts = ev.reduce((s, c) => s + c.score, 0); return ev.length ? `${pts}/${ev.length * 2} · ${Math.round(pts / ev.length / 2 * 100)}%` : '—'; };
  return `<h3><span class="secnum">6</span> Análise por reunião <small>· ${esc(cols[0].templateName || '')}</small></h3><div class="tablewrap"><table class="report matrix"><thead><tr><th>CRITÉRIO</th>${cols.map(m => `<th title="${esc(m.title)}">${esc((m.client || m.title).slice(0, 18))}<small>${shortDate(m.date)}</small></th>`).join('')}<th>MÉDIA</th></tr></thead><tbody>
    ${names.map((n, i) => { const v = cols.map(m => cell(m, n)), a = mean(v.filter(x => x != null)); return `<tr><td>${i + 1}. ${esc(n)}</td>${v.map(x => `<td class="${x == null ? 'na' : ''}">${x == null ? 'N/A' : x}</td>`).join('')}<td class="${a != null && a < 1 ? 'lost' : ''}"><b>${num2(a)}</b></td></tr>`; }).join('')}
    <tr class="total"><td>Nota da reunião</td>${cols.map(m => `<td>${foot(m)}</td>`).join('')}<td></td></tr></tbody></table></div><p class="desc">0 = ausente · 1 = parcial · 2 = completo · N/A = não se aplica. A nota de 0 a 10 de cada reunião considera os pesos dos critérios.</p>`;
}
function meetingCards(ms) {
  return audited(ms).sort((a, b) => (b.date || '').localeCompare(a.date || '')).slice(0, 3).map(m => {
    const good = (m.criteria || []).filter(c => c.score === 2 && c.evidence).slice(0, 3), bad = (m.criteria || []).filter(c => c.score != null && c.score < 2).slice(0, 3);
    return `<div class="card coach"><div class="cardhead"><div><h2>${esc(m.client || m.title)}</h2><p class="desc">${esc(m.date)} · ${esc(m.type || m.templateName || '')} · ${esc(m.title)}</p></div><div class="bigpct ${scoreClass(m.score)}">${pct(m.score * 10)}<small>${fmt(m.score)} / 10</small></div></div>
      <div class="detailgrid"><div><div class="coach-label ok">REPITA ISSO</div>${good.map(c => `<p><b>${esc(cname(c))}</b><br><i>“${esc(c.evidence)}”</i></p>`).join('') || '<p class="desc">—</p>'}</div>
      <div><div class="coach-label bad">DA PRÓXIMA VEZ, DIGA ASSIM</div>${bad.map(c => `<p><b>${esc(cname(c))}</b>${c.evidence ? `<br><i>“${esc(c.evidence)}”</i>` : ''}${c.suggestion ? `<span class="say"><b>Diga:</b> ${esc(sayText(c.suggestion))}</span>` : ''}</p>`).join('') || '<p class="desc">Sem pontos de melhoria nesta reunião.</p>'}</div></div>
      <button class="small" data-meeting="${esc(m.id)}">Abrir auditoria completa ↗</button></div>`;
  }).join('');
}
function espelho(name) {
  const ms = data.meetings.filter(m => m.analyst === name), done = audited(ms), s = sectorOf(name), r = data.reports?.[name] || {};
  const end = lastDate(done) || lastDate(ms), last = done.filter(m => m.date === end);
  const lastScore = mean(last.map(m => m.score)), week = end ? weekScore(ms, end) : null, prev = end ? weekScore(ms, end, 1) : null, general = mean(done.map(m => m.score)), pot = potential(ms);
  const peers = data.members.filter(m => (m.sector_id || '') === (memberOf(name)?.sector_id || '')).map(m => m.name);
  const ranks = peers.map(p => ({p, v: end ? weekScore(data.meetings.filter(m => m.analyst === p), end) : null})).filter(x => x.v != null).sort((a, b) => b.v - a.v);
  const rank = ranks.findIndex(x => x.p === name) + 1;
  const statsLast = pillarStats(last), statsAll = pillarStats(ms), worstAll = [...statsAll].filter(x => x.lost != null).sort((a, b) => b.lost - a.lost)[0];
  const {good, bad} = coachingRows(ms), crit = criteriaAvg(ms), best = crit[crit.length - 1], months = monthRows(ms), groupsNames = statsAll.map(x => x.name);
  const ws = weeklySeries(ms);
  const mission = r.mission || done.sort((a, b) => (b.date || '').localeCompare(a.date || ''))[0]?.focus;
  const first = lastDate([...ms].sort((a, b) => (a.date || '').localeCompare(b.date || '')).slice(0, 1)) || '';
  const html = `<div class="report-head"><div class="report-person">${avatar(name, 'xl')}<div><span class="eyebrow">RELATÓRIO ESPELHO</span><h1>${esc(name)}</h1><p class="desc">${esc(memberOf(name)?.title || 'Analista')} · <span class="dot" style="background:${s?.color || 'var(--faint)'}"></span>${esc(s?.name || 'Sem setor')}${s?.supervisors?.length ? ' · Gestão: ' + s.supervisors.map(userName).map(esc).join(', ') : ''}</p></div></div>
    <div class="report-meta">Última reunião: <b>${end ? new Date(end + 'T12:00').toLocaleDateString('pt-BR') : '—'}</b><br>Histórico desde ${first ? new Date(first + 'T12:00').toLocaleDateString('pt-BR') : '—'}<div class="noprint export-box"><button class="primary small" id="printEspelho">↓ PDF do analista</button></div></div></div>
  <div class="scorecards"><div class="scorecard main"><small>NOTA DA ÚLTIMA REUNIÃO · ${shortDate(end)}</small><strong>${fmt(lastScore)}</strong>${bandTag(lastScore)}</div>
    <div class="scorecard"><small>NOTA DA SEMANA</small><strong>${fmt(week)}</strong>${bandTag(week)}<p>${delta(week, prev)} vs semana anterior${rank ? ` · ${rank}º de ${ranks.length} no setor` : ''}</p></div>
    <div class="scorecard"><small>NOTA GERAL · ${done.length} REUNIÕES</small><strong>${fmt(general)}</strong>${bandTag(general)}</div>
    <div class="scorecard"><small>POTENCIAL</small><strong>${fmt(pot?.score)}</strong><p>${pot ? `com nota 2 em <b>${esc(pot.criterion)}</b> em toda reunião` : 'Sem ponto fraco claro'}</p></div></div>
  ${statsLast.length ? `<h3>Por que ${fmt(lastScore)} em ${shortDate(end)}</h3>${pillarTable(statsLast, 'O QUE ACONTECEU')}` : ''}
  ${worstAll ? `<div class="callout"><b>Onde mais pesou:</b> ${esc(worstAll.name)} (perdeu ${num2(worstAll.lost)} de ${num2(worstAll.max)} pontos)${worstAll.worst ? `, principalmente em <b>${esc(worstAll.worst.name)}</b>` : ''}.${best ? ` O ponto forte é <b>${esc(best.name)}</b> (${num2(best.avg)}/2).` : ''}</div>` : ''}
  ${statsAll.length ? `<h3>Nota geral — ${done.length} reuniões auditadas</h3>${pillarTable(statsAll, 'BASE DO PERÍODO')}` : ''}
  ${pot ? `<div class="callout"><b>Potencial:</b> com nota 2 em “${esc(pot.criterion)}” (hoje ${num2(pot.avg)}/2) em toda reunião, a nota geral vai de ${fmt(general)} para ${fmt(pot.score)}.</div>` : ''}
  <h3>Evolução da nota</h3><div class="card">${bandChart(ws.labels, ws.series, 'Faixas: 8+ Alta performance · 6–7,9 No caminho · até 5,9 Atenção')}
    <div class="tablewrap"><table class="report"><thead><tr><th>MÊS</th><th>REUNIÕES</th><th>AUDITADAS</th>${groupsNames.map(g => `<th>${esc(g.toUpperCase())}</th>`).join('')}<th>NOTA</th></tr></thead><tbody>
    ${months.map(mo => { const st = pillarStats(mo.all); return `<tr><td>${monthName(mo.k)}</td><td>${mo.all.length}</td><td>${mo.done.length}</td>${groupsNames.map(g => `<td>${fmt(st.find(x => x.name === g)?.score)}</td>`).join('')}<td><b>${fmt(mo.score)}</b></td></tr>`; }).join('')}</tbody></table></div>
    ${r.trend ? `<div class="callout"><b>Leitura da evolução:</b> ${esc(r.trend)}.${r.patterns?.length ? ' ' + r.patterns.map(esc).join(' ') : ''}</div>` : ''}</div>
  <h3><span class="secnum">1</span> Leitura do gestor</h3>
  ${r.error ? `<p class="notice error">${esc(r.error)}</p>` : ''}
  <div class="reading">${esc(r.managerReading || r.summary || 'A leitura será gerada pela IA assim que houver reuniões auditadas.')}${mission ? `<p><b>Missão: ${esc(mission)}</b></p>` : ''}<small>— Leitura gerada pela IA a partir das auditorias${r.generatedAt ? ' · ' + new Date(r.generatedAt).toLocaleDateString('pt-BR') : ''}. Valide com a supervisão.</small>
    <div class="noprint"><button class="small" id="refreshReport">↻ Atualizar leitura da IA</button></div></div>
  <div class="minikpis">${[[ms.length, 'reuniões no período'], [done.length, 'auditadas'], [pct(mean(done.map(m => m.coverage))), 'cobertura média'], [ms.filter(m => m.review === 'Revisada').length + '/' + done.length, 'revisadas pela supervisão'], [ms.filter(m => m.stage === 'risco').length, 'em risco e atenção'], [esc(r.trend || '—'), 'tendência']].map(([a, b]) => `<div><strong>${a}</strong><small>${b}</small></div>`).join('')}</div>
  <h3 class="ok-title">✔ O que foi bom — continue usando</h3>
  <div class="tablewrap"><table class="report"><thead><tr><th>TÉCNICA</th><th>FRASE QUE VOCÊ USOU</th><th>REUNIÃO</th></tr></thead><tbody>${good.map(g => `<tr><td><b>${esc(cname(g.c))}</b></td><td>“${esc(g.c.evidence)}”</td><td>${esc(g.where)}</td></tr>`).join('') || '<tr><td colspan="3" class="empty">Ainda sem evidências de nota máxima.</td></tr>'}</tbody></table></div>
  <h3 class="bad-title">✖ O que precisa melhorar — o que você disse e o que dizer da próxima vez</h3>
  <div class="tablewrap"><table class="report"><thead><tr><th>SITUAÇÃO</th><th>O QUE VOCÊ DISSE</th><th>DA PRÓXIMA VEZ, DIGA</th></tr></thead><tbody>${bad.map(b => `<tr><td><b>${esc(cname(b.c))}</b><small>${esc(b.where)}</small></td><td>${b.c.evidence ? `“${esc(b.c.evidence)}”` : `<span class="desc">${esc(b.c.reason || '')}</span>`}</td><td>${esc(sayText(b.c.suggestion)) || '—'}</td></tr>`).join('') || '<tr><td colspan="3" class="empty">Nenhum ponto de melhoria com evidência.</td></tr>'}</tbody></table></div>
  ${matrix(ms)}
  ${meetingCards(ms)}
  <h3><span class="secnum">7</span> Consolidado</h3><div class="detailgrid"><div class="callout bad"><b>Padrões negativos</b>${list([...(r.improvements || []), ...(r.patterns || [])].slice(0, 6), '•') || '<p class="desc">—</p>'}</div><div class="callout ok"><b>Padrões positivos</b>${list((r.strengths || []).slice(0, 6), '•') || '<p class="desc">—</p>'}</div></div>
  <h3><span class="secnum">8</span> Plano de treino</h3><div class="card plan">
    ${pot ? `<p><b>O ponto que mais custou:</b> ${esc(pot.criterion)} (${num2(pot.avg)}/2 na média).</p>` : ''}${best ? `<p><b>O ponto forte para repetir:</b> ${esc(best.name)} (${num2(best.avg)}/2).</p>` : ''}
    ${r.drill ? `<p><b>Treino recomendado:</b> ${esc(r.drill)}</p>` : ''}${r.modelPhrase ? `<div class="say">“${esc(r.modelPhrase)}”</div>` : ''}
    ${mission ? `<div class="mission">Uma única prioridade: ${esc(mission)}</div>` : ''}
    ${(r.plan || []).map(p => `<div class="action"><span class="tag">PRIORIDADE ${esc(p.priority)}</span><h3>${esc(p.action)}</h3><p>${esc(p.how)}</p><small>Como medir: ${esc(p.indicator)}</small></div>`).join('')}
    ${r.managerNotes?.length ? `<h3>Orientações para a gestão</h3>${list(r.managerNotes, '→')}` : ''}</div>
  <h3><span class="secnum">9</span> Histórico de feedbacks</h3>${feedbackHistory(ms)}
  <h3><span class="secnum">10</span> Auditorias e qualidade</h3><p class="desc noprint">Marque o que já foi revisado pela supervisão, registre feedbacks, refaça a auditoria com a IA ou desconsidere uma nota mal avaliada (reunião de teste, cliente desrespeitoso…).</p>${auditTable(ms)}`;
  return html;
}

// ---------------------------------------------------------------- Leitura do gestor (equipe)
function teamKey() { const s = $('#fSector').value; return s && s !== '_none' ? 'sector:' + s : isAdmin() ? 'all' : 'sup:' + data.me.email; }
function leituraView(ms) {
  const done = audited(ms), people = [...new Set(ms.map(m => m.analyst))], end = lastDate(done) || lastDate(ms), ai = data.teamReports?.[teamKey()] || {};
  const teamWeek = end ? weekScore(ms, end) : null, teamPrev = end ? weekScore(ms, end, 1) : null, general = mean(done.map(m => m.score));
  const groupsNames = pillarStats(ms).map(x => x.name);
  const rows = people.map(p => {
    const pm = ms.filter(m => m.analyst === p), pd = audited(pm), score = mean(pd.map(m => m.score));
    return {p, pm, pd, score, week: end ? weekScore(pm, end) : null, prev: end ? weekScore(pm, end, 1) : null, stats: pillarStats(pm), weakest: criteriaAvg(pm)[0]};
  }).sort((a, b) => (b.score ?? -1) - (a.score ?? -1));
  const crit = {};
  for (const r of rows) for (const c of criteriaAvg(r.pm)) (crit[c.name] ??= []).push(c.avg);
  const critList = Object.entries(crit).map(([name, v]) => ({name, avg: mean(v), below: v.filter(x => x < 1).length, n: v.length})).sort((a, b) => a.avg - b.avg);
  const bandCount = list => BANDS.map(b => list.filter(x => x != null && bandOf(x)[0] === b[1]).length);
  const ws = weeklySeries(ms, people), months = monthRows(ms);
  const hours = {}; done.forEach(m => { const h = startHour(m); if (h != null) (hours[h] ??= []).push(m.score); });
  const types = {}; done.forEach(m => (types[m.type || 'Sem tipo'] ??= []).push(m.score));
  const aiPeople = Object.fromEntries((ai.people || []).map(x => [x.name, x.training]));
  const scope = $('#fSector').value ? ($('#fSector').selectedOptions[0]?.textContent || '') : (isAdmin() ? 'Todas as equipes' : 'Meus setores');
  return `<div class="report-head"><div><span class="eyebrow">LEITURA DO GESTOR</span><h1>${esc(scope)}</h1><p class="desc">${people.length} analistas · ${done.length} reuniões auditadas${end ? ' · última em ' + new Date(end + 'T12:00').toLocaleDateString('pt-BR') : ''} · use os filtros do topo para escolher setor e período</p></div>
    <div class="report-meta noprint"><button class="primary small" id="teamAi">✧ ${ai.generatedAt ? 'Atualizar' : 'Gerar'} leitura da IA</button> <button class="small" id="printTeam">⎙ Imprimir / PDF</button></div></div>
  <div class="scorecards six">${[
    [fmt(general), 'nota da equipe', `${delta(teamWeek, teamPrev)} semana · ${bandOf(general)[0]}`],
    [done.length, 'reuniões auditadas', `${ms.length} na seleção`],
    [people.length, 'analistas', `${bandCount(rows.map(r => r.score)).join(' · ')} por faixa`],
    [pct(mean(done.map(m => m.coverage))), 'cobertura média', 'critérios avaliáveis'],
    [ms.filter(m => m.stage === 'risco').length, 'em risco e atenção', 'nota abaixo de ' + fmt(data.attention)],
    [pct(done.length ? ms.filter(m => m.review === 'Revisada').length / done.length * 100 : null), 'revisadas', 'pela supervisão']].map(([a, b, c], i) => `<div class="scorecard ${i ? '' : 'main'}"><strong>${a}</strong><small>${b}</small><p>${c}</p></div>`).join('')}</div>
  <div class="reading">${ai.error ? `<p class="notice error">${esc(ai.error)}</p>` : ''}${esc(ai.reading || 'Clique em "Gerar leitura da IA" para receber a leitura do gestor com a prioridade da semana. Os indicadores abaixo já estão atualizados.')}${ai.priority ? `<p><b>Prioridade da semana: ${esc(ai.priority)}</b></p>` : ''}${ai.generatedAt ? `<small>— Gerada pela IA em ${new Date(ai.generatedAt).toLocaleString('pt-BR')}</small>` : ''}</div>
  <h3><span class="secnum">1</span> Ranking dos analistas</h3>
  <div class="tablewrap"><table class="report"><thead><tr><th>#</th><th>ANALISTA</th><th>NOTA</th><th>FAIXA</th><th>VS SEM. ANT.</th>${groupsNames.map(g => `<th>${esc(g.toUpperCase())}</th>`).join('')}<th>REUNIÕES</th><th>REVISADAS</th></tr></thead><tbody>
  ${rows.map((r, i) => `<tr><td><span class="rank r${i + 1}">${i + 1}</span></td><td><div class="person">${avatar(r.p)}<div><button class="linkbtn" data-person="${esc(r.p)}">${esc(r.p)}</button><small>${esc(sectorOf(r.p)?.name || 'Sem setor')}</small></div></div></td><td><b>${fmt(r.score)}</b></td><td>${bandTag(r.score)}</td><td>${delta(r.week, r.prev)}</td>
    ${groupsNames.map(g => `<td>${fmt(r.stats.find(x => x.name === g)?.score)}</td>`).join('')}<td>${r.pd.length}/${r.pm.length}</td><td>${pct(r.pd.length ? r.pm.filter(m => m.review === 'Revisada').length / r.pd.length * 100 : null)}</td></tr>`).join('') || `<tr><td colspan="${7 + groupsNames.length}" class="empty">Sem reuniões na seleção.</td></tr>`}
  </tbody></table></div><p class="desc">Nota = 10 × soma(peso × nota ÷ 2) ÷ soma dos pesos avaliáveis · Faixas: 8,0+ Alta performance · 6,0–7,9 No caminho · até 5,9 Atenção.</p>
  <div class="grid"><div><h3><span class="secnum">2</span> Ranking de pontos de melhoria</h3><div class="tablewrap"><table class="report"><thead><tr><th>#</th><th>CRITÉRIO</th><th>MÉDIA DA EQUIPE</th><th>ABAIXO DE 1,0</th></tr></thead><tbody>
    ${critList.slice(0, 5).map((c, i) => `<tr><td>${i + 1}</td><td><b>${esc(c.name)}</b></td><td><b>${num2(c.avg)}</b> / 2 <span class="minibar"><i style="width:${c.avg / 2 * 100}%"></i></span></td><td>${c.below} de ${c.n}</td></tr>`).join('') || '<tr><td colspan="4" class="empty">—</td></tr>'}</tbody></table></div></div>
    <div><h3><span class="secnum">3</span> Onde a equipe está acertando</h3>${[...critList].reverse().slice(0, 4).map(c => `<div class="strong-row"><b>${num2(c.avg)}</b>${esc(c.name)}</div>`).join('') || '<p class="desc">—</p>'}<p class="desc">Média da equipe por critério (0 a 2). Use como modelo nos treinos.</p></div></div>
  <h3><span class="secnum">4</span> Evolução da equipe</h3><div class="card">${bandChart(ws.labels, ws.series, 'A distância entre o melhor e o pior mostra o quanto a equipe está desigual')}
    <div class="tablewrap"><table class="report"><thead><tr><th>MÊS</th><th>NOTA DA EQUIPE</th><th>REUNIÕES</th><th>AUDITADAS</th><th>ANALISTAS: ALTA · NO CAMINHO · ATENÇÃO</th></tr></thead><tbody>
    ${months.map(mo => { const per = people.map(p => mean(mo.done.filter(m => m.analyst === p).map(m => m.score))); const [a, b, c] = bandCount(per); return `<tr><td>${monthName(mo.k)}</td><td><b>${fmt(mo.score)}</b></td><td>${mo.all.length}</td><td>${mo.done.length}</td><td><span class="status">${a}</span> <span class="status mid">${b}</span> <span class="status attention">${c}</span></td></tr>`; }).join('')}</tbody></table></div></div>
  <div class="grid"><div><h3><span class="secnum">5</span> Treinamento em grupo</h3><div class="card">${(ai.groupTraining || []).map((g, i) => `<p><b>${i + 1}. ${esc(g.title)}</b> — ${esc(g.how)}</p>${g.phrase ? `<div class="say">“${esc(g.phrase)}”</div>` : ''}`).join('') || critList.slice(0, 3).map((c, i) => `<p><b>${i + 1}. ${esc(c.name)}</b> (média ${num2(c.avg)}): roleplay em duplas com situações reais das reuniões auditadas.</p>`).join('') || '<p class="desc">—</p>'}</div></div>
    <div><h3>Por tipo de reunião</h3><div class="card">${Object.entries(types).map(([t, v]) => `<div class="barrow"><div><span>${esc(t)} <small>· ${v.length} reuniões</small></span><b>${fmt(mean(v))}</b></div><div class="track"><i style="width:${mean(v) * 10}%"></i></div></div>`).join('') || '<p class="desc">—</p>'}</div></div></div>
  <h3><span class="secnum">6</span> Treinamento indicado por analista</h3>
  <div class="tablewrap"><table class="report"><thead><tr><th>ANALISTA (NOTA)</th><th>ERRO QUE MAIS CUSTOU</th><th>TREINO RECOMENDADO</th></tr></thead><tbody>
  ${rows.filter(r => r.pd.length).map(r => { const rep = data.reports?.[r.p] || {}; return `<tr><td><b>${esc(r.p)}</b> <span class="score ${scoreClass(r.score)}">${fmt(r.score)}</span></td><td>${r.weakest ? `${esc(r.weakest.name)} (${num2(r.weakest.avg)})` : '—'}</td><td>${esc(aiPeople[r.p] || rep.drill || rep.mission || rep.plan?.[0]?.action || 'Gere a leitura da IA para receber o treino indicado.')}</td></tr>`; }).join('') || '<tr><td colspan="3" class="empty">—</td></tr>'}</tbody></table></div>
  ${Object.keys(hours).length ? `<h3><span class="secnum">7</span> Blocos de horário — nota média por horário de início</h3><div class="hours">${Object.entries(hours).sort((a, b) => a[0] - b[0]).map(([h, v]) => { const a = mean(v); return `<div class="hour"><b>${fmt(a)}</b><div class="hbar"><i class="${scoreClass(a)}" style="height:${a * 10}%"></i></div><span>${String(h).padStart(2, '0')}h</span><small>${v.length} reun.</small></div>`; }).join('')}</div>` : ''}`;
}
function bindLeitura() {
  $('#teamAi').onclick = async e => {
    e.target.disabled = true; e.target.textContent = 'A IA está lendo a equipe…';
    const s = $('#fSector').value;
    try { await api('team-report', {sectorId: s && s !== '_none' ? s : null}); await load(); toast('Leitura da equipe atualizada.'); }
    catch (err) { toast(err.message); e.target.disabled = false; e.target.textContent = '✧ Gerar leitura da IA'; }
  };
  $('#printTeam').onclick = () => printHtml($('#content').innerHTML, 'Leitura do gestor');
}
// Blocos "Repita isso / Da próxima vez, diga assim" dentro da auditoria de uma reunião.
function meetingCoaching(m) {
  const good = (m.criteria || []).filter(c => c.score === 2 && c.evidence), bad = (m.criteria || []).filter(c => c.score != null && c.score < 2);
  if (!good.length && !bad.length) return '';
  return `${m.focus ? `<div class="mission">Uma única prioridade para a próxima reunião: ${esc(m.focus)}</div>` : ''}<div class="detailgrid coach"><div><div class="coach-label ok">REPITA ISSO</div>${good.map(c => `<p><b>${esc(cname(c))}</b><br><i>“${esc(c.evidence)}”</i></p>`).join('') || '<p class="desc">—</p>'}</div>
    <div><div class="coach-label bad">DA PRÓXIMA VEZ, DIGA ASSIM</div>${bad.map(c => `<p><b>${esc(cname(c))}</b> <span class="tag gray">${c.score}/2</span>${c.evidence ? `<br><i>“${esc(c.evidence)}”</i>` : ''}${c.suggestion ? `<span class="say">${/^\s*diga:/i.test(c.suggestion) ? '' : '<b>Diga:</b> '}${esc(c.suggestion)}</span>` : ''}</p>`).join('') || '<p class="desc">Nenhum ponto de melhoria.</p>'}</div></div>`;
}


// ---------------------------------------------------------------- Qualidade: revisão, feedback, nota desconsiderada, refazer com IA
const STAGE_HINT = {fila: 'Aguardando transcrição ou IA', semconteudo: 'Reunião vazia ou curta demais para auditar', auditada: 'Auditadas, nota na média ou acima', risco: 'Nota abaixo da média de atenção', analisada: 'Revisadas pela supervisão',
  aprovada: 'Auditoria aprovada pela gestão', feedback: 'Feedback registrado e aplicado', desconsiderada: 'Fora das médias e rankings'};
const movableStages = () => data.stages.filter(s => !['fila', 'semconteudo', 'desconsiderada'].includes(s[0]));
const today = () => new Date().toISOString().slice(0, 10);
const brDate = d => d ? new Date(String(d).slice(0, 10) + 'T12:00').toLocaleDateString('pt-BR') : '—';

function qualityActions(m, opts = {}) {
  const id = esc(m.id), n = (m.feedbacks || []).length;
  if (m.status === 'Desconsiderada') return `<div class="qactions"><span class="tag gray">⊘ Nota desconsiderada</span><button class="small" data-act="regard" data-id="${id}">↺ Reconsiderar nota</button>${opts.noFeedback ? '' : `<button class="small" data-act="feedback" data-id="${id}">✎ Feedback${n ? ` (${n})` : ''}</button>`}</div>`;
  if (m.status !== 'Auditada') return opts.noReaudit || !['Erro', 'Aguardando IA'].includes(m.status) ? '' : `<div class="qactions"><button class="small" data-act="reaudit" data-id="${id}">✧ Refazer com IA</button></div>`;
  return `<div class="qactions"><label class="qcheck" title="Marca que a supervisão revisou esta auditoria"><input type="checkbox" data-act="review" data-id="${id}" ${m.review === 'Revisada' ? 'checked' : ''}> Revisado pela supervisão</label>
    <button class="small" data-act="feedback" data-id="${id}">✎ ${n ? `Feedbacks (${n})` : 'Registrar feedback'}</button>
    ${opts.noReaudit ? '' : `<button class="small" data-act="reaudit" data-id="${id}">✧ Refazer com IA</button>`}
    <button class="small danger" data-act="disregard" data-id="${id}">⊘ Desconsiderar nota</button></div>`;
}
// Liga as ações de qualidade dentro de "root"; "after" redesenha a tela de onde a ação veio.
function bindQuality(root, after) {
  root.querySelectorAll('[data-act]').forEach(el => {
    const id = el.dataset.id, run = async (fn, msg) => { try { await fn(); await load(); toast(msg); after(); } catch (e) { toast(e.message); after(); } };
    if (el.dataset.act === 'review') el.onchange = e => { e.stopPropagation(); run(() => api('review', {id, undo: !el.checked}), el.checked ? 'Marcada como revisada pela supervisão.' : 'Revisão desfeita.'); };
    el.onclick = e => {
      e.stopPropagation();
      const act = el.dataset.act;
      if (act === 'feedback') feedbackModal(id, after);
      if (act === 'disregard') disregardModal(id, after);
      if (act === 'regard') run(() => api('meetings/disregard', {id, undo: true}), 'A nota voltou a contar nas médias.');
      if (act === 'reaudit') {
        if (!confirmTwice(el, 'Confirmar: refazer com IA?')) return;
        el.disabled = true; el.textContent = 'A IA está auditando…';
        run(() => api('meetings/reaudit', {id}), 'Auditoria refeita pela IA.');
      }
    };
  });
}
function feedbackModal(id, after) {
  const m = data.meetings.find(x => x.id === id); if (!m) return;
  const fbs = [...(m.feedbacks || [])].reverse();
  open(`<span class="eyebrow">FEEDBACK AO ANALISTA</span><h1>${esc(m.analyst)}</h1><p class="desc">${esc(m.title)} · ${esc(m.date)} · nota ${fmt(m.score)}</p>
    ${fbs.length ? `<h3>Feedbacks registrados</h3>${fbs.map(f => `<div class="action fb"><div class="cardhead"><div><b>${brDate(f.sharedAt)}</b> <small>· por ${esc(userName(f.by))}</small></div>${f.applied ? '<span class="status">Aplicado</span>' : '<span class="status mid">Registrado</span>'}</div>
      <p>${esc(f.text)}</p>${f.action ? `<p><b>Ação combinada:</b> ${esc(f.action)}${f.due ? ` · <b>prazo</b> ${brDate(f.due)}` : ''}</p>` : ''}
      ${f.by === data.me.email || isAdmin() ? `<button type="button" class="small danger" data-del-fb="${esc(f.id)}">Remover</button>` : ''}</div>`).join('')}` : ''}
    <h3>Registrar novo feedback</h3>
    <form class="form" id="fbForm" style="max-width:none"><label>O que foi conversado com o analista<textarea name="text" required maxlength="4000" placeholder="Ex.: Revisamos a reunião com a Clínica X. Ponto forte: abertura com objetivo claro. Ponto a melhorar: encerrar com próximo passo e data."></textarea></label>
      <div class="detailgrid"><label>Ação combinada / compromisso<input name="action" maxlength="1000" placeholder="Ex.: Toda reunião termina com data do próximo passo"></label><label>Prazo<input type="date" name="due"></label></div>
      <div class="detailgrid"><label>Feedback dado em<input type="date" name="sharedAt" value="${today()}"></label><label class="checks" style="align-self:end"><label><input type="checkbox" name="applied" checked> Feedback já aplicado (vai para “Feedback aplicado”)</label></label></div>
      <div class="row"><button class="primary">Salvar feedback</button><button type="button" id="fbBack">← Voltar</button></div></form>`, true);
  $('#fbBack').onclick = after;
  $$('[data-del-fb]').forEach(b => b.onclick = async () => {
    if (!confirmTwice(b, 'Confirmar remoção?')) return;
    try { await api('meetings/feedback/delete', {id, feedbackId: b.dataset.delFb}); await load(); feedbackModal(id, after); toast('Feedback removido.'); } catch (e) { toast(e.message); }
  });
  $('#fbForm').onsubmit = async e => {
    e.preventDefault(); const f = e.target;
    try { await api('meetings/feedback', {id, text: f.text.value, action: f.action.value, due: f.due.value, sharedAt: f.sharedAt.value, applied: f.applied.checked}); await load(); toast('Feedback registrado.'); after(); }
    catch (err) { toast(err.message); }
  };
}
function disregardModal(id, after) {
  const m = data.meetings.find(x => x.id === id); if (!m) return;
  const reasons = ['Reunião de teste', 'Cliente desrespeitoso ou hostil com o analista', 'Problema técnico na gravação ou transcrição', 'Reunião interna, não é atendimento', 'Avaliação incorreta da IA'];
  open(`<span class="eyebrow">DESCONSIDERAR NOTA</span><h1>${esc(m.title)}</h1><p class="desc">${esc(m.analyst)} · ${esc(m.date)} · nota ${fmt(m.score)}</p>
    <div class="notice">A auditoria continua guardada, mas a nota sai de todas as médias, rankings, relatórios e do Excel. Dá para reconsiderar depois.</div>
    <form class="form" id="dsForm" style="max-width:none"><label>Motivo <span class="hint">obrigatório, fica registrado com o seu nome</span><textarea name="reason" required minlength="5" maxlength="1000" style="min-height:90px"></textarea></label>
      <div class="chips">${reasons.map(r => `<button type="button" class="small chip" data-reason="${esc(r)}">${esc(r)}</button>`).join('')}</div>
      <div class="row"><button class="primary">⊘ Desconsiderar nota</button><button type="button" id="dsBack">← Voltar</button></div></form>`, true);
  $$('[data-reason]').forEach(b => b.onclick = () => { $('#dsForm').reason.value = b.dataset.reason; });
  $('#dsBack').onclick = after;
  $('#dsForm').onsubmit = async e => {
    e.preventDefault();
    try { await api('meetings/disregard', {id, reason: e.target.reason.value}); await load(); toast('Nota desconsiderada.'); after(); } catch (err) { toast(err.message); }
  };
}
// Tabela de auditorias do analista no espelho, com as ações de qualidade em cada linha.
function auditTable(ms) {
  const rows = [...ms].sort((a, b) => (b.date || '').localeCompare(a.date || ''));
  return `<div class="tablewrap"><table class="report"><thead><tr><th>DATA</th><th>REUNIÃO</th><th>NOTA</th><th>ETAPA</th><th>AÇÕES DE QUALIDADE</th></tr></thead><tbody>
    ${rows.map(m => `<tr class="${m.status === 'Desconsiderada' ? 'muted-row' : ''}"><td>${brDate(m.date)}</td><td><button class="linkbtn" data-meeting="${esc(m.id)}" title="${esc(m.title)}">${esc(titleOf(m))}</button><small>${esc(m.client || '')}${m.disregarded ? ' · desconsiderada: ' + esc(m.disregarded.reason) : ''}</small></td>
      <td><span class="score ${scoreClass(m.status === 'Auditada' ? m.score : null)}">${fmt(m.score)}</span></td><td><span class="stage-tag st-${m.stage}">${esc(stageName(m.stage))}</span></td><td class="noprint">${qualityActions(m) || '<span class="desc">—</span>'}</td></tr>`).join('') || '<tr><td colspan="5" class="empty">Sem auditorias.</td></tr>'}
  </tbody></table></div>`;
}
function feedbackHistory(ms) {
  const all = ms.flatMap(m => (m.feedbacks || []).map(f => ({f, m}))).sort((a, b) => (b.f.sharedAt || '').localeCompare(a.f.sharedAt || ''));
  if (!all.length) return '<p class="desc">Nenhum feedback registrado ainda. Use “Registrar feedback” em uma auditoria.</p>';
  return all.map(({f, m}) => `<div class="action fb"><div class="cardhead"><div><b>${brDate(f.sharedAt)}</b> · ${esc(m.title)} <small>· por ${esc(userName(f.by))}</small></div>${f.applied ? '<span class="status">Aplicado</span>' : '<span class="status mid">Registrado</span>'}</div><p>${esc(f.text)}</p>${f.action ? `<p><b>Ação combinada:</b> ${esc(f.action)}${f.due ? ` · <b>prazo</b> ${brDate(f.due)}` : ''}</p>` : ''}</div>`).join('');
}

// ---------------------------------------------------------------- Títulos legíveis para reuniões do Meet
// "2026-10-30_ana-empresa.com.br_ebp-xwif-rof" e "Reunião iniciada às 2026/10/20 13:59 …" viram "Reunião de 30/10/2026 …".
function prettyTitle(t) {
  t = String(t || '').replace(/\.(txt|docx|pdf|vtt|srt|mp4|mkv|mov|webm|mp3|wav|m4a)$/i, '');
  const d = (y, m, dd) => `${dd}/${m}/${y}`;
  let x = t.match(/(\d{4})[\/_.-](\d{2})[\/_.-](\d{2})[ _T]+(\d{2})[:_h](\d{2})/);
  if (/^reuni[aã]o iniciada/i.test(t) && x) return `Reunião de ${d(x[1], x[2], x[3])} às ${x[4]}:${x[5]}`;
  x = t.match(/^([a-z]{3,4}-[a-z]{4}-[a-z]{3})\s*\((\d{4})-(\d{2})-(\d{2})\s+(\d{2}:\d{2})/i);
  if (x) return `Reunião de ${d(x[2], x[3], x[4])} às ${x[5]} · ${x[1]}`;
  x = t.match(/^(\d{4})-(\d{2})-(\d{2})_.*?_([a-z]{3,4}-[a-z]{4}-[a-z]{3})(?:_.*)?$/i);
  if (x) return `Reunião de ${d(x[1], x[2], x[3])} · ${x[4]}`;
  return t.replace(/_/g, ' ');
}
const titleOf = m => prettyTitle(m.title);

// ---------------------------------------------------------------- Reuniões e auditorias
function meetingsTable(ms) {
  const rows = [...ms].sort((a, b) => (b.date || '').localeCompare(a.date || ''));
  return `<div class="card tablecard"><div class="cardhead"><div><h2>Reuniões e evidências</h2><p class="desc">Abra uma auditoria para ver o parecer, os critérios, a transcrição e o vídeo.</p></div><span class="tag">${ms.length} registros</span></div>
  <div class="tablewrap"><table class="pro-table"><thead><tr><th>REUNIÃO</th><th>ANALISTA</th><th>DATA</th><th>MODELO</th><th class="c">NOTA</th><th>ETAPA</th><th></th></tr></thead><tbody>
  ${rows.map(m => `<tr data-row-meeting="${esc(m.id)}"><td><div class="cell-title" title="${esc(m.title)}">${esc(titleOf(m))}</div><div class="cell-sub">${esc(m.client || 'Cliente não identificado')}${m.type ? ' · ' + esc(m.type) : ''}${m.video ? '<span class="pill-mini">▶ vídeo</span>' : ''}</div></td>
    <td><div class="person sm">${avatar(m.analyst, 'sm')}<span>${esc(m.analyst)}</span></div></td><td class="nowrap">${brDate(m.date)}</td><td class="muted">${esc(m.templateName || '—')}</td>
    <td class="c"><span class="score ${scoreClass(m.status === 'Auditada' ? m.score : null)}">${fmt(m.score)}</span></td><td><span class="stage-tag st-${m.stage}">${esc(stageName(m.stage))}</span></td>
    <td class="r"><button class="small btn-open" data-meeting="${esc(m.id)}">Abrir <span aria-hidden="true">→</span></button></td></tr>`).join('') || '<tr><td colspan="7" class="empty">A base está pronta para receber suas reuniões.</td></tr>'}
  </tbody></table></div></div>`;
}

// ---------------------------------------------------------------- Vídeos e transcrições
async function loadLibrary() {
  try {
    const r = await api('files'); if (view !== 'library') return;
    const q = $('#search').value.toLowerCase(), a = $('#analyst').value, sec = $('#fSector').value;
    const fs = r.files.filter(f => (!a || f.analyst === a) && (!sec || (sectorOf(f.analyst)?.id || '_none') === sec) && (!q || (f.name + ' ' + f.analyst + ' ' + f.path).toLowerCase().includes(q)));
    // Vídeo e transcrição da mesma reunião ficam numa única linha.
    const rows = [], byMeeting = {};
    fs.forEach(f => { if (!f.meeting_id) return rows.push([f]); if (!byMeeting[f.meeting_id]) rows.push(byMeeting[f.meeting_id] = []); byMeeting[f.meeting_id].push(f); });
    const ico = {down: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4v11"/><path d="m7 10 5 5 5-5"/><path d="M5 20h14"/></svg>',
      ext: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 4h6v6"/><path d="M20 4 11 13"/><path d="M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5"/></svg>'};
    $('#content').innerHTML = `<div class="card tablecard"><div class="cardhead"><div><h2>Vídeos e transcrições</h2><p class="desc">Gravações e transcrições guardadas no servidor, prontas para assistir e baixar.</p></div>
      <div class="row"><span class="tag">▶ ${fs.filter(f => f.kind === 'video').length} vídeos</span><span class="tag">▤ ${fs.filter(f => f.kind === 'transcript').length} transcrições</span><span class="tag gray">${size(fs.reduce((n, f) => n + (f.stored ? f.size : 0), 0))}</span></div></div>
    <div class="tablewrap"><table class="pro-table"><thead><tr><th>ANALISTA</th><th>REUNIÃO</th><th>ARQUIVOS</th><th>ATUALIZADO</th><th class="r">AÇÕES</th></tr></thead><tbody>
    ${rows.map(g => {
      const t = g.find(x => x.kind === 'transcript'), v = g.find(x => x.kind === 'video'), main = t || g[0], last = g.map(x => x.modified).filter(Boolean).sort().pop();
      return `<tr><td><div class="person sm">${avatar(main.analyst, 'sm')}<span>${esc(main.analyst)}</span></div></td>
      <td><div class="cell-title" title="${esc(main.name)}">${esc(prettyTitle(main.name))}</div><div class="cell-sub">${esc(main.path || '')}</div>${g.filter(x => x.error).map(x => `<div class="cell-sub err">${esc(x.error)}</div>`).join('')}</td>
      <td><div class="file-pills">${v ? `<span class="file-pill video">▶ Vídeo <b>${size(v.size)}</b></span>` : ''}${t ? `<span class="file-pill text">▤ Transcrição${t.size ? ` <b>${size(t.size)}</b>` : ''}</span>` : ''}</div></td>
      <td class="nowrap">${last ? new Date(last).toLocaleDateString('pt-BR') : '—'}</td>
      <td class="r"><div class="btn-group">${main.meeting_id ? `<button class="small btn-open" data-open="${esc(main.meeting_id)}">Abrir <span aria-hidden="true">→</span></button>` : ''}
        ${v && v.stored ? `<a class="icon-action" href="/media/${esc(v.id)}?download=1" title="Baixar vídeo">${ico.down}<span>Vídeo</span></a>` : ''}
        ${t && t.stored ? `<a class="icon-action" href="/media/${esc(t.id)}?download=1" title="Baixar transcrição">${ico.down}<span>Texto</span></a>` : ''}
        ${(v || t)?.url ? `<a class="icon-action" href="${esc((v || t).url)}" target="_blank" rel="noopener" title="Abrir no Google Drive">${ico.ext}<span>Drive</span></a>` : ''}</div></td></tr>`;
    }).join('') || '<tr><td colspan="5" class="empty">Nenhum arquivo ainda.</td></tr>'}
    </tbody></table></div></div>`;
    $$('[data-open]').forEach(b => b.onclick = () => detail(b.dataset.open));
  } catch (e) { $('#content').innerHTML = `<p class="notice error">${esc(e.message)}</p>`; }
}

// ---------------------------------------------------------------- Planos de desenvolvimento por setor e analista
function plansView(ms) {
  const people = [...new Set(ms.map(m => m.analyst))];
  const sectorsShown = [...data.sectors.filter(s => people.some(p => sectorOf(p)?.id === s.id)), ...(people.some(p => !sectorOf(p)) ? [{id: '', name: 'Sem setor', color: 'var(--faint)'}] : [])];
  const top = criteriaAvg(ms).slice(0, 3);
  const cardFor = p => {
    const pm = ms.filter(m => m.analyst === p), done = pm.filter(m => m.status === 'Auditada' && m.score != null), score = mean(done.map(m => m.score)), r = data.reports?.[p] || {};
    const latest = [...done].sort((a, b) => (b.date || '').localeCompare(a.date || ''))[0], weakest = criteriaAvg(pm)[0];
    const plan = (r.plan || []).slice(0, 4), loose = plan.length ? [] : [...new Set(done.flatMap(m => m.plan || []))].slice(0, 3);
    const fbs = pm.reduce((n, m) => n + (m.feedbacks || []).length, 0);
    return `<div class="plan-card"><div class="plan-head">${avatar(p, 'md')}<div class="grow"><b>${esc(p)}</b><small>${esc(memberOf(p)?.title || 'Analista')}</small></div><span class="score ${scoreClass(score)}">${fmt(score)}</span></div>
      <div class="plan-tags">${score != null ? bandTag(score) : '<span class="status mid">Sem nota ainda</span>'}${weakest ? `<span class="tag gray">Foco: ${esc(weakest.name)}</span>` : ''}</div>
      ${r.mission || latest?.focus ? `<div class="plan-mission"><span>Prioridade</span>${esc(r.mission || latest.focus)}</div>` : ''}
      <ol class="plan-steps">${plan.map(x => `<li><b>${esc(x.action)}</b>${x.how ? `<small>${esc(x.how)}</small>` : ''}${x.indicator ? `<small class="ind">Como medir: ${esc(x.indicator)}</small>` : ''}</li>`).join('')}${loose.map(x => `<li><b>${esc(x)}</b><small>Sugestão da IA nas reuniões recentes</small></li>`).join('')}</ol>
      ${!plan.length && !loose.length ? '<p class="desc">O plano aparece depois das primeiras auditorias deste analista.</p>' : ''}
      <div class="plan-foot"><span class="desc">${done.length} auditadas · ${fbs} feedback${fbs === 1 ? '' : 's'}</span><button class="small primary" data-person="${esc(p)}">Ver espelho</button></div></div>`;
  };
  return `<div class="plan-top card"><div><span class="eyebrow">PRIORIDADES DA EQUIPE</span><h2>Onde concentrar o desenvolvimento</h2><p class="desc">Critérios com as menores médias na seleção atual (use os filtros do topo para escolher setor, analista ou período).</p></div>
      <div class="plan-prios">${top.map((c, i) => `<div class="prio"><span>${i + 1}</span><div><b>${esc(c.name)}</b><small>${num2(c.avg)} / 2 · ${c.n} avaliações</small><div class="track"><i style="width:${c.avg / 2 * 100}%"></i></div></div></div>`).join('') || '<p class="desc">As prioridades aparecem depois das primeiras auditorias.</p>'}</div></div>
    ${sectorsShown.map(s => { const ps = people.filter(p => (sectorOf(p)?.id || '') === s.id), sc = mean(ms.filter(m => ps.includes(m.analyst) && m.status === 'Auditada' && m.score != null).map(m => m.score));
      return `<section class="plan-sector"><div class="plan-sector-head"><h2><span class="dot" style="background:${s.color}"></span>${esc(s.name)}</h2><span class="tag gray">${ps.length} analista${ps.length === 1 ? '' : 's'}</span><span class="score ${scoreClass(sc)}">${fmt(sc)}</span></div>
        <div class="plan-grid">${ps.map(cardFor).join('')}</div></section>`; }).join('') || '<div class="card empty">Nenhum analista na seleção.</div>'}`;
}

// ---------------------------------------------------------------- Arrastar setores (mecanismo próprio, funciona em qualquer navegador)
function bindSectorDrag() {
  $$('[data-sector-handle]').forEach(h => h.onpointerdown = e => {
    if (e.button !== 0 || e.target.closest('button,input,select')) return;
    const col = h.closest('.column'), board = col.parentElement, id = col.dataset.sector, sx = e.clientX, sy = e.clientY;
    let active = false, target = null, after = false, ghost = null;
    const clear = () => $$('.sector-target,.sector-target-after').forEach(x => x.classList.remove('sector-target', 'sector-target-after'));
    const move = ev => {
      if (!active) {
        if (Math.hypot(ev.clientX - sx, ev.clientY - sy) < 6) return;
        active = true; dragKind = 'sector'; col.classList.add('dragging'); document.body.classList.add('dragging-sector');
        ghost = col.cloneNode(true); ghost.classList.add('sector-ghost'); ghost.style.width = col.offsetWidth + 'px'; document.body.appendChild(ghost);
      }
      ev.preventDefault();
      ghost.style.left = (ev.clientX - col.offsetWidth / 2) + 'px'; ghost.style.top = (ev.clientY - 24) + 'px';
      const br = board.getBoundingClientRect();
      if (ev.clientX < br.left + 80) board.scrollLeft -= 22; else if (ev.clientX > br.right - 80) board.scrollLeft += 22;
      clear(); target = null;
      for (const c of board.querySelectorAll('.column[data-sector]')) {
        if (!c.dataset.sector || c === col) continue;
        const r = c.getBoundingClientRect();
        if (ev.clientX >= r.left && ev.clientX <= r.right) { target = c; after = ev.clientX > r.left + r.width / 2; c.classList.add(after ? 'sector-target-after' : 'sector-target'); }
      }
    };
    const up = async () => {
      document.removeEventListener('pointermove', move); document.removeEventListener('pointerup', up);
      if (!active) return;
      // Evita que o "soltar" vire um clique no nome do setor.
      document.addEventListener('click', ev => { ev.stopPropagation(); ev.preventDefault(); }, {capture: true, once: true});
      ghost?.remove(); clear(); col.classList.remove('dragging'); document.body.classList.remove('dragging-sector'); dragKind = '';
      if (!target) return;
      const ids = data.sectors.map(s => s.id).filter(x => x !== id);
      ids.splice(ids.indexOf(target.dataset.sector) + (after ? 1 : 0), 0, id);
      try { await api('sectors/order', {ids}); await load(); toast('Ordem dos setores atualizada.'); } catch (err) { toast(err.message); }
    };
    document.addEventListener('pointermove', move); document.addEventListener('pointerup', up);
  });
}

// ---------------------------------------------------------------- Foto de perfil (administrador e supervisor)
async function uploadMyPhoto(file, email) {
  if ((file.type && !file.type.startsWith('image/')) || file.size > 10 * 1024 * 1024) throw Error('Use uma imagem (JPG, PNG ou WEBP) de até 10 MB.');
  const r = await fetch('/api/me/photo', {method: 'POST', headers: {'Content-Type': file.type || 'application/octet-stream', ...(email ? {'X-User': encodeURIComponent(email)} : {})}, body: file});
  const x = await r.json().catch(() => ({})); if (!r.ok) throw Error(x.error || 'Não foi possível enviar a foto.');
  return x;
}
function staffAvatar(u, cls = '') {
  return u?.photo ? `<img class="avatar ${cls}" src="/photos/${encodeURIComponent(u.photo)}" alt="">` : `<span class="avatar ${cls}">${initials(u?.name || u?.email || '?')}</span>`;
}
function renderUserChip() {
  const chip = $('.userchip'), img = $('#userPhoto');
  chip.classList.toggle('has-photo', !!data.me.photo);
  if (data.me.photo) img.src = '/photos/' + encodeURIComponent(data.me.photo);
  img.hidden = !data.me.photo;
}

// Ícone simples de câmera (trocar foto).
const CAM_ICON = '<svg class="btn-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 8h3l1.6-2.4A1 1 0 0 1 9.4 5h5.2a1 1 0 0 1 .8.6L17 8h3a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z"/><circle cx="12" cy="13" r="3.5"/></svg>';

// Modo suporte: o dono abriu este ambiente pelo CRM. Faixa no topo com o atalho para voltar ao painel do dono.
function renderSupportBar() {
  const bar = $('#supportBar'); if (!bar) return;
  bar.hidden = !data.support; document.body.classList.toggle('in-support', !!data.support);
  if (!data.support) return;
  bar.innerHTML = `<span><b>Modo suporte</b> · você está no ambiente de <b>${esc(data.tenantName || 'cliente')}</b> como ${esc(data.me.email)}</span><button class="small" id="supportExit">← Voltar ao painel do dono</button>`;
  $('#supportExit').onclick = async () => { try { await api('support/exit', {}); } finally { location.replace('/owner'); } };
}
