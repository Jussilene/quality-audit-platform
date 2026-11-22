"""Separação por cliente (multiempresa).

- Banco "mestre" (data/master.sqlite): os clientes (empresas), o plano de cada um e as contas do DONO do software.
- Cada cliente tem banco e pastas próprios: reuniões, vídeos, fotos, setores, modelos, conexão com o Drive e usuários.
  Os dados de um cliente nunca aparecem para outro.
- O cliente "principal" usa a pasta data/ que já existia (os dados de antes continuam onde estavam).

O servidor usa DB, MEDIA, PHOTOS e STATE como sempre; aqui eles apontam para o cliente da requisição em andamento.
"""
import contextvars
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid
from collections.abc import MutableMapping
from contextlib import contextmanager
from pathlib import Path

import auth

BASE = Path(__file__).resolve().parent
DATA = BASE / 'data'
MASTER = Path(os.getenv('MASTER_DB') or DATA / 'master.sqlite')
PRINCIPAL = 'principal'
STATUSES = ('ativo', 'suspenso')

class Tenant:
    """Um cliente: caminhos próprios e o estado da sincronização dele."""
    def __init__(self, id, folder=None):
        self.id = id
        if id == PRINCIPAL:
            self.db = DATA / 'auditoria.sqlite'
            self.media = BASE / os.getenv('MEDIA_DIR', 'data/arquivos')
            self.photos = DATA / 'fotos'
        else:
            root = Path(folder or DATA / 'clientes' / id)
            self.db, self.media, self.photos = root / 'auditoria.sqlite', root / 'arquivos', root / 'fotos'
        for p in (self.db.parent, self.media, self.photos): p.mkdir(parents=True, exist_ok=True)
        self.state = {'running': False, 'lastSync': None, 'error': None, 'files': 0, 'root': None, 'step': ''}
        self.lock = threading.Lock(); self.rerun = threading.Event(); self.changes = {}

_cache = {}
_cache_lock = threading.Lock()
_current = contextvars.ContextVar('tenant', default=None)

def get(id):
    with _cache_lock:
        if id not in _cache: _cache[id] = Tenant(id)
        return _cache[id]
def current():
    return _current.get() or get(PRINCIPAL)
@contextmanager
def use(id):
    token = _current.set(get(id))
    try: yield _current.get()
    finally: _current.reset(token)
def activate(id):
    """Liga o cliente para o restante desta requisição (cada requisição roda na sua própria thread)."""
    _current.set(get(id))
def spawn(fn, *args):
    """Thread em segundo plano que continua no mesmo cliente de quem a iniciou."""
    ctx = contextvars.copy_context()
    threading.Thread(target=ctx.run, args=(fn,) + args, daemon=True).start()

class PathProxy(os.PathLike):
    """Caminho que muda conforme o cliente atual (funciona com sqlite3, Path / 'x', .resolve(), .exists()...)."""
    def __init__(self, attr): self._attr = attr
    def _p(self): return getattr(current(), self._attr)
    def __fspath__(self): return str(self._p())
    def __str__(self): return str(self._p())
    def __repr__(self): return f'<{self._attr} de {current().id}: {self._p()}>'
    def __truediv__(self, other): return self._p() / other
    def __eq__(self, other): return self._p() == other
    def __hash__(self): return hash(self._p())
    def __getattr__(self, name): return getattr(self._p(), name)

class StateProxy(MutableMapping):
    def _d(self): return current().state
    def __getitem__(self, k): return self._d()[k]
    def __setitem__(self, k, v): self._d()[k] = v
    def __delitem__(self, k): del self._d()[k]
    def __iter__(self): return iter(self._d())
    def __len__(self): return len(self._d())

class LockProxy:
    def acquire(self, *a, **k): return current().lock.acquire(*a, **k)
    def release(self): return current().lock.release()
class EventProxy:
    def set(self): current().rerun.set()
    def clear(self): current().rerun.clear()
    def is_set(self): return current().rerun.is_set()

# ---------------------------------------------------------------- Banco mestre: clientes, planos e conta do dono
@contextmanager
def master():
    c = sqlite3.connect(MASTER); c.row_factory = sqlite3.Row
    try:
        with c: yield c
    finally: c.close()

