"""Conectores nativos do QualivIA: buscam atendimentos, ligações e reuniões nas APIs oficiais de cada fornecedor e
devolvem registros no formato da QualivIA Integration API (o mesmo motor de normalização e auditoria).

Regras deste módulo:
- Somente endpoints conferidos na documentação oficial (links e data em docs/integrations/). O que não foi possível
  verificar não é chamado.
- Somente leitura. Hosts fixos por fornecedor; partes informadas pelo cliente (subdomínio, região) são validadas.
- Credenciais chegam já decriptadas do servidor e nunca são registradas em log nem devolvidas ao navegador.
- Arquivos (áudio, vídeo, transcrição) só são baixados na importação e só para registros novos (carga sob demanda).
"""
import base64, hashlib, hmac, html, json, re, time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlencode, urlsplit

import requests

TIMEOUT = 40
MAX_TEXT = 5 * 1024 * 1024           # transcrições baixadas
MAX_AUDIO = 25 * 1024 * 1024         # limite usado para enviar áudio à transcrição da OpenAI
MAX_ITEMS = 200                      # registros por execução (o restante vem na próxima)
TEXT_FILES = ('.vtt', '.txt', '.srt', '.docx', '.pdf')
AUDIO_FILES = ('.mp3', '.m4a', '.wav', '.mp4', '.webm', '.mpeg', '.mpga', '.ogg', '.flac')

class ConnectorError(ValueError): pass

# ---------------------------------------------------------------- HTTP
def _session():
    s = requests.Session(); s.headers['User-Agent'] = 'QualivIA-Integracoes/1.0'; return s
HTTP = _session   # os testes substituem por uma sessão simulada

def _check(r, vendor):
    if r.status_code in (401, 403):
        detail = ''
        try: detail = json.dumps(r.json(), ensure_ascii=False)[:200]
        except Exception: pass
        raise ConnectorError(f'{vendor} recusou a credencial ou a permissão (HTTP {r.status_code}). {detail}'.strip())
    if r.status_code == 404: raise ConnectorError(f'{vendor}: recurso não encontrado (HTTP 404). Confira os dados informados.')
    if r.status_code == 429: raise ConnectorError(f'{vendor} limitou as requisições (HTTP 429). A próxima execução continua de onde parou.')
    if r.status_code >= 400: raise ConnectorError(f'{vendor} respondeu HTTP {r.status_code}.')
    return r

def _json(s, method, url, vendor, **kw):
    kw.setdefault('timeout', TIMEOUT)
    try: r = s.request(method, url, **kw)
    except requests.RequestException as e: raise ConnectorError(f'Falha de conexão com {vendor}: {e.__class__.__name__}.')
    _check(r, vendor)
    try: return r.json()
    except ValueError: raise ConnectorError(f'{vendor} não respondeu JSON.')

def _bytes(s, url, vendor, limit, **kw):
    """Download com limite de tamanho (para no meio se passar do limite)."""
    if urlsplit(url).scheme != 'https': raise ConnectorError(f'{vendor}: link de arquivo não é HTTPS.')
    kw.setdefault('timeout', 300)
    try:
        with s.get(url, stream=True, **kw) as r:
            _check(r, vendor); out = bytearray()
            for chunk in r.iter_content(1024 * 256):
                out += chunk
                if len(out) > limit: raise ConnectorError(f'Arquivo acima de {limit // 1024 // 1024} MB.')
            return bytes(out)
    except requests.RequestException as e: raise ConnectorError(f'Falha ao baixar arquivo de {vendor}: {e.__class__.__name__}.')

def _basic(user, password): return 'Basic ' + base64.b64encode(f'{user}:{password}'.encode()).decode()
def _iso(ts):
    if ts in (None, ''): return None
    if isinstance(ts, (int, float)): return datetime.fromtimestamp(ts / 1000 if ts > 1e11 else ts, timezone.utc).isoformat()
    s = str(ts).strip()
    try: return datetime.fromisoformat(s.replace('Z', '+00:00')).isoformat()
    except ValueError: pass
    try:
        from email.utils import parsedate_to_datetime   # Twilio usa RFC 2822
        return parsedate_to_datetime(s).isoformat()
    except Exception: return None
def _strip_html(v): return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', str(v or '')))).strip()
def _since(state, cfg, days=7):
    """Ponto de partida: último sincronismo, ou N dias atrás (configurável) na primeira execução."""
    if state.get('since'): return datetime.fromisoformat(state['since'])
    return datetime.now(timezone.utc) - timedelta(days=int(cfg.get('initial_days') or days))
def _slug_ok(v, what):
    v = str(v or '').strip().lower()
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}', v): raise ConnectorError(f'{what} inválido: use só letras, números e hífen.')
    return v
def _list(v): return [x.strip() for x in re.split(r'[,;\n]', str(v or '')) if x.strip()]

# ---------------------------------------------------------------- Transcrições (VTT/SRT) → falas com tempo
def parse_captions(text):
    """WebVTT/SRT → [{'speaker','start_seconds','text'}]. Aceita "<v Nome>fala" e "Nome: fala"."""
    segs, start = [], None
    for raw in str(text).replace('\r', '').split('\n'):
        line = raw.strip()
        m = re.match(r'(\d{1,2}:)?(\d{2}):(\d{2})[.,](\d{3})\s*-->', line)
        if m:
            start = int((m.group(1) or '0:')[:-1]) * 3600 + int(m.group(2)) * 60 + int(m.group(3)); continue
        if not line or line == 'WEBVTT' or line.isdigit() or line.startswith(('NOTE', 'STYLE')) or start is None: continue
        sp, body = 'Participante', line
        v = re.match(r'<v(?:\.[^ >]*)?\s+([^>]+)>(.*)', line)
        if v: sp, body = v.group(1).strip(), v.group(2)
        else:
            c = re.match(r'([^:]{2,60}):\s+(.+)', line)
            if c: sp, body = c.group(1).strip(), c.group(2)
        body = re.sub(r'</?[^>]+>', '', body).strip()
        if not body: continue
        if segs and segs[-1]['start_seconds'] == start and segs[-1]['speaker'] == sp: segs[-1]['text'] += ' ' + body
        else: segs.append({'speaker': sp, 'start_seconds': start, 'text': body})
    return segs

def media_loader(s, url, vendor, filename, headers=None, auth=None):
    """Carga sob demanda de um arquivo: ('text', bytes, nome) ou ('audio', bytes, nome)."""
    ext = '.' + filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    def load():
        if ext in TEXT_FILES: return ('text', _bytes(s, url, vendor, MAX_TEXT, headers=headers or {}, auth=auth), filename)
        return ('audio', _bytes(s, url, vendor, MAX_AUDIO, headers=headers or {}, auth=auth), filename)
    return load

