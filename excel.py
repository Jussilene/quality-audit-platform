"""Relatório em Excel: uma aba de resumo pronta para apresentar e abas detalhadas com filtros."""
import io
from datetime import datetime
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.formatting.rule import ColorScaleRule, DataBarRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

BRAND = '123F78'; GOLD = 'D4A53C'; INK = '0F1D33'; MUTED = '5E6B82'; SOFT = 'E2ECF9'; LINE = 'DFE6F1'
from pathlib import Path
LOGO = Path(__file__).resolve().parent / 'public' / 'logo-light.png'

def _logo(ws, anchor):
    """Logo da marca na faixa do título (versão clara, sobre o verde)."""
    if not LOGO.exists(): return
    from openpyxl.drawing.image import Image as XLImage
    img = XLImage(str(LOGO)); img.height = 40; img.width = round(40 * 1331 / 381); ws.add_image(img, anchor)
WHITE = Font(color='FFFFFF', bold=True)
THIN = Border(bottom=Side(style='thin', color=LINE))
WRAP = Alignment(wrap_text=True, vertical='top')
SCORE_SCALE = ColorScaleRule(start_type='num', start_value=0, start_color='F8696B', mid_type='num', mid_value=6, mid_color='FFEB84', end_type='num', end_value=10, end_color='63BE7B')

def mean(values):
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), 2) if values else None

def band(n):
    return 'Não avaliável' if n is None else 'Alta performance' if n >= 8 else 'No caminho' if n >= 6 else 'Atenção'

def pillars(ms):
    """Nota 0-10 de cada grupo de critérios (pilar), ponderada pelos pesos."""
    acc = {}
    for m in ms:
        for c in m.get('criteria') or []:
            g = acc.setdefault(c.get('group') or 'Geral', [0, 0])
            if c.get('score') is not None: g[0] += c['score'] / 2 * (c.get('weight') or 1); g[1] += c.get('weight') or 1
    return {k: round(v[0] / v[1] * 10, 2) if v[1] else None for k, v in acc.items()}

def criteria_by_person(ms):
    out = {}
    for m in ms:
        for c in m.get('criteria') or []:
            if c.get('score') is not None: out.setdefault(c.get('name') or c.get('id'), {}).setdefault(m['analyst'], []).append(c['score'])
    return out

def _fill(color): return PatternFill('solid', start_color=color, end_color=color)

def _table(ws, row, col, headers, rows, name, widths=None):
    """Escreve uma tabela do Excel (com filtro e linhas zebradas) e devolve a última linha usada."""
    for j, h in enumerate(headers): ws.cell(row, col + j, h)
    for i, r in enumerate(rows, 1):
        for j, v in enumerate(r):
            cell = ws.cell(row + i, col + j, v)
            if isinstance(v, str) and len(v) > 60: cell.alignment = WRAP
    last = row + max(len(rows), 1)
    if not rows:
        ws.cell(row + 1, col, 'Sem dados na seleção').font = Font(italic=True, color=MUTED)
    ref = f'{get_column_letter(col)}{row}:{get_column_letter(col + len(headers) - 1)}{last}'
    t = Table(displayName=name, ref=ref)
    t.tableStyleInfo = TableStyleInfo(name='TableStyleMedium2', showRowStripes=True)
    ws.add_table(t)
    for j, w in enumerate(widths or []):
        letter = get_column_letter(col + j)
        ws.column_dimensions[letter].width = max(ws.column_dimensions[letter].width or 0, w)
    return last

def _section(ws, row, text, span=8):
    ws.cell(row, 1, text).font = Font(size=13, bold=True, color=INK)
    for j in range(1, span + 1): ws.cell(row, j).border = Border(bottom=Side(style='medium', color=BRAND))
    return row + 2

