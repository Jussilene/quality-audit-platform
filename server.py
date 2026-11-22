"""Servidor da Auditoria IA: espelha reuniões do Google Drive (vídeos e transcrições do Meet), audita com IA conforme
os modelos de auditoria de cada empresa e organiza tudo por setores, supervisores e um quadro kanban."""
import os, json, sqlite3, threading, time, hashlib, io, re, uuid, unicodedata, importlib.util, mimetypes, secrets, base64
from pathlib import Path
from contextlib import contextmanager
from html import escape as html_escape
from http.cookies import SimpleCookie
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, quote, unquote, urlencode
import auth
import ai
import connectors
import tenancy
import integrations
import templates as tpl

BASE = Path(__file__).resolve().parent
if (BASE / '.env').exists():
    for line in (BASE / '.env').read_text(encoding='utf-8-sig').splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            k,v = line.split('=',1); os.environ.setdefault(k.strip(),v.strip())
DATA = BASE / 'data'; DATA.mkdir(exist_ok=True)
tenancy.initialize()
# Banco, vídeos, fotos e estado da sincronização são do cliente da requisição atual (ver tenancy.py).
DB = tenancy.PathProxy('db')
# Vídeos e transcrições baixados do Drive ficam aqui; o SQLite guarda o índice e o texto.
MEDIA = tenancy.PathProxy('media')
# Fotos dos analistas (usadas no painel e no Excel individual).
PHOTOS = tenancy.PathProxy('photos')
auth.initialize(DB)
DRIVE_PARENT = os.getenv('DRIVE_PARENT_FOLDER_ID','').strip()
TEXT_EXT = ('.txt','.vtt','.srt','.pdf','.docx')
MEDIA_EXT = ('.mp4','.mkv','.mov','.webm','.mp3','.wav','.m4a')
GDOC = 'application/vnd.google-apps.document'
FOLDER = 'application/vnd.google-apps.folder'
SHORTCUT = 'application/vnd.google-apps.shortcut'
FILES = 'https://www.googleapis.com/drive/v3/files'
FIELDS = 'id,name,mimeType,createdTime,modifiedTime,webViewLink,size,shortcutDetails'
# Edição só é necessária para a cópia opcional das reuniões para uma pasta dos supervisores.
SCOPES = ['https://www.googleapis.com/auth/drive']
OAUTH_FILE = BASE / 'google-oauth-client.json'
LOCK = tenancy.LockProxy()
RERUN = tenancy.EventProxy()
STATE = tenancy.StateProxy()
# Etapas do quadro kanban de auditorias.
STAGES = [('fila','Na fila da IA'),('semconteudo','Sem conteúdo avaliável'),('auditada','Auditadas pela IA'),('risco','Risco e atenção'),('analisada','Analisadas pela gestão'),
          ('aprovada','Aprovadas'),('feedback','Feedback aplicado'),('desconsiderada','Desconsideradas')]
LEGACY_STAGES = {'revisar':None,'feedback_antigo':'analisada','concluido':'aprovada'}
REVIEWED_STAGES = ('analisada','aprovada','feedback')
STAGE_IDS = [s[0] for s in STAGES]
COLORS = ('#6366f1','#0ea5e9','#10b981','#f59e0b','#ef4444','#ec4899','#8b5cf6','#14b8a6','#64748b')
NO_SECTOR = 'Sem pasta de analista'
class NotFound(Exception): pass

@contextmanager
def connect():
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row
    try:
        with c: yield c
    finally: c.close()
def init_db():
    with connect() as c:
        c.execute('CREATE TABLE IF NOT EXISTS meetings (id TEXT PRIMARY KEY, fingerprint TEXT, payload TEXT)')
        c.execute('CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT)')
        c.execute('CREATE TABLE IF NOT EXISTS files (id TEXT PRIMARY KEY, meeting_id TEXT, analyst TEXT, name TEXT, mime TEXT, kind TEXT, path TEXT, modified TEXT, size INTEGER, url TEXT, local TEXT, text TEXT, error TEXT)')
        c.execute('CREATE TABLE IF NOT EXISTS reports (analyst TEXT PRIMARY KEY, fingerprint TEXT, payload TEXT)')
        c.execute('CREATE TABLE IF NOT EXISTS mirror (source TEXT PRIMARY KEY, copy TEXT, modified TEXT)')
        c.execute('CREATE TABLE IF NOT EXISTS templates (id TEXT PRIMARY KEY, position INTEGER, payload TEXT)')
        c.execute('CREATE TABLE IF NOT EXISTS sectors (id TEXT PRIMARY KEY, name TEXT, color TEXT, template_id TEXT, created_by TEXT, created_at TEXT)')
        c.execute('CREATE TABLE IF NOT EXISTS sector_users (sector_id TEXT, email TEXT, PRIMARY KEY (sector_id,email))')
        c.execute('CREATE TABLE IF NOT EXISTS members (name TEXT PRIMARY KEY, sector_id TEXT, title TEXT)')
        if 'photo' not in [r[1] for r in c.execute('PRAGMA table_info(members)')]: c.execute('ALTER TABLE members ADD COLUMN photo TEXT')
        if 'position' not in [r[1] for r in c.execute('PRAGMA table_info(members)')]: c.execute('ALTER TABLE members ADD COLUMN position INTEGER NOT NULL DEFAULT 0')
        if 'position' not in [r[1] for r in c.execute('PRAGMA table_info(sectors)')]: c.execute('ALTER TABLE sectors ADD COLUMN position INTEGER NOT NULL DEFAULT 0')
        if not c.execute('SELECT 1 FROM templates LIMIT 1').fetchone():
            for i,t in enumerate(tpl.DEFAULTS): c.execute('INSERT INTO templates VALUES (?,?,?)',(t['id'],i,json.dumps(t,ensure_ascii=False)))
        # Modelos por canal (chat/WhatsApp e ligações): adicionados uma única vez; depois o cliente decide se mantém.
        if not c.execute("SELECT 1 FROM metadata WHERE key='channel_templates'").fetchone():
            pos=c.execute('SELECT COALESCE(MAX(position),0) FROM templates').fetchone()[0]
            for i,t in enumerate(tpl.CHANNEL_DEFAULTS,1):
                c.execute('INSERT OR IGNORE INTO templates VALUES (?,?,?)',(t['id'],pos+i,json.dumps(t,ensure_ascii=False)))
            c.execute("INSERT OR REPLACE INTO metadata VALUES ('channel_templates','1')")
        legacy={x['id']:x for x in tpl.DEFAULTS[0]['criteria']}
        for r in c.execute('SELECT id,payload FROM meetings').fetchall():
            m=json.loads(r['payload']); changed=False
            # Reuniões auditadas antes da regra "sem conteúdo avaliável" e que ficaram sem nenhuma nota.
            if m.get('status')=='Auditada' and m.get('score') is None: m['status']=EMPTY; changed=True
            # Auditorias da primeira versão (critérios fixos): passam a apontar para o modelo equivalente.
            if m.get('criteria') and not m.get('templateId'):
                for x in m['criteria']:
                    d=legacy.get(x.get('id'))
                    if d: x.setdefault('name',d['name']); x.setdefault('group',d['group']); x.setdefault('weight',d['weight'])
                m.update(templateId='implantacao',templateName=tpl.DEFAULTS[0]['name']); changed=True
            if changed: c.execute('UPDATE meetings SET payload=? WHERE id=?',(json.dumps(m,ensure_ascii=False),r['id']))
            c.execute("INSERT OR IGNORE INTO members (name,sector_id,title) VALUES (?,NULL,'')",(m.get('analyst') or 'Não informado',))
        for r in c.execute('SELECT DISTINCT analyst FROM files WHERE analyst IS NOT NULL').fetchall():
            if r[0]!=NO_SECTOR: c.execute("INSERT OR IGNORE INTO members (name,sector_id,title) VALUES (?,NULL,'')",(r[0],))
        row=c.execute("SELECT value FROM metadata WHERE key='sync'").fetchone()
        if row: STATE.update(json.loads(row[0]),running=False,step='')
        # Primeira execução com dados já existentes: todos entram num setor "Geral", que vira o setor padrão.
        loose=c.execute('SELECT COUNT(*) FROM members WHERE sector_id IS NULL').fetchone()[0]
        first=not c.execute('SELECT 1 FROM sectors LIMIT 1').fetchone() and not c.execute("SELECT 1 FROM metadata WHERE key='org_ready'").fetchone()
        if first and loose:
            sid='s-'+uuid.uuid4().hex[:10]
            c.execute('INSERT INTO sectors (id,name,color,template_id,created_by,created_at) VALUES (?,?,?,?,?,?)',(sid,'Geral',COLORS[0],None,'sistema',datetime.now(timezone.utc).isoformat()))
            c.execute('UPDATE members SET sector_id=? WHERE sector_id IS NULL',(sid,))
            cur=json.loads((c.execute("SELECT value FROM metadata WHERE key='settings'").fetchone() or ['{}'])[0]); cur['DEFAULT_SECTOR']=sid
            c.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)',('settings',json.dumps(cur)))
        c.execute("INSERT OR REPLACE INTO metadata VALUES ('org_ready','1')")
    integrations.init(connect)

# Configurações salvas pelo painel têm prioridade sobre o .env (exceto a chave da IA, que fica só no .env).
def settings():
    with connect() as c: row=c.execute("SELECT value FROM metadata WHERE key='settings'").fetchone()
    return json.loads(row[0]) if row else {}
def setting(name):
    return settings().get(name) or os.getenv(name,'')
def save_setting(name,value):
    s=settings(); s[name]=value
    with connect() as c: c.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)',('settings',json.dumps(s)))
def brand():
    return {'name':setting('BRAND_NAME') or 'QualivIA','tagline':setting('BRAND_TAGLINE') or 'Auditoria Inteligente de Performance'}
# O modelo fica fixo no sistema (o usuário só edita o prompt). Só o .env do servidor pode trocá-lo.
def ai_model():
    model = os.getenv('AI_MODEL', '').strip()
    return model if ai.is_openai_model(model) else ai.DEFAULT_MODEL
def ai_effort():
    effort = os.getenv('AI_EFFORT', '').strip()
    return effort if effort in [e for e, _ in ai.EFFORTS] else ai.DEFAULT_EFFORT
def band(n): return 'Não avaliável' if n is None else 'Alta performance' if n>=8 else 'No caminho' if n>=6 else 'Atenção'
def mean(values):
    values=[v for v in values if v is not None]
    return round(sum(values)/len(values),2) if values else None
def cred_path():
    return BASE/(os.getenv('GOOGLE_APPLICATION_CREDENTIALS') or 'credentials-google.json')
def service_account_email():
    try: return json.loads(cred_path().read_text(encoding='utf-8')).get('client_email','')
    except Exception: return ''
def save_credentials(text):
    try: info=json.loads(text)
    except Exception: raise ValueError('O arquivo enviado não é um JSON válido.')
    if info.get('type')!='service_account' or not info.get('client_email') or not info.get('private_key'):
        raise ValueError('Envie a chave JSON de uma conta de serviço do Google Cloud (tipo service_account).')
    cred_path().write_text(json.dumps(info),encoding='utf-8')
    return info['client_email']
def folder_id(value):
    value=str(value).strip()
    m=re.search(r'folders/([A-Za-z0-9_-]{10,})',value) or re.search(r'[?&]id=([A-Za-z0-9_-]{10,})',value) or re.fullmatch(r'([A-Za-z0-9_-]{10,})',value)
    if not m: raise ValueError('Cole o link da pasta do Drive (ex.: https://drive.google.com/drive/folders/...).')
    return m.group(1)
def transcriber_available():
    return importlib.util.find_spec('faster_whisper') is not None
def configured():
    root=setting('DRIVE_ROOT_FOLDER_ID') or DRIVE_PARENT
    with connect() as c: used=c.execute('SELECT COALESCE(SUM(size),0) FROM files WHERE local IS NOT NULL').fetchone()[0]
    acc=oauth_account(); mirror=mirror_root()
    return {'google':drive_ready(),'oauthClient':bool(oauth_client()),'oauthEmail':acc.get('email','') if acc.get('refresh_token') else '','oauthBy':acc.get('connectedBy',''),'oauthAt':acc.get('connectedAt',''),
            'lastChange':STATE.get('lastChange'),'serviceAccount':service_account_email() if cred_path().exists() else '',
            'ai':bool(ai.api_key()),'aiHint':ai.key_hint(),'aiModel':ai_model(),'aiEffort':ai_effort(),'aiContext':setting('AI_CONTEXT'),
            'aiProvider':'OpenAI','aiKeyName':'OPENAI_API_KEY',
            'aiModels':ai.MODELS,'aiEfforts':ai.EFFORTS,'defaultTemplate':default_template()['id'],'defaultSector':setting('DEFAULT_SECTOR'),
            'folderId':root,'transcriber':transcriber_available(),'storage':used,'interval':sync_minutes(),
            'mirrorUrl':'https://drive.google.com/drive/folders/'+mirror if mirror else '','mirrorWrite':can_write(),'mirrored':mirrored()}

# ---------------------------------------------------------------- Modelos de auditoria (abas)
def list_templates():
    with connect() as c: return [json.loads(r[0]) for r in c.execute('SELECT payload FROM templates ORDER BY position,id')]
def get_template(id):
    with connect() as c: row=c.execute('SELECT payload FROM templates WHERE id=?',(id or '',)).fetchone()
    return json.loads(row[0]) if row else None
def default_template():
    ts=list_templates()
    return next((t for t in ts if t['id']==setting('DEFAULT_TEMPLATE')),None) or (ts[0] if ts else tpl.DEFAULTS[0])
def save_template(data):
    existing={t['id'] for t in list_templates()}
    t=tpl.validate(data,existing)
    with connect() as c:
        pos=c.execute('SELECT position FROM templates WHERE id=?',(t['id'],)).fetchone()
        pos=pos[0] if pos else (c.execute('SELECT COALESCE(MAX(position),0)+1 FROM templates').fetchone()[0])
        c.execute('INSERT OR REPLACE INTO templates VALUES (?,?,?)',(t['id'],pos,json.dumps(t,ensure_ascii=False)))
    return t
def delete_template(id):
    with connect() as c:
        if c.execute('SELECT COUNT(*) FROM templates').fetchone()[0]<=1: raise ValueError('Mantenha pelo menos um modelo de auditoria.')
        if not c.execute('DELETE FROM templates WHERE id=?',(id,)).rowcount: raise ValueError('Modelo não encontrado.')
        c.execute('UPDATE sectors SET template_id=NULL WHERE template_id=?',(id,))
    if setting('DEFAULT_TEMPLATE')==id: save_setting('DEFAULT_TEMPLATE','')
def template_for(analyst):
    """Modelo usado nas reuniões de uma pessoa: o do setor dela ou, sem setor, o modelo padrão."""
    with connect() as c: row=c.execute('SELECT s.template_id FROM members m JOIN sectors s ON s.id=m.sector_id WHERE m.name=?',(analyst,)).fetchone()
    return (row and get_template(row[0])) or default_template()

# ---------------------------------------------------------------- Setores, equipe e escopo de acesso
def sectors():
    with connect() as c:
        rows=[dict(r) for r in c.execute('SELECT * FROM sectors ORDER BY position, name COLLATE NOCASE')]
        links=c.execute('SELECT sector_id,email FROM sector_users').fetchall()
    for s in rows: s['supervisors']=sorted(l[1] for l in links if l[0]==s['id'])
    return rows
def members():
    with connect() as c: return [dict(r) for r in c.execute('SELECT name,sector_id,title,photo,position FROM members ORDER BY position, name COLLATE NOCASE')]
def order_members(u,sector_id,names):
    """Arrastar no quadro da equipe: grava o setor e a sequência das pessoas da coluna."""
    target=check_sector(u,sector_id,allow_none=True)
    known={m['name']:m['sector_id'] for m in members()}; sc=scope(u)
    for i,name in enumerate(names or []):
        if name not in known: continue
        if sc is not None and known[name] is not None and known[name] not in sc: raise PermissionError('Este analista está em um setor ao qual você não tem acesso.')
        with connect() as c: c.execute('UPDATE members SET sector_id=?,position=? WHERE name=?',(target,i,name))
def order_sectors(u,ids):
    sc=scope(u); valid={s['id'] for s in sectors()}
    for i,id in enumerate(ids or []):
        if id not in valid or (sc is not None and id not in sc): continue
        with connect() as c: c.execute('UPDATE sectors SET position=? WHERE id=?',(i,id))
def default_sector():
    sid=setting('DEFAULT_SECTOR')
    return sid if sid and any(s['id']==sid for s in sectors()) else None
def ensure_member(name):
    if name and name!=NO_SECTOR:
        with connect() as c: c.execute("INSERT OR IGNORE INTO members (name,sector_id,title) VALUES (?,?,'')",(name,default_sector()))
def user_sectors(email):
    with connect() as c: return {r[0] for r in c.execute('SELECT sector_id FROM sector_users WHERE email=?',(email,))}
def set_user_sectors(email,ids):
    valid={s['id'] for s in sectors()}
    with connect() as c:
        c.execute('DELETE FROM sector_users WHERE email=?',(email,))
        for id in set(ids or [])&valid: c.execute('INSERT INTO sector_users VALUES (?,?)',(id,email))
def scope(u):
    """None = acesso total (administrador); senão, o conjunto de setores do supervisor."""
    return None if u['role']=='admin' else user_sectors(u['email'])
def visible_people(u):
    sc=scope(u)
    if sc is None: return None
    return {m['name'] for m in members() if m['sector_id'] in sc}
def can_see(u,analyst):
    people=visible_people(u)
    return people is None or analyst in people
def check_sector(u,sector_id,allow_none=False):
    if sector_id in (None,''):
        if allow_none: return None
        raise ValueError('Escolha um setor.')
    if not any(s['id']==sector_id for s in sectors()): raise ValueError('Setor não encontrado.')
    sc=scope(u)
    if sc is not None and sector_id not in sc: raise PermissionError('Você não tem acesso a este setor.')
    return sector_id
