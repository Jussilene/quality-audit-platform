"""Contas de acesso criadas apenas pelo administrador, sem cadastro público.

Papéis:
- admin: acesso total (configurações, IA, Drive, modelos de auditoria, usuários e todos os setores).
- supervisor: vê e gerencia apenas os setores aos quais tem acesso.
"""
import hashlib
import hmac
import re
import secrets
import sqlite3
import time
import threading
from contextlib import contextmanager
from http.cookies import SimpleCookie

ROLES = ('admin', 'supervisor')
SESSION_SECONDS = 8 * 60 * 60
_attempts = {}
_lock = threading.Lock()

@contextmanager
def connection(db):
    c = sqlite3.connect(db)
    try:
        with c:
            yield c
    finally:
        c.close()

def initialize(db):
    with connection(db) as c:
        c.execute('CREATE TABLE IF NOT EXISTS managers (email TEXT PRIMARY KEY, salt TEXT NOT NULL, password_hash TEXT NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS sessions (token_hash TEXT PRIMARY KEY, email TEXT NOT NULL, expires REAL NOT NULL)')
        cols = [r[1] for r in c.execute('PRAGMA table_info(managers)')]
        # Senha inicial definida por outra pessoa precisa ser trocada no primeiro acesso.
        if 'must_change' not in cols: c.execute('ALTER TABLE managers ADD COLUMN must_change INTEGER NOT NULL DEFAULT 0')
        # Contas anteriores aos papéis tinham acesso total: viram administradores.
        if 'role' not in cols: c.execute("ALTER TABLE managers ADD COLUMN role TEXT NOT NULL DEFAULT 'admin'")
        if 'name' not in cols: c.execute("ALTER TABLE managers ADD COLUMN name TEXT NOT NULL DEFAULT ''")
        if 'active' not in cols: c.execute('ALTER TABLE managers ADD COLUMN active INTEGER NOT NULL DEFAULT 1')
        if 'photo' not in cols: c.execute('ALTER TABLE managers ADD COLUMN photo TEXT')
        # Código de "Esqueci a senha": guardado só como hash, vale 15 minutos e 5 tentativas.
        c.execute('CREATE TABLE IF NOT EXISTS password_resets (email TEXT PRIMARY KEY, code_hash TEXT NOT NULL, salt TEXT NOT NULL, expires REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL)')

def normalize(email):
    email = str(email).strip().lower()
    if len(email) > 254 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email):
        raise ValueError('Informe um e-mail válido.')
    return email

def check_role(role):
    if role not in ROLES: raise ValueError('Perfil inválido: use administrador ou supervisor.')
    return role

def password_hash(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 600000).hex()

def _check_password(password):
    if not isinstance(password, str) or not 12 <= len(password) <= 256:
        raise ValueError('A senha deve ter entre 12 e 256 caracteres.')

def create_manager(db, email, password, must_change=False, role='admin', name=''):
    """Cria um usuário (o nome histórico foi mantido: 'manager' = qualquer pessoa com acesso ao painel)."""
    email = normalize(email); check_role(role); _check_password(password)
    salt = secrets.token_hex(16)
    hashed = password_hash(password, salt)
    with connection(db) as c:
        if c.execute('SELECT 1 FROM managers WHERE email=?', (email,)).fetchone():
            raise ValueError('Este e-mail já está cadastrado.')
        c.execute('INSERT INTO managers (email,salt,password_hash,must_change,role,name,active) VALUES (?,?,?,?,?,?,1)',
                  (email, salt, hashed, int(must_change), role, str(name or '').strip()[:120]))
    return email

def reset_password(db, email, password, must_change=False):
    email = normalize(email); _check_password(password)
    salt = secrets.token_hex(16)
    hashed = password_hash(password, salt)
    with connection(db) as c:
        if not c.execute('SELECT 1 FROM managers WHERE email=?', (email,)).fetchone():
            raise ValueError('Usuário não encontrado.')
        c.execute('UPDATE managers SET salt=?,password_hash=?,must_change=? WHERE email=?', (salt, hashed, int(must_change), email))
        c.execute('DELETE FROM sessions WHERE email=?', (email,))

def list_managers(db):
    with connection(db) as c:
        return [r[0] for r in c.execute('SELECT email FROM managers ORDER BY email')]