# ================================================================ Zoom (Server-to-Server OAuth)
# Docs: developers.zoom.us/docs/internal-apps/s2s-oauth/ · developers.zoom.us/docs/api/meetings/ (List all recordings)
def zoom_token(s, cfg, sec):
    acc = str(cfg.get('account_id') or '').strip()
    if not acc or not sec.get('client_secret') or not cfg.get('client_id'): raise ConnectorError('Informe Account ID, Client ID e Client Secret do app Server-to-Server OAuth.')
    d = _json(s, 'POST', 'https://zoom.us/oauth/token?' + urlencode({'grant_type': 'account_credentials', 'account_id': acc}), 'Zoom',
              headers={'Authorization': _basic(cfg['client_id'], sec['client_secret'])})
    return d['access_token']

def zoom_fetch(cfg, sec, state, test=False):
    s = HTTP(); tok = zoom_token(s, cfg, sec); h = {'Authorization': 'Bearer ' + tok}
    since, today = _since(state, cfg).date(), datetime.now(timezone.utc).date()
    out = []
    for user in _list(cfg.get('users')) or ['me']:
        frm = since
        while frm <= today and len(out) < MAX_ITEMS:   # a API aceita no máximo 1 mês por consulta
            to = min(frm + timedelta(days=29), today); token = ''
            while True:
                q = {'from': frm.isoformat(), 'to': to.isoformat(), 'page_size': 300}
                if token: q['next_page_token'] = token
                d = _json(s, 'GET', f'https://api.zoom.us/v2/users/{quote(user, safe="@")}/recordings?' + urlencode(q), 'Zoom', headers=h)
                for m in d.get('meetings') or []:
                    files = m.get('recording_files') or []
                    cap = next((f for f in files if str(f.get('file_extension', '')).upper() == 'VTT' and f.get('file_type') in ('TRANSCRIPT', 'CC')), None)
                    aud = next((f for f in files if f.get('file_type') == 'M4A'), None) or next((f for f in files if f.get('file_type') == 'MP4'), None)
                    pick = cap or aud
                    if not pick or not pick.get('download_url'): continue
                    name = f"zoom_{m.get('id')}.{'vtt' if pick is cap else str(pick.get('file_extension') or 'm4a').lower()}"
                    out.append({'type': 'meeting', 'external_id': str(m.get('uuid')), 'title': m.get('topic') or 'Reunião Zoom', 'started_at': _iso(m.get('start_time')),
                                'duration_seconds': int(m.get('duration') or 0) * 60, 'employee_external_id': m.get('host_email') or user, 'version': pick.get('id') or pick.get('recording_end'),
                                '_load': media_loader(s, pick['download_url'], 'Zoom', name, headers=h)})
                token = d.get('next_page_token') or ''
                if not token or test: break
            if test: break
            frm = to + timedelta(days=1)
    return out

# ================================================================ Microsoft Graph (Teams e OneDrive/SharePoint)
# Docs: learn.microsoft.com/.../v2-oauth2-client-creds-grant-flow · onlinemeeting-getalltranscripts · calltranscript-get
#       driveitem-list-children · driveitem-get-content
GRAPH = 'https://graph.microsoft.com/v1.0'
def graph_token(s, cfg, sec):
    tenant = str(cfg.get('tenant_id') or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9.-]{3,100}', tenant): raise ConnectorError('Informe o Tenant ID (diretório) do Microsoft Entra.')
    if not cfg.get('client_id') or not sec.get('client_secret'): raise ConnectorError('Informe Client ID e Client Secret do aplicativo registrado no Entra.')
    d = _json(s, 'POST', f'https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token', 'Microsoft Entra',
              data={'client_id': cfg['client_id'], 'client_secret': sec['client_secret'], 'scope': 'https://graph.microsoft.com/.default', 'grant_type': 'client_credentials'})
    return {'Authorization': 'Bearer ' + d['access_token']}

def _graph_user(s, h, u):
    if re.fullmatch(r'[0-9a-fA-F-]{36}', u): return u, u
    d = _json(s, 'GET', f'{GRAPH}/users/{quote(u)}?$select=id,displayName', 'Microsoft Graph', headers=h)   # requer User.Read.All
    return d['id'], d.get('displayName') or u

def teams_fetch(cfg, sec, state, test=False):
    s = HTTP(); h = graph_token(s, cfg, sec); since = _since(state, cfg); out = []
    organizers = _list(cfg.get('organizers'))
    if not organizers: raise ConnectorError('Informe os organizadores (e-mail ou ID do usuário) cujas reuniões serão auditadas.')
    for org in organizers:
        uid, name = _graph_user(s, h, org)
        url = (f"{GRAPH}/users/{uid}/onlineMeetings/getAllTranscripts(meetingOrganizerUserId='{uid}',"
               f"startDateTime={since.strftime('%Y-%m-%dT%H:%M:%SZ')})")
        while url and len(out) < MAX_ITEMS:
            d = _json(s, 'GET', url, 'Microsoft Graph', headers=h)
            for t in d.get('value') or []:
                mid, tid = t.get('meetingId'), t.get('id')
                if not mid or not tid: continue
                content = f'{GRAPH}/users/{uid}/onlineMeetings/{mid}/transcripts/{tid}/content'
                def load(content=content, tid=tid):
                    try: raw = _bytes(s, content + '?$format=text/vtt', 'Microsoft Graph', MAX_TEXT, headers=h)
                    except ConnectorError as e:
                        if '403' not in str(e): raise
                        # Locatário sem atribuição de falantes: a documentação indica o formato texto, sem nomes.
                        raw = _bytes(s, content, 'Microsoft Graph', MAX_TEXT, headers=dict(h, Accept='application/vnd.microsoft.graph.transcript+text'))
                    return ('text', raw, f'teams_{tid}.vtt')
                out.append({'type': 'meeting', 'external_id': tid, 'title': 'Reunião do Teams', 'started_at': _iso(t.get('createdDateTime')),
                            'employee_external_id': uid, 'employee_name': name, 'version': t.get('endDateTime') or t.get('createdDateTime'), '_load': load})
            url = None if test else d.get('@odata.nextLink')
    return out