def create_sector(u,body):
    name=str(body.get('name','')).strip()[:60]
    if not name: raise ValueError('Dê um nome ao setor.')
    if any(s['name'].casefold()==name.casefold() for s in sectors()): raise ValueError('Já existe um setor com esse nome.')
    tid=body.get('templateId') or None
    if tid and not get_template(tid): raise ValueError('Modelo de auditoria não encontrado.')
    id='s-'+uuid.uuid4().hex[:10]; color=body.get('color') if body.get('color') in COLORS else COLORS[len(sectors())%len(COLORS)]
    with connect() as c:
        c.execute('INSERT INTO sectors (id,name,color,template_id,created_by,created_at) VALUES (?,?,?,?,?,?)',(id,name,color,tid,u['email'],datetime.now(timezone.utc).isoformat()))
        # Quem cria o setor passa a ter acesso a ele.
        if u['role']!='admin': c.execute('INSERT INTO sector_users VALUES (?,?)',(id,u['email']))
    if u['role']=='admin' and body.get('supervisors') is not None: set_sector_supervisors(id,body['supervisors'])
    if u['role']=='admin' and body.get('isDefault'): save_setting('DEFAULT_SECTOR',id)
    return id
def set_sector_supervisors(id,emails):
    valid={x['email'] for x in auth.list_users(DB) if x['role']=='supervisor'}
    with connect() as c:
        c.execute('DELETE FROM sector_users WHERE sector_id=?',(id,))
        for e in set(emails or [])&valid: c.execute('INSERT INTO sector_users VALUES (?,?)',(id,e))
def update_sector(u,body):
    id=check_sector(u,body.get('id'))
    with connect() as c:
        if body.get('name') is not None:
            name=str(body['name']).strip()[:60]
            if not name: raise ValueError('Dê um nome ao setor.')
            if c.execute('SELECT 1 FROM sectors WHERE lower(name)=lower(?) AND id<>?',(name,id)).fetchone(): raise ValueError('Já existe um setor com esse nome.')
            c.execute('UPDATE sectors SET name=? WHERE id=?',(name,id))
        if body.get('color') in COLORS: c.execute('UPDATE sectors SET color=? WHERE id=?',(body['color'],id))
        if 'templateId' in body:
            tid=body['templateId'] or None
            if tid and not get_template(tid): raise ValueError('Modelo de auditoria não encontrado.')
            c.execute('UPDATE sectors SET template_id=? WHERE id=?',(tid,id))
    if u['role']=='admin' and body.get('supervisors') is not None: set_sector_supervisors(id,body['supervisors'])
    if u['role']=='admin' and 'isDefault' in body:
        if body['isDefault']: save_setting('DEFAULT_SECTOR',id)
        elif setting('DEFAULT_SECTOR')==id: save_setting('DEFAULT_SECTOR','')
def sectorById_name(id):
    return next((s['name'] for s in sectors() if s['id']==id),'Setor')
def delete_sector(u,id):
    check_sector(u,id)
    with connect() as c:
        c.execute('UPDATE members SET sector_id=NULL WHERE sector_id=?',(id,))
        c.execute('DELETE FROM sector_users WHERE sector_id=?',(id,)); c.execute('DELETE FROM sectors WHERE id=?',(id,))
def member_sector(name):
    with connect() as c: row=c.execute('SELECT sector_id FROM members WHERE name=?',(name,)).fetchone()
    if not row: raise ValueError('Pessoa não encontrada.')
    return row[0]
def move_member(u,name,sector_id):
    current=member_sector(name)
    sc=scope(u)
    # Supervisor movimenta quem está nos setores dele ou ainda sem setor.
    if sc is not None and current is not None and current not in sc: raise PermissionError('Esta pessoa está em um setor ao qual você não tem acesso.')
    target=check_sector(u,sector_id,allow_none=True)
    with connect() as c: c.execute('UPDATE members SET sector_id=? WHERE name=?',(target,name))
def create_member(u,body):
    name=re.sub(r'\s+',' ',str(body.get('name',''))).strip()[:120]
    if not name: raise ValueError('Informe o nome da pessoa.')
    sector=check_sector(u,body.get('sectorId'),allow_none=u['role']=='admin')
    with connect() as c:
        if c.execute('SELECT 1 FROM members WHERE lower(name)=lower(?)',(name,)).fetchone(): raise ValueError('Esta pessoa já está na equipe.')
        c.execute('INSERT INTO members (name,sector_id,title) VALUES (?,?,?)',(name,sector,str(body.get('title','')).strip()[:80]))
def update_member(u,body):
    name=str(body.get('name',''))
    current=member_sector(name)
    sc=scope(u)
    if sc is not None and current not in sc: raise PermissionError('Esta pessoa está em um setor ao qual você não tem acesso.')
    with connect() as c: c.execute('UPDATE members SET title=? WHERE name=?',(str(body.get('title','')).strip()[:80],name))
def check_member_access(u,name):
    current=member_sector(name)
    sc=scope(u)
    if sc is not None and current not in sc: raise PermissionError('Este analista está em um setor ao qual você não tem acesso.')
def save_photo(u,name,stream,n):
    """Foto do analista: aceita JPG, PNG ou WEBP de até 5 MB, recorta em quadrado e grava como PNG 400×400."""
    check_member_access(u,name)
    file=store_image(stream,n,name)
    remove_photo(u,name,keep=file)
    with connect() as c: c.execute('UPDATE members SET photo=? WHERE name=?',(file,name))
    return file
def store_image(stream,n,label):
    if not 0<n<=10*1024*1024: raise ValueError('Envie uma imagem de até 10 MB.')
    from PIL import Image, ImageOps, UnidentifiedImageError
    raw=stream.read(n)
    try:
        img=Image.open(io.BytesIO(raw))
        if img.format not in ('JPEG','MPO','PNG','WEBP','GIF','BMP','TIFF'): raise ValueError
        img=ImageOps.fit(ImageOps.exif_transpose(img).convert('RGB'),(400,400))
    except (UnidentifiedImageError,ValueError,OSError): raise ValueError('Não foi possível ler esta imagem. Use uma foto JPG, PNG ou WEBP (fotos HEIC do iPhone: exporte como JPG).')
    file=slug(label)+'-'+uuid.uuid4().hex[:8]+'.png'
    img.save(PHOTOS/file,'PNG')
    return file
def save_user_photo(u,email,stream,n):
    """Foto de perfil do administrador ou supervisor (a própria; o administrador também pode trocar a de outros)."""
    email=auth.normalize(email or u['email'])
    if email!=u['email'] and u['role']!='admin': raise PermissionError('Você só pode alterar a sua própria foto.')
    file=store_image(stream,n,email.split('@')[0])
    old=auth.set_photo(DB,email,file)
    if old and old!=file: (PHOTOS/old).unlink(missing_ok=True)
    return file
def remove_user_photo(u,email):
    email=auth.normalize(email or u['email'])
    if email!=u['email'] and u['role']!='admin': raise PermissionError('Você só pode alterar a sua própria foto.')
    old=auth.set_photo(DB,email,None)
    if old: (PHOTOS/old).unlink(missing_ok=True)
def mail_configured():
    return bool(os.getenv('SMTP_HOST') and (os.getenv('SMTP_FROM') or os.getenv('SMTP_USER')))
def send_mail(to,subject,text,html):
    """Envio de e-mail pelo servidor SMTP configurado no .env (SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_FROM)."""
    import smtplib, ssl
    from email.message import EmailMessage
    if not mail_configured(): raise ValueError('O envio de e-mail não está configurado no servidor. Fale com o administrador.')
    msg=EmailMessage(); msg['Subject']=subject; msg['From']=os.getenv('SMTP_FROM') or os.getenv('SMTP_USER'); msg['To']=to
    msg.set_content(text); msg.add_alternative(html,subtype='html')
    host=os.getenv('SMTP_HOST'); port=int(os.getenv('SMTP_PORT','587')); ctx=ssl.create_default_context()
    if port==465 or os.getenv('SMTP_SSL','').lower() in ('1','true','sim'):
        server=smtplib.SMTP_SSL(host,port,context=ctx,timeout=30)
    else:
        server=smtplib.SMTP(host,port,timeout=30); server.starttls(context=ctx)
    with server:
        if os.getenv('SMTP_USER'): server.login(os.getenv('SMTP_USER'),os.getenv('SMTP_PASSWORD',''))
        server.send_message(msg)
FORGOT_HITS={}
def account_db(email):
    """Banco onde está a conta deste e-mail: dono (mestre) ou o cliente dele (que fica ativo nesta requisição)."""
    try: email=auth.normalize(email)
    except ValueError: return DB
    if auth.get_user(tenancy.MASTER,email): return tenancy.MASTER
    tid=tenancy.find_user(email)
    if tid: tenancy.activate(tid)
    return DB
def forgot_password(email,ip):
    now=time.time(); hits=[t for t in FORGOT_HITS.get(ip,[]) if t>now-900]
    if len(hits)>=5: raise ValueError('Muitos pedidos. Aguarde 15 minutos e tente novamente.')
    FORGOT_HITS[ip]=hits+[now]
    if not mail_configured(): raise ValueError('O envio de e-mail não está configurado no servidor. Fale com o administrador.')
    db=account_db(email)
    code=auth.create_reset_code(db,email)
    if code:
        b=brand()['name']
        send_mail(auth.normalize(email),f'{b} · código para redefinir sua senha',
                  f'Seu código para redefinir a senha do {b} é {code}. Ele vale por 15 minutos. Se você não pediu, ignore este e-mail.',
                  f'<div style="font-family:Segoe UI,Arial,sans-serif;max-width:480px;margin:auto;padding:24px;border:1px solid #dfe6f1;border-radius:14px">'
                  f'<h2 style="color:#123f78;margin:0 0 8px">{html_escape(b)}</h2><p>Use o código abaixo para redefinir sua senha:</p>'
                  f'<p style="font-size:32px;letter-spacing:8px;font-weight:700;color:#051847;background:#f0f4fa;padding:14px;text-align:center;border-radius:10px">{code}</p>'
                  f'<p style="color:#5e6b82">O código vale por 15 minutos. Se você não pediu, ignore este e-mail: sua senha continua a mesma.</p></div>')
    # Mesma resposta exista ou não o e-mail, para não revelar quem tem cadastro.
    return {'message':'Se o e-mail estiver cadastrado, enviamos um código de 6 dígitos. Confira também a caixa de spam.'}
def remove_photo(u,name,keep=None):
    check_member_access(u,name)
    with connect() as c: row=c.execute('SELECT photo FROM members WHERE name=?',(name,)).fetchone()
    if row and row[0] and row[0]!=keep: (PHOTOS/row[0]).unlink(missing_ok=True)
    if not keep:
        with connect() as c: c.execute('UPDATE members SET photo=NULL WHERE name=?',(name,))
def photo_path(name):
    with connect() as c: row=c.execute('SELECT photo FROM members WHERE name=?',(name,)).fetchone()
    path=PHOTOS/row[0] if row and row[0] else None
    return path if path and path.exists() else None
def delete_member(u,name):
    current=member_sector(name)
    sc=scope(u)
    if sc is not None and current not in sc: raise PermissionError('Esta pessoa está em um setor ao qual você não tem acesso.')
    with connect() as c:
        if c.execute('SELECT 1 FROM files WHERE analyst=? LIMIT 1',(name,)).fetchone() or any(m['analyst']==name for m in records()):
            raise ValueError('Esta pessoa tem reuniões registradas; mova-a de setor em vez de remover.')
        c.execute('DELETE FROM members WHERE name=?',(name,))

# ---------------------------------------------------------------- Reuniões
def attention_score():
    """Nota abaixo da qual a auditoria vai para "Risco e atenção" (editável pelo administrador)."""
    try: return max(0.0,min(10.0,float(str(setting('ATTENTION_SCORE') or '6').replace(',','.'))))
    except ValueError: return 6.0
def stage_of(m):
    if m.get('disregarded'): return 'desconsiderada'
    if m.get('status')==EMPTY: return 'semconteudo'
    if m.get('status')!='Auditada': return 'fila'
    st=m.get('stage')
    if st=='feedback' and not m.get('feedbacks'): st='analisada'   # etapa da versão anterior ("Feedback com a pessoa")
    st=LEGACY_STAGES.get(st,st)
    if st in STAGE_IDS and st not in ('fila','desconsiderada'): return st
    if m.get('review')=='Revisada': return 'analisada'
    return 'risco' if m.get('score') is not None and m['score']<attention_score() else 'auditada'
def view(m):
    """Como a auditoria aparece para o painel e relatórios: nota desconsiderada sai de todas as médias."""
    m['stage']=stage_of(m)
    if m.get('disregarded') and m.get('status')=='Auditada': m['status']='Desconsiderada'
    return m
def records(u=None):
    people=visible_people(u) if u else None
    with connect() as c: rows=[json.loads(r[0]) for r in c.execute('SELECT payload FROM meetings')]
    rows=[m for m in rows if people is None or m.get('analyst') in people]
    for m in rows: m.pop('transcript',None); view(m)
    return rows
def meeting(id):
    with connect() as c:
        row=c.execute('SELECT payload FROM meetings WHERE id=?',(id,)).fetchone()
        files=[dict(r) for r in c.execute('SELECT id,name,mime,kind,size,url,local IS NOT NULL AS stored FROM files WHERE meeting_id=?',(id,))]
    if not row: return None
    m=view(json.loads(row[0]))
    if not m.get('video'):
        # Transcrição importada à mão: mostra a gravação do Drive da mesma sessão (mesmo horário de início), só na leitura.
        keys={meeting_key(f['name']) for f in files if f['kind']=='transcript'}-{''}
        with connect() as c: videos=[dict(r) for r in c.execute('SELECT id,name,mime,kind,size,url,local IS NOT NULL AS stored FROM files WHERE kind=? AND analyst=?',('video',m.get('analyst','')))]
        v=next((v for v in videos if v['stored'] and meeting_key(v['name']) in keys),None)
        if v: m.update(video={'id':v['id'],'name':v['name'],'url':v['url'],'mime':v['mime']},media=True); files.append(v)
    m['files']=files; return m
def save(m,fp):
    m=dict(m); m.pop('files',None)
    with connect() as c: c.execute('INSERT OR REPLACE INTO meetings VALUES (?,?,?)',(m['id'],fp,json.dumps(m,ensure_ascii=False)))
def stored(id):
    with connect() as c: row=c.execute('SELECT payload,fingerprint FROM meetings WHERE id=?',(str(id or ''),)).fetchone()
    if not row: raise NotFound('Reunião inexistente')
    return json.loads(row[0]),row[1]
def set_stage(m,stage,user):
    if stage not in STAGE_IDS: raise ValueError('Etapa inválida.')
    if m.get('disregarded'): raise ValueError('Esta nota foi desconsiderada. Reconsidere a nota antes de mudar a etapa.')
    if stage=='desconsiderada': raise ValueError('Para desconsiderar, use "Desconsiderar nota" e informe o motivo.')
    if m.get('status')!='Auditada' and stage!='fila': raise ValueError('Só reuniões auditadas pela IA avançam no quadro.')
    if m.get('status')=='Auditada' and stage=='fila': raise ValueError('Esta reunião já foi auditada pela IA.')
    if stage=='feedback' and not m.get('feedbacks'): raise ValueError('Registre o feedback dado ao analista antes de marcar como "Feedback aplicado".')
    m['stage']=stage
    if stage in REVIEWED_STAGES:
        if m.get('review')!='Revisada': m.update(review='Revisada',reviewedBy=user,reviewedAt=datetime.now(timezone.utc).isoformat())
    elif m.get('status')=='Auditada':
        m['review']='Pendente de revisão humana'; m.pop('reviewedBy',None); m.pop('reviewedAt',None)
    m['stageBy']=user; m['stageAt']=datetime.now(timezone.utc).isoformat()
    return m
def add_feedback(m,body,user):
    text=str(body.get('text','')).strip()[:4000]
    if not text: raise ValueError('Escreva o feedback dado ao analista.')
    fb={'id':uuid.uuid4().hex[:10],'text':text,'action':str(body.get('action','')).strip()[:1000],'due':str(body.get('due') or '')[:10],
        'sharedAt':str(body.get('sharedAt') or datetime.now().date().isoformat())[:10],'applied':bool(body.get('applied')),
        'by':user,'at':datetime.now(timezone.utc).isoformat()}
    m.setdefault('feedbacks',[]).append(fb)
    if m.get('status')=='Auditada' and not m.get('disregarded'):
        if fb['applied']: m=set_stage(m,'feedback',user)
        elif stage_of(m) in ('auditada','risco'): m=set_stage(m,'analisada',user)
    return m
def disregard(m,body,user):
    if body.get('undo'): m.pop('disregarded',None); return m
    reason=str(body.get('reason','')).strip()[:1000]
    if len(reason)<5: raise ValueError('Informe o motivo para desconsiderar a nota (ex.: reunião de teste, cliente desrespeitoso).')
    if m.get('status')!='Auditada': raise ValueError('Só é possível desconsiderar a nota de uma reunião auditada.')
    m['disregarded']={'reason':reason,'by':user,'at':datetime.now(timezone.utc).isoformat()}
    return m
def reports(u=None):
    people=visible_people(u) if u else None
    with connect() as c: return {r['analyst']:json.loads(r['payload']) for r in c.execute('SELECT analyst,payload FROM reports') if people is None or r['analyst'] in people}

def locate(text,quote):
    """Posição do trecho na transcrição, tolerando diferenças de espaços e maiúsculas."""
    words=str(quote or '').split()
    if not words: return None
    m=re.search(r'\s+'.join(re.escape(w) for w in words),text,re.I)
    return [m.start(),m.end()] if m else None
def nearest_timestamp(text,pos):
    found=re.findall(r'(?<![\d:])(\d{1,2}:\d{2}(?::\d{2})?)(?![\d:])',text[:pos])
    return found[-1] if found else ''