def list_users(db):
    with connection(db) as c:
        rows = c.execute('SELECT email,name,role,active,must_change,photo FROM managers ORDER BY role,name,email').fetchall()
    return [{'email': r[0], 'name': r[1], 'role': r[2], 'active': bool(r[3]), 'pending': bool(r[4]), 'photo': r[5]} for r in rows]

def get_user(db, email):
    with connection(db) as c:
        r = c.execute('SELECT email,name,role,active,photo FROM managers WHERE email=?', (email,)).fetchone()
    return {'email': r[0], 'name': r[1], 'role': r[2], 'active': bool(r[3]), 'photo': r[4]} if r else None

def set_photo(db, email, file):
    with connection(db) as c:
        old = c.execute('SELECT photo FROM managers WHERE email=?', (email,)).fetchone()
        if not old: raise ValueError('Usuário não encontrado.')
        c.execute('UPDATE managers SET photo=? WHERE email=?', (file, email))
    return old[0]

RESET_SECONDS = 15 * 60
def create_reset_code(db, email):
    """Gera um código de 6 dígitos para quem esqueceu a senha. Devolve None se o e-mail não existe ou está inativo
    (quem pede não fica sabendo: a resposta da tela é sempre a mesma). Um novo pedido só depois de 60 segundos."""
    try: email = normalize(email)
    except ValueError: return None
    now = time.time()
    with connection(db) as c:
        if not c.execute('SELECT 1 FROM managers WHERE email=? AND active=1', (email,)).fetchone(): return None
        last = c.execute('SELECT created FROM password_resets WHERE email=?', (email,)).fetchone()
        if last and now - last[0] < 60: raise ValueError('Aguarde 1 minuto para pedir um novo código.')
        code = f'{secrets.randbelow(1000000):06d}'; salt = secrets.token_hex(16)
        c.execute('INSERT OR REPLACE INTO password_resets VALUES (?,?,?,?,0,?)', (email, password_hash(code, salt), salt, now + RESET_SECONDS, now))
    return code

def reset_with_code(db, email, code, password):
    try: email = normalize(email)
    except ValueError: raise ValueError('Código inválido ou expirado.')
    _check_password(password)
    # O erro é levantado só depois de gravar (dentro do "with" ele desfaria a contagem de tentativas).
    with connection(db) as c:
        row = c.execute('SELECT code_hash,salt,expires,attempts FROM password_resets WHERE email=?', (email,)).fetchone()
        if not row or row[2] < time.time() or row[3] >= 5:
            c.execute('DELETE FROM password_resets WHERE email=?', (email,)); problem = 'Código inválido ou expirado. Peça um novo código.'
        elif not hmac.compare_digest(password_hash(str(code).strip()[:12], row[1]), row[0]):
            c.execute('UPDATE password_resets SET attempts=attempts+1 WHERE email=?', (email,)); problem = 'Código incorreto. Confira o código enviado ao seu e-mail.'
        else:
            c.execute('DELETE FROM password_resets WHERE email=?', (email,)); problem = None
    if problem: raise ValueError(problem)
    reset_password(db, email, password)

def _admins(c, exclude=None):
    return c.execute("SELECT COUNT(*) FROM managers WHERE role='admin' AND active=1 AND email<>?", (exclude or '',)).fetchone()[0]

def update_user(db, email, requester, name=None, role=None, active=None):
    email = normalize(email)
    with connection(db) as c:
        row = c.execute('SELECT role,active FROM managers WHERE email=?', (email,)).fetchone()
        if not row: raise ValueError('Usuário não encontrado.')
        losing_admin = row[0] == 'admin' and row[1] and ((role is not None and role != 'admin') or active is False)
        if losing_admin and email == requester: raise ValueError('Você não pode remover o próprio acesso de administrador.')
        if losing_admin and not _admins(c, email): raise ValueError('O sistema precisa de pelo menos um administrador ativo.')
        if name is not None: c.execute('UPDATE managers SET name=? WHERE email=?', (str(name).strip()[:120], email))
        if role is not None: c.execute('UPDATE managers SET role=? WHERE email=?', (check_role(role), email))
        if active is not None:
            c.execute('UPDATE managers SET active=? WHERE email=?', (int(bool(active)), email))
            if not active: c.execute('DELETE FROM sessions WHERE email=?', (email,))