def onedrive_fetch(cfg, sec, state, test=False):
    s = HTTP(); h = graph_token(s, cfg, sec)
    drive = str(cfg.get('drive_id') or '').strip()
    if not drive:
        user = str(cfg.get('user') or '').strip()
        if not user: raise ConnectorError('Informe o ID do drive (biblioteca do SharePoint) ou o e-mail do dono do OneDrive.')
        drive = _json(s, 'GET', f'{GRAPH}/users/{quote(user)}/drive?$select=id', 'Microsoft Graph', headers=h)['id']
    folder = str(cfg.get('folder') or '').strip().strip('/')
    root = f'{GRAPH}/drives/{drive}/root' + (f':/{quote(folder)}:' if folder else '')
    since, out = _since(state, cfg, 30), []
    def walk(url, analyst, depth):
        while url and len(out) < MAX_ITEMS:
            d = _json(s, 'GET', url, 'Microsoft Graph', headers=h)
            for it in d.get('value') or []:
                if 'folder' in it and depth < 2: walk(f"{GRAPH}/drives/{drive}/items/{it['id']}/children", analyst or it['name'], depth + 1)
                elif 'file' in it:
                    ext = '.' + it['name'].rsplit('.', 1)[-1].lower() if '.' in it['name'] else ''
                    mod = _iso(it.get('lastModifiedDateTime'))
                    if ext not in TEXT_FILES + AUDIO_FILES or (mod and datetime.fromisoformat(mod) < since): continue
                    out.append({'type': cfg.get('content') or 'meeting', 'external_id': it['id'], 'title': it['name'].rsplit('.', 1)[0], 'started_at': _iso(it.get('createdDateTime')),
                                'employee_name': analyst or '', 'employee_external_id': analyst or '', 'version': it.get('eTag') or mod,
                                '_load': media_loader(s, f"{GRAPH}/drives/{drive}/items/{it['id']}/content", 'Microsoft Graph', it['name'], headers=h)})
            url = None if test else d.get('@odata.nextLink')
    walk(root + '/children', '', 0)
    return out

# ================================================================ Dropbox
# Docs: docs.dropboxapi.com (authorization, files/list_folder, files/list_folder/continue, files/download)
def dropbox_exchange(cfg, sec, code):
    """Troca o código de autorização (fluxo sem redirecionamento, token_access_type=offline) por refresh token."""
    d = _json(HTTP(), 'POST', 'https://api.dropboxapi.com/oauth2/token', 'Dropbox',
              data={'grant_type': 'authorization_code', 'code': code.strip(), 'client_id': cfg.get('app_key'), 'client_secret': sec.get('app_secret')})
    if not d.get('refresh_token'): raise ConnectorError('O Dropbox não devolveu refresh token. Gere o código pelo link de autorização desta tela.')
    return d['refresh_token']
def dropbox_auth_url(app_key): return 'https://www.dropbox.com/oauth2/authorize?' + urlencode({'client_id': app_key, 'response_type': 'code', 'token_access_type': 'offline'})

def dropbox_fetch(cfg, sec, state, test=False):
    s = HTTP()
    if not sec.get('refresh_token'): raise ConnectorError('Autorize o acesso: abra o link de autorização, copie o código e salve a conexão.')
    tok = _json(s, 'POST', 'https://api.dropboxapi.com/oauth2/token', 'Dropbox',
                data={'grant_type': 'refresh_token', 'refresh_token': sec['refresh_token'], 'client_id': cfg.get('app_key'), 'client_secret': sec.get('app_secret')})['access_token']
    h = {'Authorization': 'Bearer ' + tok}
    root = '/' + str(cfg.get('path') or '').strip().strip('/') if str(cfg.get('path') or '').strip('/ ') else ''
    since, out = _since(state, cfg, 30), []
    d = _json(s, 'POST', 'https://api.dropboxapi.com/2/files/list_folder', 'Dropbox', headers=h, json={'path': root, 'recursive': True, 'limit': 2000})
    while True:
        for e in d.get('entries') or []:
            if e.get('.tag') != 'file': continue
            name = e['name']; ext = '.' + name.rsplit('.', 1)[-1].lower() if '.' in name else ''
            mod = _iso(e.get('server_modified'))
            if ext not in TEXT_FILES + AUDIO_FILES or (mod and datetime.fromisoformat(mod) < since): continue
            rel = e.get('path_display', '')[len(root):].strip('/').split('/')
            analyst = rel[0] if len(rel) > 1 else ''
            def load(fid=e['id'], name=name, ext=ext):
                hh = dict(h, **{'Dropbox-API-Arg': json.dumps({'path': fid})})
                try: r = s.post('https://content.dropboxapi.com/2/files/download', headers=hh, timeout=300, stream=True)
                except requests.RequestException as x: raise ConnectorError(f'Falha ao baixar do Dropbox: {x.__class__.__name__}.')
                _check(r, 'Dropbox'); limit = MAX_TEXT if ext in TEXT_FILES else MAX_AUDIO; buf = bytearray()
                for chunk in r.iter_content(1024 * 256):
                    buf += chunk
                    if len(buf) > limit: raise ConnectorError(f'Arquivo acima de {limit // 1024 // 1024} MB.')
                return ('text' if ext in TEXT_FILES else 'audio', bytes(buf), name)
            out.append({'type': cfg.get('content') or 'meeting', 'external_id': e['id'], 'title': name.rsplit('.', 1)[0], 'started_at': mod,
                        'employee_name': analyst, 'employee_external_id': analyst, 'version': e.get('rev'), '_load': load})
            if len(out) >= MAX_ITEMS: return out
        if test or not d.get('has_more'): return out
        d = _json(s, 'POST', 'https://api.dropboxapi.com/2/files/list_folder/continue', 'Dropbox', headers=h, json={'cursor': d['cursor']})

# ================================================================ Amazon S3 / Google Cloud Storage (XML, SigV4)
# Docs: docs.aws.amazon.com/AmazonS3/latest/API/API_ListObjectsV2.html · AWS Signature Version 4
#       GCS: docs.cloud.google.com/storage/docs/interoperability (chaves HMAC; região "auto" NÃO verificada)
def _sigv4(method, host, path, query, region, ak, sk, service='s3'):
    t = datetime.now(timezone.utc); amz = t.strftime('%Y%m%dT%H%M%SZ'); day = t.strftime('%Y%m%d')
    cq = '&'.join(f'{quote(k, safe="-_.~")}={quote(str(v), safe="-_.~")}' for k, v in sorted(query.items()))
    payload = hashlib.sha256(b'').hexdigest()
    ch = f'host:{host}\nx-amz-content-sha256:{payload}\nx-amz-date:{amz}\n'; sh = 'host;x-amz-content-sha256;x-amz-date'
    creq = '\n'.join([method, quote(path, safe='/-_.~'), cq, ch, sh, payload])
    scope = f'{day}/{region}/{service}/aws4_request'
    sts = '\n'.join(['AWS4-HMAC-SHA256', amz, scope, hashlib.sha256(creq.encode()).hexdigest()])
    k = ('AWS4' + sk).encode()
    for part in (day, region, service, 'aws4_request'): k = hmac.new(k, part.encode(), hashlib.sha256).digest()
    sig = hmac.new(k, sts.encode(), hashlib.sha256).hexdigest()
    return {'x-amz-date': amz, 'x-amz-content-sha256': payload, 'Authorization': f'AWS4-HMAC-SHA256 Credential={ak}/{scope}, SignedHeaders={sh}, Signature={sig}'}, cq

