// Live video calls for the Mavae pages. Same signals as Family Hub's calls (templates/base.html):
// POST /api/calls/session/start, POST /api/calls/signal (offer | answer | ice | reject | end),
// GET /api/calls/signals?member=&after_id= — so a Mavae screen and a Family Hub page can call each other.
//   FamilyCall.init({ me })   start listening for calls to `me` (call again when the person changes)
//   FamilyCall.call(name)     ring someone
(() => {
  if (window.FamilyCall) return;
  const css = `
  .fc-wrap { position: fixed; inset: 0; z-index: 2147482000; background: #05030d; color: #fff; display: flex; flex-direction: column; font-family: Inter, "Segoe UI", system-ui, sans-serif; }
  .fc-wrap[hidden] { display: none; }
  .fc-stage { flex: 1; min-height: 0; position: relative; background: radial-gradient(circle at 50% 35%, #2e1065, #05030d 70%); }
  .fc-stage video.remote { width: 100%; height: 100%; object-fit: contain; background: transparent; }
  .fc-stage video.local { position: absolute; right: 1rem; bottom: 1rem; width: min(30vw, 15rem); aspect-ratio: 4/3; object-fit: cover; border-radius: 1rem; border: 2px solid rgba(255,255,255,.35); background: #000; transform: scaleX(-1); }
  .fc-who { position: absolute; top: max(1.2rem, env(safe-area-inset-top)); left: 0; right: 0; text-align: center; text-shadow: 0 2px 8px #000; }
  .fc-who b { display: block; font-size: 1.6rem; }
  .fc-who span { color: #ddd6fe; font-weight: 700; }
  .fc-bar { display: flex; gap: .7rem; justify-content: center; flex-wrap: wrap; padding: 1rem 1rem calc(1rem + env(safe-area-inset-bottom)); background: #0d0920; }
  .fc-bar button { font: inherit; font-weight: 800; font-size: 1.05rem; border: 0; border-radius: 999px; padding: .9rem 1.4rem; cursor: pointer; background: #2a2145; color: #fff; min-width: 7rem; }
  .fc-bar .yes { background: #16a34a; } .fc-bar .no { background: #dc2626; }
  .fc-bar button:focus-visible { outline: 3px solid #c4b5fd; outline-offset: 2px; }`;
  const style = document.createElement('style'); style.textContent = css; document.head.appendChild(style);

  const wrap = document.createElement('div');
  wrap.className = 'fc-wrap'; wrap.hidden = true;
  wrap.setAttribute('role', 'dialog'); wrap.setAttribute('aria-modal', 'true'); wrap.setAttribute('aria-label', 'Video call');
  wrap.innerHTML = `<div class="fc-stage"><video class="remote" playsinline autoplay></video><video class="local" playsinline autoplay muted></video>
    <div class="fc-who"><b data-name></b><span data-status></span></div></div><div class="fc-bar" data-bar></div>`;
  const attach = () => { if (!wrap.isConnected) document.body.appendChild(wrap); };
  if (document.body) attach(); else document.addEventListener('DOMContentLoaded', attach);
  const $ = (sel) => wrap.querySelector(sel);
  const remoteV = $('video.remote'), localV = $('video.local');

  const S = { me: '', cursor: 0, timer: null, ice: null, session: '', peer: '', pc: null, local: null, remote: null,
              offer: null, ignored: new Set(), ring: null, noAnswer: null, busy: false };
  const esc = (t) => String(t ?? '').replace(/[&<>"']/g, (m) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;' }[m]));
  const cursorKey = (m) => `homehub:lastCallSignalId:${m || 'anonymous'}`;    // shared with Family Hub pages

  async function post(url, body) {
    const r = await fetch(url, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || d.ok === false) throw new Error(d.error || 'The call could not be placed.');
    return d;
  }
  const signal = (type, payload = {}) => (S.session && S.peer
    ? post('/api/calls/signal', { session_id: S.session, sender: S.me, recipient: S.peer, signal_type: type, payload }).catch(() => {})
    : Promise.resolve());

  async function iceServers() {
    if (S.ice) return S.ice;
    try { const r = await fetch('/api/calls/ice', { credentials: 'same-origin' }); S.ice = (await r.json()).ice_servers || []; } catch (_) { S.ice = []; }
    return S.ice;
  }

  // A soft two-tone ring while a call is coming in or going out.
  function ring(on) {
    if (!on) { if (S.ring) { clearInterval(S.ring.t); S.ring.ctx.close().catch(() => {}); S.ring = null; } return; }
    if (S.ring) return;
    try {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const beep = () => [0, .45].forEach((d, i) => {
        const o = ctx.createOscillator(), g = ctx.createGain();
        o.frequency.value = i ? 660 : 880; g.gain.setValueAtTime(.0001, ctx.currentTime + d);
        g.gain.exponentialRampToValueAtTime(.18, ctx.currentTime + d + .03); g.gain.exponentialRampToValueAtTime(.0001, ctx.currentTime + d + .35);
        o.connect(g).connect(ctx.destination); o.start(ctx.currentTime + d); o.stop(ctx.currentTime + d + .4);
      });
      beep(); S.ring = { ctx, t: setInterval(beep, 2200) };
    } catch (_) { /* no sound: the screen still shows the call */ }
  }

  function show(name, status, buttons) {
    attach();
    $('[data-name]').textContent = name; $('[data-status]').textContent = status;
    $('[data-bar]').innerHTML = buttons.map(([key, label, cls]) => `<button type="button" data-act="${key}" class="${cls || ''}">${esc(label)}</button>`).join('');
    localV.style.visibility = S.local ? 'visible' : 'hidden';      // no empty box while it's still ringing
    wrap.hidden = false;
    ($('[data-bar] .yes') || $('[data-bar] button'))?.focus();    // OK on a remote answers; it never declines by accident
  }
  const status = (text) => { $('[data-status]').textContent = text; };
  const inCallButtons = () => [['mute', S.local?.getAudioTracks().some((t) => !t.enabled) ? '🎙️ Unmute' : '🔇 Mute'],
    ['cam', S.local?.getVideoTracks().some((t) => !t.enabled) ? '📷 Camera on' : '🚫 Camera off'], ['end', '📞 Hang up', 'no']];

  function reset(message) {
    ring(false); clearTimeout(S.noAnswer);
    if (S.pc) { try { S.pc.close(); } catch (_) {} }
    S.local?.getTracks().forEach((t) => t.stop());
    S.pc = null; S.local = null; S.remote = null; S.session = ''; S.peer = ''; S.offer = null;
    remoteV.srcObject = null; localV.srcObject = null;
    if (message) { status(message); $('[data-bar]').innerHTML = ''; setTimeout(() => { if (!S.session && !S.offer) wrap.hidden = true; }, 1800); }
    else wrap.hidden = true;
  }

  async function connection() {
    const pc = new RTCPeerConnection({ iceServers: await iceServers() });
    S.pc = pc; S.remote = new MediaStream(); remoteV.srcObject = S.remote;
    if (!S.local) {
      S.local = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 1280 }, height: { ideal: 720 } }, audio: { echoCancellation: true, noiseSuppression: true } });
    }
    localV.srcObject = S.local; localV.style.visibility = 'visible';
    S.local.getTracks().forEach((t) => pc.addTrack(t, S.local));
    pc.ontrack = (e) => { e.streams[0].getTracks().forEach((t) => S.remote.addTrack(t)); remoteV.play().catch(() => {}); };
    pc.onicecandidate = (e) => { if (e.candidate) signal('ice', { candidate: e.candidate }); };
    pc.onconnectionstatechange = () => {
      if (pc.connectionState === 'connected') { ring(false); clearTimeout(S.noAnswer); status('Connected'); show(S.peer, 'Connected', inCallButtons()); }
      if (pc.connectionState === 'failed') { signal('end'); reset('The connection dropped.'); }
    };
    return pc;
  }

  async function call(name) {
    if (!S.me) { alert('Sign in first so the call can say who it\'s from.'); return; }
    if (!name || name === S.me) return;
    if (S.session || S.offer) { alert('You\'re already in a call.'); return; }
    show(name, 'Calling…', [['end', 'Cancel', 'no']]);
    try {
      const d = await post('/api/calls/session/start', { caller: S.me, callee: name });
      S.session = String(d.session_id || ''); S.peer = name;
      const pc = await connection();
      const offer = await pc.createOffer();
      await pc.setLocalDescription(offer);
      await signal('offer', { sdp: offer.sdp, type: offer.type });
      ring(true);
      S.noAnswer = setTimeout(() => { if (S.pc && S.pc.connectionState !== 'connected') { signal('end'); reset(`${name} didn't answer.`); } }, 45000);
    } catch (err) {
      reset(); alert(err.name === 'NotAllowedError' ? 'Allow the camera and microphone for this site to make calls.' : (err.message || 'The call could not be placed.'));
    }
  }

  async function accept() {
    const o = S.offer; if (!o) return;
    ring(false); S.offer = null; S.ignored.add(o.session_id);
    S.session = o.session_id; S.peer = o.sender;
    show(o.sender, 'Connecting…', [['end', 'Hang up', 'no']]);
    try {
      const pc = await connection();
      await pc.setRemoteDescription(new RTCSessionDescription({ type: o.payload?.type || 'offer', sdp: o.payload?.sdp || '' }));
      const answer = await pc.createAnswer();
      await pc.setLocalDescription(answer);
      await signal('answer', { sdp: answer.sdp, type: answer.type });
    } catch (err) {
      signal('end'); reset(err.name === 'NotAllowedError' ? 'Camera or microphone blocked.' : 'Could not connect.');
    }
  }

  async function handle(sig) {
    const type = String(sig.signal_type || '').toLowerCase(), id = String(sig.session_id || '');
    if (!id || (S.ignored.has(id) && (type === 'offer' || type === 'ice'))) return;
    if (type === 'offer') {
      if (S.offer?.session_id === id) return;
      if (S.session || S.offer) {                      // already on a call: tell them we're busy
        await post('/api/calls/signal', { session_id: id, sender: S.me, recipient: sig.sender, signal_type: 'reject', payload: { reason: 'busy' } }).catch(() => {});
        S.ignored.add(id); return;
      }
      S.offer = sig;
      show(sig.sender, 'Video call…', [['decline', 'Decline', 'no'], ['accept', '📹 Answer', 'yes']]);
      ring(true);
      document.dispatchEvent(new CustomEvent('familycall:incoming', { detail: { from: sig.sender } }));
      return;
    }
    if (S.offer && S.offer.session_id === id && (type === 'end' || type === 'reject')) { S.ignored.add(id); reset(`Missed call from ${sig.sender}`); return; }
    if (id !== S.session) return;
    if (type === 'answer' && S.pc) {
      await S.pc.setRemoteDescription(new RTCSessionDescription({ type: sig.payload?.type || 'answer', sdp: sig.payload?.sdp || '' }));
      ring(false); clearTimeout(S.noAnswer); status('Connecting…');
    } else if (type === 'ice' && S.pc && sig.payload?.candidate) {
      try { await S.pc.addIceCandidate(new RTCIceCandidate(sig.payload.candidate)); } catch (_) {}
    } else if (type === 'reject') {
      S.ignored.add(id); reset(sig.payload?.reason === 'busy' ? `${sig.sender} is on another call.` : `${sig.sender} can't talk right now.`);
    } else if (type === 'end') {
      S.ignored.add(id); reset('Call ended');
    }
  }

  async function poll() {
    if (!S.me || S.busy) return;
    S.busy = true;
    try {
      const r = await fetch(`/api/calls/signals?member=${encodeURIComponent(S.me)}&after_id=${S.cursor}`, { credentials: 'same-origin' });
      const d = await r.json();
      for (const row of (d.items || [])) {
        S.cursor = Math.max(S.cursor, Number(row.id || 0));
        await handle(row);
      }
      try { localStorage.setItem(cursorKey(S.me), String(S.cursor)); } catch (_) {}
    } catch (_) { /* offline for a moment */ }
    S.busy = false;
  }

  wrap.addEventListener('click', async (e) => {
    const b = e.target.closest('[data-act]'); if (!b) return;
    const act = b.dataset.act;
    if (act === 'accept') accept();
    else if (act === 'decline') {
      const o = S.offer;
      if (o) await post('/api/calls/signal', { session_id: o.session_id, sender: S.me, recipient: o.sender, signal_type: 'reject', payload: {} }).catch(() => {});
      if (o) S.ignored.add(o.session_id);
      reset();
    } else if (act === 'end') { if (S.session) S.ignored.add(S.session); await signal('end'); reset(); }
    else if (act === 'mute' || act === 'cam') {
      const tracks = act === 'mute' ? S.local?.getAudioTracks() : S.local?.getVideoTracks();
      const on = (tracks || []).some((t) => t.enabled);
      (tracks || []).forEach((t) => { t.enabled = !on; });
      show(S.peer, 'Connected', inCallButtons());
    }
  });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !wrap.hidden && S.session) { signal('end'); if (S.session) S.ignored.add(S.session); reset(); } });
  window.addEventListener('pagehide', () => { if (S.session) navigator.sendBeacon?.('/api/calls/signal', new Blob([JSON.stringify({ session_id: S.session, sender: S.me, recipient: S.peer, signal_type: 'end', payload: {} })], { type: 'application/json' })); });

  function init({ me } = {}) {
    me = String(me || '').trim();
    if (/^(administrator|admin)$/i.test(me)) me = '';
    if (me === S.me && S.timer) return;
    S.me = me; S.ignored.clear();
    try { S.cursor = Number(localStorage.getItem(cursorKey(me)) || 0) || 0; } catch (_) { S.cursor = 0; }
    clearInterval(S.timer);
    if (me) { poll(); S.timer = setInterval(poll, 1500); }
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });

  window.FamilyCall = { init, call, get me() { return S.me; }, get inCall() { return !!(S.session || S.offer); } };
})();
