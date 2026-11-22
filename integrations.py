"""Central de integrações do QualivIA.

Tudo aqui é por empresa (cliente): as tabelas ficam no banco do cliente atual (tenancy) e as credenciais são
guardadas criptografadas. Os adaptadores só CAPTURAM e NORMALIZAM dados; a auditoria usa o motor existente
(server.audit), para qualquer origem: upload, Google Drive, API do QualivIA ou API personalizada do cliente.
"""
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import tenancy

# ---------------------------------------------------------------- Catálogo (status real de cada conector)
# pronto = implementado e testado neste código · beta = implementado conforme a documentação oficial, aguardando teste com conta real · parcial = funciona com limitações descritas · desenvolvimento = só previsto.
CATEGORIES = [('reunioes', 'Reuniões e vídeos'), ('atendimento', 'WhatsApp e atendimento'), ('chat', 'Chat e suporte'),
              ('telefonia', 'Ligações e telefonia'), ('armazenamento', 'Armazenamento'), ('api', 'API personalizada')]
D = 'desenvolvimento'
PROVIDERS = [
    {'id': 'qualivia-api', 'name': 'QualivIA Integration API', 'category': 'api', 'auth': 'Chave de API', 'status': 'pronto',
     'description': 'Seu sistema envia atendimentos de chat, WhatsApp, reuniões (transcrições), ligações e arquivos para auditoria automática.', 'docs': 'docs/integrations/13-qualivia-integration-api.md'},
    {'id': 'custom-rest', 'name': 'API Personalizada (REST)', 'category': 'api', 'auth': 'API Key, Bearer ou Basic', 'status': 'parcial',
     'description': 'O QualivIA consulta a API REST do seu sistema (HTTPS público), com mapeamento declarativo de campos. OAuth 2.0 ainda não implementado.', 'docs': 'docs/integrations/12-api-personalizada.md'},
    {'id': 'upload', 'name': 'Upload de arquivos', 'category': 'armazenamento', 'auth': 'Login do painel', 'status': 'pronto',
     'description': 'Envio de transcrições (TXT, VTT, SRT, PDF com texto, DOCX) e vídeos/áudios (MP4, MOV, WEBM, MP3, WAV, M4A) pela tela “Nova auditoria”.', 'docs': 'docs/integrations/03-instalacao-e-configuracao.md'},
    {'id': 'google-drive', 'name': 'Google Drive', 'category': 'armazenamento', 'auth': 'OAuth 2.0 (Google)', 'status': 'pronto',
     'description': 'Lê as pastas de gravações e transcrições (uma pasta por analista), inclusive pastas compartilhadas e atalhos.', 'docs': 'docs/integrations/05-google-drive.md'},
    {'id': 'google-meet', 'name': 'Google Meet', 'category': 'reunioes', 'auth': 'Via Google Drive', 'status': 'parcial',
     'description': 'Gravações e transcrições do Meet salvas no Drive são pareadas e auditadas. A Google Meet API (conferenceRecords) ainda não está integrada.', 'docs': 'docs/integrations/04-google-meet.md'},
    {'id': 'digisac', 'name': 'Digisac', 'category': 'atendimento', 'auth': 'Token de acesso pessoal', 'status': 'beta', 'description': 'Atendimentos encerrados de WhatsApp e demais canais, com atendente identificado e notas internas descartadas.', 'docs': 'docs/integrations/06-digisac.md'},
    {'id': 'microsoft-teams', 'name': 'Microsoft Teams', 'category': 'reunioes', 'auth': 'Microsoft Graph (aplicativo)', 'status': 'beta', 'description': 'Transcrições das reuniões dos organizadores escolhidos (getAllTranscripts), com nome de quem falou.', 'docs': 'docs/integrations/09-microsoft-teams.md'},
    {'id': 'zoom', 'name': 'Zoom', 'category': 'reunioes', 'auth': 'Server-to-Server OAuth', 'status': 'beta', 'description': 'Gravações em nuvem: usa a transcrição (VTT); sem ela, transcreve o áudio.', 'docs': 'docs/integrations/08-zoom.md'},
    {'id': 'onedrive', 'name': 'OneDrive / SharePoint', 'category': 'armazenamento', 'auth': 'Microsoft Graph (aplicativo)', 'status': 'beta', 'description': 'Pasta de gravações e transcrições, com subpastas por analista.', 'docs': 'docs/integrations/21-armazenamento.md'},
    {'id': 'dropbox', 'name': 'Dropbox', 'category': 'armazenamento', 'auth': 'OAuth 2.0 (refresh token)', 'status': 'beta', 'description': 'Pasta de gravações e transcrições, com subpastas por analista.', 'docs': 'docs/integrations/21-armazenamento.md'},
    {'id': 's3', 'name': 'Amazon S3 / Google Cloud Storage', 'category': 'armazenamento', 'auth': 'Chave de leitura (SigV4/HMAC)', 'status': 'beta', 'description': 'Buckets de gravações (inclui gravações do Amazon Connect salvas no S3).', 'docs': 'docs/integrations/21-armazenamento.md'},
    {'id': 'zendesk', 'name': 'Zendesk', 'category': 'chat', 'auth': 'E-mail + token de API', 'status': 'beta', 'description': 'Tickets e conversas (exportação incremental), com notas internas descartadas.', 'docs': 'docs/integrations/10-chat-e-atendimento.md'},
    {'id': 'hubspot', 'name': 'HubSpot', 'category': 'chat', 'auth': 'Aplicativo privado (token)', 'status': 'beta', 'description': 'Conversas da caixa de entrada (chat, e-mail, WhatsApp conectados ao HubSpot).', 'docs': 'docs/integrations/10-chat-e-atendimento.md'},
    {'id': 'freshdesk', 'name': 'Freshdesk', 'category': 'chat', 'auth': 'Chave de API', 'status': 'beta', 'description': 'Tickets e conversas, com notas privadas descartadas.', 'docs': 'docs/integrations/10-chat-e-atendimento.md'},
    {'id': 'intercom', 'name': 'Intercom', 'category': 'chat', 'auth': 'Access Token', 'status': 'beta', 'description': 'Conversas encerradas, com notas internas descartadas.', 'docs': 'docs/integrations/10-chat-e-atendimento.md'},
    {'id': 'twilio', 'name': 'Twilio', 'category': 'telefonia', 'auth': 'Account SID + token', 'status': 'beta', 'description': 'Gravações de ligações transcritas e auditadas.', 'docs': 'docs/integrations/11-telefonia.md'},
    {'id': 'aircall', 'name': 'Aircall', 'category': 'telefonia', 'auth': 'API ID + token', 'status': 'beta', 'description': 'Ligações gravadas, transcritas e auditadas, já com o atendente identificado.', 'docs': 'docs/integrations/11-telefonia.md'},
]