def s3_fetch(cfg, sec, state, test=False):
    import xml.etree.ElementTree as ET
    s = HTTP(); bucket = str(cfg.get('bucket') or '').strip()
    if not re.fullmatch(r'[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]', bucket): raise ConnectorError('Nome do bucket inválido.')
    ak, sk = str(cfg.get('access_key') or '').strip(), sec.get('secret_key') or ''
    if not ak or not sk: raise ConnectorError('Informe Access Key e Secret Key (somente leitura).')
    if cfg.get('provider') == 'gcs': host, base, region = 'storage.googleapis.com', f'/{bucket}/', 'auto'
    else:
        region = _slug_ok(cfg.get('region') or 'us-east-1', 'Região')
        host, base = f'{bucket}.s3.{region}.amazonaws.com', '/'
    prefix = str(cfg.get('prefix') or '').lstrip('/'); since, out, token = _since(state, cfg, 30), [], ''
    ns = lambda tag: tag.split('}', 1)[-1]
    while len(out) < MAX_ITEMS:
        q = {'list-type': '2', 'prefix': prefix, 'max-keys': '1000'}
        if token: q['continuation-token'] = token
        hdr, cq = _sigv4('GET', host, base, q, region, ak, sk)
        try: r = s.get(f'https://{host}{base}?{cq}', headers=hdr, timeout=TIMEOUT)
        except requests.RequestException as e: raise ConnectorError(f'Falha de conexão com o armazenamento: {e.__class__.__name__}.')
        _check(r, 'Armazenamento S3')
        root = ET.fromstring(r.content); items = {}
        for c in root:
            if ns(c.tag) != 'Contents': continue
            items = {ns(x.tag): x.text for x in c}
            key = items.get('Key') or ''; ext = '.' + key.rsplit('.', 1)[-1].lower() if '.' in key else ''
            mod = _iso(items.get('LastModified'))
            if ext not in TEXT_FILES + AUDIO_FILES or (mod and datetime.fromisoformat(mod) < since): continue
            rel = key[len(prefix):].strip('/').split('/'); analyst = rel[0] if len(rel) > 1 else ''
            def load(key=key, ext=ext):
                path = base + key if cfg.get('provider') == 'gcs' else '/' + key
                hh, _ = _sigv4('GET', host, path, {}, region, ak, sk)
                raw = _bytes(s, f'https://{host}{quote(path, safe="/-_.~")}', 'Armazenamento S3', MAX_TEXT if ext in TEXT_FILES else MAX_AUDIO, headers=hh)
                return ('text' if ext in TEXT_FILES else 'audio', raw, key.rsplit('/', 1)[-1])
            out.append({'type': cfg.get('content') or 'call', 'external_id': key, 'title': key.rsplit('/', 1)[-1].rsplit('.', 1)[0], 'started_at': mod,
                        'employee_name': analyst, 'employee_external_id': analyst, 'version': items.get('ETag'), '_load': load})
        nxt = next((x.text for x in root if ns(x.tag) == 'NextContinuationToken'), None)
        if test or not nxt: break
        token = nxt
    return out

# ================================================================ Zendesk
# Docs: developer.zendesk.com/api-reference/ticketing/ticket-management/incremental_exports/ · tickets/ticket_comments/ · users/users/
def zendesk_fetch(cfg, sec, state, test=False):
    s = HTTP(); sub = _slug_ok(cfg.get('subdomain'), 'Subdomínio'); base = f'https://{sub}.zendesk.com/api/v2'
    if not cfg.get('email') or not sec.get('api_token'): raise ConnectorError('Informe o e-mail do administrador e o token de API.')
    h = {'Authorization': _basic(f"{cfg['email']}/token", sec['api_token'])}
    if state.get('cursor'): url = f"{base}/incremental/tickets/cursor?cursor={quote(state['cursor'])}"
    else: url = f"{base}/incremental/tickets/cursor?start_time={int(min(_since(state, cfg).timestamp(), time.time() - 120))}"
    d = _json(s, 'GET', url, 'Zendesk', headers=h)
    tickets = [t for t in d.get('tickets') or [] if not cfg.get('only_closed', True) or t.get('status') in ('solved', 'closed')][:MAX_ITEMS if not test else 5]
    users = {}
    def who(ids):
        need = [str(i) for i in ids if i and i not in users]
        for i in range(0, len(need), 100):
            for u in _json(s, 'GET', f"{base}/users/show_many?ids={','.join(need[i:i + 100])}", 'Zendesk', headers=h).get('users') or []: users[u['id']] = u
    out = []
    for t in tickets:
        comments, url = [], f"{base}/tickets/{t['id']}/comments?page[size]=100"
        while url:
            c = _json(s, 'GET', url, 'Zendesk', headers=h); comments += c.get('comments') or []
            url = (c.get('links') or {}).get('next') if (c.get('meta') or {}).get('has_more') else None
        who([x.get('author_id') for x in comments] + [t.get('assignee_id')])
        msgs = []
        for c in comments:
            u = users.get(c.get('author_id')) or {}
            kind = 'internal' if c.get('public') is False else 'customer' if u.get('role') == 'end-user' else 'employee' if u else 'system'
            msgs.append({'sender_type': kind, 'sender_name': u.get('name') or '', 'timestamp': c.get('created_at'), 'text': c.get('plain_body') or _strip_html(c.get('html_body') or c.get('body'))})
        if not msgs: continue
        ag = users.get(t.get('assignee_id')) or {}
        out.append({'type': 'whatsapp' if (t.get('via') or {}).get('channel') == 'whatsapp' else 'chat', 'external_id': str(t['id']), 'title': t.get('subject') or f"Ticket {t['id']}",
                    'started_at': t.get('created_at'), 'ended_at': t.get('updated_at'), 'employee_external_id': str(t.get('assignee_id') or ''), 'employee_name': ag.get('name') or '',
                    'status': t.get('status'), 'tags': t.get('tags') or [], 'messages': msgs, 'version': t.get('updated_at')})
    if not test: state['cursor'] = d.get('after_cursor') or state.get('cursor')
    return out