def finalize(result,text,template=None):
    """Confere as evidências na transcrição, completa os critérios com nome/grupo/peso do modelo e calcula a nota."""
    t=template or default_template()
    got={}
    for x in result.get('criteria') or []:
        if isinstance(x,dict) and x.get('id') not in got: got[x.get('id')]=x
    scores=[]
    for d in t['criteria']:
        x=dict(got.get(d['id']) or {'score':None,'evidence':'','reason':'A IA não avaliou este critério; requer revisão humana.','suggestion':''})
        x.update(id=d['id'],name=d['name'],group=d['group'],weight=d['weight'])
        score=x.get('score'); pos=locate(text,x.get('evidence',''))
        if score not in (None,0,1,2): raise ValueError('Nota inválida')
        if score is not None and not pos:
            x.update(score=None,evidence='',reason='Evidência literal não localizada; requer revisão humana.')
        x['pos']=pos
        if pos and not x.get('timestamp'): x['timestamp']=nearest_timestamp(text,pos[0])
        scores.append(x)
    result['criteria']=scores
    for topic in result.get('topics') or []:
        topic['pos']=locate(text,topic.get('quote',''))
        if topic['pos'] and not topic.get('timestamp'): topic['timestamp']=nearest_timestamp(text,topic['pos'][0])
    if t.get('types') and result.get('type') not in t['types']: result['type']=None
    weighted=den=0
    for x in scores:
        if x['score'] is not None: weighted+=x['score']/2*x['weight']; den+=x['weight']
    total=sum(x['weight'] for x in scores) or 1
    result['score']=round(weighted/den*10,2) if den else None
    result['coverage']=round(den/total*100)
    result['review']='Pendente de revisão humana'
    result.update(templateId=t['id'],templateName=t['name'])
    return result

def ask_ai(system,task,content,schema):
    return ai.ask(system,task,content,schema,model=ai_model(),effort=ai_effort())

EMPTY='Sem conteúdo avaliável'
# Transcrição do Meet de reunião vazia tem só o cabeçalho (~250 caracteres): não vale chamar a IA nem dar nota 0.
MIN_CHARS=int(os.getenv('MIN_TRANSCRIPT_CHARS','400'))
SHORT_MSG='Transcrição curta demais para auditar (reunião sem conversa ou muito curta). PDF digitalizado precisa de OCR.'
def audited_status(m):
    # Sem nenhum critério avaliável (ex.: reunião de teste vazia) não entra em médias nem no relatório da pessoa.
    return 'Auditada' if m.get('score') is not None else EMPTY
def audit(text,template=None):
    if len(text)>400000: raise ValueError('Transcrição acima de 400 mil caracteres; divida a reunião em partes antes de auditar.')
    t=template or default_template()
    result,request=ask_ai(tpl.system_prompt(t,setting('AI_CONTEXT')),tpl.AUDIT_TASK,text,tpl.audit_schema(t))
    result=finalize(result,text,t)
    result.update(conversation=request,auditedAt=datetime.now(timezone.utc).isoformat(),model=ai_model())
    return result

def consolidate(analyst,force=False):
    ms=sorted([m for m in records() if m['analyst']==analyst and m.get('status')=='Auditada'],key=lambda m:m.get('date',''))
    if not ms:
        with connect() as c: c.execute('DELETE FROM reports WHERE analyst=?',(analyst,))
        return None
    fp=hashlib.sha256(json.dumps([(m['id'],m.get('auditedAt')) for m in ms]).encode()).hexdigest()
    with connect() as c: old=c.execute('SELECT fingerprint FROM reports WHERE analyst=?',(analyst,)).fetchone()
    if old and old[0]==fp and not force: return None
    digest=[{'data':m.get('date'),'reuniao':m.get('title'),'modelo':m.get('templateName'),'cliente':m.get('client'),'tipo':m.get('type'),'nota':m.get('score'),'cobertura':m.get('coverage'),
             'parecer':m.get('summary'),'pontos_fortes':m.get('strengths'),'melhorias':m.get('risks'),'assuntos':[t.get('title') for t in m.get('topics') or []],
             'criterios':[{'criterio':x.get('name') or x['id'],'nota':x.get('score'),'motivo':x.get('reason')} for x in m.get('criteria',[])]} for m in ms]
    report={'analyst':analyst,'meetings':len(ms),'generatedAt':datetime.now(timezone.utc).isoformat()}
    try:
        context=setting('AI_CONTEXT')
        system=tpl.REPORT_SYSTEM+('\n\nCONTEXTO DA EMPRESA (definido pelo cliente)\n'+context if context.strip() else '')
        result,request=ask_ai(system,tpl.REPORT_TASK,'Pessoa: '+analyst+'\n'+json.dumps(digest,ensure_ascii=False),tpl.REPORT_SCHEMA)
        report.update(result,conversation=request)
    except Exception as e: report['error']=str(e)[:400]; fp=''
    with connect() as c: c.execute('INSERT OR REPLACE INTO reports VALUES (?,?,?)',(analyst,fp,json.dumps(report,ensure_ascii=False)))
    return report

def team_key(u,sector=None):
    if sector: return 'sector:'+sector
    return 'all' if u is None or u['role']=='admin' else 'sup:'+u['email']
def team_reports(u):
    sc=scope(u)
    with connect() as c: rows=c.execute("SELECT key,value FROM metadata WHERE key LIKE 'team:%'").fetchall()
    out={}
    for k,v in rows:
        k=k[5:]
        if sc is None or k=='sup:'+u['email'] or (k.startswith('sector:') and k[7:] in sc): out[k]=json.loads(v)['report']
    return out
def team_consolidate(key,people,label,force=False):
    """Leitura do gestor sobre a equipe (como o relatório do squad): indicadores calculados aqui; leitura e treinos pela IA."""
    ms=[m for m in records() if m['analyst'] in people and m.get('status')=='Auditada' and m.get('score') is not None]
    with connect() as c: old=c.execute('SELECT value FROM metadata WHERE key=?',('team:'+key,)).fetchone()
    if not ms:
        with connect() as c: c.execute('DELETE FROM metadata WHERE key=?',('team:'+key,))
        return None
    fp=hashlib.sha256(json.dumps(sorted((m['id'],m.get('auditedAt') or '') for m in ms)).encode()).hexdigest()
    if old and json.loads(old[0]).get('fp')==fp and not force: return None
    reps=reports(); crit={}; rows=[]
    for p in sorted({m['analyst'] for m in ms}):
        mm=[m for m in ms if m['analyst']==p]; pc={}
        for m in mm:
            for x in m.get('criteria') or []:
                if x.get('score') is None: continue
                name=x.get('name') or x['id']
                pc.setdefault(name,[]).append(x['score']); crit.setdefault(name,{}).setdefault(p,[]).append(x['score'])
        avg=sorted(((mean(v),k) for k,v in pc.items()),key=lambda t:t[0])
        score=mean(m['score'] for m in mm)
        rows.append({'pessoa':p,'nota':score,'faixa':band(score),'reunioes':len(mm),
                     'criterio_mais_fraco':f'{avg[0][1]} ({avg[0][0]})' if avg else '','criterio_mais_forte':f'{avg[-1][1]} ({avg[-1][0]})' if avg else '',
                     'tendencia':(reps.get(p) or {}).get('trend',''),'melhorias':((reps.get(p) or {}).get('improvements') or [])[:3]})
    team=[{'criterio':k,'media_equipe':mean([mean(v) for v in d.values()]),'pessoas_abaixo_de_1':sum(1 for v in d.values() if mean(v)<1),'pessoas_avaliadas':len(d)} for k,d in crit.items()]
    content=json.dumps({'equipe':label,'nota_equipe':mean(m['score'] for m in ms),'reunioes_auditadas':len(ms),'pessoas':rows,'criterios':sorted(team,key=lambda x:x['media_equipe'])},ensure_ascii=False)
    report={'label':label,'meetings':len(ms),'people':len(rows),'generatedAt':datetime.now(timezone.utc).isoformat()}
    try:
        context=setting('AI_CONTEXT')
        system=tpl.REPORT_SYSTEM+('\n\nCONTEXTO DA EMPRESA (definido pelo cliente)\n'+context if context.strip() else '')
        result,request=ask_ai(system,tpl.TEAM_TASK,content,tpl.TEAM_SCHEMA)
        report.update(result,conversation=request)
    except Exception as e: report['error']=str(e)[:400]; fp=''
    with connect() as c: c.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)',('team:'+key,json.dumps({'fp':fp,'report':report},ensure_ascii=False)))
    return report
def team_scopes():
    """Equipe inteira e cada setor: (chave, pessoas, rótulo)."""
    ms=members(); out=[('all',{m['name'] for m in ms},'Todas as equipes')]
    for s in sectors(): out.append(('sector:'+s['id'],{m['name'] for m in ms if m['sector_id']==s['id']},s['name']))
    return out

SAMPLE=('[00:00:05] Ana: Bom dia, Carlos! O objetivo de hoje é você sair sabendo cadastrar um pedido sozinho. Era isso que você esperava?\n'
        '[00:00:20] Carlos: Isso mesmo, hoje a equipe ainda usa planilha e queremos parar este mês.\n'
        '[00:02:10] Ana: Então vou mostrar uma vez e depois você repete. Primeiro, clique em Pedidos e depois em Novo.\n'
        '[00:05:40] Carlos: Pronto, consegui cadastrar o pedido sem ajuda.\n'
        '[00:07:00] Ana: Ótimo! Me explica com suas palavras quando usar o status pendente?\n'
        '[00:07:30] Carlos: Quando o pagamento ainda não caiu.\n'
        '[00:09:00] Ana: Perfeito. Próximo passo: você cadastra os pedidos da semana até sexta e marcamos o acompanhamento na segunda às 10h. Combinado?\n'
        '[00:09:20] Carlos: Combinado.')
def ai_test():
    t=default_template(); r=audit(SAMPLE,t)
    return {'provider':'OpenAI','model':ai_model(),'template':t['name'],'score':r.get('score'),'coverage':r.get('coverage'),'type':r.get('type'),'summary':r.get('summary')}

# ---------------------------------------------------------------- Google Drive
# Preferência: conta Google autorizada uma vez pelo administrador (OAuth). Alternativa: conta de serviço.
OAUTH_PENDING = {}
def oauth_client():
    if os.getenv('GOOGLE_OAUTH_CLIENT_ID') and os.getenv('GOOGLE_OAUTH_CLIENT_SECRET'):
        return {'client_id':os.getenv('GOOGLE_OAUTH_CLIENT_ID'),'client_secret':os.getenv('GOOGLE_OAUTH_CLIENT_SECRET')}
    try: d=json.loads(OAUTH_FILE.read_text(encoding='utf-8'))
    except Exception: return None
    return d.get('installed') or d.get('web')
def oauth_account():
    return settings().get('GOOGLE_OAUTH') or {}
def drive_ready():
    return bool(oauth_account().get('refresh_token') and oauth_client()) or cred_path().exists()
def drive_configured():
    return drive_ready() and bool(setting('DRIVE_ROOT_FOLDER_ID') or DRIVE_PARENT)
def oauth_start(host,user):
    c=oauth_client()
    if not c: raise ValueError('Credencial OAuth do Google não encontrada (google-oauth-client.json ou GOOGLE_OAUTH_CLIENT_ID/SECRET no .env).')
    if host.split(':')[0] not in ('localhost','127.0.0.1'):
        raise ValueError(f'Para conectar, abra o sistema no próprio servidor pelo endereço http://localhost:{PORT}. É uma exigência do Google para este tipo de credencial; depois de conectado, o acesso pela rede funciona normalmente.')
    now=time.time()
    for k in [k for k,v in OAUTH_PENDING.items() if v['expires']<now]: OAUTH_PENDING.pop(k,None)
    state=secrets.token_urlsafe(24); verifier=secrets.token_urlsafe(64)
    OAUTH_PENDING[state]={'verifier':verifier,'redirect':f'http://{host}/oauth/callback','user':user,'expires':now+600,'tenant':tenancy.current().id}
    challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    return 'https://accounts.google.com/o/oauth2/v2/auth?'+urlencode({'client_id':c['client_id'],'redirect_uri':OAUTH_PENDING[state]['redirect'],'response_type':'code',
        'scope':' '.join(SCOPES+['openid','email']),'access_type':'offline','prompt':'consent','state':state,'code_challenge':challenge,'code_challenge_method':'S256'})
def oauth_finish(state,code):
    import requests
    p=OAUTH_PENDING.pop(state,None)
    if not p or p['expires']<time.time(): raise ValueError('Solicitação expirada ou inválida. Clique em "Conectar com Google" novamente.')
    c=oauth_client()
    r=requests.post('https://oauth2.googleapis.com/token',data={'code':code,'client_id':c['client_id'],'client_secret':c['client_secret'],'redirect_uri':p['redirect'],
        'grant_type':'authorization_code','code_verifier':p['verifier']},timeout=30)
    if not r.ok: raise ValueError('O Google recusou a autorização: '+r.text[:200])
    t=r.json()
    if SCOPES[0] not in t.get('scope','').split(): raise ValueError('A permissão do Google Drive não foi marcada. Conecte novamente e autorize ver, editar e criar arquivos no Drive.')
    if not t.get('refresh_token'): raise ValueError('O Google não devolveu o acesso permanente. Remova o app em myaccount.google.com/permissions e conecte novamente.')
    email=''
    try:
        part=t['id_token'].split('.')[1]; email=json.loads(base64.urlsafe_b64decode(part+'='*(-len(part)%4))).get('email','')
    except Exception: pass
    save_setting('GOOGLE_OAUTH',{'refresh_token':t['refresh_token'],'scope':t.get('scope',''),'email':email,'connectedBy':p['user'],'connectedAt':datetime.now(timezone.utc).isoformat()})
    _creds.clear()
    return email
def oauth_disconnect():
    import requests
    token=oauth_account().get('refresh_token')
    if token:
        try: requests.post('https://oauth2.googleapis.com/revoke',data={'token':token},timeout=15)
        except Exception: pass
    save_setting('GOOGLE_OAUTH',{}); _creds.clear()
_creds = {}
def google_session():
    from google.auth.transport.requests import AuthorizedSession
    acc=oauth_account(); c=oauth_client()
    if acc.get('refresh_token') and c:
        if acc['refresh_token'] not in _creds:
            from google.oauth2.credentials import Credentials
            _creds.clear(); _creds[acc['refresh_token']]=Credentials(None,refresh_token=acc['refresh_token'],token_uri='https://oauth2.googleapis.com/token',client_id=c['client_id'],client_secret=c['client_secret'])
        return AuthorizedSession(_creds[acc['refresh_token']])
    if cred_path().exists():
        from google.oauth2 import service_account
        return AuthorizedSession(service_account.Credentials.from_service_account_file(str(cred_path()),scopes=SCOPES))
    raise ValueError('Conecte o Google Drive em Configurações › Google Drive.')
def access_hint():
    acc=oauth_account()
    return ('a conta '+acc['email']) if acc.get('refresh_token') and acc.get('email') else (service_account_email() or 'a conta conectada')
def get_json(s,url,params):
    from google.auth.exceptions import RefreshError
    try: r=s.get(url,params=params,timeout=60)
    except RefreshError: raise ValueError('A conexão com o Google expirou ou foi revogada. Clique em "Conectar com Google" novamente.')
    if r.status_code==404: raise ValueError('Pasta não encontrada ou sem acesso. Confira o link e se '+access_hint()+' tem acesso de leitura à pasta.')
    if r.status_code==403: raise ValueError('Acesso negado pelo Drive. Confira se a Google Drive API está ativada no projeto da credencial e se '+access_hint()+' tem acesso à pasta.')
    if not r.ok: raise ValueError('Drive HTTP '+str(r.status_code)+': verifique a conexão e o compartilhamento da pasta.')
    return r.json()
def resolve_root(s=None):
    root=setting('DRIVE_ROOT_FOLDER_ID') or DRIVE_PARENT
    if not root: raise ValueError('Informe a pasta principal do Drive em Configurações › Google Drive.')
    return root
def children(s,id):
    out=[]; token=None
    while True:
        d=get_json(s,FILES,{'q':"'"+id+"' in parents and trashed=false",'pageSize':1000,'pageToken':token,'supportsAllDrives':'true','includeItemsFromAllDrives':'true','fields':'nextPageToken,files('+FIELDS+')'})
        out.extend(d.get('files',[])); token=d.get('nextPageToken')
        if not token: return out
def resolve(s,f):
    """Segue atalhos do Drive: a pasta ou arquivo de destino entra com o nome do atalho."""
    if f['mimeType']!=SHORTCUT: return f
    d=f.get('shortcutDetails') or {}
    if d.get('targetMimeType')==FOLDER: return {'id':d['targetId'],'name':f['name'],'mimeType':FOLDER}
    try: return get_json(s,FILES+'/'+d['targetId'],{'fields':FIELDS,'supportsAllDrives':'true'})
    except ValueError: return None
def analyst_folders(s,root):
    """Pessoas = subpastas da pasta principal e da pasta "Auditoria" dentro dela (pastas ou atalhos)."""
    folders=[]; loose=[]; seen=set(); mirror=mirror_root()
    def scan(id,path):
        for f in children(s,id):
            f=resolve(s,f)
            if not f: continue
            if f['mimeType']!=FOLDER: f['parent']=id; f['path']=path; loose.append(f); continue
            if f['id'] in seen or (mirror and f['id']==mirror): continue  # a pasta de cópias só recebe cópias
            seen.add(f['id'])
            if not path and f['name'].strip().casefold()=='auditoria': scan(f['id'],'/'+f['name'])
            else: folders.append({'id':f['id'],'name':f['name'].strip(),'path':path+'/'+f['name']})
    scan(root,'')
    return folders,loose
def mirror_root():
    """Pasta opcional que recebe cópias organizadas por pessoa (vazio = desligado)."""
    return setting('DRIVE_MIRROR_FOLDER_ID') or os.getenv('DRIVE_MIRROR_FOLDER_ID','').strip()
def can_write():
    acc=oauth_account()
    if acc.get('refresh_token'): return SCOPES[0] in acc.get('scope','').split()
    return cred_path().exists()