def build(meetings, reports, sector_of, brand='Auditoria IA', scope='Todos os setores'):
    """meetings: auditorias já filtradas pelo painel; sector_of: pessoa -> nome do setor."""
    wb = Workbook()
    audited = [m for m in meetings if m.get('status') == 'Auditada' and m.get('score') is not None]
    people = sorted({m['analyst'] for m in meetings})
    dates = sorted(m.get('date') or '' for m in meetings if m.get('date'))

    # ---------- Resumo ----------
    ws = wb.active; ws.title = 'Resumo'; ws.sheet_view.showGridLines = False
    for col, w in zip('ABCDEFGH', (26, 18, 14, 14, 14, 18, 18, 14)): ws.column_dimensions[col].width = w
    ws.merge_cells('A1:H1'); ws['A1'] = f'{brand} · Relatório de auditoria de reuniões'
    ws['A1'].font = Font(size=18, bold=True, color='FFFFFF'); ws['A1'].fill = _fill(BRAND); ws['A1'].alignment = Alignment(vertical='center', indent=1)
    ws.row_dimensions[1].height = 38; _logo(ws, 'G1')
    ws.merge_cells('A2:H2')
    period = f'{dates[0]} a {dates[-1]}' if dates else 'sem datas'
    ws['A2'] = f'{scope} · Período: {period} · Gerado em {datetime.now().strftime("%d/%m/%Y %H:%M")}'
    ws['A2'].font = Font(color=MUTED, italic=True); ws['A2'].alignment = Alignment(indent=1)

    kpis = [('Nota média', mean(m['score'] for m in audited), '0.0', 'de 0 a 10'),
            ('Reuniões auditadas', len(audited), '0', f'{len(meetings)} na seleção'),
            ('Analistas avaliados', len({m["analyst"] for m in audited}), '0', f'{len(set(sector_of.get(p, "") for p in people) - {""})} setores'),
            ('Precisam de atenção', sum(1 for m in audited if m['score'] < 6), '0', 'reuniões com nota < 6')]
    for i, (label, value, fmt, hint) in enumerate(kpis):
        c = 1 + i * 2
        for r in (4, 5, 6):
            ws.merge_cells(start_row=r, start_column=c, end_row=r, end_column=c + 1)
            for k in (c, c + 1): ws.cell(r, k).fill = _fill(SOFT)
        ws.cell(4, c, label).font = Font(size=10, bold=True, color=BRAND)
        v = ws.cell(5, c, value if value is not None else '—'); v.font = Font(size=22, bold=True, color=INK); v.number_format = fmt
        ws.cell(6, c, hint).font = Font(size=9, color=MUTED)
        for r in (4, 5, 6): ws.cell(r, c).alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[5].height = 32

    row = _section(ws, 8, 'Ranking dos analistas')
    groups = sorted({g for m in audited for g in pillars([m])})
    rows = []
    for p in people:
        ms = [m for m in audited if m['analyst'] == p]
        score = mean(m['score'] for m in ms); pil = pillars(ms)
        rows.append([p, sector_of.get(p) or 'Sem setor', len(ms), score, mean(m.get('coverage') for m in ms), band(score), (reports.get(p) or {}).get('trend') or '—'] + [pil.get(g) for g in groups])
    rows.sort(key=lambda r: -(r[3] if r[3] is not None else -1))
    start = row
    row = _table(ws, row, 1, ['Analista', 'Setor', 'Reuniões', 'Nota média', 'Cobertura %', 'Faixa', 'Tendência'] + groups, rows, 'PorPessoa')
    for r in range(start + 1, row + 1):
        for j in range(len(groups)): ws.cell(r, 8 + j).number_format = '0.0'
    if rows and groups: ws.conditional_formatting.add(f'H{start + 1}:{get_column_letter(7 + len(groups))}{row}', SCORE_SCALE)
    if rows:
        ws.conditional_formatting.add(f'D{start + 1}:D{row}', SCORE_SCALE)
        for r in range(start + 1, row + 1): ws.cell(r, 4).number_format = '0.0'; ws.cell(r, 5).number_format = '0'
        chart = BarChart(); chart.type = 'bar'; chart.style = 10; chart.title = 'Nota média por pessoa'
        chart.y_axis.scaling.min = 0; chart.y_axis.scaling.max = 10; chart.legend = None
        chart.add_data(Reference(ws, min_col=4, min_row=start, max_row=row), titles_from_data=True)
        chart.set_categories(Reference(ws, min_col=1, min_row=start + 1, max_row=row))
        chart.series[0].graphicalProperties.solidFill = BRAND
        chart.dataLabels = DataLabelList(); chart.dataLabels.showVal = True
        chart.height = max(6, 0.7 * len(rows) + 3); chart.width = 16
        ws.add_chart(chart, get_column_letter(9 + len(groups)) + '8')

    row = _section(ws, row + 2, 'Desempenho por setor')
    srows = []
    for s in sorted({sector_of.get(p) or 'Sem setor' for p in people}):
        ms = [m for m in audited if (sector_of.get(m['analyst']) or 'Sem setor') == s]
        srows.append([s, len({m['analyst'] for m in meetings if (sector_of.get(m['analyst']) or 'Sem setor') == s}), len(ms), mean(m['score'] for m in ms)])
    start = row
    row = _table(ws, row, 1, ['Setor', 'Pessoas', 'Reuniões auditadas', 'Nota média'], srows, 'PorSetor')
    if srows:
        ws.conditional_formatting.add(f'D{start + 1}:D{row}', SCORE_SCALE)
        for r in range(start + 1, row + 1): ws.cell(r, 4).number_format = '0.0'

    row = _section(ws, row + 2, 'Desempenho por critério (0 a 2)')
    crit = {}
    for m in audited:
        for c in m.get('criteria') or []:
            key = (m.get('templateName') or '—', c.get('name') or c.get('id'))
            item = crit.setdefault(key, {'group': c.get('group') or '', 'weight': c.get('weight'), 'values': []})
            if c.get('score') is not None: item['values'].append(c['score'])
    crows = sorted(([k[0], k[1], v['group'], v['weight'], mean(v['values']), len(v['values'])] for k, v in crit.items()), key=lambda r: (r[0], r[4] if r[4] is not None else 9))
    start = row
    row = _table(ws, row, 1, ['Modelo', 'Critério', 'Grupo', 'Peso', 'Média', 'Avaliações'], crows, 'PorCriterio')
    if crows:
        ws.conditional_formatting.add(f'E{start + 1}:E{row}', DataBarRule(start_type='num', start_value=0, end_type='num', end_value=2, color=GOLD))
        for r in range(start + 1, row + 1): ws.cell(r, 5).number_format = '0.00'
    row = _section(ws, row + 2, 'Ranking de pontos de melhoria da equipe')
    cbp = criteria_by_person(audited)
    irows = sorted(([k, mean([mean(v) for v in d.values()]), sum(1 for v in d.values() if mean(v) < 1), len(d)] for k, d in cbp.items()), key=lambda r: r[1])
    start = row
    row = _table(ws, row, 1, ['Critério', 'Média da equipe (0-2)', 'Analistas abaixo de 1,0', 'Analistas avaliados'], irows, 'PontosMelhoria')
    if irows:
        ws.conditional_formatting.add(f'B{start + 1}:B{row}', ColorScaleRule(start_type='num', start_value=0, start_color='F8696B', mid_type='num', mid_value=1, mid_color='FFEB84', end_type='num', end_value=2, end_color='63BE7B'))
        for r in range(start + 1, row + 1): ws.cell(r, 2).number_format = '0.00'
    row = _section(ws, row + 2, 'Treinamento indicado por analista')
    trows = []
    for p in people:
        mine = {k: mean(d[p]) for k, d in cbp.items() if p in d}
        if not mine: continue
        worst = min(mine, key=mine.get); rep_ = reports.get(p) or {}
        trows.append([p, f'{worst} ({mine[worst]:.2f})', rep_.get('drill') or rep_.get('mission') or ((rep_.get('plan') or [{}])[0].get('action') or '')])
    _table(ws, row, 1, ['Analista', 'Erro que mais custou', 'Treino recomendado'], trows, 'TreinoIndicado')
    row += max(len(trows), 1)
    ws.cell(row + 2, 1, 'Faixas: 8,0 a 10 Alta performance · 6,0 a 7,9 No caminho · até 5,9 Atenção. A nota considera apenas critérios com evidência literal na transcrição.').font = Font(size=9, italic=True, color=MUTED)

    # ---------- Auditorias ----------
    ws = wb.create_sheet('Auditorias'); ws.freeze_panes = 'A2'
    rows = [[m.get('date'), m['analyst'], sector_of.get(m['analyst']) or 'Sem setor', m.get('templateName') or '', m.get('type') or '', m.get('title'), m.get('client') or '',
             m.get('score'), m.get('coverage'), band(m.get('score')) if m.get('status') == 'Auditada' else m.get('status'), m.get('stageName') or '', m.get('reviewedBy') or '',
             m.get('summary') or '', '\n'.join(m.get('strengths') or []), '\n'.join(m.get('risks') or [])] for m in sorted(meetings, key=lambda m: m.get('date') or '', reverse=True)]
    last = _table(ws, 1, 1, ['Data', 'Analista', 'Setor', 'Modelo', 'Tipo', 'Reunião', 'Cliente', 'Nota', 'Cobertura %', 'Situação', 'Etapa', 'Revisado por', 'Parecer', 'Pontos fortes', 'Melhorias'],
                  rows, 'Auditorias', [12, 22, 18, 22, 16, 36, 22, 9, 12, 16, 14, 24, 60, 50, 50])
    if rows:
        ws.conditional_formatting.add(f'H2:H{last}', SCORE_SCALE)
        for r in range(2, last + 1): ws.cell(r, 8).number_format = '0.0'; ws.cell(r, 9).number_format = '0'

    # ---------- Critérios ----------
    ws = wb.create_sheet('Critérios'); ws.freeze_panes = 'A2'
    rows = [[m.get('date'), m['analyst'], m.get('title'), c.get('name') or c.get('id'), c.get('group') or '', c.get('score'), c.get('timestamp') or '', c.get('evidence') or '', c.get('reason') or '', c.get('suggestion') or '']
            for m in audited for c in (m.get('criteria') or [])]
    last = _table(ws, 1, 1, ['Data', 'Analista', 'Reunião', 'Critério', 'Grupo', 'Nota (0-2)', 'Minuto', 'O que foi dito (evidência)', 'Motivo', 'Da próxima vez, diga'], rows, 'Criterios',
                  [12, 22, 32, 30, 16, 11, 10, 50, 50, 50])
    if rows: ws.conditional_formatting.add(f'F2:F{last}', ColorScaleRule(start_type='num', start_value=0, start_color='F8696B', mid_type='num', mid_value=1, mid_color='FFEB84', end_type='num', end_value=2, end_color='63BE7B'))

    # ---------- Planos ----------
    ws = wb.create_sheet('Planos de desenvolvimento'); ws.freeze_panes = 'A2'
    rows = []
    for p in people:
        r = reports.get(p) or {}
        for item in r.get('plan') or []:
            rows.append([p, sector_of.get(p) or 'Sem setor', 'Consolidado da IA', item.get('priority'), item.get('action'), item.get('how'), item.get('indicator')])
        for m in audited:
            if m['analyst'] == p:
                for a in m.get('plan') or []: rows.append([p, sector_of.get(p) or 'Sem setor', f'{m.get("date")} · {m.get("title")}', None, a, '', ''])
    _table(ws, 1, 1, ['Analista', 'Setor', 'Origem', 'Prioridade', 'Ação', 'Como treinar', 'Como medir'], rows, 'Planos', [22, 18, 36, 11, 50, 50, 40])

    for sheet in wb.worksheets[1:]:
        for cell in sheet[1]: cell.font = WHITE
        sheet.row_dimensions[1].height = 22
    out = io.BytesIO(); wb.save(out)
    return out.getvalue()