# ================================================================ Freshdesk
# Docs: developers.freshdesk.com/api/ (tickets, conversations, agents)
def freshdesk_fetch(cfg, sec, state, test=False):
    s = HTTP(); dom = _slug_ok(cfg.get('domain'), 'Domínio'); base = f'https://{dom}.freshdesk.com/api/v2'
    if not sec.get('api_key'): raise ConnectorError('Informe a chave de API do Freshdesk.')
    h = {'Authorization': _basic(sec['api_key'], 'X')}; since = _since(state, cfg).strftime('%Y-%m-%dT%H:%M:%SZ')
    tickets, page = [], 1
    while len(tickets) < MAX_ITEMS and page <= 10:
        batch = _json(s, 'GET', f'{base}/tickets?' + urlencode({'updated_since': since, 'per_page': 100, 'page': page}), 'Freshdesk', headers=h)
        tickets += [t for t in batch if not cfg.get('only_closed', True) or t.get('status') in (4, 5)]   # 4 resolvido, 5 fechado
        if len(batch) < 100 or test: break
        page += 1
    agents, out = {}, []
    for t in tickets[:5 if test else MAX_ITEMS]:
        conv, p = [], 1
        while True:
            c = _json(s, 'GET', f"{base}/tickets/{t['id']}/conversations?" + urlencode({'per_page': 100, 'page': p}), 'Freshdesk', headers=h); conv += c
            if len(c) < 100: break
            p += 1
        rid = t.get('responder_id')
        if rid and rid not in agents:
            try: agents[rid] = (_json(s, 'GET', f'{base}/agents/{rid}', 'Freshdesk', headers=h).get('contact') or {}).get('name') or ''
            except ConnectorError: agents[rid] = ''
        msgs = [{'sender_type': 'customer', 'timestamp': t.get('created_at'), 'text': t.get('description_text') or _strip_html(t.get('description'))}] if (t.get('description_text') or t.get('description')) else []
        for c in conv:
            msgs.append({'sender_type': 'internal' if c.get('private') else 'customer' if c.get('incoming') else 'employee', 'timestamp': c.get('created_at'),
                         'sender_name': agents.get(c.get('user_id'), '') if not c.get('incoming') else '', 'text': c.get('body_text') or _strip_html(c.get('body'))})
        if not msgs: continue
        out.append({'type': 'chat', 'external_id': str(t['id']), 'title': t.get('subject') or f"Ticket {t['id']}", 'started_at': t.get('created_at'), 'ended_at': t.get('updated_at'),
                    'employee_external_id': str(rid or ''), 'employee_name': agents.get(rid, ''), 'tags': t.get('tags') or [], 'messages': msgs, 'version': t.get('updated_at')})
    return out

# ================================================================ Intercom
# Docs: developers.intercom.com/docs/references/rest-api/api.intercom.io/conversations/searchconversations · retrieveconversation
def intercom_fetch(cfg, sec, state, test=False):
    s = HTTP()
    if not sec.get('token'): raise ConnectorError('Informe o Access Token do Intercom.')
    h = {'Authorization': 'Bearer ' + sec['token'], 'Accept': 'application/json'}
    since = int(_since(state, cfg).timestamp()); ids, after = [], None
    while len(ids) < MAX_ITEMS:
        body = {'query': {'field': 'updated_at', 'operator': '>', 'value': since}, 'pagination': {'per_page': 5 if test else 50}}
        if after: body['pagination']['starting_after'] = after
        d = _json(s, 'POST', 'https://api.intercom.io/conversations/search', 'Intercom', headers=h, json=body)
        ids += [c for c in d.get('conversations') or [] if not cfg.get('only_closed', True) or c.get('state') == 'closed']
        after = ((d.get('pages') or {}).get('next') or {}).get('starting_after')
        if test or not after: break
    kind = lambda a: {'admin': 'employee', 'team': 'employee', 'bot': 'bot', 'user': 'customer', 'lead': 'customer', 'contact': 'customer'}.get(str((a or {}).get('type', '')).lower(), 'system')
    out = []
    for c in ids[:MAX_ITEMS]:
        full = _json(s, 'GET', f"https://api.intercom.io/conversations/{quote(str(c['id']))}?per_page=500", 'Intercom', headers=h)
        src = full.get('source') or {}
        msgs = [{'sender_type': kind(src.get('author')), 'sender_name': (src.get('author') or {}).get('name') or '', 'timestamp': _iso(full.get('created_at')), 'text': _strip_html(src.get('body'))}] if src.get('body') else []
        for p in ((full.get('conversation_parts') or {}).get('conversation_parts') or []):
            if not p.get('body'): continue
            msgs.append({'sender_type': 'internal' if p.get('part_type') == 'note' else kind(p.get('author')), 'sender_name': (p.get('author') or {}).get('name') or '',
                         'timestamp': _iso(p.get('created_at')), 'text': _strip_html(p.get('body'))})
        if not msgs: continue
        admin = str(full.get('admin_assignee_id') or '')
        name = next((m['sender_name'] for m in msgs if m['sender_type'] == 'employee' and m['sender_name']), '')
        out.append({'type': 'chat', 'external_id': str(full.get('id')), 'title': src.get('subject') and _strip_html(src['subject']) or f"Conversa {full.get('id')}",
                    'started_at': _iso(full.get('created_at')), 'ended_at': _iso(full.get('updated_at')), 'employee_external_id': admin, 'employee_name': name,
                    'messages': msgs, 'version': str(full.get('updated_at'))})
    return out

# ================================================================ HubSpot (Conversations Inbox)
# Docs: developers.hubspot.com/docs/api-reference/conversations-conversations-v3/threads
def hubspot_fetch(cfg, sec, state, test=False):
    s = HTTP()
    if not sec.get('token'): raise ConnectorError('Informe o token do aplicativo privado (escopo conversations.read).')
    h = {'Authorization': 'Bearer ' + sec['token']}; base = 'https://api.hubspot.com/conversations/v3/conversations'
    since = _since(state, cfg); threads, after = [], None
    while len(threads) < MAX_ITEMS:
        q = {'limit': 5 if test else 100}
        if after: q['after'] = after
        d = _json(s, 'GET', f'{base}/threads?' + urlencode(q), 'HubSpot', headers=h)
        for t in d.get('results') or []:
            ts = _iso(t.get('latestMessageTimestamp') or t.get('createdAt'))
            if ts and datetime.fromisoformat(ts) < since: continue
            if cfg.get('only_closed', True) and t.get('status') != 'CLOSED': continue
            threads.append(t)
        after = ((d.get('paging') or {}).get('next') or {}).get('after')
        if test or not after: break
    out = []
    for t in threads[:MAX_ITEMS]:
        msgs, after = [], None
        while True:
            d = _json(s, 'GET', f"{base}/threads/{quote(str(t['id']))}/messages?" + urlencode({'limit': 100, **({'after': after} if after else {})}), 'HubSpot', headers=h)
            for m in d.get('results') or []:
                if m.get('type') not in ('MESSAGE', 'COMMENT') or not (m.get('text') or m.get('richText')): continue
                sender = (m.get('senders') or [{}])[0]; actor = str(sender.get('actorId') or '')
                who = 'internal' if m['type'] == 'COMMENT' else 'employee' if actor.startswith('A-') else 'customer' if actor.startswith('V-') else 'bot' if actor.startswith(('S-', 'I-')) else 'system'
                msgs.append({'sender_type': who, 'sender_name': sender.get('name') or '', 'timestamp': m.get('createdAt'), 'text': m.get('text') or _strip_html(m.get('richText')), '_actor': actor})
            after = ((d.get('paging') or {}).get('next') or {}).get('after')
            if not after: break
        if not msgs: continue
        emp = next((m for m in msgs if m['sender_type'] == 'employee'), {})
        for m in msgs: m.pop('_actor', None)
        out.append({'type': 'chat', 'external_id': str(t['id']), 'title': f"Conversa {t['id']}", 'started_at': t.get('createdAt'), 'ended_at': t.get('closedAt'),
                    'employee_external_id': str(t.get('assignedTo') or emp.get('sender_name') or ''), 'employee_name': emp.get('sender_name') or '', 'messages': msgs,
                    'version': t.get('latestMessageTimestamp')})
    return out