def initialize():
    MASTER.parent.mkdir(parents=True, exist_ok=True)
    auth.initialize(MASTER)   # contas do dono (tabela managers do banco mestre)
    with master() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS tenants (id TEXT PRIMARY KEY, name TEXT NOT NULL, plan TEXT, max_supervisors INTEGER NOT NULL,
                     max_admins INTEGER NOT NULL DEFAULT 1, price REAL, status TEXT NOT NULL DEFAULT 'ativo', notes TEXT, contact TEXT, created TEXT)''')
        cols = [r[1] for r in c.execute('PRAGMA table_info(tenants)')]
        for col, kind in (('doc', 'TEXT'), ('contract_start', 'TEXT'), ('billing_day', 'INTEGER')):
            if col not in cols: c.execute(f'ALTER TABLE tenants ADD COLUMN {col} {kind}')
        # Histórico de acessos (login, tentativa recusada, acesso de suporte do dono).
        c.execute('CREATE TABLE IF NOT EXISTS access_log (at REAL NOT NULL, tenant_id TEXT, email TEXT, ip TEXT, kind TEXT, detail TEXT)')
        c.execute('CREATE INDEX IF NOT EXISTS access_log_at ON access_log(at)')
        if not c.execute('SELECT 1 FROM tenants WHERE id=?', (PRINCIPAL,)).fetchone():
            c.execute("INSERT INTO tenants (id,name,plan,max_supervisors,max_admins,price,status,notes,contact,created) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (PRINCIPAL, 'Minha empresa', 'Interno', 999, 99, 0, 'ativo', 'Dados que já existiam no sistema.', '', time.strftime('%Y-%m-%dT%H:%M:%S')))

def tenants():
    with master() as c: return [dict(r) for r in c.execute('SELECT * FROM tenants ORDER BY id=?, name COLLATE NOCASE', (PRINCIPAL,))]
def tenant_info(id):
    with master() as c: row = c.execute('SELECT * FROM tenants WHERE id=?', (id,)).fetchone()
    return dict(row) if row else None
def is_active(id):
    info = tenant_info(id)
    return bool(info and info['status'] == 'ativo')

def find_user(email):
    """Em qual cliente está este e-mail (os e-mails são únicos em todo o sistema)."""
    for t in tenants():
        if auth.get_user(get(t['id']).db, email): return t['id']
    return None
def email_in_use(email):
    return bool(find_user(email)) or bool(auth.get_user(MASTER, email))

def _limits(plan):
    try: sup = int(plan.get('maxSupervisors')); adm = int(plan.get('maxAdmins', 1))
    except (TypeError, ValueError): raise ValueError('Informe números válidos para a quantidade de acessos.')
    if not 0 <= sup <= 999: raise ValueError('Supervisores: informe de 0 a 999.')
    if not 1 <= adm <= 99: raise ValueError('Administradores: informe de 1 a 99.')
    price = plan.get('price')
    try: price = round(float(str(price).replace(',', '.')), 2) if str(price or '').strip() else None
    except ValueError: raise ValueError('Valor da mensalidade inválido.')
    return sup, adm, price

def _contract(body):
    """Dados do contrato: CNPJ/CPF, início e dia de vencimento da mensalidade."""
    doc = re.sub(r'[^0-9./\-]', '', str(body.get('doc', '')))[:20]
    start = str(body.get('contractStart') or '')[:10]
    if start and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', start): raise ValueError('Data de início do contrato inválida.')
    day = str(body.get('billingDay') or '').strip()
    if day and (not day.isdigit() or not 1 <= int(day) <= 31): raise ValueError('Dia de vencimento: informe de 1 a 31.')
    return doc, start or None, int(day) if day else None

def log_access(tenant_id, email, ip, kind, detail=''):
    try:
        with master() as c: c.execute('INSERT INTO access_log VALUES (?,?,?,?,?,?)', (time.time(), tenant_id, str(email or '')[:254], str(ip or '')[:64], kind, str(detail)[:300]))
    except sqlite3.Error: pass

def recent_access(limit=200, tenant_id=None):
    with master() as c:
        q = 'SELECT * FROM access_log' + (' WHERE tenant_id=?' if tenant_id else '') + ' ORDER BY at DESC LIMIT ?'
        return [dict(r) for r in c.execute(q, ((tenant_id,) if tenant_id else ()) + (limit,))]

def last_logins(tenant_id):
    with master() as c:
        return {r[0]: r[1] for r in c.execute("SELECT email, MAX(at) FROM access_log WHERE tenant_id=? AND kind='login' GROUP BY email", (tenant_id,))}

def create_tenant(body, init_db):
    """Novo cliente: banco e pastas próprios + o primeiro administrador (senha temporária, troca obrigatória)."""
    name = re.sub(r'\s+', ' ', str(body.get('name', ''))).strip()[:80]
    if not name: raise ValueError('Informe o nome do cliente (empresa).')
    sup, adm, price = _limits(body)
    email = auth.normalize(body.get('adminEmail', ''))
    if email_in_use(email): raise ValueError('Este e-mail já está cadastrado no sistema.')
    if body.get('password') != body.get('confirm'): raise ValueError('As senhas não coincidem.')
    if not isinstance(body.get('password'), str) or len(body['password']) < 12: raise ValueError('A senha inicial deve ter pelo menos 12 caracteres.')
    id = 'c-' + uuid.uuid4().hex[:10]
    with use(id):
        auth.initialize(get(id).db); init_db()
        auth.create_manager(get(id).db, email, body['password'], must_change=True, role='admin', name=str(body.get('adminName', '')).strip()[:120])
    doc, start, day = _contract(body)
    with master() as c:
        c.execute('INSERT INTO tenants (id,name,plan,max_supervisors,max_admins,price,status,notes,contact,created,doc,contract_start,billing_day) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                  (id, name, str(body.get('plan', '')).strip()[:60], sup, adm, price, 'ativo', str(body.get('notes', '')).strip()[:1000], str(body.get('contact', '')).strip()[:200],
                   time.strftime('%Y-%m-%dT%H:%M:%S'), doc, start or time.strftime('%Y-%m-%d'), day))
    return id

def update_tenant(body):
    id = str(body.get('id', ''))
    if not tenant_info(id): raise ValueError('Cliente não encontrado.')
    sup, adm, price = _limits(body)
    status = body.get('status', 'ativo')
    if status not in STATUSES: raise ValueError('Situação inválida.')
    if id == PRINCIPAL and status != 'ativo': raise ValueError('A empresa principal não pode ser suspensa.')
    name = re.sub(r'\s+', ' ', str(body.get('name', ''))).strip()[:80]
    if not name: raise ValueError('Informe o nome do cliente.')
    doc, start, day = _contract(body)
    with master() as c:
        c.execute('UPDATE tenants SET name=?,plan=?,max_supervisors=?,max_admins=?,price=?,status=?,notes=?,contact=?,doc=?,contract_start=?,billing_day=? WHERE id=?',
                  (name, str(body.get('plan', '')).strip()[:60], sup, adm, price, status, str(body.get('notes', '')).strip()[:1000], str(body.get('contact', '')).strip()[:200], doc, start, day, id))
    if status != 'ativo':
        # Suspenso: encerra as sessões abertas de todos os usuários do cliente.
        with auth.connection(get(id).db) as c: c.execute('DELETE FROM sessions')

def usage(id):
    users = auth.list_users(get(id).db)
    import sqlite3 as _s
    con = _s.connect(get(id).db)
    try:
        analysts = con.execute('SELECT COUNT(*) FROM members').fetchone()[0]
        meetings = con.execute('SELECT COUNT(*) FROM meetings').fetchone()[0]
    except _s.Error: analysts = meetings = 0
    finally: con.close()
    return {'supervisors': sum(1 for u in users if u['role'] == 'supervisor' and u['active']),
            'admins': sum(1 for u in users if u['role'] == 'admin' and u['active']),
            'users': [{'email': u['email'], 'name': u['name'], 'role': u['role'], 'active': u['active'], 'pending': u['pending']} for u in users],
            'analysts': analysts, 'meetings': meetings}

def check_plan(role, db, exclude_email=None):
    """Confere o limite do plano antes de criar ou ativar um supervisor/administrador no cliente atual."""
    info = tenant_info(current().id)
    if not info or role not in ('supervisor', 'admin'): return
    users = [u for u in auth.list_users(db) if u['active'] and u['email'] != exclude_email]
    used = sum(1 for u in users if u['role'] == role)
    limit = info['max_supervisors'] if role == 'supervisor' else info['max_admins']
    if used >= limit:
        quem = 'supervisores' if role == 'supervisor' else 'administradores'
        raise ValueError(f'O plano contratado permite até {limit} {quem} ativos e todos já estão em uso. Desative um acesso ou fale com o fornecedor para ampliar o plano.')

def plan_summary(id):
    info = tenant_info(id) or {}
    u = usage(id)
    return {'name': info.get('name'), 'plan': info.get('plan'), 'maxSupervisors': info.get('max_supervisors'), 'maxAdmins': info.get('max_admins'),
            'supervisors': u['supervisors'], 'admins': u['admins']}

def owner_bootstrap(email, password):
    """Primeira conta do dono, pelo .env (OWNER_EMAIL / OWNER_PASSWORD), só se ainda não houver nenhuma."""
    if not email or not password: return False
    with auth.connection(MASTER) as c:
        if c.execute('SELECT 1 FROM managers LIMIT 1').fetchone(): return False
    if email_in_use(auth.normalize(email)): raise ValueError('OWNER_EMAIL já é usado por um usuário de cliente. Use outro e-mail para a conta do dono.')
    auth.create_manager(MASTER, email, password, must_change=True, role='admin', name='Dono do sistema')
    return True