# ---------------------------------------------------------------- Credenciais criptografadas em repouso
_KEY_FILE = tenancy.DATA / 'secret.key'
_fernet = None
def _crypto():
    """Chave mestra: variável QUALIVIA_SECRET_KEY (produção) ou arquivo data/secret.key gerado no 1º uso (desenvolvimento)."""
    global _fernet
    if _fernet is None:
        from cryptography.fernet import Fernet
        key = os.getenv('QUALIVIA_SECRET_KEY', '').strip()
        if not key:
            if not _KEY_FILE.exists(): _KEY_FILE.write_bytes(Fernet.generate_key())
            key = _KEY_FILE.read_text().strip()
        _fernet = Fernet(key.encode() if isinstance(key, str) else key)
    return _fernet
def encrypt(value): return _crypto().encrypt(json.dumps(value).encode()).decode() if value else ''
def decrypt(token): return json.loads(_crypto().decrypt(token.encode())) if token else None

# ---------------------------------------------------------------- Tabelas (no banco do cliente)
def init(connect):
    with connect() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS integrations (id TEXT PRIMARY KEY, provider TEXT NOT NULL, name TEXT, status TEXT, config TEXT, secret TEXT,
                     created TEXT, last_sync TEXT, imported INTEGER DEFAULT 0, audited INTEGER DEFAULT 0, last_error TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS api_keys (id TEXT PRIMARY KEY, name TEXT, prefix TEXT, hash TEXT UNIQUE, scopes TEXT, created TEXT, created_by TEXT,
                     expires TEXT, revoked TEXT, last_used TEXT, uses INTEGER DEFAULT 0)''')
        c.execute('''CREATE TABLE IF NOT EXISTS ingest_jobs (id TEXT PRIMARY KEY, source TEXT, kind TEXT, external_id TEXT, content_hash TEXT, status TEXT, meeting_id TEXT,
                     error TEXT, created TEXT, updated TEXT, key_id TEXT, payload TEXT)''')
        c.execute('CREATE INDEX IF NOT EXISTS ingest_ext ON ingest_jobs(source, kind, external_id)')
        c.execute('CREATE TABLE IF NOT EXISTS employee_map (source TEXT, external_id TEXT, member TEXT, PRIMARY KEY (source, external_id))')
        c.execute('CREATE TABLE IF NOT EXISTS usage_events (at REAL, kind TEXT, units REAL, detail TEXT)')
        c.execute('CREATE TABLE IF NOT EXISTS upload_tokens (token_hash TEXT PRIMARY KEY, job TEXT, filename TEXT, size INTEGER, expires REAL, used INTEGER DEFAULT 0)')

def now(): return datetime.now(timezone.utc).isoformat()

def record_usage(connect, kind, units, detail=''):
    try:
        with connect() as c: c.execute('INSERT INTO usage_events VALUES (?,?,?,?)', (time.time(), kind, float(units or 0), str(detail)[:200]))
    except Exception: pass

def usage_summary(connect, days=30):
    since = time.time() - days * 86400
    with connect() as c: rows = c.execute('SELECT kind, COUNT(*), COALESCE(SUM(units),0) FROM usage_events WHERE at>=? GROUP BY kind', (since,)).fetchall()
    return {r[0]: {'events': r[1], 'units': r[2]} for r in rows}

# ---------------------------------------------------------------- Chaves da QualivIA Integration API
SCOPES = {'ingest:write': 'Enviar atendimentos, reuniões, ligações e arquivos', 'ingest:read': 'Consultar jobs e auditorias', 'records:delete': 'Excluir registros enviados'}
def create_key(connect, tenant_id, name, scopes, days, user):
    name = str(name or '').strip()[:60]
    if not name: raise ValueError('Dê um nome à chave (ex.: “Sistema de atendimento”).')
    scopes = [s for s in (scopes or []) if s in SCOPES] or ['ingest:write', 'ingest:read']
    try: days = int(days or 0)
    except ValueError: raise ValueError('Validade inválida.')
    if days < 0 or days > 730: raise ValueError('Validade: de 1 a 730 dias (0 = sem vencimento).')
    secret = f'qvk_{tenant_id}_{secrets.token_urlsafe(32)}'
    kid = 'k-' + uuid.uuid4().hex[:10]
    expires = datetime.fromtimestamp(time.time() + days * 86400, timezone.utc).isoformat() if days else None
    with connect() as c:
        c.execute('INSERT INTO api_keys (id,name,prefix,hash,scopes,created,created_by,expires) VALUES (?,?,?,?,?,?,?,?)',
                  (kid, name, secret[:18] + '…', _hash(secret), json.dumps(scopes), now(), user, expires))
    return {'id': kid, 'secret': secret, 'scopes': scopes, 'expires': expires}
def _hash(secret): return hashlib.sha256(secret.encode()).hexdigest()
def list_keys(connect):
    with connect() as c: rows = [dict(r) for r in c.execute('SELECT id,name,prefix,scopes,created,created_by,expires,revoked,last_used,uses FROM api_keys ORDER BY created DESC')]
    for r in rows: r['scopes'] = json.loads(r['scopes'] or '[]')
    return rows
def revoke_key(connect, kid):
    with connect() as c:
        if not c.execute('UPDATE api_keys SET revoked=? WHERE id=? AND revoked IS NULL', (now(), kid)).rowcount: raise ValueError('Chave não encontrada ou já revogada.')

def tenant_from_key(secret):
    """A empresa vem da CREDENCIAL (nunca do corpo da requisição): qvk_<empresa>_<segredo>, conferida pelo hash no banco dela."""
    m = re.fullmatch(r'qvk_((?:c-[0-9a-f]{10})|principal)_[A-Za-z0-9_\-]{30,}', secret or '')
    return m.group(1) if m else None
def verify_key(connect, secret, scope):
    with connect() as c: row = c.execute('SELECT * FROM api_keys WHERE hash=?', (_hash(secret),)).fetchone()
    if not row: raise PermissionError('Chave de API inválida.')
    if row['revoked']: raise PermissionError('Chave de API revogada.')
    if row['expires'] and row['expires'] < now(): raise PermissionError('Chave de API vencida.')
    if scope not in json.loads(row['scopes'] or '[]'): raise PermissionError(f'Esta chave não tem a permissão {scope}.')
    with connect() as c: c.execute('UPDATE api_keys SET last_used=?, uses=uses+1 WHERE id=?', (now(), row['id']))
    return dict(row)

_rate = {}
_rate_lock = threading.Lock()
def rate_limit(key_id, per_minute=120):
    t = time.time()
    with _rate_lock:
        hits = [x for x in _rate.get(key_id, []) if x > t - 60]
        if len(hits) >= per_minute: return False
        _rate[key_id] = hits + [t]
    return True

# ---------------------------------------------------------------- Minimização de dados (antes de ir para a IA)
_PII = [(re.compile(r'[\w.+-]+@[\w-]+\.[\w.-]+'), '[e-mail]'),
        (re.compile(r'\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b'), '[CPF]'),
        (re.compile(r'\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b'), '[CNPJ]'),
        (re.compile(r'(?<!\d)(?:\+?55\s?)?\(?\d{2}\)?\s?9?\d{4}[-\s]?\d{4}(?!\d)'), '[telefone]')]
def mask(text):
    for rx, sub in _PII: text = rx.sub(sub, text)
    return text

# ---------------------------------------------------------------- Normalização: qualquer origem → registro padrão do QualivIA
KINDS = {'chat': 'Chat', 'whatsapp': 'WhatsApp', 'meeting': 'Reunião', 'call': 'Ligação'}
SENDERS = {'customer': 'Cliente', 'employee': 'Atendente', 'bot': 'Robô', 'system': 'Mensagem automática', 'internal': 'Nota interna'}
def _ts(value):
    if value in (None, ''): return None
    try: return datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError: raise ValueError(f'Data/hora inválida: {value!r} (use ISO 8601, ex.: 2026-11-22T09:00:00-03:00).')
def _hms(seconds): seconds = max(0, int(seconds)); return '%02d:%02d:%02d' % (seconds // 3600, seconds % 3600 // 60, seconds % 60)
def _text(value, limit=20000): return re.sub(r'\s+', ' ', str(value or '')).strip()[:limit]

def normalize(kind, p, source, include_internal=False):
    """Valida o payload e devolve o registro normalizado (transcrição com tempo de cada fala + métricas)."""
    if kind not in KINDS: raise ValueError('Tipo inválido.')
    if not isinstance(p, dict): raise ValueError('Envie um objeto JSON.')
    ext = _text(p.get('external_id'), 200)
    if not ext: raise ValueError('Campo obrigatório: external_id.')
    if kind == 'chat' and p.get('type') == 'whatsapp': kind = 'whatsapp'
    started, ended = _ts(p.get('started_at')), _ts(p.get('ended_at'))
    rec = {'kind': kind, 'source': _text(p.get('source') or source, 80), 'external_id': ext, 'employee_external_id': _text(p.get('employee_external_id'), 120),
           'employee_name': _text(p.get('employee_name'), 120), 'department': _text(p.get('department_external_id') or p.get('department'), 120),
           'title': _text(p.get('title'), 200), 'customer': _text(p.get('customer_name') or p.get('client_name'), 120),
           'started_at': started.isoformat() if started else None, 'ended_at': ended.isoformat() if ended else None,
           'status': _text(p.get('status'), 40), 'tags': [_text(t, 60) for t in (p.get('tags') or [])][:30], 'csat': p.get('csat'),
           'template_id': _text(p.get('template_id'), 60), 'metrics': {}}
    lines = []
    if kind in ('chat', 'whatsapp'):
        msgs = p.get('messages')
        if not isinstance(msgs, list) or not msgs: raise ValueError('Atendimento sem mensagens: envie "messages" com pelo menos uma mensagem.')
        if len(msgs) > 5000: raise ValueError('Máximo de 5.000 mensagens por atendimento.')
        parsed = []
        for i, m in enumerate(msgs):
            if not isinstance(m, dict): raise ValueError(f'messages[{i}] deve ser um objeto.')
            who = m.get('sender_type')
            if who not in SENDERS: raise ValueError(f'messages[{i}].sender_type deve ser um de: {", ".join(SENDERS)}.')
            if who == 'internal' and not include_internal: continue
            parsed.append((_ts(m.get('timestamp')), who, _text(m.get('sender_name'), 80), _text(m.get('text'))))
        parsed.sort(key=lambda x: x[0] or datetime.min.replace(tzinfo=timezone.utc))
        base = started or next((x[0] for x in parsed if x[0]), None)
        first_customer = next((x[0] for x in parsed if x[1] == 'customer' and x[0]), None)
        first_reply = next((x[0] for x in parsed if x[1] == 'employee' and x[0] and first_customer and x[0] >= first_customer), None)
        gaps, last_customer = [], None
        for t, who, name, text in parsed:
            if who == 'customer' and t: last_customer = t
            if who == 'employee' and t and last_customer: gaps.append((t - last_customer).total_seconds()); last_customer = None
            label = SENDERS[who] + (f' ({name})' if name and who in ('employee', 'customer') else '')
            if text: lines.append(f'[{_hms((t - base).total_seconds()) if t and base else "--:--:--"}] {label}: {text}')
        rec['metrics'] = {'mensagens': len(parsed), 'primeira_resposta_s': round((first_reply - first_customer).total_seconds()) if first_reply and first_customer else None,
                          'tempo_medio_resposta_s': round(sum(gaps) / len(gaps)) if gaps else None, 'transferencias': int(p.get('transfers') or 0)}
    else:
        segs = p.get('segments')
        if isinstance(segs, list) and segs:
            for i, s in enumerate(segs[:20000]):
                if not isinstance(s, dict) or not _text(s.get('text')): continue
                start = s.get('start_seconds')
                speaker = _text(s.get('speaker') or 'Participante', 80)
                lines.append(f'[{_hms(float(start)) if isinstance(start, (int, float)) else "--:--:--"}] {speaker}: {_text(s.get("text"))}')
        elif _text(p.get('transcript'), 10):
            lines = [str(p['transcript'])[:400000]]
        rec['metrics'] = {'duracao_s': int(p.get('duration_seconds') or 0) or None}
        rec['participants'] = [_text(x, 80) for x in (p.get('participants') or [])][:50]
    rec['transcript'] = mask('\n'.join(lines)) if p.get('mask_pii', True) else '\n'.join(lines)
    rec['content_hash'] = hashlib.sha256(json.dumps([kind, rec['transcript'], rec['employee_external_id'], rec['template_id']]).encode()).hexdigest()
    return rec

# ---------------------------------------------------------------- API Personalizada (REST do cliente) — segura contra SSRF
MAX_BODY = 5 * 1024 * 1024
def _public_ip(ip):
    a = ipaddress.ip_address(ip)
    return a.is_global and not (a.is_private or a.is_loopback or a.is_link_local or a.is_multicast or a.is_reserved or a.is_unspecified)
def safe_get(url, headers=None, timeout=20):
    """GET só para HTTPS público na porta 443: resolve o DNS, recusa IP interno/localhost/metadata, conecta no IP
    já validado (evita DNS rebinding), confere o certificado do domínio e não segue redirecionamentos."""
    from urllib.parse import urlsplit
    u = urlsplit(url)
    if u.scheme != 'https' or not u.hostname: raise ValueError('Use uma URL HTTPS pública (https://…).')
    if u.port not in (None, 443): raise ValueError('Por segurança, só a porta 443 (HTTPS padrão) é permitida.')
    if u.username or u.password: raise ValueError('Não coloque usuário/senha na URL; use o campo de autenticação.')
    host = u.hostname
    try: ip = ipaddress.ip_address(host); raise ValueError('Use o nome do domínio, não um endereço IP.')
    except ValueError as e:
        if 'domínio' in str(e): raise
    try: infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror: raise ValueError(f'Domínio não encontrado: {host}.')
    ips = sorted({i[4][0] for i in infos})
    if not ips or not all(_public_ip(x) for x in ips): raise ValueError('O endereço aponta para uma rede interna ou reservada e foi bloqueado por segurança.')
    import http.client
    ctx = ssl.create_default_context()
    sock = socket.create_connection((ips[0], 443), timeout=timeout)
    conn = http.client.HTTPSConnection(host, 443, timeout=timeout, context=ctx)
    conn.sock = ctx.wrap_socket(sock, server_hostname=host)
    path = (u.path or '/') + ('?' + u.query if u.query else '')
    conn.request('GET', path, headers=dict({'Accept': 'application/json', 'User-Agent': 'QualivIA-Integracoes/1.0'}, **(headers or {})))
    r = conn.getresponse()
    if 300 <= r.status < 400: raise ValueError(f'A API respondeu com redirecionamento (HTTP {r.status}); informe a URL final.')
    body = r.read(MAX_BODY + 1); conn.close()
    if len(body) > MAX_BODY: raise ValueError('Resposta maior que 5 MB; use paginação menor.')
    if r.status in (401, 403): raise ValueError(f'A API recusou a credencial (HTTP {r.status}).')
    if r.status == 429: raise ValueError('A API do seu sistema limitou as requisições (HTTP 429). Tente mais tarde ou reduza a frequência.')
    if r.status >= 400: raise ValueError(f'A API respondeu HTTP {r.status}.')
    try: return json.loads(body)
    except ValueError: raise ValueError('A resposta não é JSON.')

def get_path(data, path):
    """Caminho declarativo simples: "data.items", "agent.id", "messages" (sem código, sem expressões)."""
    if not path: return data
    cur = data
    for part in str(path).split('.'):
        if not re.fullmatch(r'[A-Za-z0-9_\-]{1,60}', part): raise ValueError(f'Caminho inválido: {path!r}.')
        if isinstance(cur, dict): cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur): cur = cur[int(part)]
        else: return None
    return cur

MAPPING_FIELDS = ['items_path', 'external_id', 'employee_external_id', 'employee_name', 'department', 'started_at', 'ended_at',
                  'messages_path', 'message_text', 'message_sender', 'message_timestamp', 'customer_values', 'employee_values', 'bot_values']
def validate_custom(body):
    url = str(body.get('url', '')).strip()
    if not url.startswith('https://'): raise ValueError('Informe a URL completa do endpoint de listagem (https://…).')
    auth = body.get('auth', 'none')
    if auth not in ('none', 'api_key', 'bearer', 'basic'): raise ValueError('Autenticação inválida.')
    mapping = {k: str((body.get('mapping') or {}).get(k, '')).strip()[:120] for k in MAPPING_FIELDS}
    for need in ('external_id', 'messages_path', 'message_text', 'message_sender'):
        if not mapping[need]: raise ValueError(f'Mapeamento obrigatório: {need}.')
    try: freq = int(body.get('frequency') or 0)
    except ValueError: raise ValueError('Frequência inválida.')
    return {'url': url, 'auth': auth, 'header': str(body.get('header') or 'X-API-Key').strip()[:60], 'kind': body.get('kind') if body.get('kind') in ('chat', 'whatsapp') else 'chat',
            'mapping': mapping, 'frequency': max(0, min(1440, freq)), 'template_id': str(body.get('templateId') or '')[:60], 'auto_audit': bool(body.get('autoAudit', True))}

def custom_headers(cfg, secret):
    if cfg['auth'] == 'api_key' and secret: return {cfg['header']: secret.get('token', '')}
    if cfg['auth'] == 'bearer' and secret: return {'Authorization': 'Bearer ' + secret.get('token', '')}
    if cfg['auth'] == 'basic' and secret: return {'Authorization': 'Basic ' + base64.b64encode(f"{secret.get('user', '')}:{secret.get('token', '')}".encode()).decode()}
    return {}

def map_records(cfg, data):
    """Converte a resposta da API do cliente em payloads do formato padrão (os mesmos da QualivIA Integration API)."""
    m = cfg['mapping']; items = get_path(data, m['items_path'])
    if not isinstance(items, list): raise ValueError(f'"{m["items_path"] or "(raiz)"}" não é uma lista na resposta da API.')
    split = lambda s: {x.strip().lower() for x in s.split(',') if x.strip()}
    customers, employees, bots = split(m['customer_values'] or 'customer,cliente,contact'), split(m['employee_values'] or 'agent,atendente,user,employee'), split(m['bot_values'] or 'bot,robo,robô,system')
    out = []
    for it in items[:500]:
        msgs = get_path(it, m['messages_path']) or []
        messages = []
        for msg in msgs if isinstance(msgs, list) else []:
            sender = str(get_path(msg, m['message_sender']) or '').strip().lower()
            kind = 'customer' if sender in customers else 'employee' if sender in employees else 'bot' if sender in bots else 'system'
            messages.append({'sender_type': kind, 'text': get_path(msg, m['message_text']), 'timestamp': get_path(msg, m['message_timestamp']) if m['message_timestamp'] else None})
        out.append({'external_id': str(get_path(it, m['external_id']) or ''), 'employee_external_id': str(get_path(it, m['employee_external_id']) or '') if m['employee_external_id'] else '',
                    'employee_name': str(get_path(it, m['employee_name']) or '') if m['employee_name'] else '', 'department': str(get_path(it, m['department']) or '') if m['department'] else '',
                    'started_at': get_path(it, m['started_at']) if m['started_at'] else None, 'ended_at': get_path(it, m['ended_at']) if m['ended_at'] else None,
                    'type': cfg['kind'], 'messages': messages, 'template_id': cfg.get('template_id') or ''})
    return out