# ---------------------------------------------------------------- Excel individual (Relatório Espelho)
GRAINS = {'day': 'Dia', 'week': 'Semana', 'month': 'Mês', 'year': 'Ano'}
MONTHS = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez']

def _bucket(date, grain):
    from datetime import date as _d, timedelta
    try: d = _d.fromisoformat(str(date)[:10])
    except ValueError: return None, None
    if grain == 'day': return d.isoformat(), d.strftime('%d/%m/%Y')
    if grain == 'week':
        start = d - timedelta(days=d.weekday()); return start.isoformat(), 'Semana de ' + start.strftime('%d/%m/%Y')
    if grain == 'year': return str(d.year), str(d.year)
    return d.strftime('%Y-%m'), f'{MONTHS[d.month - 1]}/{d.year}'

def _card(ws, row, col, label, value, hint, fmt='0.0', color=BRAND):
    for r in (row, row + 1, row + 2):
        ws.merge_cells(start_row=r, start_column=col, end_row=r, end_column=col + 1)
        for k in (col, col + 1): ws.cell(r, k).fill = _fill(SOFT)
    ws.cell(row, col, label).font = Font(size=9, bold=True, color=color)
    v = ws.cell(row + 1, col, value if value is not None else '—'); v.font = Font(size=20, bold=True, color=INK); v.number_format = fmt
    ws.cell(row + 2, col, hint).font = Font(size=9, color=MUTED)
    for r in (row, row + 1, row + 2): ws.cell(r, col).alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)

