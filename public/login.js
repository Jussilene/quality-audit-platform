const $ = s => document.querySelector(s);
const EYE = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';
const EYE_OFF = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M10.6 5.1A10.8 10.8 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-2.6 3.5"/><path d="M6.6 6.6A17.3 17.3 0 0 0 2 12s3.6 7 10 7a9.8 9.8 0 0 0 5.4-1.6"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/><path d="m3 3 18 18"/></svg>';
let resetEmail = '';

// Olho para mostrar/ocultar a senha.
document.querySelectorAll('[data-eye]').forEach(b => {
  b.innerHTML = EYE;
  b.onclick = () => {
    const input = $('#' + b.dataset.eye), show = input.type === 'password';
    input.type = show ? 'text' : 'password'; b.innerHTML = show ? EYE_OFF : EYE;
    b.setAttribute('aria-label', show ? 'Ocultar senha' : 'Mostrar senha'); input.focus();
  };
});
function step(id) { ['#loginForm', '#forgotForm', '#resetForm'].forEach(s => $(s).hidden = s !== id); const f = $(id).querySelector('input'); if (f) f.focus(); }
function msg(el, text, ok) { el.textContent = text || ''; el.classList.toggle('ok', !!ok); }
async function post(path, body) {
  const r = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const x = await r.json().catch(() => ({}));
  if (!r.ok) throw Error(x.error || 'Não foi possível concluir.');
  return x;
}
async function busy(btn, label, fn) { const old = btn.textContent; btn.disabled = true; btn.textContent = label; try { await fn(); } finally { btn.disabled = false; btn.textContent = old; } }

$('#loginForm').onsubmit = e => {
  e.preventDefault(); msg($('#loginError'));
  busy($('#loginButton'), 'Entrando…', async () => {
    try { await post('/api/login', Object.fromEntries(new FormData(e.target))); location.replace('/'); }
    catch (err) { msg($('#loginError'), err.message); }
  });
};
$('#forgotLink').onclick = e => { e.preventDefault(); $('#fEmail').value = $('#email').value; msg($('#forgotMsg')); step('#forgotForm'); };
document.querySelectorAll('[data-back]').forEach(a => a.onclick = e => { e.preventDefault(); step('#loginForm'); });
async function sendCode(button, out) {
  await busy(button, 'Enviando…', async () => {
    try {
      const r = await post('/api/password/forgot', {email: resetEmail});
      $('#resetSub').textContent = r.message + ' Digite o código e escolha a nova senha.';
      msg(out, '');
      step('#resetForm');
    } catch (err) { msg(out, err.message); }
  });
}
$('#forgotForm').onsubmit = e => { e.preventDefault(); resetEmail = $('#fEmail').value.trim(); sendCode($('#forgotButton'), $('#forgotMsg')); };
$('#resend').onclick = e => { e.preventDefault(); sendCode($('#resetButton'), $('#resetMsg')); };
$('#resetForm').onsubmit = e => {
  e.preventDefault();
  const f = e.target;
  if (f.password.value !== f.confirm.value) return msg($('#resetMsg'), 'As senhas não coincidem.');
  busy($('#resetButton'), 'Salvando…', async () => {
    try {
      const r = await post('/api/password/reset', {email: resetEmail, code: f.code.value.trim(), password: f.password.value, confirm: f.confirm.value});
      f.reset(); step('#loginForm'); $('#email').value = resetEmail; msg($('#loginError'), r.message, true); $('#password').focus();
    } catch (err) { msg($('#resetMsg'), err.message); }
  });
};