# ================================================================ Telefonia: Twilio e Aircall (gravações → transcrição)
# Docs: twilio.com/docs/voice/api/recording · twilio.com/docs/voice/api/call-resource · developers.aircall.io/api-references
def twilio_fetch(cfg, sec, state, test=False):
    s = HTTP(); sid = str(cfg.get('account_sid') or '').strip()
    if not re.fullmatch(r'AC[0-9a-fA-F]{32}', sid): raise ConnectorError('Account SID inválido (começa com AC).')
    user = str(cfg.get('api_key_sid') or '').strip() or sid
    if not sec.get('auth_token'): raise ConnectorError('Informe o Auth Token (ou o segredo da API Key).')
    auth = (user, sec['auth_token']); base = f'https://api.twilio.com/2010-04-01/Accounts/{sid}'
    url = f'{base}/Recordings.json?' + urlencode({'DateCreated>': _since(state, cfg).strftime('%Y-%m-%d'), 'PageSize': 5 if test else 100})
    out = []
    while url and len(out) < MAX_ITEMS:
        d = _json(s, 'GET', url, 'Twilio', auth=auth)
        for r in d.get('recordings') or []:
            if r.get('status') not in (None, 'completed') or not r.get('call_sid'): continue
            try: call = _json(s, 'GET', f"{base}/Calls/{r['call_sid']}.json", 'Twilio', auth=auth)
            except ConnectorError: call = {}
            inbound = call.get('direction') == 'inbound'
            agent = call.get('to') if inbound else call.get('from')
            out.append({'type': 'call', 'external_id': r['sid'], 'title': f"Ligação {'recebida de' if inbound else 'para'} {call.get('from') if inbound else call.get('to') or ''}".strip(),
                        'started_at': _iso(call.get('start_time') or r.get('date_created')), 'duration_seconds': int(r.get('duration') or 0),
                        'employee_external_id': agent or '', 'version': r['sid'],
                        '_load': media_loader(s, f"{base}/Recordings/{r['sid']}.mp3", 'Twilio', f"twilio_{r['sid']}.mp3", auth=auth)})
        nxt = d.get('next_page_uri'); url = None if test or not nxt else 'https://api.twilio.com' + nxt
    return out

def aircall_fetch(cfg, sec, state, test=False):
    s = HTTP()
    if not cfg.get('api_id') or not sec.get('api_token'): raise ConnectorError('Informe API ID e API Token do Aircall.')
    h = {'Authorization': _basic(cfg['api_id'], sec['api_token'])}; since = int(_since(state, cfg).timestamp()); out, page = [], 1
    while len(out) < MAX_ITEMS:
        d = _json(s, 'GET', 'https://api.aircall.io/v1/calls?' + urlencode({'from': since, 'order': 'asc', 'per_page': 5 if test else 50, 'page': page}), 'Aircall', headers=h)
        for c in d.get('calls') or []:
            if not c.get('recording'): continue
            u = c.get('user') or {}
            out.append({'type': 'call', 'external_id': str(c['id']), 'title': f"Ligação {'recebida' if c.get('direction') == 'inbound' else 'realizada'} · {c.get('raw_digits') or ''}".strip(' ·'),
                        'started_at': _iso(c.get('started_at')), 'duration_seconds': int(c.get('duration') or 0), 'employee_external_id': str(u.get('id') or ''),
                        'employee_name': u.get('name') or '', 'version': str(c['id']),
                        # O link da gravação vale por pouco tempo (1 hora, segundo a documentação): baixa na mesma execução.
                        '_load': media_loader(s, c['recording'], 'Aircall', f"aircall_{c['id']}.mp3")})
        if test or not (d.get('meta') or {}).get('next_page_link'): break
        page += 1
    return out

# ================================================================ Digisac
# Fontes (não há referência oficial legível publicamente): docs.nekt.com/sources/digisac (campos de tickets/mensagens/usuários,
# token pessoal Bearer), github.com/douglara/digisac (filtros where[...] e order[0][0]). O prefixo (/api/v1 ou /v1) é detectado.
def _digisac_base(cfg):
    url = str(cfg.get('url') or '').strip().rstrip('/')
    if not re.match(r'^https://', url): url = 'https://' + url.split('://', 1)[-1]
    u = urlsplit(url)
    if not u.hostname or u.port not in (None, 443) or u.username: raise ConnectorError('Informe o endereço do Digisac da empresa, ex.: https://suaempresa.digisac.app')
    import ipaddress, socket
    try: ipaddress.ip_address(u.hostname); raise ConnectorError('Use o endereço (domínio) do Digisac, não um IP.')
    except ValueError: pass
    try: ips = {i[4][0] for i in socket.getaddrinfo(u.hostname, 443)}
    except socket.gaierror: raise ConnectorError(f'Endereço do Digisac não encontrado: {u.hostname}.')
    if not ips or any(not ipaddress.ip_address(x).is_global for x in ips): raise ConnectorError('O endereço aponta para uma rede interna e foi bloqueado por segurança.')
    path = re.sub(r'/(api/)?v1$', '', u.path.rstrip('/'))
    return f'https://{u.hostname}{path}'

def _digisac_list(d):
    if isinstance(d, list): return d, None
    if isinstance(d, dict):
        rows = d.get('data') if isinstance(d.get('data'), list) else d.get('rows') if isinstance(d.get('rows'), list) else []
        last = d.get('lastPage') or d.get('totalPages')
        return rows, last
    return [], None