def delete_manager(db, email, requester):
    email = normalize(email)
    if email == requester: raise ValueError('Você não pode remover o próprio acesso.')
    with connection(db) as c:
        row = c.execute('SELECT role,active FROM managers WHERE email=?', (email,)).fetchone()
        if not row: raise ValueError('Usuário não encontrado.')
        if row[0] == 'admin' and row[1] and not _admins(c, email): raise ValueError('O sistema precisa de pelo menos um administrador ativo.')
        c.execute('DELETE FROM managers WHERE email=?', (email,))
        c.execute('DELETE FROM sessions WHERE email=?', (email,))

def change_password(db, email, current, new):
    with connection(db) as c:
        row = c.execute('SELECT salt,password_hash FROM managers WHERE email=?', (email,)).fetchone()
    if not row or not isinstance(current, str) or not hmac.compare_digest(password_hash(current[:256], row[0]), row[1]):
        raise ValueError('Senha atual incorreta.')
    if hmac.compare_digest(str(new), current): raise ValueError('A nova senha precisa ser diferente da atual.')
    reset_password(db, email, new)

def must_change(db, email):
    with connection(db) as c:
        row = c.execute('SELECT must_change FROM managers WHERE email=?', (email,)).fetchone()
    return bool(row and row[0])

def bootstrap_admin(db, email, password):
    """Primeira implantação: cria o administrador do .env (ADMIN_EMAIL/ADMIN_PASSWORD) só se ainda não houver
    nenhum usuário. Nunca altera contas existentes; a senha temporária deve ser trocada no primeiro acesso."""
    if not email or not password: return False
    with connection(db) as c:
        if c.execute('SELECT 1 FROM managers LIMIT 1').fetchone(): return False
    create_manager(db, email, password, must_change=True, role='admin', name='Administrador')
    return True

def login(db, email, password, address):
    now = time.time()
    with _lock:
        recent = [t for t in _attempts.get(address, []) if t > now - 900]
        if len(recent) >= 8:
            raise ValueError('Muitas tentativas. Aguarde 15 minutos e tente novamente.')
        _attempts[address] = recent + [now]
    try: email = normalize(email)
    except ValueError: email = ''
    if not isinstance(password, str) or len(password) > 256: password = ''
    with connection(db) as c:
        row = c.execute('SELECT salt,password_hash,active FROM managers WHERE email=?', (email,)).fetchone()
    salt, expected, active = row if row else ('00' * 16, '00' * 32, 0)
    valid = hmac.compare_digest(password_hash(password, salt), expected)
    if not row or not valid: raise ValueError('E-mail ou senha inválidos.')
    if not active: raise ValueError('Seu acesso está desativado. Fale com o administrador.')
    token = secrets.token_urlsafe(32)
    with connection(db) as c:
        c.execute('DELETE FROM sessions WHERE expires<=?', (now,))
        c.execute('INSERT INTO sessions VALUES (?,?,?)', (hashlib.sha256(token.encode()).hexdigest(), email, now + SESSION_SECONDS))
    with _lock: _attempts.pop(address, None)
    return token, email

def create_session(db, email, seconds=2 * 60 * 60):
    """Sessão aberta pelo dono do software (modo suporte), sem senha; vale 2 horas."""
    token = secrets.token_urlsafe(32)
    with connection(db) as c:
        c.execute('INSERT INTO sessions VALUES (?,?,?)', (hashlib.sha256(token.encode()).hexdigest(), normalize(email), time.time() + seconds))
    return token

def end_session(db, token):
    with connection(db) as c: c.execute('DELETE FROM sessions WHERE token_hash=?', (hashlib.sha256(str(token).encode()).hexdigest(),))

def token_from_cookie(header):
    try:
        cookie = SimpleCookie(); cookie.load(header or '')
        return cookie['auditoria_session'].value if 'auditoria_session' in cookie else ''
    except Exception: return ''

def current_user(db, header):
    token = token_from_cookie(header)
    if not token: return None
    with connection(db) as c:
        row = c.execute('SELECT email FROM sessions WHERE token_hash=? AND expires>? AND email IN (SELECT email FROM managers WHERE active=1)',
                        (hashlib.sha256(token.encode()).hexdigest(), time.time())).fetchone()
    return row[0] if row else None

def logout(db, header):
    with connection(db) as c:
        c.execute('DELETE FROM sessions WHERE token_hash=?', (hashlib.sha256(token_from_cookie(header).encode()).hexdigest(),))