def mirrored():
    with connect() as c: return c.execute('SELECT COUNT(*) FROM mirror').fetchone()[0]
def drive_write(s,method,url,params=None,body=None):
    r=s.request(method,url,params=dict(params or {},supportsAllDrives='true'),json=body,timeout=900)
    if not r.ok: raise ValueError('Drive HTTP '+str(r.status_code)+' ao copiar para a pasta de cópias: '+r.text[:200])
    return r.json() if r.content else {}
def mirror(s,found):
    """Copia cada arquivo das pessoas para <pasta de cópias>/<pessoa>. Cada cópia leva o id do original (appProperties),
    então nada é copiado duas vezes; se o original mudar (ex.: o Gemini termina a transcrição), a cópia é trocada."""
    root=mirror_root(); folders={}
    for f in children(s,root):
        if f['mimeType']==FOLDER: folders.setdefault(f['name'].strip().casefold(),f['id'])
    with connect() as c: done={r['source']:dict(r) for r in c.execute('SELECT * FROM mirror')}
    for f in found:
        if f['analyst']==NO_SECTOR: continue
        old=done.get(f['id']); version=str(f.get('modifiedTime') or '')
        if old and old['modified']==version: continue
        key=f['analyst'].casefold()
        if key not in folders: folders[key]=drive_write(s,'POST',FILES,{'fields':'id'},{'name':f['analyst'],'mimeType':FOLDER,'parents':[root]})['id']
        if not old:
            # Base local sem registro (nova ou restaurada): confere no Drive se já existe cópia deste original.
            q="'"+folders[key]+"' in parents and trashed=false and appProperties has { key='origem' and value='"+f['id']+"' }"
            hit=get_json(s,FILES,{'q':q,'fields':'files(id,appProperties)','supportsAllDrives':'true','includeItemsFromAllDrives':'true'}).get('files',[])
            if hit and (hit[0].get('appProperties') or {}).get('versao')==version:
                with connect() as c: c.execute('INSERT OR REPLACE INTO mirror VALUES (?,?,?)',(f['id'],hit[0]['id'],version))
                continue
            old={'copy':hit[0]['id']} if hit else None
        STATE['step']='Copiando para a pasta de cópias: '+f['name']
        new=drive_write(s,'POST',FILES+'/'+f['id']+'/copy',{'fields':'id'},{'name':f['name'],'parents':[folders[key]],'appProperties':{'origem':f['id'],'versao':version}})['id']
        if old and old.get('copy'):
            try: drive_write(s,'PATCH',FILES+'/'+old['copy'],None,{'trashed':True})  # versão anterior vai para a lixeira
            except ValueError: pass
        with connect() as c: c.execute('INSERT OR REPLACE INTO mirror VALUES (?,?,?)',(f['id'],new,version))
def drive_test():
    s=google_session(); root=resolve_root()
    meta=get_json(s,FILES+'/'+root,{'fields':'id,name','supportsAllDrives':'true'})
    folders,loose=analyst_folders(s,root)
    return {'folder':meta['name'],'url':'https://drive.google.com/drive/folders/'+root,'account':access_hint(),
            'analysts':sorted({f['name'] for f in folders}),'looseFiles':sum(1 for f in loose if kind(f))}

def slug(value):
    value=unicodedata.normalize('NFKD',str(value)).encode('ascii','ignore').decode().lower()
    return re.sub(r'[^a-z0-9]+','-',value).strip('-')[:80] or 'arquivo'
def kind(f):
    ext=Path(f['name']).suffix.lower(); mime=f['mimeType']
    if mime==GDOC or ext in TEXT_EXT: return 'transcript'
    if ext in MEDIA_EXT or mime.startswith(('video/','audio/')): return 'video'
    return None
def meeting_key(name):
    """Agrupa gravação e transcrição da mesma reunião (padrão do Google Meet: mesmo nome + "- Transcrição")."""
    n=name.rsplit('.',1)[0] if Path(name).suffix.lower() in TEXT_EXT+MEDIA_EXT else name
    n=unicodedata.normalize('NFKD',n).encode('ascii','ignore').decode().lower()
    # Meet com Gemini: "abc-defg-hij (2026-10-20 13:59 GMT-3)" e "Reunião iniciada às 2026/10/20 13:59 GMT-03:00 - Anotações
    # do Gemini" têm nomes diferentes; o que os une é o horário de início da reunião.
    inicio=re.search(r'(\d{4})[-/_.](\d{2})[-/_.](\d{2})[ _T]+(\d{2})[:_h](\d{2})\s*gmt',n)
    if inicio: return 'meet '+' '.join(inicio.groups())
    n=re.sub(r'[_\-]+',' ',n)  # Meet também salva como "..._Gravacao.mp4" e "..._Transcricao.txt"
    n=re.sub(r'\b(transcricao|transcript|gravacao|recording|anotacoes do gemini|notes by gemini|chat)\b','',n)
    return re.sub(r'[^a-z0-9]+',' ',n).strip()
PAIR_WINDOW=15*60
def created(f):
    try: return datetime.fromisoformat(str(f.get('createdTime') or f.get('modifiedTime')).replace('Z','+00:00')).timestamp()
    except Exception: return 0
def pair_meetings(files):
    """Salas recorrentes do Meet salvam várias gravações com o MESMO nome no mesmo dia. Por isso, dentro de cada
    nome-base, cada vídeo é pareado com a transcrição criada mais perto dele (o Meet grava os dois com segundos de
    diferença), começando pelos pares mais próximos. O que sobra vira reunião própria."""
    buckets={}
    for f in files: buckets.setdefault((f['parent'],meeting_key(f['name'])),[]).append(f)
    meetings=[]
    for (_,key),group in buckets.items():
        texts=[f for f in group if f['kind']=='transcript']; videos=[f for f in group if f['kind']=='video']
        # Com o horário de início no nome a sessão já é única; o Gemini pode salvar as anotações bem depois do vídeo.
        window=float('inf') if key.startswith('meet ') else PAIR_WINDOW
        options=sorted((abs(created(t)-created(v)),t['id'],v['id']) for t in texts for v in videos if abs(created(t)-created(v))<=window)
        used=set()
        for _,tid,vid in options:
            if tid in used or vid in used: continue
            used|={tid,vid}; meetings.append([next(f for f in texts if f['id']==tid),next(f for f in videos if f['id']==vid)])
        meetings+=[[f] for f in group if f['id'] not in used]
    return sorted(meetings,key=lambda m:min(created(f) for f in m))
def local_path(f):
    name=f['name']+('.txt' if f['mimeType']==GDOC else '')
    return MEDIA/slug(f['analyst'])/(f['id']+'_'+slug(Path(name).stem)+Path(name).suffix.lower())
def download(s,f,dest):
    url='https://www.googleapis.com/drive/v3/files/'+f['id']
    params={'mimeType':'text/plain'} if f['mimeType']==GDOC else {'alt':'media','supportsAllDrives':'true'}
    dest.parent.mkdir(parents=True,exist_ok=True); tmp=dest.with_suffix(dest.suffix+'.part')
    with s.get(url+('/export' if f['mimeType']==GDOC else ''),params=params,timeout=900,stream=True) as r:
        r.raise_for_status()
        with tmp.open('wb') as out:
            for chunk in r.iter_content(1024*1024): out.write(chunk)
    tmp.replace(dest)
def extract(path,name):
    ext=Path(name).suffix.lower(); raw=Path(path).read_bytes()
    if ext=='.pdf':
        from pypdf import PdfReader
        return '\n'.join(p.extract_text() or '' for p in PdfReader(io.BytesIO(raw)).pages)
    if ext=='.docx':
        from docx import Document
        return '\n'.join(p.text for p in Document(io.BytesIO(raw)).paragraphs)
    return raw.decode('utf-8-sig',errors='replace')
_whisper=None
def transcribe_local(path):
    """Transcrição de vídeos sem transcrição no próprio servidor (faster-whisper); o áudio não sai da máquina."""
    global _whisper
    from faster_whisper import WhisperModel
    if _whisper is None: _whisper=WhisperModel(os.getenv('WHISPER_MODEL','small'),device='cpu',compute_type='int8')
    segments,_=_whisper.transcribe(str(path),language='pt',vad_filter=True)
    hms=lambda t:'%02d:%02d:%02d'%(t//3600,t%3600//60,t%60)
    return '\n'.join(f'[{hms(int(x.start))}] {x.text.strip()}' for x in segments)
def save_upload(stream,n,name,analyst):
    """Grava vídeo ou transcrição enviados pelo painel, em blocos, sem carregar o arquivo na memória."""
    ext=Path(name).suffix.lower()
    if ext not in TEXT_EXT+MEDIA_EXT: raise ValueError('Formato não suportado. Transcrição: TXT, VTT, SRT, DOCX ou PDF. Vídeo/áudio: MP4, MKV, MOV, WEBM, MP3, WAV ou M4A.')
    if n<=0: raise ValueError('Arquivo vazio.')
    analyst=analyst.strip() or 'Não informado'; id='up-'+uuid.uuid4().hex
    dest=MEDIA/slug(analyst)/(id+'_'+slug(Path(name).stem)+ext); dest.parent.mkdir(parents=True,exist_ok=True)
    with dest.open('wb') as out:
        left=n
        while left>0:
            chunk=stream.read(min(1024*1024,left))
            if not chunk: break
            out.write(chunk); left-=len(chunk)
    if left: dest.unlink(missing_ok=True); raise ValueError('O envio foi interrompido. Tente novamente.')
    k='video' if ext in MEDIA_EXT else 'transcript'
    text=extract(dest,name) if k=='transcript' else None
    mime=mimetypes.guess_type(name)[0] or ('video/mp4' if k=='video' else 'text/plain')
    with connect() as c: c.execute('INSERT INTO files VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',(id,None,analyst,name,mime,k,'Importação manual',datetime.now(timezone.utc).isoformat(),n,'',str(dest),text,None))
    return {'id':id,'kind':k,'chars':len(text or '')}
def file_row(id):
    with connect() as c: return c.execute('SELECT * FROM files WHERE id=?',(id,)).fetchone()

def sync():
    # Se já houver uma sincronização rodando, agenda mais uma rodada ao final para não perder alterações.
    if not LOCK.acquire(blocking=False): RERUN.set(); return
    RERUN.clear()
    STATE.update(running=True,error=None,step='Listando pastas do Drive…')
    try:
        s=google_session(); root=resolve_root(s)
        STATE['root']=root
        found={}; seen=set()
        def walk(id,analyst,path):
            for f in children(s,id):
                f=resolve(s,f)
                if not f: continue
                if f['mimeType']==FOLDER:
                    if f['id'] not in seen: seen.add(f['id']); walk(f['id'],analyst,path+'/'+f['name'])
                elif kind(f) and f['id'] not in found: f.update(analyst=analyst,path=path,parent=id,kind=kind(f)); found[f['id']]=f
        folders,loose=analyst_folders(s,root)
        for i,folder in enumerate(folders,1):
            STATE['step']=f'Lendo pasta {i}/{len(folders)}: {folder["name"]}'
            seen.add(folder['id']); walk(folder['id'],folder['name'],folder['path']); ensure_member(folder['name'])
        for f in loose:
            if kind(f) and f['id'] not in found: f.update(analyst=NO_SECTOR,kind=kind(f)); found[f['id']]=f
        found=list(found.values()); STATE['files']=len(found)
        # Cópia opcional para a pasta dos supervisores; uma falha aqui não interrompe a auditoria.
        if mirror_root():
            if not can_write(): STATE['mirrorError']='Reconecte o Google Drive autorizando edição para copiar as reuniões.'
            else:
                try: mirror(s,found); STATE['mirrorError']=None
                except Exception as e: STATE['mirrorError']=str(e)[:300]
        # 1. Espelho local: baixa somente arquivos novos ou alterados.
        for i,f in enumerate(found,1):
            old=file_row(f['id']); dest=local_path(f)
            if old and old['modified']==f.get('modifiedTime') and old['local'] and Path(old['local']).exists(): f['text']=old['text']; continue
            STATE['step']=f'Baixando {i}/{len(found)}: {f["name"]}'
            text=error=None; local=None
            try:
                download(s,f,dest); local=str(dest)
                if f['kind']=='transcript': text=extract(dest,dest.name)
            except Exception as e: error=str(e)[:300]
            if old and old['local'] and old['local']!=local: Path(old['local']).unlink(missing_ok=True)
            f['text']=text
            with connect() as c: c.execute('INSERT OR REPLACE INTO files VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',(f['id'],None,f['analyst'],f['name'],f['mimeType'],f['kind'],f['path'],f.get('modifiedTime'),
                int(f.get('size') or (dest.stat().st_size if local else 0)),f.get('webViewLink') or 'https://drive.google.com/file/d/'+f['id']+'/view',local,text,error))
        # 2. Uma reunião = vídeo + transcrição da mesma sessão (mesma pasta, mesmo nome-base, criados juntos).
        groups=pair_meetings(found)
        changed=set(); ids=set()
        for n,group in enumerate(groups,1):
            t=next((f for f in group if f['kind']=='transcript'),None); v=next((f for f in group if f['kind']=='video'),None); main=t or v
            # A identidade da reunião é o arquivo principal: a transcrição (ou o vídeo, quando não há transcrição).
            mid='m-'+hashlib.sha1(main['id'].encode()).hexdigest()[:24]; ids.add(mid)
            with connect() as c: c.execute(f'UPDATE files SET meeting_id=? WHERE id IN ({",".join("?"*len(group))})',[mid]+[f['id'] for f in group])
            fp='|'.join(sorted(f['id']+':'+str(f.get('modifiedTime')) for f in group))
            with connect() as c: old=c.execute('SELECT fingerprint,payload FROM meetings WHERE id=?',(mid,)).fetchone()
            if old and old[0]==fp: continue
            if old and old[0] and t and v and old[0]==t['id']+':'+str(t.get('modifiedTime')):
                # Só a gravação é nova: junta o vídeo à auditoria existente sem refazer a análise da transcrição.
                p=json.loads(old[1]); p.update(video={'id':v['id'],'name':v['name'],'url':v.get('webViewLink',''),'mime':v['mimeType']},media=True)
                save(p,fp); continue
            title=re.sub(r'[\s_-]*(Transcrição|Transcricao|Transcript|Gravação|Gravacao|Recording)\s*$','',main['name'].rsplit('.',1)[0] if Path(main['name']).suffix.lower() in TEXT_EXT+MEDIA_EXT else main['name'],flags=re.I)
            named=re.search(r'(\d{4})[-/.](\d{2})[-/.](\d{2})',main['name'])
            m={'id':mid,'analyst':main['analyst'],'title':title,'path':main['path'],'source':'Drive',
               'date':'-'.join(named.groups()) if named else str(main.get('modifiedTime',''))[:10],
               'dateSource':'Nome do arquivo' if named else 'Data de modificação do arquivo',
               'url':main.get('webViewLink',''),'transcriptFile':t and {'id':t['id'],'name':t['name'],'url':t.get('webViewLink','')},
               'video':v and {'id':v['id'],'name':v['name'],'url':v.get('webViewLink',''),'mime':v['mimeType']},'media':bool(v)}
            text=t and t.get('text')
            if not text and v and not t:
                row=file_row(v['id'])
                if row['text']: text=row['text']
                elif row['local'] and transcriber_available():
                    STATE['step']=f'Transcrevendo vídeo {n}/{len(groups)}: {v["name"]}'
                    try:
                        text=transcribe_local(row['local'])
                        with connect() as c: c.execute('UPDATE files SET text=? WHERE id=?',(text,v['id']))
                    except Exception as e: m.update(status='Erro',error='Falha na transcrição local: '+str(e)[:300])
            if m.get('status')=='Erro': pass
            elif t and not text: m.update(status='Erro',error='Não foi possível baixar ou ler a transcrição: '+str((file_row(t['id']) or {})['error'] or 'arquivo vazio'))
            elif not text: m.update(status='Aguardando transcrição',error='Sem transcrição na pasta.'+('' if transcriber_available() else ' Ative a transcrição do Meet ou instale o transcritor local (faster-whisper) para auditar só pelo vídeo.'))
            elif len(text.strip())<MIN_CHARS: m.update(status=EMPTY,transcript=text,error=SHORT_MSG)
            elif not ai.api_key(): m.update(status='Aguardando IA',transcript=text)
            else:
                STATE['step']=f'Auditando com IA {n}/{len(groups)}: {title}'
                m['transcript']=text
                try:
                    m.update(audit(text,template_for(m['analyst']))); m['status']=audited_status(m)
                except Exception as e: m.update(status='Erro',error=str(e)[:400])
            # Somente reuniões auditadas guardam a impressão digital; as demais são tentadas de novo.
            save(m,fp if m['status'] in ('Auditada',EMPTY) else ''); changed.add(m['analyst'])
        # 3. Arquivos removidos do Drive saem da base e do disco após uma varredura completa.
        keep={f['id'] for f in found}
        with connect() as c:
            for row in c.execute('SELECT id,local FROM files').fetchall():
                if row['id'] not in keep and not row['id'].startswith('up-'):
                    if row['local']: Path(row['local']).unlink(missing_ok=True)
                    c.execute('DELETE FROM files WHERE id=?',(row['id'],))
            for row in c.execute('SELECT id,payload FROM meetings').fetchall():
                p=json.loads(row['payload'])
                if p.get('source')=='Drive' and row['id'] not in ids: c.execute('DELETE FROM meetings WHERE id=?',(row['id'],)); changed.add(p['analyst'])
        # Transcrição importada à mão da mesma sessão de uma reunião do Drive com vídeo e transcrição: fica só a do Drive.
        drive={(f['analyst'],meeting_key(f['name'])) for g in groups if {x['kind'] for x in g}=={'video','transcript'} for f in g}
        with connect() as c:
            for row in c.execute("SELECT id,meeting_id,analyst,name,local FROM files WHERE id LIKE 'up-%' AND kind='transcript'").fetchall():
                if (row['analyst'],meeting_key(row['name'])) not in drive: continue
                c.execute('DELETE FROM meetings WHERE id=?',(row['meeting_id'],)); c.execute('DELETE FROM files WHERE id=?',(row['id'],))
                if row['local']: Path(row['local']).unlink(missing_ok=True)
                changed.add(row['analyst'])
        # 4. Relatório individual: a IA relê as auditorias de cada pessoa separadamente.
        if ai.api_key():
            pending=changed|{m['analyst'] for m in records()}-set(reports())
            for i,analyst in enumerate(sorted(pending),1):
                STATE['step']=f'Consolidando analista {i}/{len(pending)}: {analyst}'; consolidate(analyst)
            for key,people,label in team_scopes():
                STATE['step']=f'Leitura da equipe: {label}'; team_consolidate(key,people,label)
        STATE['lastSync']=datetime.now(timezone.utc).isoformat()
    except Exception as e: STATE['error']=str(e)[:400]
    finally:
        STATE.update(running=False,step='')
        with connect() as c: c.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)',('sync',json.dumps(dict(STATE))))
        LOCK.release()
        if RERUN.is_set(): tenancy.spawn(sync)