def digisac_fetch(cfg, sec, state, test=False):
    s = HTTP()
    if not sec.get('token'): raise ConnectorError('Informe o token de acesso pessoal do Digisac (Conta › API › Tokens de acesso pessoal).')
    h = {'Authorization': 'Bearer ' + sec['token'], 'Accept': 'application/json'}
    root = _digisac_base(cfg); prefix = state.get('prefix')
    def get(path, params):
        nonlocal prefix
        for pre in ([prefix] if prefix else ['/api/v1', '/v1']):
            try:
                d = _json(s, 'GET', f'{root}{pre}{path}?' + urlencode(params), 'Digisac', headers=h)
                prefix = pre; state['prefix'] = pre; return d
            except ConnectorError as e:
                if '404' not in str(e) or pre == '/v1' or prefix: raise
    since = _since(state, cfg)
    users = {}
    try:
        rows, _ = _digisac_list(get('/users', {'limit': 500}))
        users = {str(u.get('id')): u.get('name') or u.get('email') or '' for u in rows}
    except ConnectorError: pass   # token sem permissão para listar usuários: segue sem nomes (use “Pessoas”)
    tickets, page = [], 1
    while len(tickets) < MAX_ITEMS:
        params = {'where[isOpen]': 'false', 'where[updatedAt][$gte]': since.isoformat(), 'order[0][0]': 'updatedAt', 'order[0][1]': 'ASC',
                  'limit': 5 if test else 100, 'page': page}
        rows, last = _digisac_list(get('/tickets', params))
        for t in rows:   # confere também aqui, caso o filtro não seja aplicado pela API
            upd = _iso(t.get('updatedAt') or t.get('endedAt'))
            if t.get('isOpen') is True or (upd and datetime.fromisoformat(upd) < since): continue
            tickets.append(t)
        if test or not rows or len(rows) < params['limit'] or (last and page >= int(last)): break
        page += 1
    out = []
    for t in tickets[:5 if test else MAX_ITEMS]:
        rows, _ = _digisac_list(get('/messages', {'where[ticketId]': t['id'], 'order[0][0]': 'timestamp', 'order[0][1]': 'ASC', 'limit': 1000}))
        msgs = []
        for m in rows:
            if str(m.get('ticketId') or t['id']) != str(t['id']) or m.get('deletedAt'): continue
            kind = m.get('type')
            if kind == 'ticket' or not (m.get('text') or '').strip(): continue      # abertura/fechamento/transferência e mídias sem texto
            who = 'internal' if kind == 'comment' else 'bot' if m.get('isFromBot') or m.get('origin') == 'bot' else 'employee' if m.get('isFromMe') else 'customer'
            msgs.append({'sender_type': who, 'sender_name': users.get(str(m.get('userId')), '') if who == 'employee' else '',
                         'timestamp': _iso(m.get('timestamp') or m.get('createdAt')), 'text': m.get('text')})
        if not msgs: continue
        agent = str(t.get('userId') or next((m.get('userId') for m in rows if m.get('isFromMe') and m.get('userId')), '') or '')
        out.append({'type': cfg.get('content') or 'whatsapp', 'external_id': str(t['id']), 'title': f"Atendimento {t.get('protocol') or t['id']}",
                    'started_at': _iso(t.get('startedAt') or t.get('createdAt')), 'ended_at': _iso(t.get('endedAt')), 'employee_external_id': agent,
                    'employee_name': users.get(agent, ''), 'department': '', 'messages': msgs, 'version': str(t.get('updatedAt') or t.get('endedAt') or '')})
    return out