def build_person(name, meetings, report, sector, title, photo, brand='Auditoria IA', period='Todo o período', grain='month', supervisors=''):
    import re
    from openpyxl.chart import LineChart
    wb = Workbook()
    done = sorted([m for m in meetings if m.get('status') == 'Auditada' and m.get('score') is not None], key=lambda m: m.get('date') or '')
    score = mean(m['score'] for m in done)
    # Critérios: média, avaliações e quantas vezes tirou nota máxima.
    crit = {}
    for m in done:
        for c in m.get('criteria') or []:
            x = crit.setdefault(c.get('name') or c.get('id'), {'group': c.get('group') or '', 'weight': c.get('weight'), 'scores': []})
            if c.get('score') is not None: x['scores'].append(c['score'])
    ranked = sorted(((k, v) for k, v in crit.items() if v['scores']), key=lambda kv: mean(kv[1]['scores']))
    potential = None
    if ranked and mean(ranked[0][1]['scores']) < 2:
        weakest = ranked[0][0]; vals = []
        for m in done:
            n = d = 0
            for c in m.get('criteria') or []:
                s = 2 if (c.get('name') or c.get('id')) == weakest else c.get('score')
                if s is not None: n += s / 2 * (c.get('weight') or 1); d += c.get('weight') or 1
            if d: vals.append(n / d * 10)
        potential = (mean(vals), weakest)

    # ---------- Espelho ----------
    ws = wb.active; ws.title = 'Espelho'; ws.sheet_view.showGridLines = False
    for col in 'ABCDEFGHIJ': ws.column_dimensions[col].width = 16
    ws.merge_cells('A1:J1'); ws['A1'] = f'{brand} · Relatório Espelho'
    ws['A1'].font = Font(size=16, bold=True, color='FFFFFF'); ws['A1'].fill = _fill(BRAND); ws['A1'].alignment = Alignment(vertical='center', indent=1)
    ws.row_dimensions[1].height = 34; _logo(ws, 'H1')
    for r in range(3, 9): ws.row_dimensions[r].height = 20
    if photo:
        from openpyxl.drawing.image import Image as XLImage
        img = XLImage(str(photo)); img.width = img.height = 132
        ws.add_image(img, 'A3')
    else:
        ws.merge_cells('A3:A8'); ws['A3'] = ''.join(p[0] for p in name.split()[:2]).upper()
        ws['A3'].font = Font(size=28, bold=True, color=BRAND); ws['A3'].fill = _fill(SOFT); ws['A3'].alignment = Alignment(horizontal='center', vertical='center')
    ws.merge_cells('C3:J4'); ws['C3'] = name; ws['C3'].font = Font(size=22, bold=True, color=INK); ws['C3'].alignment = Alignment(vertical='center')
    ws.merge_cells('C5:J5'); ws['C5'] = ' · '.join(x for x in (title or 'Analista', sector, ('Gestão: ' + supervisors) if supervisors else '') if x); ws['C5'].font = Font(color=MUTED)
    ws.merge_cells('C6:J6'); ws['C6'] = f'Período: {period} · Evolução por {GRAINS[grain].lower()} · Gerado em {datetime.now().strftime("%d/%m/%Y %H:%M")}'; ws['C6'].font = Font(color=MUTED, italic=True)
    ws.merge_cells('C7:J8'); ws['C7'] = f'Faixa: {band(score)}' + (f' · Tendência: {report.get("trend")}' if report.get('trend') else '')
    ws['C7'].font = Font(size=13, bold=True, color={'Alta performance': '059669', 'No caminho': 'B45309', 'Atenção': 'DC2626'}.get(band(score), MUTED)); ws['C7'].alignment = Alignment(vertical='center')

    _card(ws, 10, 1, 'NOTA DO PERÍODO', score, 'de 0 a 10')
    _card(ws, 10, 3, 'REUNIÕES AUDITADAS', len(done), f'{len(meetings)} no período', '0')
    _card(ws, 10, 5, 'COBERTURA MÉDIA', mean(m.get('coverage') for m in done), '% dos critérios avaliáveis', '0')
    _card(ws, 10, 7, 'POTENCIAL', potential[0] if potential else None, f'com 2 em {potential[1]}' if potential else 'sem ponto fraco claro')
    _card(ws, 10, 9, 'REVISADAS', sum(1 for m in done if m.get('review') == 'Revisada'), 'pela supervisão', '0')
    ws.row_dimensions[11].height = 30

    # Pilares (grupos de critérios): peso, nota, pontos ganhos e perdidos.
    row = _section(ws, 14, 'Nota por grupo de critérios (pilares)', 10)
    groups = {}
    for m in done:
        total = sum(c.get('weight') or 0 for c in m.get('criteria') or []) or 1
        for c in m.get('criteria') or []:
            g = groups.setdefault(c.get('group') or 'Geral', {'share': 0, 'n': 0, 'd': 0})
            g['share'] += (c.get('weight') or 0) / total
            if c.get('score') is not None: g['n'] += c['score'] / 2 * (c.get('weight') or 1); g['d'] += c.get('weight') or 1
    prow = []
    for k, g in groups.items():
        share = g['share'] / len(done); s = round(g['n'] / g['d'] * 10, 2) if g['d'] else None
        prow.append([k, round(share * 100), s, round(s * share, 2) if s is not None else None, round(share * 10, 2), round(share * 10 - s * share, 2) if s is not None else None])
    start = row
    row = _table(ws, row, 1, ['Grupo', 'Peso %', 'Nota (0-10)', 'Pontos ganhos', 'Pontos possíveis', 'Perdidos'], prow, 'Pilares')
    if prow:
        ws.conditional_formatting.add(f'C{start + 1}:C{row}', SCORE_SCALE)
        for r in range(start + 1, row + 1):
            for c in (3, 4, 5, 6): ws.cell(r, c).number_format = '0.00'
            ws.cell(r, 6).font = Font(color='DC2626')

    # Evolução no agrupamento escolhido + gráfico.
    row = _section(ws, row + 2, f'Evolução por {GRAINS[grain].lower()}', 10)
    buckets = {}
    for m in meetings:
        key, label = _bucket(m.get('date'), grain)
        if key: buckets.setdefault(key, {'label': label, 'all': [], 'done': []})['all'].append(m)
    for m in done:
        key, _ = _bucket(m.get('date'), grain)
        if key: buckets[key]['done'].append(m)
    erows = [[b['label'], len(b['all']), len(b['done']), mean(m['score'] for m in b['done']), mean(m.get('coverage') for m in b['done'])] for _, b in sorted(buckets.items())]
    start = row
    row = _table(ws, row, 1, [GRAINS[grain], 'Reuniões', 'Auditadas', 'Nota média', 'Cobertura %'], erows, 'Evolucao')
    if erows:
        ws.conditional_formatting.add(f'D{start + 1}:D{row}', SCORE_SCALE)
        for r in range(start + 1, row + 1): ws.cell(r, 4).number_format = '0.0'; ws.cell(r, 5).number_format = '0'
        ch = LineChart(); ch.title = f'Evolução da nota por {GRAINS[grain].lower()}'; ch.style = 12; ch.height = 7.5; ch.width = 17
        ch.y_axis.scaling.min = 0; ch.y_axis.scaling.max = 10; ch.y_axis.title = 'Nota'; ch.legend = None
        ch.add_data(Reference(ws, min_col=4, min_row=start, max_row=row), titles_from_data=True)
        ch.set_categories(Reference(ws, min_col=1, min_row=start + 1, max_row=row))
        s = ch.series[0]; s.graphicalProperties.line.solidFill = BRAND; s.graphicalProperties.line.width = 28000; s.marker.symbol = 'circle'; s.smooth = False
        ws.add_chart(ch, f'G{start}')
        row = max(row, start + 15)

    # Critérios gerais.
    row = _section(ws, row + 2, 'Critérios gerais (0 a 2)', 10)
    crows = [[k, v['group'], v['weight'], mean(v['scores']), len(v['scores']), round(sum(1 for s in v['scores'] if s == 2) / len(v['scores']) * 100)] for k, v in ranked]
    start = row
    row = _table(ws, row, 1, ['Critério', 'Grupo', 'Peso', 'Média', 'Avaliações', '% nota máxima'], crows, 'CriteriosGerais')
    if crows:
        ws.conditional_formatting.add(f'D{start + 1}:D{row}', DataBarRule(start_type='num', start_value=0, end_type='num', end_value=2, color=GOLD))
        for r in range(start + 1, row + 1): ws.cell(r, 4).number_format = '0.00'

    # O que foi bom / o que dizer da próxima vez.
    good, bad, seen_g, seen_b = [], [], set(), set()
    for m in sorted(done, key=lambda m: m.get('date') or '', reverse=True):
        for c in m.get('criteria') or []:
            k = c.get('name') or c.get('id'); where = f'{m.get("date")} · {m.get("client") or m.get("title")}'
            if c.get('score') == 2 and c.get('evidence') and k not in seen_g: seen_g.add(k); good.append([k, c['evidence'], where])
            if c.get('score') in (0, 1) and k not in seen_b: seen_b.add(k); bad.append([k, c.get('evidence') or c.get('reason') or '', re.sub(r'^\s*diga:\s*', '', c.get('suggestion') or '', flags=re.I), where])
    row = _section(ws, row + 2, '✔ O que foi bom — continue usando', 10)
    row = _table(ws, row, 1, ['Técnica', 'Frase que você usou', 'Reunião'], good[:10], 'Bom')
    row = _section(ws, row + 2, '✖ O que precisa melhorar — o que você disse e o que dizer da próxima vez', 10)
    row = _table(ws, row, 1, ['Situação', 'O que você disse', 'Da próxima vez, diga', 'Reunião'], bad[:10], 'Melhorar')

    # Leitura e plano (IA).
    row = _section(ws, row + 2, 'Leitura do gestor e plano de treino', 10)
    for label, text in (('Leitura', report.get('managerReading') or report.get('summary')), ('Uma única prioridade', report.get('mission')),
                        ('Treino recomendado', report.get('drill')), ('Frase modelo', report.get('modelPhrase'))):
        if not text: continue
        ws.cell(row, 1, label).font = Font(bold=True, color=BRAND)
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=10)
        ws.cell(row, 2, text).alignment = WRAP
        ws.row_dimensions[row].height = max(18, 15 * (len(text) // 120 + 1)); row += 1
    for p in report.get('plan') or []:
        ws.cell(row, 1, f'Prioridade {p.get("priority")}').font = Font(bold=True)
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=10)
        ws.cell(row, 2, f'{p.get("action")} — {p.get("how")} (como medir: {p.get("indicator")})').alignment = WRAP
        ws.row_dimensions[row].height = 32; row += 1
    ws.column_dimensions['A'].width = 26; ws.column_dimensions['B'].width = 40; ws.column_dimensions['C'].width = 40
    for r in ws.iter_rows(min_row=13, max_row=ws.max_row):
        for cell in r:
            if isinstance(cell.value, str) and len(cell.value) > 40: cell.alignment = WRAP

    # ---------- Reuniões ----------
    ws2 = wb.create_sheet('Reuniões'); ws2.freeze_panes = 'A2'
    rows = [[m.get('date'), m.get('title'), m.get('client') or '', m.get('templateName') or '', m.get('type') or '', m.get('score'), m.get('coverage'),
             band(m.get('score')) if m.get('status') == 'Auditada' else m.get('status'), m.get('stageName') or '', m.get('reviewedBy') or '', m.get('focus') or '', m.get('summary') or '']
            for m in sorted(meetings, key=lambda m: m.get('date') or '', reverse=True)]
    last = _table(ws2, 1, 1, ['Data', 'Reunião', 'Cliente', 'Modelo', 'Tipo', 'Nota', 'Cobertura %', 'Situação', 'Etapa', 'Revisado por', 'Prioridade da próxima reunião', 'Parecer'],
                  rows, 'Reunioes', [12, 36, 22, 22, 16, 9, 12, 16, 16, 24, 40, 70])
    if rows: ws2.conditional_formatting.add(f'F2:F{last}', SCORE_SCALE)

    # ---------- Critérios por reunião (matriz) ----------
    ws3 = wb.create_sheet('Critérios por reunião'); ws3.freeze_panes = 'B2'
    names = sorted(crit)
    rows = [[k] + [next((c.get('score') for c in m.get('criteria') or [] if (c.get('name') or c.get('id')) == k), None) for m in done] + [mean(crit[k]['scores'])] for k in names]
    heads = ['Critério'] + [f'{i + 1}. {m.get("date")} {(m.get("client") or m.get("title") or "")[:18]}' for i, m in enumerate(done)] + ['Média']
    last = _table(ws3, 1, 1, heads, rows, 'Matriz', [34] + [18] * (len(done) + 1))
    if rows and done:
        ws3.conditional_formatting.add(f'B2:{get_column_letter(len(heads))}{last}', ColorScaleRule(start_type='num', start_value=0, start_color='F8696B', mid_type='num', mid_value=1, mid_color='FFEB84', end_type='num', end_value=2, end_color='63BE7B'))

    for sheet in wb.worksheets[1:]:
        for cell in sheet[1]: cell.font = WHITE
        sheet.row_dimensions[1].height = 22
    out = io.BytesIO(); wb.save(out)
    return out.getvalue()