# ---------------------------------------------------------------- Exportação
def export_xlsx(u,ids):
    import excel
    wanted=set(ids or [])
    with connect() as c: rows=[json.loads(r[0]) for r in c.execute('SELECT payload FROM meetings')]
    people=visible_people(u)
    ms=[view(m) for m in rows if m['id'] in wanted and (people is None or m.get('analyst') in people)]
    names={s['id']:s['name'] for s in sectors()}
    sector_of={m['name']:names.get(m['sector_id'],'') for m in members()}
    stage_names=dict(STAGES)
    for m in ms: m['stageName']=stage_names[stage_of(m)]
    sc=scope(u)
    label='Todos os setores' if sc is None else 'Setores: '+(', '.join(sorted(names[i] for i in sc if i in names)) or 'nenhum')
    return excel.build(ms,reports(u),sector_of,brand()['name'],label)

def export_person(u,body):
    import excel
    name=str(body.get('name',''))
    if not can_see(u,name) or name not in {m['name'] for m in members()}: raise NotFound('Analista não encontrado.')
    start=str(body.get('from') or ''); end=str(body.get('to') or '')
    grain=body.get('grain') if body.get('grain') in excel.GRAINS else 'month'
    with connect() as c: rows=[json.loads(r[0]) for r in c.execute('SELECT payload FROM meetings')]
    ms=[view(m) for m in rows if m.get('analyst')==name and (not start or (m.get('date') or '')>=start) and (not end or (m.get('date') or '')<=end)]
    member=next(m for m in members() if m['name']==name)
    sector=next((s for s in sectors() if s['id']==member['sector_id']),None)
    stage_names=dict(STAGES)
    for m in ms: m['stageName']=stage_names[stage_of(m)]
    period=(f'{start or "início"} a {end or "hoje"}') if (start or end) else 'Todo o período'
    sups=', '.join((auth.get_user(DB,e) or {}).get('name') or e for e in (sector or {}).get('supervisors',[]))
    return excel.build_person(name,ms,reports().get(name) or {},sector['name'] if sector else 'Sem setor',member.get('title') or '',
                              photo_path(name),brand()['name'],period,grain,sups)

# ---------------------------------------------------------------- Integrações: ingestão e processamento (motor único)
UNASSIGNED='Sem responsável identificado'
ai.USAGE_HOOK=lambda model,u: integrations.record_usage(connect,'tokens_ia',(u or {}).get('total_tokens',0),model)
ai.TRANSCRIBE_HOOK=lambda model,n: integrations.record_usage(connect,'transcricao_ia',n,model)
def resolve_employee(rec):
    """Funcionário do registro: pelo vínculo (origem + id externo), pelo nome enviado, ou fica para associação manual."""
    src,ext,name=rec['source'],rec['employee_external_id'],rec['employee_name']
    if ext:
        with connect() as c: row=c.execute('SELECT member FROM employee_map WHERE source=? AND external_id=?',(src,ext)).fetchone()
        if row: return row[0]
    if not name: return None
    new=name not in {m['name'] for m in members()}
    ensure_member(name)
    if new and rec.get('department'):
        # Setor informado pela origem: se existir um setor com esse nome, a pessoa nova já entra nele.
        sec=next((x for x in sectors() if x['name'].casefold()==rec['department'].casefold()),None)
        if sec:
            with connect() as c: c.execute('UPDATE members SET sector_id=? WHERE name=?',(sec['id'],name))
    if ext:
        with connect() as c: c.execute('INSERT OR REPLACE INTO employee_map VALUES (?,?,?)',(src,ext,name))
    return name
def template_for_record(rec,analyst):
    t=get_template(rec.get('template_id')) if rec.get('template_id') else None
    if not t and rec['kind'] in ('chat','whatsapp'): t=get_template('atendimento')
    if not t and rec['kind']=='call': t=get_template('ligacoes')
    return t or (template_for(analyst) if analyst else default_template())
def ingest(rec,key_id=None):
    """Cria (ou atualiza) o job do registro e agenda o processamento. Idempotente: o mesmo conteúdo não é reauditado."""
    with connect() as c:
        row=c.execute('SELECT * FROM ingest_jobs WHERE source=? AND kind=? AND external_id=? ORDER BY created DESC LIMIT 1',(rec['source'],rec['kind'],rec['external_id'])).fetchone()
    if row and row['content_hash']==rec['content_hash'] and row['status'] not in ('erro','aguardando_ia'):
        return dict(row),False
    jid=row['id'] if row else 'j-'+uuid.uuid4().hex[:12]; stamp=integrations.now()
    with connect() as c:
        c.execute('INSERT OR REPLACE INTO ingest_jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',(jid,rec['source'],rec['kind'],rec['external_id'],rec['content_hash'],'na_fila',
                  row['meeting_id'] if row else None,None,row['created'] if row else stamp,stamp,key_id,json.dumps(rec,ensure_ascii=False)))
    integrations.record_usage(connect,'ingestao_'+rec['kind'],1,rec['source'])
    tenancy.spawn(process_job,jid)
    return job_row(jid),True
def job_row(jid):
    with connect() as c: row=c.execute('SELECT id,source,kind,external_id,status,meeting_id,error,created,updated FROM ingest_jobs WHERE id=?',(jid,)).fetchone()
    return dict(row) if row else None
def set_job(jid,status,meeting_id=None,error=None):
    with connect() as c: c.execute('UPDATE ingest_jobs SET status=?,meeting_id=COALESCE(?,meeting_id),error=?,updated=? WHERE id=?',(status,meeting_id,error,integrations.now(),jid))
def process_job(jid):
    """Registro normalizado → reunião/atendimento no QualivIA → mesmo motor de auditoria das reuniões."""
    with connect() as c: row=c.execute('SELECT payload FROM ingest_jobs WHERE id=?',(jid,)).fetchone()
    if not row: return
    rec=json.loads(row['payload'])
    try:
        set_job(jid,'processando')
        analyst=resolve_employee(rec)
        mid='in-'+hashlib.sha1(f"{rec['source']}|{rec['kind']}|{rec['external_id']}".encode()).hexdigest()[:24]
        with connect() as c: old=c.execute('SELECT payload FROM meetings WHERE id=?',(mid,)).fetchone()
        old=json.loads(old[0]) if old else {}
        when=(rec.get('started_at') or integrations.now())[:10]
        label=integrations.KINDS[rec['kind']]
        m={'id':mid,'analyst':analyst or UNASSIGNED,'title':rec.get('title') or f"{label} {rec['external_id']}"+(f" · {rec['customer']}" if rec.get('customer') else ''),
           'date':when,'source':'Integração','channel':rec['kind'],'origin':rec['source'],'externalId':rec['external_id'],'client':rec.get('customer') or '',
           'department':rec.get('department'),'metrics':rec.get('metrics'),'tags':rec.get('tags'),'csat':rec.get('csat'),'participants':rec.get('participants') or [],
           'transcript':rec['transcript'],'url':'','media':False,'version':old.get('version',0)+1,'feedbacks':old.get('feedbacks',[])}
        text=rec['transcript'].strip()
        if rec['kind']=='call' and not text:
            m.update(status=EMPTY,error='Somente metadados da ligação: não há gravação nem transcrição para auditar a conversa.'); status='sem_conteudo'
        elif len(text)<MIN_CHARS: m.update(status=EMPTY,error=SHORT_MSG); status='sem_conteudo'
        elif not ai.api_key(): m.update(status='Aguardando IA'); status='aguardando_ia'
        else:
            m.update(audit(text,template_for_record(rec,analyst))); m['status']=audited_status(m)
            integrations.record_usage(connect,'auditoria_'+rec['kind'],1); status='auditada' if m['status']=='Auditada' else 'sem_conteudo'
        save(m,rec['content_hash'])
        set_job(jid,status,mid,m.get('error') if status!='auditada' else None)
        if analyst: tenancy.spawn(consolidate,analyst)
    except Exception as e:
        set_job(jid,'erro',None,str(e)[:400]); integrations.record_usage(connect,'falha',1,str(e)[:120])

MEDIA_SIGNATURES={'.mp4':[(4,b'ftyp')],'.mov':[(4,b'ftyp'),(4,b'moov'),(4,b'wide'),(4,b'mdat')],'.m4a':[(4,b'ftyp')],'.webm':[(0,b'\x1a\x45\xdf\xa3')],'.mkv':[(0,b'\x1a\x45\xdf\xa3')],
                  '.wav':[(0,b'RIFF')],'.mp3':[(0,b'ID3'),(0,b'\xff\xfb'),(0,b'\xff\xf3'),(0,b'\xff\xf2')]}
def media_ok(path,ext):
    """Confere a assinatura do arquivo (não confia só na extensão)."""
    head=Path(path).read_bytes()[:16] if Path(path).exists() else b''
    return any(head[o:o+len(sig)]==sig for o,sig in MEDIA_SIGNATURES.get(ext,[]))
def create_upload(body,key_id):
    name=str(body.get('filename','')).strip()[:200]; ext=Path(name).suffix.lower()
    if ext not in TEXT_EXT+MEDIA_EXT: raise ValueError('Formato não suportado. Transcrição: TXT, VTT, SRT, DOCX, PDF. Áudio/vídeo: MP4, MOV, WEBM, MKV, MP3, WAV, M4A.')
    try: size=int(body.get('size'))
    except (TypeError,ValueError): raise ValueError('Informe "size" (tamanho do arquivo em bytes).')
    if not 0<size<=2*1024**3: raise ValueError('Tamanho permitido: até 2 GB por arquivo.')
    kind=body.get('type') if body.get('type') in ('meeting','call') else 'meeting'
    rec=integrations.normalize(kind,dict(body,transcript=''),'api')
    token=secrets.token_urlsafe(32); jid='j-'+uuid.uuid4().hex[:12]; stamp=integrations.now()
    with connect() as c:
        c.execute('INSERT INTO ingest_jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',(jid,rec['source'],rec['kind'],rec['external_id'],'','aguardando_upload',None,None,stamp,stamp,key_id,json.dumps(rec,ensure_ascii=False)))
        c.execute('INSERT INTO upload_tokens VALUES (?,?,?,?,?,0)',(hashlib.sha256(token.encode()).hexdigest(),jid,name,size,time.time()+900))
    return {'job_id':jid,'upload_url':f'/api/v1/uploads/{tenancy.current().id}.{token}','method':'PUT','expires_in':900,'max_bytes':size}