# ================================================================ Catálogo dos conectores nativos (campos do formulário)
F = lambda key, label, **kw: dict(key=key, label=label, **kw)
GRAPH_FIELDS = [F('tenant_id', 'Tenant ID (diretório)', required=True), F('client_id', 'Client ID do aplicativo', required=True), F('client_secret', 'Client Secret', secret=True, required=True)]
CONNECTORS = {
    'zoom': {'fetch': zoom_fetch, 'kind': 'meeting', 'fields': [F('account_id', 'Account ID', required=True), F('client_id', 'Client ID', required=True), F('client_secret', 'Client Secret', secret=True, required=True),
             F('users', 'Usuários (e-mails) a auditar', hint='separe por vírgula; vazio = dono do app (me)')],
             'help': 'Crie um app “Server-to-Server OAuth” no Zoom Marketplace com o escopo de leitura de gravações em nuvem (cloud_recording:read:list_user_recordings:admin ou recording:read:admin). Usa a transcrição (VTT) da gravação; sem ela, transcreve o áudio.'},
    'microsoft-teams': {'fetch': teams_fetch, 'kind': 'meeting', 'fields': GRAPH_FIELDS + [F('organizers', 'Organizadores das reuniões', required=True, hint='e-mails ou IDs, separados por vírgula')],
             'help': 'Registre um aplicativo no Microsoft Entra com permissão de APLICATIVO OnlineMeetingTranscript.Read.All (e User.Read.All para usar e-mails), dê consentimento de administrador e crie a política de acesso de aplicativo (application access policy) no Teams para os organizadores.'},
    'onedrive': {'fetch': onedrive_fetch, 'kind': 'meeting', 'fields': GRAPH_FIELDS + [F('user', 'E-mail do dono do OneDrive', hint='ou informe o ID do drive abaixo'), F('drive_id', 'ID do drive (biblioteca do SharePoint)'),
             F('folder', 'Pasta', hint='ex.: Gravações — subpastas com o nome de cada analista'), F('content', 'Conteúdo', options=[['meeting', 'Reuniões'], ['call', 'Ligações']])],
             'help': 'Aplicativo no Microsoft Entra com permissão de APLICATIVO Files.Read.All (mínima para leitura) e consentimento de administrador.'},
    'dropbox': {'fetch': dropbox_fetch, 'kind': 'meeting', 'fields': [F('app_key', 'App key', required=True), F('app_secret', 'App secret', secret=True, required=True),
             F('auth_code', 'Código de autorização', secret=True, hint='abra o link de autorização após salvar a App key'), F('path', 'Pasta', hint='ex.: /Gravações — subpastas por analista'),
             F('content', 'Conteúdo', options=[['meeting', 'Reuniões'], ['call', 'Ligações']])],
             'help': 'Crie um app no Dropbox App Console com os escopos files.metadata.read e files.content.read. Salve a App key/secret, abra o link de autorização, copie o código e salve de novo.'},
    's3': {'fetch': s3_fetch, 'kind': 'call', 'fields': [F('provider', 'Serviço', options=[['aws', 'Amazon S3'], ['gcs', 'Google Cloud Storage (HMAC)']]), F('bucket', 'Bucket', required=True),
             F('region', 'Região (S3)', hint='ex.: sa-east-1'), F('prefix', 'Prefixo/pasta', hint='subpastas por analista'), F('access_key', 'Access Key (somente leitura)', required=True),
             F('secret_key', 'Secret Key', secret=True, required=True), F('content', 'Conteúdo', options=[['call', 'Ligações'], ['meeting', 'Reuniões']])],
             'help': 'Use uma credencial só com s3:ListBucket e s3:GetObject no bucket. Funciona com gravações do Amazon Connect salvas no S3. Google Cloud Storage via chaves HMAC: não testado com conta real.'},
    'digisac': {'fetch': digisac_fetch, 'kind': 'chat', 'fields': [F('url', 'Endereço do Digisac', required=True, hint='o mesmo que você usa para entrar, ex.: https://suaempresa.digisac.app'),
             F('token', 'Token de acesso pessoal', secret=True, required=True), F('content', 'Canal', options=[['whatsapp', 'WhatsApp'], ['chat', 'Chat / outros canais']])],
             'help': 'No Digisac, entre com um usuário ADMINISTRADOR › menu do usuário › Conta › API › Tokens de acesso pessoal › Gerar token (escolha “Não expirar” ou um prazo longo). O token aparece uma única vez: copie e cole aqui. São importados os atendimentos encerrados; notas internas e mensagens automáticas de abertura/fechamento ficam fora da auditoria.'},
    'zendesk': {'fetch': zendesk_fetch, 'kind': 'chat', 'fields': [F('subdomain', 'Subdomínio', required=True, hint='suaempresa (de suaempresa.zendesk.com)'), F('email', 'E-mail do administrador', required=True),
             F('api_token', 'Token de API', secret=True, required=True), F('only_closed', 'Somente tickets resolvidos/fechados', type='checkbox', default=True)],
             'help': 'Admin Center › Apps e integrações › APIs › Zendesk API: ative o acesso por token e crie um token. A exportação incremental exige perfil de administrador.'},
    'freshdesk': {'fetch': freshdesk_fetch, 'kind': 'chat', 'fields': [F('domain', 'Domínio', required=True, hint='suaempresa (de suaempresa.freshdesk.com)'), F('api_key', 'Chave de API', secret=True, required=True),
             F('only_closed', 'Somente tickets resolvidos/fechados', type='checkbox', default=True)], 'help': 'Perfil › Configurações do perfil › Sua chave de API.'},
    'intercom': {'fetch': intercom_fetch, 'kind': 'chat', 'fields': [F('token', 'Access Token', secret=True, required=True), F('only_closed', 'Somente conversas encerradas', type='checkbox', default=True)],
             'help': 'Developer Hub › seu app › Authentication: copie o Access Token (leitura de conversas).'},
    'hubspot': {'fetch': hubspot_fetch, 'kind': 'chat', 'fields': [F('token', 'Token do aplicativo privado', secret=True, required=True), F('only_closed', 'Somente conversas encerradas', type='checkbox', default=True)],
             'help': 'Configurações › Integrações › Aplicativos privados: crie um app com o escopo conversations.read e copie o token.'},
    'twilio': {'fetch': twilio_fetch, 'kind': 'call', 'fields': [F('account_sid', 'Account SID', required=True), F('api_key_sid', 'API Key SID', hint='opcional; vazio = usa o Auth Token da conta'),
             F('auth_token', 'Auth Token / segredo da API Key', secret=True, required=True)],
             'help': 'Lê as gravações concluídas e os dados da ligação. Associe o número do atendente ao analista em “Pessoas”.'},
    'aircall': {'fetch': aircall_fetch, 'kind': 'call', 'fields': [F('api_id', 'API ID', required=True), F('api_token', 'API Token', secret=True, required=True)],
             'help': 'Aircall Dashboard › Integrações › API Keys. O link de cada gravação vale por 1 hora, por isso o download é feito na mesma execução.'},
}
COMMON = [F('frequency', 'Importação automática', options=[[0, 'Manual'], [15, 'A cada 15 min'], [60, 'A cada hora'], [1440, 'Diária']]),
          F('initial_days', 'Na 1ª importação, buscar os últimos (dias)', default=7), F('transcribe', 'Transcrever áudio sem transcrição com a OpenAI (cobrado por minuto na sua conta)', type='checkbox', default=True),
          F('people', 'Pessoas (ID externo = Nome do analista)', type='textarea', hint='uma por linha, ex.: ana@empresa.com = Ana Souza ou +5511999990000 = Ana')]

def public_fields(pid):
    c = CONNECTORS[pid]
    return {'fields': [{k: v for k, v in f.items()} for f in c['fields'] + COMMON], 'help': c['help'], 'kind': c['kind']}

def validate(pid, body, old_cfg, old_sec):
    if pid not in CONNECTORS: raise ConnectorError('Conector desconhecido.')
    cfg, sec = {}, dict(old_sec or {})
    for f in CONNECTORS[pid]['fields'] + COMMON:
        v = body.get(f['key'])
        if f.get('secret'):
            if v not in (None, ''): sec[f['key']] = str(v).strip()[:4000]
            if f.get('required') and not sec.get(f['key']): raise ConnectorError(f"Informe: {f['label']}.")
            continue
        if f.get('type') == 'checkbox': cfg[f['key']] = bool(v) if v is not None else f.get('default', False)
        elif f['key'] in ('frequency', 'initial_days'):
            try: cfg[f['key']] = max(0, min(int(v if v not in (None, '') else f.get('default', 0)), 3650))
            except (TypeError, ValueError): raise ConnectorError(f"{f['label']}: informe um número.")
        else:
            cfg[f['key']] = str(v or '').strip()[:4000]
            if f.get('options') and cfg[f['key']] and cfg[f['key']] not in [str(o[0]) for o in f['options']]: raise ConnectorError(f"{f['label']}: opção inválida.")
            if f.get('required') and not cfg[f['key']]: raise ConnectorError(f"Informe: {f['label']}.")
    if pid == 'dropbox' and sec.get('auth_code'):
        sec['refresh_token'] = dropbox_exchange(cfg, sec, sec.pop('auth_code'))
    cfg['state'] = (old_cfg or {}).get('state') or {}
    cfg['people_map'] = parse_people(cfg.get('people'))
    return cfg, sec

def parse_people(text):
    out = {}
    for line in str(text or '').splitlines():
        if '=' in line:
            k, v = line.split('=', 1)
            if k.strip() and v.strip(): out[k.strip().lower()] = v.strip()[:120]
    return out

def run(pid, cfg, sec, test=False):
    """Executa o conector. Devolve (registros, novo_estado). O estado só avança quando a importação é real."""
    state = dict(cfg.get('state') or {}); started = datetime.now(timezone.utc)
    items = CONNECTORS[pid]['fetch'](cfg, sec or {}, state, test)
    people = cfg.get('people_map') or {}
    for it in items:
        ext = str(it.get('employee_external_id') or '').lower()
        if ext in people: it['employee_name'] = people[ext]
    if not test and len(items) < MAX_ITEMS: state['since'] = (started - timedelta(minutes=10)).isoformat()   # margem p/ atrasos da origem
    return items, state
