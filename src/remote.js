// Nightdeck: lets a device in, with the code from the computer's screen.
const $ = s => document.querySelector(s), code = location.hash.slice(1), agent = navigator.userAgent;
history.replaceState(null, '', '/');  // the code works once and need not stay in the address
if (code) { $('#code').value = code; $('#codebox').hidden = true; }
$('#name').value = /iPhone/.test(agent) ? 'iPhone' : /iPad/.test(agent) || /Mac/.test(agent) && navigator.maxTouchPoints > 1 ? 'iPad' : /Android/.test(agent) ? 'Android' : /Mac/.test(agent) ? 'Mac' : /Windows/.test(agent) ? 'Windows PC' : /Linux/.test(agent) ? 'Linux PC' : 'Device';
$('#form').onsubmit = async e => {
  e.preventDefault(); $('#bad').textContent = ''; $('#go').disabled = true;
  try {
    const r = await fetch('/pair', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code: $('#code').value, name: $('#name').value }) });
    if (r.ok) return location.replace('/');
    $('#bad').textContent = (await r.json().catch(() => ({}))).error || 'That did not work. Try again.'; $('#codebox').hidden = false; $('#code').value = ''; $('#code').focus();
  } catch { $('#bad').textContent = 'The computer did not answer. Is Nightdeck still open there?'; }
  $('#go').disabled = false;
};