def receive_upload(token,stream,n):
    with connect() as c: row=c.execute('SELECT * FROM upload_tokens WHERE token_hash=?',(hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
    if not row or row['used'] or row['expires']<time.time(): raise PermissionError('Link de envio inválido, já usado ou vencido.')
    if n<=0 or n!=row['size']: raise ValueError(f'O arquivo deve ter exatamente {row["size"]} bytes (o tamanho informado ao criar o envio).')
    with connect() as c: c.execute('UPDATE upload_tokens SET used=1 WHERE token_hash=?',(row['token_hash'],))
    with connect() as c: job=c.execute('SELECT payload FROM ingest_jobs WHERE id=?',(row['job'],)).fetchone()
    rec=json.loads(job['payload'])
    saved=save_upload(stream,n,row['filename'],rec.get('employee_name') or 'integracao')
    f=file_row(saved['id']); ext=Path(row['filename']).suffix.lower()
    if saved['kind']=='video' and not media_ok(f['local'],ext):
        Path(f['local']).unlink(missing_ok=True)
        with connect() as c: c.execute('DELETE FROM files WHERE id=?',(saved['id'],))
        set_job(row['job'],'erro',None,'O conteúdo do arquivo não corresponde a um áudio/vídeo válido.'); raise ValueError('Arquivo inválido: o conteúdo não corresponde ao formato informado.')
    text=f['text'] or ''
    if saved['kind']=='video':
        if not transcriber_available():
            set_job(row['job'],'aguardando_transcricao',None,'Arquivo recebido. A transcrição automática ainda não está instalada no servidor (faster-whisper); envie a transcrição ou instale o transcritor.')
            return job_row(row['job'])
        text=transcribe_local(f['local'])
        integrations.record_usage(connect,'transcricao_arquivos',1,row['filename'])
    rec=integrations.normalize(rec['kind'],{**{k:rec.get(k) for k in ('external_id','employee_external_id','employee_name','title','started_at','ended_at','status','template_id')},
                                             'department':rec.get('department'),'transcript':text,'source':rec['source']},rec['source'])
    with connect() as c: c.execute('UPDATE ingest_jobs SET payload=?,content_hash=?,status=? WHERE id=?',(json.dumps(rec,ensure_ascii=False),rec['content_hash'],'na_fila',row['job']))
    with connect() as c: c.execute('UPDATE files SET meeting_id=? WHERE id=?',('in-'+hashlib.sha1(f"{rec['source']}|{rec['kind']}|{rec['external_id']}".encode()).hexdigest()[:24],saved['id']))
    tenancy.spawn(process_job,row['job'])
    return job_row(row['job'])

def custom_run(iid,import_all):
    """API Personalizada: busca a página configurada, mapeia e (se pedido) envia ao motor de ingestão."""
    with connect() as c: row=c.execute('SELECT * FROM integrations WHERE id=?',(iid,)).fetchone()
    if not row: raise NotFound('Integração não encontrada.')
    cfg=json.loads(row['config']); secret=integrations.decrypt(row['secret']) if row['secret'] else None
    try:
        data=integrations.safe_get(cfg['url'],integrations.custom_headers(cfg,secret))
        items=integrations.map_records(cfg,data); recs=[]; errors=[]
        for it in items:
            try: recs.append(integrations.normalize(it['type'],dict(it,source='api-personalizada:'+row['name']),'api-personalizada'))
            except ValueError as e: errors.append(f"{it.get('external_id') or '?'}: {e}")
    except Exception as e:
        with connect() as c: c.execute("UPDATE integrations SET status='erro',last_error=? WHERE id=?",(str(e)[:300],iid))
        raise
    result={'found':len(items),'valid':len(recs),'errors':errors[:20],'sample':[{'external_id':r['external_id'],'employee':r['employee_name'] or r['employee_external_id'] or '—','preview':r['transcript'][:400]} for r in recs[:5]]}
    if import_all:
        new=0
        for r in recs: new+=1 if ingest(r)[1] else 0
        result['queued']=new
        with connect() as c: c.execute("UPDATE integrations SET status='conectado',last_error=NULL,last_sync=?,imported=imported+? WHERE id=?",(integrations.now(),new,iid))
    else:
        with connect() as c: c.execute("UPDATE integrations SET status='conectado',last_error=NULL WHERE id=?",(iid,))
    return result
def connector_record(pid,cfg,item):
    """Item do conector → registro normalizado. Baixa e transcreve o arquivo só aqui (registro novo ou alterado)."""
    load=item.pop('_load',None); version=str(item.pop('version','') or ''); kind=item.pop('type','chat')
    item['source']=pid; item.setdefault('template_id',cfg.get('template_id') or '')
    pending=None
    if load:
        what,raw,name=load(); ext=Path(name).suffix.lower()
        if what=='text':
            if ext in ('.vtt','.srt'): item['segments']=connectors.parse_captions(raw.decode('utf-8-sig',errors='replace'))
            else:
                tmp=DATA/'tmp'; tmp.mkdir(exist_ok=True); f=tmp/(uuid.uuid4().hex+ext)
                try: f.write_bytes(raw); item['transcript']=extract(f,name)
                finally: f.unlink(missing_ok=True)
        elif cfg.get('transcribe') and ai.api_key():
            item['transcript']=ai.transcribe(raw,name); integrations.record_usage(connect,'transcricao_arquivos',1,name)
        elif transcriber_available():
            tmp=DATA/'tmp'; tmp.mkdir(exist_ok=True); f=tmp/(uuid.uuid4().hex+ext)
            try: f.write_bytes(raw); item['transcript']=transcribe_local(f)
            finally: f.unlink(missing_ok=True)
        else: pending='Gravação encontrada, mas sem transcrição: ative “Transcrever áudio com a OpenAI” na conexão (e preencha OPENAI_API_KEY) ou instale o transcritor local.'
    rec=integrations.normalize(kind,item,pid); rec['version']=version
    return rec,pending
def known_version(rec_kind,pid,external_id,version):
    with connect() as c: row=c.execute('SELECT status,payload FROM ingest_jobs WHERE source=? AND kind IN (?,?) AND external_id=? ORDER BY created DESC LIMIT 1',
                                       (pid,rec_kind,'whatsapp' if rec_kind=='chat' else rec_kind,external_id)).fetchone()
    if not row or row['status'] in ('erro','aguardando_ia','aguardando_transcricao'): return False
    try: return bool(version) and json.loads(row['payload']).get('version')==version
    except ValueError: return False
def connector_run(iid,import_all):
    """Conector nativo: consulta a API oficial do fornecedor e envia cada registro novo ao motor de auditoria."""
    with connect() as c: row=c.execute('SELECT * FROM integrations WHERE id=?',(iid,)).fetchone()
    if not row: raise NotFound('Integração não encontrada.')
    pid=row['provider']
    if pid=='custom-rest': return custom_run(iid,import_all)
    cfg=json.loads(row['config'] or '{}'); sec=integrations.decrypt(row['secret']) if row['secret'] else {}
    try: items,state=connectors.run(pid,cfg,sec,test=not import_all)
    except Exception as e:
        with connect() as c: c.execute("UPDATE integrations SET status='erro',last_error=? WHERE id=?",(str(e)[:300],iid))
        raise ValueError(str(e))
    result={'found':len(items),'valid':0,'errors':[],'sample':[]}
    if not import_all:
        for it in items[:5]:
            preview=' · '.join(f"{m.get('sender_type')}: {m.get('text','')[:80]}" for m in (it.get('messages') or [])[:4]) or ('Arquivo: '+it.get('title','') if it.get('_load') else '')
            result['sample'].append({'external_id':it['external_id'],'employee':it.get('employee_name') or it.get('employee_external_id') or 'Sem responsável identificado','preview':preview[:400]})
        result['valid']=len(items)
        with connect() as c: c.execute("UPDATE integrations SET status='conectado',last_error=NULL WHERE id=?",(iid,))
        return result
    new=0
    for it in items:
        try:
            if known_version(it.get('type','chat'),pid,str(it['external_id']),str(it.get('version') or '')): continue
            rec,pending=connector_record(pid,cfg,it)
            if pending:
                jid='j-'+uuid.uuid4().hex[:12]; stamp=integrations.now()
                with connect() as c:
                    old=c.execute('SELECT id FROM ingest_jobs WHERE source=? AND kind=? AND external_id=?',(rec['source'],rec['kind'],rec['external_id'])).fetchone()
                    c.execute('INSERT OR REPLACE INTO ingest_jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',(old['id'] if old else jid,rec['source'],rec['kind'],rec['external_id'],rec['content_hash'],
                              'aguardando_transcricao',None,pending,stamp,stamp,None,json.dumps(rec,ensure_ascii=False)))
                continue
            result['valid']+=1
            if ingest(rec)[1]: new+=1
        except Exception as e: result['errors'].append(f"{it.get('external_id')}: {str(e)[:200]}")
    cfg['state']=state; result['queued']=new
    with connect() as c: c.execute("UPDATE integrations SET status='conectado',last_error=?,last_sync=?,imported=imported+?,config=? WHERE id=?",
                                   ('; '.join(result['errors'][:3])[:300] or None,integrations.now(),new,json.dumps(cfg,ensure_ascii=False),iid))
    return result
def connector_save(body):
    pid=str(body.get('provider',''))
    if pid not in connectors.CONNECTORS: raise ValueError('Conector desconhecido.')
    iid=str(body.get('id') or '') or 'i-'+uuid.uuid4().hex[:10]
    with connect() as c: old=c.execute('SELECT * FROM integrations WHERE id=?',(iid,)).fetchone()
    if old and old['provider']!=pid: raise ValueError('Conexão de outro tipo.')
    cfg,sec=connectors.validate(pid,body,json.loads(old['config']) if old else {},integrations.decrypt(old['secret']) if old and old['secret'] else {})
    t=str(body.get('template_id') or '')
    if t and not get_template(t): raise ValueError('Modelo de auditoria não encontrado.')
    cfg['template_id']=t; cfg['auto_audit']=True
    name=str(body.get('name','')).strip()[:60] or next(p['name'] for p in integrations.PROVIDERS if p['id']==pid)
    with connect() as c:
        c.execute('INSERT OR REPLACE INTO integrations (id,provider,name,status,config,secret,created,last_sync,imported,audited,last_error) VALUES (?,?,?,?,?,?,COALESCE((SELECT created FROM integrations WHERE id=?),?),(SELECT last_sync FROM integrations WHERE id=?),COALESCE((SELECT imported FROM integrations WHERE id=?),0),0,NULL)',
                  (iid,pid,name,'aguardando_teste',json.dumps(cfg,ensure_ascii=False),integrations.encrypt(sec),iid,integrations.now(),iid,iid))
    return {'id':iid}
def integrations_overview():
    with connect() as c:
        conns=[dict(r) for r in c.execute('SELECT id,provider,name,status,config,created,last_sync,imported,last_error FROM integrations ORDER BY created DESC')]
        jobs=[dict(r) for r in c.execute('SELECT id,source,kind,external_id,status,meeting_id,error,created,updated FROM ingest_jobs ORDER BY updated DESC LIMIT 100')]
        counts={r[0]:r[1] for r in c.execute('SELECT status,COUNT(*) FROM ingest_jobs GROUP BY status')}
    for x in conns:
        x['config']=json.loads(x['config'] or '{}'); x['config'].pop('state',None); x['config'].pop('people_map',None)
    return {'catalog':integrations.PROVIDERS,'categories':integrations.CATEGORIES,'connections':conns,'keys':integrations.list_keys(connect),'jobs':jobs,'jobCounts':counts,
            'usage':integrations.usage_summary(connect),'scopes':integrations.SCOPES,'connectors':{k:connectors.public_fields(k) for k in connectors.CONNECTORS},'aiReady':bool(ai.api_key()),'drive':drive_ready(),'transcriber':transcriber_available(),'tenant':tenancy.current().id}

# ---------------------------------------------------------------- HTTP
ADMIN_ONLY=('/api/integrations','/api/meetings/assign','/api/sync','/api/drive/','/api/users','/api/templates','/api/settings/','/api/ai/')
class Handler(BaseHTTPRequestHandler):
    def end_headers(self):
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Frame-Options','DENY')
        super().end_headers()
    def session(self):
        raw=auth.token_from_cookie(self.headers.get('Cookie'))
        if '.' not in raw: return tenancy.PRINCIPAL,raw
        tid,_,token=raw.partition('.')
        return tid,token
    def user(self):
        tid,token=self.session()
        if not token or tid=='owner' or not tenancy.is_active(tid): return None
        tenancy.activate(tid)
        email=auth.current_user(DB,'auditoria_session='+token)
        return auth.get_user(DB,email) if email else None
    def cookie(self,name):
        try:
            c=SimpleCookie(); c.load(self.headers.get('Cookie') or '')
            return c[name].value if name in c else ''
        except Exception: return ''
    def support(self):
        """Modo suporte: o dono abriu o ambiente de um cliente pelo CRM (o cookie do dono fica guardado à parte)."""
        tid,_,token=self.cookie('auditoria_owner').partition('.')
        if tid!='owner' or not token: return None
        return auth.current_user(tenancy.MASTER,'auditoria_session='+token)
    def owner(self):
        tid,token=self.session()
        if tid!='owner' or not token: return None
        email=auth.current_user(tenancy.MASTER,'auditoria_session='+token)
        return auth.get_user(tenancy.MASTER,email) if email else None
    def set_session(self,value):
        self.send_header('Set-Cookie',f'auditoria_session={value}; HttpOnly; SameSite=Strict; Path=/; Max-Age={auth.SESSION_SECONDS}'+COOKIE_FLAGS)
    def client_ip(self):
        forwarded=self.headers.get('X-Forwarded-For','').split(',')[0].strip()
        return forwarded if TRUST_PROXY and forwarded else self.client_address[0]
    def redirect(self,path):
        self.send_response(303); self.send_header('Location',path); self.end_headers()
    def send(self,status,obj):
        raw=json.dumps(obj,ensure_ascii=False).encode(); self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8'); self.end_headers(); self.wfile.write(raw)
    def page(self,title,message,ok):
        # O retorno do Google é navegação externa (cookie SameSite=Strict não vai); o JS volta ao painel já como mesmo site.
        body=f'<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><title>{html_escape(title)}</title><link rel="stylesheet" href="/style.css"></head><body class="login-page"><div class="login-layout single"><div class="login-card"><div class="icon">{"✓" if ok else "!"}</div><h2>{html_escape(title)}</h2><p>{html_escape(message)}</p><a class="link" id="back" href="/#drive">Voltar para Configurações › Google Drive</a></div></div>{"<script>setTimeout(()=>location.replace(`/#drive`),2500)</script>" if ok else ""}</body></html>'
        raw=body.encode(); self.send_response(200); self.send_header('Content-Type','text/html; charset=utf-8'); self.end_headers(); self.wfile.write(raw)
    def send_file(self,path,mime,name,attachment):
        """Entrega com suporte a Range, para o player pular direto para o minuto da evidência."""
        size=path.stat().st_size; start,end=0,size-1
        m=re.fullmatch(r'bytes=(\d*)-(\d*)',self.headers.get('Range',''))
        if m and (m.group(1) or m.group(2)):
            if m.group(1): start=int(m.group(1)); end=min(int(m.group(2)) if m.group(2) else size-1,size-1)
            else: start=max(0,size-int(m.group(2)))
            if start>end or start>=size:
                self.send_response(416); self.send_header('Content-Range',f'bytes */{size}'); self.end_headers(); return
            self.send_response(206); self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
        else: self.send_response(200)
        self.send_header('Content-Type',mime); self.send_header('Accept-Ranges','bytes'); self.send_header('Content-Length',str(end-start+1))
        self.send_header('Content-Disposition',('attachment' if attachment else 'inline')+"; filename*=UTF-8''"+quote(name))
        self.end_headers()
        try:
            with path.open('rb') as f:
                f.seek(start); left=end-start+1
                while left>0:
                    chunk=f.read(min(1024*1024,left))
                    if not chunk: break
                    self.wfile.write(chunk); left-=len(chunk)
        except (ConnectionResetError,BrokenPipeError,ConnectionAbortedError): pass
    def data(self,u):
        admin=u['role']=='admin'; sc=scope(u); root=setting('DRIVE_ROOT_FOLDER_ID') or DRIVE_PARENT
        secs=[s for s in sectors() if sc is None or s['id'] in sc]
        visible={s['id'] for s in secs}
        team=[m for m in members() if m['sector_id'] in visible or m['sector_id'] is None]
        linked={e for s in secs for e in s['supervisors']}|{u['email']}
        users=[{'email':x['email'],'name':x['name'],'role':x['role'],'photo':x.get('photo')} for x in auth.list_users(DB) if x['active'] and (x['role']=='supervisor' if admin else x['email'] in linked)]
        return {'meetings':records(u),'reports':reports(u),'teamReports':team_reports(u),'state':dict(STATE),'templates':list_templates(),'sectors':secs,'members':team,'users':users,
                'support':bool(self.support()),'tenantName':(tenancy.tenant_info(tenancy.current().id) or {}).get('name',''),
                'stages':STAGES,'attention':attention_score(),'plan':tenancy.plan_summary(tenancy.current().id) if admin else None,'colors':COLORS,'brand':brand(),'me':u,
                'configured':configured() if admin else {'ai':bool(ai.api_key()),'google':drive_ready(),'defaultTemplate':default_template()['id'],'defaultSector':setting('DEFAULT_SECTOR')},
                'driveUrl':'https://drive.google.com/drive/folders/'+root if admin and root else ''}
    # ---------------------------------------------------------------- QualivIA Integration API (v1)
    def api_error(self,status,code,message,extra=None):
        return self.send(status,dict({'error':{'code':code,'message':message}},**(extra or {})))
    def api_v1(self,method,path,q):
        """Autenticação por chave (Authorization: Bearer qvk_…). A empresa vem da chave, nunca do corpo."""
        if method=='PUT' and path.startswith('/api/v1/uploads/'):
            tid,_,token=path[len('/api/v1/uploads/'):].partition('.')
            if not tenancy.tenant_info(tid) or not tenancy.is_active(tid): return self.api_error(404,'not_found','Link de envio inválido.')
            tenancy.activate(tid)
            try: return self.send(202,{'job':receive_upload(token,self.rfile,int(self.headers.get('Content-Length','0')))})
            except PermissionError as e: return self.api_error(403,'upload_forbidden',str(e))
            except ValueError as e: return self.api_error(400,'invalid_file',str(e))
        auth_header=self.headers.get('Authorization','')
        secret=auth_header[7:].strip() if auth_header.lower().startswith('bearer ') else ''
        tid=integrations.tenant_from_key(secret)
        if not tid or not tenancy.tenant_info(tid): return self.api_error(401,'unauthorized','Envie a chave no cabeçalho Authorization: Bearer qvk_…')
        if not tenancy.is_active(tid): return self.api_error(403,'tenant_suspended','O acesso desta empresa está suspenso.')
        tenancy.activate(tid)
        need='records:delete' if method=='DELETE' else 'ingest:read' if method=='GET' else 'ingest:write'
        try: key=integrations.verify_key(connect,secret,need)
        except PermissionError as e: return self.api_error(401 if 'inválida' in str(e) or 'vencida' in str(e) or 'revogada' in str(e) else 403,'forbidden',str(e))
        if not integrations.rate_limit(key['id']): return self.api_error(429,'rate_limited','Limite de 120 requisições por minuto por chave. Aguarde e tente de novo.')
        try:
            if method=='POST':
                n=int(self.headers.get('Content-Length','0'))
                if n>10*1024*1024: return self.api_error(413,'payload_too_large','Corpo acima de 10 MB. Para áudio/vídeo use /api/v1/ingestion/files.')
                try: body=json.loads(self.rfile.read(n) or b'{}')
                except ValueError: return self.api_error(400,'invalid_json','O corpo não é um JSON válido.')
                kinds={'/api/v1/ingestion/conversations':'chat','/api/v1/ingestion/meetings':'meeting','/api/v1/ingestion/calls':'call'}
                if path in kinds:
                    try: rec=integrations.normalize(kinds[path],body,'api')
                    except ValueError as e: return self.api_error(400,'invalid_payload',str(e))
                    job,created=ingest(rec,key['id'])
                    return self.send(202 if created else 200,{'job':job,'duplicate':not created})
                if path=='/api/v1/ingestion/files':
                    try: return self.send(201,create_upload(body,key['id']))
                    except ValueError as e: return self.api_error(400,'invalid_payload',str(e))
            if method=='GET':
                if path=='/api/v1/integrations/status':
                    with connect() as c: counts={r[0]:r[1] for r in c.execute('SELECT status,COUNT(*) FROM ingest_jobs GROUP BY status')}
                    return self.send(200,{'company':(tenancy.tenant_info(tid) or {}).get('name'),'key':{'name':key['name'],'scopes':json.loads(key['scopes'])},'jobs':counts,'ai':bool(ai.api_key()),'transcriber':transcriber_available()})
                if path=='/api/v1/ingestion/jobs':
                    limit=max(1,min(100,int((q.get('limit') or ['50'])[0]))); offset=max(0,int((q.get('cursor') or ['0'])[0] or 0))
                    with connect() as c: rows=[dict(r) for r in c.execute('SELECT id,source,kind,external_id,status,meeting_id,error,created,updated FROM ingest_jobs ORDER BY created DESC LIMIT ? OFFSET ?',(limit+1,offset))]
                    return self.send(200,{'data':rows[:limit],'next_cursor':str(offset+limit) if len(rows)>limit else None})
                if path.startswith('/api/v1/ingestion/jobs/'):
                    job=job_row(path.rsplit('/',1)[1])
                    return self.send(200,{'job':job}) if job else self.api_error(404,'not_found','Job não encontrado.')
                if path.startswith('/api/v1/audits/'):
                    m=meeting(path.rsplit('/',1)[1])
                    if not m or not m['id'].startswith('in-'): return self.api_error(404,'not_found','Auditoria não encontrada.')
                    return self.send(200,{'audit':{k:m.get(k) for k in ('id','analyst','title','date','channel','origin','externalId','status','score','coverage','templateName','type','summary','strengths','risks','plan','stage','review','error','version')}
                                          |{'criteria':[{k:c.get(k) for k in ('id','name','group','weight','score','evidence','timestamp','reason','suggestion')} for c in m.get('criteria') or []]}})
            if method=='DELETE' and path.startswith('/api/v1/records/'):
                parts=path.split('/')
                if len(parts)!=6 or parts[4] not in integrations.KINDS: return self.api_error(400,'invalid_path','Use /api/v1/records/{chat|whatsapp|meeting|call}/{external_id}.')
                kind,ext=parts[4],unquote(parts[5])
                with connect() as c:
                    jobs=c.execute('SELECT id,meeting_id FROM ingest_jobs WHERE kind=? AND external_id=?',(kind,ext)).fetchall()
                    for j in jobs:
                        if j['meeting_id']: c.execute('DELETE FROM meetings WHERE id=?',(j['meeting_id'],))
                    c.execute('DELETE FROM ingest_jobs WHERE kind=? AND external_id=?',(kind,ext))
                return self.send(200,{'deleted':len(jobs)})
            return self.api_error(404,'not_found','Rota não encontrada na API v1.')
        except Exception as e:
            return self.api_error(500,'internal_error','Erro ao processar a requisição: '+str(e)[:200])
    def do_PUT(self):
        p=urlparse(self.path).path
        if p.startswith('/api/v1/'): return self.api_v1('PUT',p,{})
        return self.send(405,{'error':'Método não permitido'})
    def do_DELETE(self):
        url=urlparse(self.path)
        if url.path.startswith('/api/v1/'): return self.api_v1('DELETE',url.path,parse_qs(url.query))
        return self.send(405,{'error':'Método não permitido'})
    def do_GET(self):
        url=urlparse(self.path); path=url.path; q=parse_qs(url.query)
        if path.startswith('/api/v1/'): return self.api_v1('GET',path,q)
        if path=='/health': return self.send(200,{'ok':True})
        if path=='/api/brand': return self.send(200,brand())
        if path in ('/owner','/owner.js','/api/owner/data') or (path in ('/','/login') and self.owner()):
            return self.owner_get(path)
        u=self.user()
        if path=='/api/me':
            sup=bool(u and self.support())
            return self.send(200,{'email':u and u['email'],'name':u and u['name'],'role':u and u['role'],'photo':u and u.get('photo'),'support':sup,
                                  'mustChange':bool(u and not sup and auth.must_change(DB,u['email']))})
        if path.startswith(('/api/','/media/','/oauth/start')) and u and auth.must_change(DB,u['email']) and not self.support():
            return self.send(403,{'error':'Troque a senha temporária para continuar.','mustChange':True})
        if path=='/oauth/callback':
            try:
                if q.get('error'): raise ValueError('A autorização foi cancelada no Google.' if q['error'][0]=='access_denied' else 'O Google retornou: '+q['error'][0])
                pending=OAUTH_PENDING.get(q.get('state',[''])[0])
                if pending: tenancy.activate(pending.get('tenant',tenancy.PRINCIPAL))
                email=oauth_finish(q.get('state',[''])[0],q.get('code',[''])[0])
                tenancy.spawn(sync)
                return self.page('Google Drive conectado',f'Conectado como {email or "conta Google"}. A primeira sincronização já começou.',True)
            except Exception as e: return self.page('Não foi possível conectar',str(e)[:400],False)
        if path not in ('/login','/login.js','/style.css','/theme.js','/logo.png','/logo-light.png','/icon.png','/favicon.ico','/docs','/brand-icons.js') and not path.startswith('/docs/integrations/') and not u:
            if path.startswith(('/api/','/media/')): return self.send(401,{'error':'Entre com seu e-mail e senha para continuar.'})
            return self.redirect('/login')
        if path=='/login' and u: return self.redirect('/')
        if (path=='/oauth/start' or path=='/api/users') and u['role']!='admin': return self.send(403,{'error':'Acesso restrito ao administrador.'})
        if path=='/api/users':
            links={}
            with connect() as c:
                for r in c.execute('SELECT email,sector_id FROM sector_users'): links.setdefault(r[0],[]).append(r[1])
            return self.send(200,{'users':[dict(x,sectors=links.get(x['email'],[])) for x in auth.list_users(DB)],'me':u['email']})
        if path=='/oauth/start':
            try: target=oauth_start(self.headers.get('Host',''),u['email'])
            except ValueError as e: return self.page('Não foi possível conectar',str(e),False)
            return self.redirect(target)
        if path=='/api/data': return self.send(200,self.data(u))
        if path=='/api/integrations':
            if u['role']!='admin': return self.send(403,{'error':'Acesso restrito ao administrador.'})
            return self.send(200,integrations_overview())
        if path=='/docs': return self.static('docs.html')
        if path.startswith('/docs/integrations/') and path.endswith('.md'):
            # Documentação antiga em .md: leva ao tópico certo da página de documentação.
            anchors={'04':'google-meet','05':'google-drive','06':'digisac','08':'zoom','09':'microsoft-teams','10':'zendesk','11':'twilio','12':'custom-rest','13':'qualivia-api',
                     '14':'seguranca','17':'api-erros','19':'problemas','20':'custos','21':'onedrive','02':'como-funciona','03':'passo-a-passo'}
            return self.redirect('/docs#'+anchors.get(path.rsplit('/',1)[1][:2],'inicio'))
        if path.startswith('/docs/integrations/'):
            name=path.rsplit('/',1)[1]
            doc=BASE/'docs'/'integrations'/name
            if not re.fullmatch(r'[a-z0-9\-]+\.yaml',name) or not doc.exists(): return self.send(404,{'error':'Documento não encontrado'})
            raw=doc.read_bytes(); self.send_response(200); self.send_header('Content-Type','application/yaml; charset=utf-8'); self.send_header('Content-Disposition','attachment; filename="qualivia-openapi.yaml"'); self.end_headers(); self.wfile.write(raw); return
        if path=='/api/meeting':
            m=meeting(q.get('id',[''])[0])
            if not m or not can_see(u,m.get('analyst')): return self.send(404,{'error':'Reunião inexistente'})
            return self.send(200,m)
        if path=='/api/files':
            people=visible_people(u)
            with connect() as c: rows=[dict(r) for r in c.execute('SELECT id,meeting_id,analyst,name,mime,kind,path,modified,size,url,local IS NOT NULL AS stored,error FROM files ORDER BY analyst,modified DESC')]
            return self.send(200,{'files':[r for r in rows if people is None or r['analyst'] in people]})
        if path.startswith('/photos/'):
            file=unquote(path[8:])
            owner=next((m['name'] for m in members() if m.get('photo')==file),None)
            pool={m['name'] for m in members() if m['sector_id'] is None}
            staff=any(x.get('photo')==file for x in auth.list_users(DB))
            if not re.fullmatch(r'[a-z0-9\-]+\.png',file) or not (staff or (owner and (can_see(u,owner) or owner in pool))):
                return self.send(404,{'error':'Foto não encontrada'})
            return self.send_file(PHOTOS/file,'image/png',file,False)
        if path.startswith('/media/'):
            row=file_row(path[7:])
            local=Path(row['local']).resolve() if row and row['local'] else None
            if not local or not local.exists() or MEDIA.resolve() not in local.parents or not can_see(u,row['analyst']): return self.send(404,{'error':'Arquivo não disponível no servidor'})
            mime=row['mime'] if row['kind']=='video' else 'text/plain; charset=utf-8'
            return self.send_file(local,mime,row['name']+('.txt' if row['mime']==GDOC else ''),'download' in q)
        # Logo e ícones são públicos (a tela de login também usa).
        if path in ('/logo.png','/logo-light.png','/icon.png','/favicon.ico'):
            raw=(BASE/'public'/path[1:]).read_bytes(); self.send_response(200)
            self.send_header('Content-Type','image/x-icon' if path.endswith('.ico') else 'image/png'); self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw); return
        target={'/':'index.html','/app.js':'app.js','/style.css':'style.css','/login':'login.html','/login.js':'login.js','/theme.js':'theme.js','/reports.js':'reports.js','/integrations.js':'integrations.js','/brand-icons.js':'brand-icons.js'}.get(path)
        if not target: return self.send(404,{'error':'Não encontrado'})
        raw=(BASE/'public'/target).read_bytes(); self.send_response(200); self.send_header('Content-Type',{'html':'text/html; charset=utf-8','js':'application/javascript; charset=utf-8','css':'text/css; charset=utf-8'}[target.split('.')[-1]]); self.end_headers(); self.wfile.write(raw)
    def owner_get(self,path):
        o=self.owner()
        if path=='/owner.js': return self.static('owner.js')
        if not o: return self.send(401,{'error':'Entre com a conta do dono.'}) if path.startswith('/api/') else self.redirect('/login')
        if path in ('/','/login'): return self.redirect('/owner')
        if path=='/owner': return self.static('owner.html')
        rows=[]
        for t in tenancy.tenants():
            u=tenancy.usage(t['id']); last=tenancy.last_logins(t['id'])
            for x in u['users']: x['lastLogin']=last.get(x['email'])
            rows.append(dict(t,usage=u))
        return self.send(200,{'owner':o,'mustChange':auth.must_change(tenancy.MASTER,o['email']),'tenants':rows,'access':tenancy.recent_access(400)})
    def static(self,name):
        raw=(BASE/'public'/name).read_bytes(); self.send_response(200)
        self.send_header('Content-Type',{'html':'text/html; charset=utf-8','js':'application/javascript; charset=utf-8'}[name.split('.')[-1]]); self.end_headers(); self.wfile.write(raw)
    def owner_post(self):
        """Painel do dono: clientes, planos e acessos."""
        o=self.owner()
        if not o: return self.send(401,{'error':'Entre com a conta do dono.'})
        n=int(self.headers.get('Content-Length','0'))
        if n>100000: return self.send(413,{'error':'Conteúdo muito grande'})
        body=json.loads(self.rfile.read(n) or b'{}'); p=self.path
        if p=='/api/logout':
            auth.logout(tenancy.MASTER,'auditoria_session='+self.session()[1])
            self.send_response(200); self.send_header('Set-Cookie','auditoria_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0'+COOKIE_FLAGS)
            self.send_header('Set-Cookie','auditoria_owner=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0'+COOKIE_FLAGS)
            self.send_header('Content-Type','application/json'); self.end_headers(); self.wfile.write(b'{}'); return
        if p=='/api/password':
            if body.get('new')!=body.get('confirm'): raise ValueError('As senhas não coincidem.')
            auth.change_password(tenancy.MASTER,o['email'],body.get('current',''),str(body.get('new','')))
            return self.send(200,{'message':'Senha alterada. Entre novamente.'})
        if auth.must_change(tenancy.MASTER,o['email']): return self.send(403,{'error':'Troque a senha temporária para continuar.','mustChange':True})
        if p=='/api/owner/tenants':
            def init_tenant():
                init_db()
            id=tenancy.create_tenant(body,init_tenant); return self.send(200,{'id':id})
        if p=='/api/owner/tenants/update': tenancy.update_tenant(body); return self.send(200,{'ok':True})
        if p in ('/api/owner/users/password','/api/owner/users/active','/api/owner/impersonate'):
            tid=str(body.get('id','')); info=tenancy.tenant_info(tid)
            if not info: raise ValueError('Cliente não encontrado.')
            with tenancy.use(tid):
                users={x['email']:x for x in auth.list_users(DB)}
                if p=='/api/owner/impersonate':
                    # Acesso de suporte: abre o ambiente do cliente com o usuário escolhido (ou o 1º administrador ativo), sem senha.
                    if info['status']!='ativo': raise ValueError('Cliente suspenso: reative para acessar o ambiente.')
                    email=str(body.get('email') or '')
                    if email not in users or not users[email]['active']:
                        email=next((e for e,x in users.items() if x['role']=='admin' and x['active']),None)
                    if not email: raise ValueError('Este cliente não tem usuário ativo para acessar.')
                    token=auth.create_session(DB,email)
                    tenancy.log_access(tid,email,self.client_ip(),'suporte','acesso de suporte por '+o['email'])
                    owner_cookie=self.cookie('auditoria_session')
                    self.send_response(200)
                    self.send_header('Set-Cookie',f'auditoria_owner={owner_cookie}; HttpOnly; SameSite=Strict; Path=/; Max-Age={auth.SESSION_SECONDS}'+COOKIE_FLAGS)
                    self.send_header('Set-Cookie',f'auditoria_session={tid}.{token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=7200'+COOKIE_FLAGS)
                    self.send_header('Content-Type','application/json'); self.end_headers(); self.wfile.write(json.dumps({'ok':True,'as':email}).encode()); return
                email=auth.normalize(body.get('email',''))
                if email not in users: raise ValueError('Usuário não encontrado neste cliente.')
                if p=='/api/owner/users/password':
                    # Senhas não são guardadas nem exibidas: o dono gera uma senha temporária, mostrada uma única vez.
                    alphabet='ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789'
                    pwd=''.join(secrets.choice(alphabet) for _ in range(14))
                    auth.reset_password(DB,email,pwd,must_change=True)
                    tenancy.log_access(tid,email,self.client_ip(),'senha','senha temporária gerada por '+o['email'])
                    return self.send(200,{'password':pwd})
                active=bool(body.get('active'))
                if active: tenancy.check_plan(users[email]['role'],DB,exclude_email=email)
                auth.update_user(DB,email,'dono@sistema',active=active)
                tenancy.log_access(tid,email,self.client_ip(),'acesso',('ativado' if active else 'desativado')+' por '+o['email'])
                return self.send(200,{'ok':True})
        if p=='/api/owner/tenants/reset':
            tid=str(body.get('id',''))
            if not tenancy.tenant_info(tid): raise ValueError('Cliente não encontrado.')
            if body.get('password')!=body.get('confirm'): raise ValueError('As senhas não coincidem.')
            with tenancy.use(tid):
                auth.reset_password(DB,body.get('email',''),str(body.get('password','')),must_change=True)
                auth.update_user(DB,auth.normalize(body.get('email','')),'dono@sistema',active=True)
            return self.send(200,{'ok':True})
        return self.send(404,{'error':'Não encontrado'})
    def do_POST(self):
        if urlparse(self.path).path.startswith('/api/v1/'): return self.api_v1('POST',urlparse(self.path).path,{})
        host=self.headers.get('X-Forwarded-Host') if TRUST_PROXY and self.headers.get('X-Forwarded-Host') else self.headers.get('Host','')
        if self.headers.get('Origin') and self.headers['Origin'] not in ('http://'+host,'https://'+host): return self.send(403,{'error':'Origem inválida'})
        try:
            if self.path=='/api/login':
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=4096: return self.send(400,{'error':'Solicitação inválida.'})
                body=json.loads(self.rfile.read(n))
                try: wanted=auth.normalize(body.get('email',''))
                except ValueError: wanted=''
                if wanted and auth.get_user(tenancy.MASTER,wanted):
                    # Conta do dono do software: vai para o painel do dono.
                    try: token,email=auth.login(tenancy.MASTER,wanted,body.get('password',''),self.client_ip())
                    except ValueError as e: tenancy.log_access('owner',wanted,self.client_ip(),'falha',str(e)); return self.send(401,{'error':str(e)})
                    tenancy.log_access('owner',email,self.client_ip(),'login','painel do dono')
                    self.send_response(200); self.set_session('owner.'+token)
                    self.send_header('Content-Type','application/json; charset=utf-8'); self.end_headers()
                    self.wfile.write(json.dumps({'email':email,'owner':True,'mustChange':auth.must_change(tenancy.MASTER,email)}).encode()); return
                tid=(tenancy.find_user(wanted) if wanted else None) or tenancy.PRINCIPAL
                if not tenancy.is_active(tid):
                    tenancy.log_access(tid,wanted,self.client_ip(),'falha','empresa suspensa')
                    return self.send(401,{'error':'O acesso desta empresa está suspenso. Fale com o fornecedor do sistema.'})
                tenancy.activate(tid)
                try: token,email=auth.login(DB,body.get('email',''),body.get('password',''),self.client_ip())
                except ValueError as e: tenancy.log_access(tid,wanted,self.client_ip(),'falha',str(e)); return self.send(401,{'error':str(e)})
                tenancy.log_access(tid,email,self.client_ip(),'login')
                self.send_response(200); self.set_session(f'{tid}.{token}')
                self.send_header('Content-Type','application/json; charset=utf-8'); self.end_headers()
                self.wfile.write(json.dumps({'email':email,'mustChange':auth.must_change(DB,email)}).encode()); return
            if self.path=='/api/support/exit':
                saved=self.cookie('auditoria_owner'); tid,token=self.session()
                if tid!='owner' and token and tenancy.tenant_info(tid):
                    with tenancy.use(tid): auth.end_session(DB,token)
                self.send_response(200)
                self.send_header('Set-Cookie',f'auditoria_session={saved}; HttpOnly; SameSite=Strict; Path=/; Max-Age={auth.SESSION_SECONDS}'+COOKIE_FLAGS if saved.startswith('owner.') else 'auditoria_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0'+COOKIE_FLAGS)
                self.send_header('Set-Cookie','auditoria_owner=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0'+COOKIE_FLAGS)
                self.send_header('Content-Type','application/json'); self.end_headers(); self.wfile.write(json.dumps({'owner':saved.startswith('owner.')}).encode()); return
            if self.path.startswith('/api/owner/') or (self.path in ('/api/logout','/api/password') and self.owner()):
                return self.owner_post()
            if self.path in ('/api/password/forgot','/api/password/reset'):
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=4096: return self.send(400,{'error':'Solicitação inválida.'})
                body=json.loads(self.rfile.read(n))
                if self.path=='/api/password/forgot': return self.send(200,forgot_password(str(body.get('email','')),self.client_ip()))
                if body.get('password')!=body.get('confirm'): raise ValueError('As senhas não coincidem.')
                auth.reset_with_code(account_db(str(body.get('email',''))),body.get('email',''),body.get('code',''),str(body.get('password','')))
                return self.send(200,{'message':'Senha alterada. Entre com a nova senha.'})
            u=self.user()
            if not u: return self.send(401,{'error':'Entre com seu e-mail e senha para continuar.'})
            if auth.must_change(DB,u['email']) and self.path not in ('/api/logout','/api/password') and not self.support():
                return self.send(403,{'error':'Troque a senha temporária para continuar.','mustChange':True})
            if self.path.startswith(ADMIN_ONLY) and u['role']!='admin': return self.send(403,{'error':'Acesso restrito ao administrador.'})
            if self.path=='/api/logout':
                auth.logout(DB,'auditoria_session='+self.session()[1])
                self.send_response(200); self.send_header('Set-Cookie','auditoria_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0'+COOKIE_FLAGS)
                self.send_header('Content-Type','application/json'); self.end_headers(); self.wfile.write(b'{}'); return
            if self.path=='/api/sync':
                tenancy.spawn(sync); return self.send(202,{'message':'Sincronização iniciada'})
            n=int(self.headers.get('Content-Length','0'))
            if self.path=='/api/upload':
                analyst=unquote(self.headers.get('X-Analyst',''))
                if analyst.strip() and not can_see(u,analyst.strip()) and analyst.strip() in {m['name'] for m in members()}: raise PermissionError('Você não tem acesso a esta pessoa.')
                return self.send(200,save_upload(self.rfile,n,unquote(self.headers.get('X-File-Name','')),analyst))
            if self.path=='/api/me/photo':
                return self.send(200,{'photo':save_user_photo(u,unquote(self.headers.get('X-User','')),self.rfile,n)})
            if self.path=='/api/members/photo':
                return self.send(200,{'photo':save_photo(u,unquote(self.headers.get('X-Member','')),self.rfile,n)})
            if n>1000000: return self.send(413,{'error':'Conteúdo acima de 1 MB'})
            body=json.loads(self.rfile.read(n) or b'{}')
            if self.path=='/api/export/analyst':
                raw=export_person(u,body)
                name=f'espelho-{slug(body.get("name",""))}-{datetime.now().strftime("%Y-%m-%d")}.xlsx'
                self.send_response(200); self.send_header('Content-Type','application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
                self.send_header('Content-Disposition',f'attachment; filename="{name}"'); self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw); return
            if self.path=='/api/export':
                raw=export_xlsx(u,body.get('ids'))
                name=f'auditoria-{datetime.now().strftime("%Y-%m-%d")}.xlsx'
                self.send_response(200); self.send_header('Content-Type','application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
                self.send_header('Content-Disposition',f'attachment; filename="{name}"'); self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw); return
            return self.send(200,self.action(u,body))
        except PermissionError as e: self.send(403,{'error':str(e) or 'Sem permissão.'})
        except NotFound as e: self.send(404,{'error':str(e)})
        except Exception as e: self.send(400,{'error':str(e)[:400]})
    def action(self,u,body):
        p=self.path; me=u['email']
        if p=='/api/audit':
            analyst=re.sub(r'\s+',' ',str(body.get('analyst',''))).strip()[:120] or 'Não informado'
            known={m['name']:m['sector_id'] for m in members()}
            if analyst in known:
                if not can_see(u,analyst): raise PermissionError('Você não tem acesso a esta pessoa.')
            else:
                sector=check_sector(u,body.get('sectorId'),allow_none=u['role']=='admin')
                with connect() as c: c.execute("INSERT OR IGNORE INTO members (name,sector_id,title) VALUES (?,?,'')",(analyst,sector))
            tf=file_row(body.get('transcriptFile') or ''); vf=file_row(body.get('videoFile') or '')
            text=str(body.get('transcript','')).strip() or (tf['text'] if tf and tf['text'] else '')
            if len(text)<MIN_CHARS: raise ValueError(f'Envie o arquivo da transcrição ou cole o texto (mínimo de {MIN_CHARS} caracteres). '+SHORT_MSG)
            t=get_template(body.get('templateId')) or template_for(analyst)
            result=audit(text,t); id=hashlib.sha256((analyst+text).encode()).hexdigest()
            m=dict(result,id=id,title=str(body.get('title') or 'Reunião importada')[:200],analyst=analyst,date=body.get('date') or datetime.now().date().isoformat(),transcript=text,status=audited_status(result),source='Importação',url='',
                   transcriptFile=tf and {'id':tf['id'],'name':tf['name'],'url':''},video=vf and {'id':vf['id'],'name':vf['name'],'url':'','mime':vf['mime']},media=bool(vf))
            with connect() as c:
                for f in (tf,vf):
                    if f: c.execute('UPDATE files SET meeting_id=?,analyst=? WHERE id=?',(id,analyst,f['id']))
            save(m,id); tenancy.spawn(consolidate,m['analyst'])
            m.pop('transcript',None); m['stage']=stage_of(m); return m
        if p in ('/api/review','/api/meetings/stage','/api/meeting/video','/api/meetings/reaudit','/api/meetings/feedback','/api/meetings/feedback/delete','/api/meetings/disregard'):
            m,fp=stored(body.get('id'))
            if not can_see(u,m.get('analyst')): raise NotFound('Reunião inexistente')
            if p=='/api/review':
                # "Revisado pela supervisão": marca (vai para Analisadas) ou desfaz (volta para a etapa automática).
                if body.get('undo'):
                    for k in ('stage','reviewedBy','reviewedAt'): m.pop(k,None)
                    m['review']='Pendente de revisão humana'
                elif stage_of(m) in ('auditada','risco'): m=set_stage(m,'analisada',me)
                elif m.get('review')!='Revisada': m.update(review='Revisada',reviewedBy=me,reviewedAt=datetime.now(timezone.utc).isoformat())
            if p=='/api/meetings/feedback': m=add_feedback(m,body,me)
            if p=='/api/meetings/feedback/delete':
                fb=next((f for f in m.get('feedbacks') or [] if f['id']==body.get('feedbackId')),None)
                if not fb: raise NotFound('Feedback não encontrado.')
                if fb['by']!=me and u['role']!='admin': raise PermissionError('Só quem registrou o feedback (ou o administrador) pode removê-lo.')
                m['feedbacks'].remove(fb)
                if not m['feedbacks'] and stage_of(m)=='feedback': m['stage']='analisada'
            if p=='/api/meetings/disregard':
                m=disregard(m,body,me); tenancy.spawn(consolidate,m['analyst'],True)
            if p=='/api/meetings/stage': m=set_stage(m,str(body.get('stage','')),me)
            if p=='/api/meeting/video':
                # Anexa um vídeo enviado pelo painel a uma reunião que ainda não tem gravação.
                vf=file_row(str(body.get('videoFile','')))
                if not vf or vf['kind']!='video': raise ValueError('Reunião ou vídeo não encontrado.')
                m.update(video={'id':vf['id'],'name':vf['name'],'url':'','mime':vf['mime']},media=True)
                with connect() as c: c.execute('UPDATE files SET meeting_id=?,analyst=? WHERE id=?',(m['id'],m['analyst'],vf['id']))
            if p=='/api/meetings/reaudit':
                text=m.get('transcript') or ''
                if len(text.strip())<MIN_CHARS: raise ValueError('Esta reunião não tem transcrição suficiente para auditar.')
                t=get_template(body.get('templateId')) or template_for(m['analyst'])
                for k in ('stage','review','reviewedBy','reviewedAt','error','disregarded'): m.pop(k,None)
                m.update(audit(text,t)); m['status']=audited_status(m)
                tenancy.spawn(consolidate,m['analyst'])
            save(m,fp); m.pop('transcript',None); return view(m)
        if p=='/api/members/order': order_members(u,body.get('sectorId') or None,body.get('names')); return {'ok':True}
        if p=='/api/sectors/order': order_sectors(u,body.get('ids')); return {'ok':True}
        if p=='/api/integrations/keys':
            return integrations.create_key(connect,tenancy.current().id,body.get('name'),body.get('scopes'),body.get('days'),me)
        if p=='/api/integrations/keys/revoke': integrations.revoke_key(connect,str(body.get('id',''))); return {'ok':True}
        if p=='/api/integrations/custom/save':
            cfg=integrations.validate_custom(body); iid=str(body.get('id') or '') or 'i-'+uuid.uuid4().hex[:10]
            name=str(body.get('name','')).strip()[:60] or 'API personalizada'
            with connect() as c:
                old=c.execute('SELECT secret FROM integrations WHERE id=?',(iid,)).fetchone()
                token=str(body.get('token') or '').strip()
                secret=integrations.encrypt({'token':token,'user':str(body.get('user') or '')[:120]}) if token else (old['secret'] if old else '')
                if cfg['auth']!='none' and not secret: raise ValueError('Informe a credencial (token, chave ou senha).')
                c.execute('INSERT OR REPLACE INTO integrations (id,provider,name,status,config,secret,created,last_sync,imported,audited,last_error) VALUES (?,?,?,?,?,?,COALESCE((SELECT created FROM integrations WHERE id=?),?),(SELECT last_sync FROM integrations WHERE id=?),COALESCE((SELECT imported FROM integrations WHERE id=?),0),0,NULL)',
                          (iid,'custom-rest',name,'aguardando_teste',json.dumps(cfg,ensure_ascii=False),secret,iid,integrations.now(),iid,iid))
            return {'id':iid}
        if p=='/api/integrations/custom/test': return connector_run(str(body.get('id','')),False)
        if p=='/api/integrations/custom/import': return connector_run(str(body.get('id','')),True)
        if p=='/api/integrations/connector/save': return connector_save(body)
        if p=='/api/integrations/disconnect':
            with connect() as c:
                if not c.execute('DELETE FROM integrations WHERE id=?',(str(body.get('id','')),)).rowcount: raise NotFound('Integração não encontrada.')
            return {'ok':True}
        if p=='/api/meetings/assign':
            # Associação manual do responsável quando a origem não identificou o funcionário.
            m,fp=stored(body.get('id')); name=re.sub(r'\s+',' ',str(body.get('analyst',''))).strip()[:120]
            if not name: raise ValueError('Escolha o analista.')
            ensure_member(name); m['analyst']=name; save(m,fp)
            if m.get('origin') and body.get('remember') is not False:
                with connect() as c:
                    j=c.execute('SELECT payload FROM ingest_jobs WHERE meeting_id=?',(m['id'],)).fetchone()
                    ext=json.loads(j['payload']).get('employee_external_id') if j else ''
                    if ext: c.execute('INSERT OR REPLACE INTO employee_map VALUES (?,?,?)',(m['origin'],ext,name))
            tenancy.spawn(consolidate,name); return view(m)
        if p=='/api/team-report':
            sector=body.get('sectorId') or None
            if sector: check_sector(u,sector)
            people={m['name'] for m in members() if m['sector_id']==sector} if sector else visible_people(u)
            if people is None: people={m['name'] for m in members()}
            label=sectorById_name(sector) if sector else ('Todas as equipes' if u['role']=='admin' else 'Meus setores')
            report=team_consolidate(team_key(u,sector),people,label,force=True)
            if not report: raise ValueError('Ainda não há reuniões auditadas nesta equipe.')
            return report
        if p=='/api/consolidate':
            analyst=str(body.get('analyst',''))
            if not can_see(u,analyst): raise PermissionError('Você não tem acesso a esta pessoa.')
            report=consolidate(analyst,force=True)
            if not report: raise ValueError('Esta pessoa ainda não tem reuniões auditadas.')
            return report
        # Setores e equipe: administrador em tudo; supervisor nos próprios setores.
        if p=='/api/sectors': return {'id':create_sector(u,body)}
        if p=='/api/sectors/update': update_sector(u,body); return {'ok':True}
        if p=='/api/sectors/delete': delete_sector(u,str(body.get('id',''))); return {'ok':True}
        if p=='/api/members': create_member(u,body); return {'ok':True}
        if p=='/api/members/move': move_member(u,str(body.get('name','')),body.get('sectorId') or None); return {'ok':True}
        if p=='/api/members/update': update_member(u,body); return {'ok':True}
        if p=='/api/members/delete': delete_member(u,str(body.get('name',''))); return {'ok':True}
        if p=='/api/me/photo/delete': remove_user_photo(u,body.get('email')); return {'ok':True}
        if p=='/api/members/photo/delete': remove_photo(u,str(body.get('name',''))); return {'ok':True}
        if p=='/api/password':
            if body.get('new')!=body.get('confirm'): raise ValueError('As senhas não coincidem.')
            auth.change_password(DB,me,body.get('current',''),str(body.get('new','')))
            return {'message':'Senha alterada. Entre novamente.'}
        # ---- Somente administrador (conferido em do_POST) ----
        if p=='/api/users':
            if body.get('password')!=body.get('confirm'): raise ValueError('As senhas não coincidem.')
            if tenancy.email_in_use(auth.normalize(body.get('email',''))): raise ValueError('Este e-mail já está cadastrado no sistema.')
            tenancy.check_plan(body.get('role','supervisor'),DB)
            email=auth.create_manager(DB,body.get('email',''),str(body.get('password','')),must_change=True,role=body.get('role','supervisor'),name=body.get('name',''))
            set_user_sectors(email,body.get('sectors')); return {'ok':True}
        if p=='/api/users/update':
            email=auth.normalize(body.get('email',''))
            cur=auth.get_user(DB,email)
            if cur:
                role=body.get('role') or cur['role']; active=cur['active'] if body.get('active') is None else bool(body.get('active'))
                if active and (role!=cur['role'] or not cur['active']): tenancy.check_plan(role,DB,exclude_email=email)
            auth.update_user(DB,email,me,name=body.get('name'),role=body.get('role'),active=body.get('active'))
            if body.get('sectors') is not None: set_user_sectors(email,body['sectors'])
            return {'ok':True}
        if p=='/api/users/reset':
            if body.get('password')!=body.get('confirm'): raise ValueError('As senhas não coincidem.')
            auth.reset_password(DB,body.get('email',''),str(body.get('password','')),must_change=True); return {'ok':True}
        if p=='/api/users/delete':
            email=auth.normalize(body.get('email',''))
            auth.delete_manager(DB,email,me); set_user_sectors(email,[]); return {'ok':True}
        if p=='/api/templates': return save_template(body.get('template') or {})
        if p=='/api/templates/delete': delete_template(str(body.get('id',''))); return {'ok':True}
        if p=='/api/templates/default':
            if not get_template(body.get('id')): raise ValueError('Modelo não encontrado.')
            save_setting('DEFAULT_TEMPLATE',body['id']); return {'ok':True}
        if p=='/api/settings/ai':
            if body.get('model') is not None:
                model=str(body['model']).strip()
                if not ai.is_openai_model(model): raise ValueError('Modelo da OpenAI inválido (ex.: gpt-5-nano).')
                save_setting('AI_MODEL',model)
            if body.get('effort') is not None:
                if body['effort'] not in [e[0] for e in ai.EFFORTS]: raise ValueError('Profundidade de análise inválida.')
                save_setting('AI_EFFORT',body['effort'])
            if body.get('context') is not None: save_setting('AI_CONTEXT',str(body['context'])[:10000])
            return {'ok':True}
        if p=='/api/settings/attention':
            try: value=float(str(body.get('score','')).replace(',','.'))
            except ValueError: raise ValueError('Informe uma nota entre 0 e 10.')
            if not 0<=value<=10: raise ValueError('Informe uma nota entre 0 e 10.')
            save_setting('ATTENTION_SCORE',str(value)); return {'attention':value}
        if p=='/api/settings/brand':
            save_setting('BRAND_NAME',str(body.get('name','')).strip()[:60]); save_setting('BRAND_TAGLINE',str(body.get('tagline','')).strip()[:120]); return brand()
        if p=='/api/ai/test': return ai_test()
        if p=='/api/drive/credentials': return {'serviceAccount':save_credentials(body.get('json',''))}
        if p=='/api/drive/folder':
            id=folder_id(body.get('url','')); save_setting('DRIVE_ROOT_FOLDER_ID',id); return {'folderId':id}
        if p=='/api/drive/mirror':
            value=str(body.get('url','')).strip(); id=folder_id(value) if value else ''
            save_setting('DRIVE_MIRROR_FOLDER_ID',id); return {'folderId':id}
        if p=='/api/drive/disconnect': oauth_disconnect(); return {'message':'Google Drive desconectado.'}
        if p=='/api/drive/test': return drive_test()
        raise NotFound('Não encontrado')

def sync_minutes():
    return max(1,int(os.getenv('SYNC_INTERVAL_MINUTES','5')))
def schedule():
    """Varredura completa periódica (padrão: 5 min). Garante a coleta mesmo quando o aviso de alterações do Drive falha,
    o que acontece com arquivos em pastas de outros donos. Só baixa e audita o que for novo ou alterado."""
    while True:
        for t in tenancy.tenants():
            if t['status']!='ativo': continue
            with tenancy.use(t['id']):
                try:
                    if drive_configured(): sync()
                    STATE['nextCheck']=datetime.fromtimestamp(time.time()+sync_minutes()*60,timezone.utc).isoformat()
                    with connect() as c: due=[r['id'] for r in c.execute("SELECT id,config,last_sync FROM integrations")
                                              if json.loads(r['config']).get('frequency') and json.loads(r['config']).get('auto_audit') and
                                              (not r['last_sync'] or datetime.fromisoformat(r['last_sync']).timestamp()<time.time()-json.loads(r['config'])['frequency']*60)]
                    for iid in due:
                        try: connector_run(iid,True)
                        except Exception: pass
                except Exception as e: STATE['error']=str(e)[:400]
        time.sleep(sync_minutes()*60)
def watch_changes():
    """Consulta a lista de alterações do Drive; havendo novidade, sincroniza na hora."""
    while True:
        for t in tenancy.tenants():
            if t['status']!='ativo': continue
            with tenancy.use(t['id']):
                w=tenancy.current().changes   # token e conta do Drive deste cliente
                try:
                    if drive_configured():
                        s=google_session(); api='https://www.googleapis.com/drive/v3/changes'
                        if w.get('account')!=access_hint(): w['token']=None; w['account']=access_hint()
                        if w.get('token') is None: w['token']=get_json(s,api+'/startPageToken',{'supportsAllDrives':'true'})['startPageToken']
                        else:
                            changed=False; page=w['token']
                            while page:
                                d=get_json(s,api,{'pageToken':page,'pageSize':1000,'supportsAllDrives':'true','includeItemsFromAllDrives':'true','fields':'nextPageToken,newStartPageToken,changes(fileId)'})
                                changed=changed or bool(d.get('changes')); page=d.get('nextPageToken')
                                if d.get('newStartPageToken'): w['token']=d['newStartPageToken']
                            if changed: STATE['lastChange']=datetime.now(timezone.utc).isoformat(); sync()
                except Exception: w['token']=None
        time.sleep(max(15,int(os.getenv('CHANGES_POLL_SECONDS','60'))))
init_db()
PORT=int(os.getenv('PORT','3000'))
HOST=os.getenv('HOST','127.0.0.1')
# Use TRUST_PROXY=true só se houver um proxy (ex.: Nginx/IIS) na frente; COOKIE_SECURE=true quando o acesso for HTTPS.
TRUST_PROXY=os.getenv('TRUST_PROXY','').lower() in ('1','true','sim')
COOKIE_FLAGS='; Secure' if os.getenv('COOKIE_SECURE','').lower() in ('1','true','sim') else ''
if __name__=='__main__':
    # Cada cliente: tabelas criadas/atualizadas ao iniciar.
    for t in tenancy.tenants():
        with tenancy.use(t['id']): auth.initialize(DB); init_db()
    try:
        if tenancy.owner_bootstrap(os.getenv('OWNER_EMAIL','').strip(),os.getenv('OWNER_PASSWORD','')):
            print('Conta do dono criada: '+os.getenv('OWNER_EMAIL','').strip()+' (troca de senha obrigatória no primeiro acesso)',flush=True)
    except ValueError as e: print('Conta do dono não criada: '+str(e),flush=True)
    if auth.bootstrap_admin(DB,os.getenv('ADMIN_EMAIL','').strip(),os.getenv('ADMIN_PASSWORD','')):
        print('Primeiro administrador criado: '+os.getenv('ADMIN_EMAIL','').strip()+' (troca de senha obrigatória no primeiro acesso)',flush=True)
    threading.Thread(target=schedule,daemon=True).start()
    threading.Thread(target=watch_changes,daemon=True).start()
    print(f'Auditoria pronta em http://localhost:{PORT}'+(f' (rede: porta {PORT} em todas as interfaces)' if HOST=='0.0.0.0' else ''),flush=True)
    ThreadingHTTPServer((HOST,PORT),Handler).serve_forever()
