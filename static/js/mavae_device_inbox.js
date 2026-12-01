/* Mavae Home device inbox, on every Home Hub page.
 *
 * When this browser is a Mavae device (the Mavae Screen stored its key here), messages,
 * memos and voice notes sent to the device pop up on whatever page it is showing: the
 * Home Screen, the star chart, anything. The Mavae Screen itself shows them its own way.
 */
(function () {
  var key = null;
  try { key = localStorage.getItem('mavaeDeviceKey'); } catch (_) { return; }
  if (!key || location.pathname === '/mavae' || window.top !== window) return;

  var seen = new Set();
  try { seen = new Set(JSON.parse(localStorage.getItem('mavaeSeen') || '[]')); } catch (_) {}
  var current = null;
  var audio = null;

  function esc(t) { return String(t == null ? '' : t).replace(/[&<>"']/g, function (m) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;' }[m]; }); }
  function post(url) { return fetch(url, { method: 'POST', credentials: 'same-origin' }).catch(function () {}); }
  function chime() {
    try {
      var Ctx = window.AudioContext || window.webkitAudioContext; var ctx = new Ctx();
      [784, 1047].forEach(function (hz, i) {
        var o = ctx.createOscillator(); var g = ctx.createGain(); o.frequency.value = hz;
        g.gain.setValueAtTime(0.0001, ctx.currentTime + i * 0.22);
        g.gain.exponentialRampToValueAtTime(0.25, ctx.currentTime + i * 0.22 + 0.02);
        g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + i * 0.22 + 0.32);
        o.connect(g); g.connect(ctx.destination); o.start(ctx.currentTime + i * 0.22); o.stop(ctx.currentTime + i * 0.22 + 0.35);
      });
      setTimeout(function () { ctx.close(); }, 900);
    } catch (_) {}
  }

  var box = document.createElement('div');
  box.id = 'mavaeDeviceInbox';
  box.setAttribute('role', 'alertdialog');
  box.style.cssText = 'position:fixed;inset:0;z-index:2147483000;display:none;align-items:center;justify-content:center;padding:2rem;background:rgba(15,10,36,.55);font-family:Inter,"Segoe UI",system-ui,sans-serif';
  box.innerHTML = '<div style="width:100%;max-width:760px;max-height:calc(100vh - 4rem);overflow:auto;background:#fff;color:#2e1065;border-radius:1.6rem;padding:1.6rem;text-align:center;box-shadow:0 30px 70px rgba(0,0,0,.4)">'
    + '<div id="mdiFrom" style="font-weight:800;color:#6b5b8a;font-size:1.1rem"></div>'
    + '<p id="mdiText" style="font-size:2rem;font-weight:800;margin:.6rem 0 1.1rem;line-height:1.25"></p>'
    + '<div style="display:flex;gap:.6rem;justify-content:center;flex-wrap:wrap">'
    + '<button type="button" id="mdiReplay" style="border:0;border-radius:1rem;padding:.85em 1.3em;font-weight:800;background:rgba(124,58,237,.14);color:#2e1065;cursor:pointer;font-size:1rem">▶ Play again</button>'
    + '<button type="button" id="mdiOk" style="border:0;border-radius:1rem;padding:.85em 1.6em;font-weight:900;background:#7c3aed;color:#fff;cursor:pointer;font-size:1rem">OK</button>'
    + '</div></div>';

  function show(m) {
    if (current) return;
    current = m;
    seen.add(m.id);
    try { localStorage.setItem('mavaeSeen', JSON.stringify(Array.from(seen).slice(-200))); } catch (_) {}
    if (!box.parentNode) document.body.appendChild(box);
    box.querySelector('#mdiFrom').textContent = m.kind === 'memo' ? '📌 Memo from ' + (m.from || 'someone') : (m.audio_url ? '🎤 Voice message from ' : '💬 Message from ') + (m.from || 'someone');
    box.querySelector('#mdiText').textContent = m.text || (m.audio_url ? 'Voice message' : '');
    box.querySelector('#mdiOk').textContent = m.kind === 'memo' ? '👍 Got it' : 'OK';
    box.querySelector('#mdiReplay').style.display = m.audio_url ? '' : 'none';
    box.style.display = 'flex';
    chime();
    if (m.audio_url) setTimeout(function () {
      audio = new Audio(m.audio_url);
      audio.play().then(function () { post('/api/mavae/messages/' + m.id + '/played'); }).catch(function () {});
    }, 900);
  }
  box.addEventListener('click', function (e) {
    if (e.target.closest('#mdiReplay') && current && current.audio_url) { new Audio(current.audio_url).play().catch(function () {}); }
    if (!e.target.closest('#mdiOk') || !current) return;
    var m = current;
    current = null;
    if (audio) { audio.pause(); audio = null; }
    box.style.display = 'none';
    post('/api/mavae/messages/' + m.id + '/read');
    if (m.kind === 'memo' && m.memo_id) post('/api/home-screen/memos/' + m.memo_id + '/ack');
    setTimeout(poll, 400);
  });

  function poll() {
    if (document.hidden && !current) return;
    fetch('/api/mavae/devices/' + encodeURIComponent(key) + '/poll', { credentials: 'same-origin' })
      .then(function (r) { if (r.status === 404) { key = null; } return r.ok ? r.json() : null; })
      .then(function (body) {
        if (!body || !body.messages || current) return;
        var fresh = body.messages.filter(function (m) { return !m.read && !seen.has(m.id); }).reverse();
        if (fresh.length) show(fresh[0]);
      })
      .catch(function () {});
  }

  if ('serviceWorker' in navigator) navigator.serviceWorker.addEventListener('message', function (e) { if (e.data && e.data.type === 'mavae-push') poll(); });
  document.addEventListener('visibilitychange', function () { if (!document.hidden) poll(); });
  setInterval(function () { if (key) poll(); }, 8000);
  setTimeout(poll, 1500);
})();
