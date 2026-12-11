// Family calls — voice or video, two people or a group — for every Home Hub page (Family Hub and Mavae).
// Server: app/services/call_rooms.py. A call is a room; whoever answers joins and offers to everyone already
// in it, so each pair has its own direct connection (fine for a family: up to 6 people).
//   FamilyCall.init({ me })                 listen for calls to the signed-in person (call again if they change)
//   FamilyCall.call(names, { voice })       ring one or more people (names: string or array)
//   FamilyCall.pick({ voice })              choose people from the family, then call
(() => {
  if (window.FamilyCall) return;
  const css = `
  .fc-wrap { position: fixed; inset: 0; z-index: 2147482000; background: #05030d; color: #fff; display: flex; flex-direction: column; font-family: Inter, "Segoe UI", system-ui, sans-serif; }
  .fc-wrap[hidden] { display: none; }
  .fc-head { text-align: center; padding: max(1rem, env(safe-area-inset-top)) 1rem .4rem; }
  .fc-head b { display: block; font-size: 1.5rem; }
  .fc-head span { color: #ddd6fe; font-weight: 700; }
  .fc-grid { flex: 1; min-height: 0; display: grid; gap: .6rem; padding: .6rem; grid-template-columns: repeat(var(--cols, 1), minmax(0, 1fr)); grid-auto-rows: minmax(0, 1fr);
             background: radial-gradient(circle at 50% 35%, #2e1065, #05030d 70%); position: relative; }
  .fc-tile { position: relative; border-radius: 1rem; overflow: hidden; background: #120c26; display: grid; place-items: center; min-height: 0; }
  .fc-tile video { width: 100%; height: 100%; object-fit: cover; }
  .fc-tile .fc-av { position: absolute; width: min(9rem, 40%); aspect-ratio: 1; border-radius: 50%; display: grid; place-items: center; font-size: 2.6rem; font-weight: 900;
                    background: linear-gradient(135deg, #7c3aed, #db2777); }
  .fc-tile.has-video .fc-av { display: none; }
  .fc-tile .fc-name { position: absolute; left: .6rem; bottom: .5rem; background: rgba(0,0,0,.55); border-radius: 999px; padding: .2rem .7rem; font-weight: 800; font-size: .9rem; }
  .fc-me { position: absolute; right: 1rem; bottom: 6rem; width: min(26vw, 13rem); aspect-ratio: 4/3; border-radius: .9rem; overflow: hidden; border: 2px solid rgba(255,255,255,.35); background: #000; z-index: 2; }
  .fc-me video { width: 100%; height: 100%; object-fit: cover; transform: scaleX(-1); }
  .fc-me[hidden] { display: none; }
  .fc-bar { display: flex; gap: .6rem; justify-content: center; flex-wrap: wrap; padding: .9rem 1rem calc(1rem + env(safe-area-inset-bottom)); background: #0d0920; }
  .fc-bar button, .fc-pick button.go { font: inherit; font-weight: 800; font-size: 1.02rem; border: 0; border-radius: 999px; padding: .85rem 1.3rem; cursor: pointer; background: #2a2145; color: #fff; }
  .fc-bar .yes, .fc-pick .go { background: #16a34a; } .fc-bar .no { background: #dc2626; }
  .fc-bar button:focus-visible, .fc-pick button:focus-visible { outline: 3px solid #c4b5fd; outline-offset: 2px; }
  .fc-pick { position: fixed; inset: 0; z-index: 2147482500; background: rgba(5,3,13,.82); display: grid; place-items: center; font-family: Inter, "Segoe UI", system-ui, sans-serif; }
  .fc-pick .box { background: #fff; color: #2e1065; border-radius: 1.4rem; padding: 1.3rem; width: min(30rem, 92vw); max-height: 86dvh; overflow: auto; }
  .fc-pick h3 { margin: 0 0 .3rem; font-size: 1.3rem; } .fc-pick p { margin: 0 0 .8rem; color: #6b5b8a; }
  .fc-pick .ppl { display: flex; flex-wrap: wrap; gap: .5rem; margin-bottom: 1rem; }
  .fc-pick .ppl button { font: inherit; font-weight: 800; border: 2px solid rgba(139,92,246,.35); background: #f5f3ff; color: #4c1d95; border-radius: 999px; padding: .55rem 1rem; cursor: pointer; }
  .fc-pick .ppl button.on { background: #7c3aed; color: #fff; border-color: #7c3aed; }
  .fc-pick .acts { display: flex; gap: .5rem; justify-content: flex-end; flex-wrap: wrap; }
  .fc-pick .acts .cancel { background: #ede9fe; color: #4c1d95; font: inherit; font-weight: 800; border: 0; border-radius: 999px; padding: .85rem 1.3rem; cursor: pointer; }
  .fc-pick .go.voice { background: #0e7490; }
  .fc-pick .go[disabled] { opacity: .45; cursor: default; }`;
  const style = document.createElement('style'); style.textContent = css; document.head.appendChild(style);

  const wrap = document.createElement('div');
  wrap.className = 'fc-wrap'; wrap.hidden = true;
  wrap.setAttribute('role', 'dialog'); wrap.setAttribute('aria-modal', 'true'); wrap.setAttribute('aria-label', 'Call');
  wrap.innerHTML = `<div class="fc-head"><b data-title></b><span data-status></span></div>
    <div class="fc-grid" data-grid></div><div class="fc-me" data-me hidden><video playsinline autoplay muted></video></div><div class="fc-bar" data-bar></div>`;
  const attach = () => { if (!wrap.isConnected) document.body.appendChild(wrap); };
  if (document.body) attach(); else document.addEventListener('DOMContentLoaded', attach);
  const q = (sel) => wrap.querySelector(sel);
  const esc = (t) => String(t ?? '').replace(/[&<>"']/g, (m) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;' }[m]));
  const cursorKey = (m) => `homehub:lastCallSignalId:${m || 'anonymous'}`;

  const S = { me: '', cursor: 0, timer: null, busy: false, ice: null, room: null, voice: false, local: null, peers: new Map(),
              invite: null, ignored: new Set(), ring: null, hb: null, noAnswer: null, inviteTimer: null, everConnected: false };

  async function api(url, body, method) {
    const r = await fetch(url, { method: method || (body === undefined ? 'GET' : 'POST'), credentials: 'same-origin',
      headers: body === undefined ? {} : { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || d.ok === false) throw Object.assign(new Error(d.error || 'The call didn\'t go through.'), { status: r.status });
    return d;
  }
  const roomApi = (action, body = {}) => api(`/api/calls/rooms/${encodeURIComponent(S.room.room)}/${action}`, body);
  const send = (to, type, payload = {}) => (S.room ? roomApi('signal', { to, type, payload }).catch(() => {}) : Promise.resolve());

  async function iceServers() {
    if (!S.ice) { try { S.ice = (await api('/api/calls/ice')).ice_servers || []; } catch (_) { S.ice = []; } }
    return S.ice;
  }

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

  // ---------------------------------------------------------------- screen
  function header(title, status) { attach(); q('[data-title]').textContent = title; q('[data-status]').textContent = status || ''; wrap.hidden = false; }
  const status = (t) => { q('[data-status]').textContent = t; };
  function buttons(list) {
    q('[data-bar]').innerHTML = list.map(([act, label, cls]) => `<button type="button" data-act="${act}" class="${cls || ''}">${esc(label)}</button>`).join('');
    (q('[data-bar] .yes') || q('[data-bar] button'))?.focus();          // OK on a remote answers; it never declines by accident
  }
  function callButtons() {
    const muted = S.local?.getAudioTracks().some((t) => !t.enabled), camOff = S.local?.getVideoTracks().some((t) => !t.enabled);
    const list = [['mute', muted ? '🎙️ Unmute' : '🔇 Mute']];
    if (S.local?.getVideoTracks().length) list.push(['cam', camOff ? '📷 Camera on' : '🚫 Camera off']);
    if ((S.room?.people?.length || 0) < (S.room?.max || 6)) list.push(['add', '➕ Add someone']);
    list.push(['leave', '📞 Hang up', 'no']);
    buttons(list);
  }
  function layout() {
    const n = Math.max(1, S.peers.size);
    q('[data-grid]').style.setProperty('--cols', String(n === 1 ? 1 : n <= 4 ? 2 : 3));
    const others = [...S.peers.keys()];
    const waiting = (S.room?.people || []).filter((p) => p !== S.me && !S.peers.has(p) && !(S.room?.declined || []).includes(p));
    if (S.room) q('[data-title]').textContent = others.length ? others.join(', ') : waiting.join(', ');
  }
  function tile(name) {
    const el = document.createElement('div');
    el.className = 'fc-tile';
    el.innerHTML = `<video playsinline autoplay></video><div class="fc-av">${esc(name.slice(0, 1).toUpperCase())}</div><div class="fc-name">${esc(name)}</div>`;
    q('[data-grid]').appendChild(el);
    return el;
  }

  // ---------------------------------------------------------------- connections (one per other person)
  function peer(name) {
    let p = S.peers.get(name);
    if (p) return p;
    p = { name, pc: null, stream: new MediaStream(), el: tile(name), pending: [], remoteSet: false, connected: false };
    p.el.querySelector('video').srcObject = p.stream;
    S.peers.set(name, p);
    layout();
    return p;
  }
  async function open(name) {
    const p = peer(name);
    if (p.pc) return p;
    const pc = new RTCPeerConnection({ iceServers: await iceServers() });
    p.pc = pc;
    S.local.getTracks().forEach((t) => pc.addTrack(t, S.local));
    pc.ontrack = (e) => {
      (e.streams[0] ? e.streams[0].getTracks() : [e.track]).forEach((t) => { if (!p.stream.getTracks().includes(t)) p.stream.addTrack(t); });
      const upd = () => p.el.classList.toggle('has-video', p.stream.getVideoTracks().some((t) => t.readyState === 'live' && !t.muted));
      e.track.onmute = upd; e.track.onunmute = upd; upd();
      p.el.querySelector('video').play().catch(() => {});
    };
    pc.onicecandidate = (e) => { if (e.candidate) send(name, 'ice', { candidate: e.candidate }); };
    pc.onconnectionstatechange = () => {
      if (pc.connectionState === 'connected') {
        p.connected = true; S.everConnected = true; ring(false); clearTimeout(S.noAnswer);
        status(S.peers.size > 1 ? `${S.peers.size + 1} people` : 'Connected'); callButtons();
      }
      if (pc.connectionState === 'failed') drop(name, 'lost the connection');
    };
    return p;
  }
  async function flush(p) {
    p.remoteSet = true;
    for (const c of p.pending.splice(0)) { try { await p.pc.addIceCandidate(new RTCIceCandidate(c)); } catch (_) {} }
  }
  function drop(name, why) {
    const p = S.peers.get(name); if (!p) return;
    try { p.pc?.close(); } catch (_) {}
    p.el.remove(); S.peers.delete(name); layout();
    if (why) status(`${name} ${why}`);
    if (S.room && !S.peers.size && S.everConnected) checkAlone();
  }
  async function checkAlone() {
    if (!S.room) return;
    try { S.room = await roomApi('heartbeat'); } catch (_) { return; }
    if (!S.room.joined.length && S.everConnected) hangUp('Everyone left');
  }

  // ---------------------------------------------------------------- media
  async function media(voice) {
    if (S.local) return S.local;
    S.local = await navigator.mediaDevices.getUserMedia(voice
      ? { audio: { echoCancellation: true, noiseSuppression: true } }
      : { video: { width: { ideal: 1280 }, height: { ideal: 720 } }, audio: { echoCancellation: true, noiseSuppression: true } });
    const me = q('[data-me]');
    me.hidden = !S.local.getVideoTracks().length;
    me.querySelector('video').srcObject = S.local;
    return S.local;
  }
  const mediaError = (err) => (err?.name === 'NotAllowedError' ? 'Allow the camera and microphone for this site to make calls.'
    : err?.name === 'NotFoundError' ? 'No camera or microphone was found.' : (err?.message || 'The call didn\'t go through.'));

  // ---------------------------------------------------------------- start / answer / leave
  async function call(names, { voice = false } = {}) {
    names = (Array.isArray(names) ? names : [names]).map((n) => String(n || '').trim()).filter((n) => n && n !== S.me);
    if (!S.me) { alert('Sign in first so the call can say who it\'s from.'); return; }
    if (!names.length) return;
    if (S.room || S.invite) { alert('You\'re already in a call.'); return; }
    S.voice = voice;
    header(names.join(', '), voice ? 'Voice call · ringing…' : 'Video call · ringing…');
    buttons([['leave', 'Cancel', 'no']]);
    try {
      await media(voice);
      S.room = await api('/api/calls/rooms', { invite: names, kind: voice ? 'voice' : 'video' });
      S.ignored.add(S.room.room);
      ring(true); heartbeatOn(); layout();
      S.noAnswer = setTimeout(() => { if (!S.everConnected) hangUp('No answer'); }, 45000);
    } catch (err) { reset(); alert(mediaError(err)); }
  }

  async function answer(audioOnly) {
    const inv = S.invite; if (!inv) return;
    clearTimeout(S.inviteTimer); ring(false); S.invite = null;
    S.voice = audioOnly || inv.payload?.kind === 'voice';
    header(inv.sender, 'Connecting…');
    buttons([['leave', 'Hang up', 'no']]);
    try {
      await media(S.voice);
      S.room = { room: inv.session_id };
      S.room = await roomApi('join');
      S.ignored.add(S.room.room);
      heartbeatOn();
      for (const name of S.room.joined) {                        // newcomer offers to everyone already there
        const p = await open(name);
        const offer = await p.pc.createOffer();
        await p.pc.setLocalDescription(offer);
        await send(name, 'offer', { sdp: offer.sdp, type: offer.type });
      }
      layout();
      if (!S.room.joined.length) hangUp('They already hung up');
    } catch (err) {
      const msg = err.status === 410 ? 'That call is over.' : mediaError(err);
      if (S.room) roomApi('leave').catch(() => {});
      reset(msg);
    }
  }

  async function decline(reason) {
    const inv = S.invite; if (!inv) return;
    clearTimeout(S.inviteTimer); ring(false); S.invite = null; S.ignored.add(inv.session_id);
    await api(`/api/calls/rooms/${encodeURIComponent(inv.session_id)}/decline`, { reason: reason || '' }).catch(() => {});
    reset();
  }

  async function hangUp(message) {
    if (S.room) { const room = S.room; S.room = null; await api(`/api/calls/rooms/${encodeURIComponent(room.room)}/leave`, {}).catch(() => {}); }
    reset(message);
  }

  function heartbeatOn() {
    clearInterval(S.hb);
    S.hb = setInterval(async () => {
      if (!S.room) return;
      try { S.room = await roomApi('heartbeat'); } catch (_) { return; }
      if (S.room.ended) { reset(S.everConnected ? 'Call ended' : 'No one could talk'); return; }
      for (const name of [...S.peers.keys()]) if (!S.room.joined.includes(name) && S.peers.get(name).connected) drop(name, 'left');
      layout();
    }, 5000);
  }

  function reset(message) {
    ring(false); clearTimeout(S.noAnswer); clearTimeout(S.inviteTimer); clearInterval(S.hb);
    for (const name of [...S.peers.keys()]) { const p = S.peers.get(name); try { p.pc?.close(); } catch (_) {} p.el.remove(); }
    S.peers.clear();
    S.local?.getTracks().forEach((t) => t.stop());
    S.local = null; S.room = null; S.invite = null; S.everConnected = false;
    q('[data-me]').hidden = true; q('[data-me] video').srcObject = null;
    if (message) { header(q('[data-title]').textContent, message); q('[data-bar]').innerHTML = ''; setTimeout(() => { if (!S.room && !S.invite) wrap.hidden = true; }, 2000); }
    else wrap.hidden = true;
  }

  // ---------------------------------------------------------------- signals
  async function handle(sig) {
    const type = String(sig.signal_type || ''), room = String(sig.session_id || ''), from = sig.sender;
    if (!room.startsWith('room_')) return;                         // old one-to-one calls (pages from before this update)
    if (type === 'invite') {
      if (S.ignored.has(room) || S.invite?.session_id === room) return;
      if (S.room || S.invite) {                                    // already on a call: they hear you're busy
        S.ignored.add(room);
        api(`/api/calls/rooms/${encodeURIComponent(room)}/decline`, { reason: 'busy' }).catch(() => {});
        return;
      }
      S.invite = sig;
      const others = (sig.payload?.people || []).filter((p) => p !== S.me && p !== from);
      const voice = sig.payload?.kind === 'voice';
      header(from, `${voice ? 'Voice' : 'Video'} call${others.length ? ` with ${others.join(', ')}` : ''}…`);
      buttons(voice ? [['decline', 'Decline', 'no'], ['answer', '📞 Answer', 'yes']]
                    : [['decline', 'Decline', 'no'], ['audio', '📞 Audio only'], ['answer', '📹 Answer', 'yes']]);
      ring(true);
      S.inviteTimer = setTimeout(() => { if (S.invite?.session_id === room) { S.ignored.add(room); reset(`Missed call from ${from}`); } }, 60000);
      document.dispatchEvent(new CustomEvent('familycall:incoming', { detail: { from, room } }));
      if (S.autoAnswer === room) { S.autoAnswer = null; answer(false); }      // answered from the phone's ringing notification
      return;
    }
    if (type === 'room-end') {
      if (S.invite?.session_id === room) { S.ignored.add(room); reset(`Missed call from ${from}`); }
      return;
    }
    if (!S.room || S.room.room !== room) return;
    if (type === 'offer') {
      const p = await open(from);
      await p.pc.setRemoteDescription(new RTCSessionDescription({ type: 'offer', sdp: sig.payload?.sdp || '' }));
      await flush(p);
      const ans = await p.pc.createAnswer();
      await p.pc.setLocalDescription(ans);
      await send(from, 'answer', { sdp: ans.sdp, type: ans.type });
      ring(false); clearTimeout(S.noAnswer);
    } else if (type === 'answer') {
      const p = S.peers.get(from);
      if (p?.pc && !p.remoteSet) { await p.pc.setRemoteDescription(new RTCSessionDescription({ type: 'answer', sdp: sig.payload?.sdp || '' })); await flush(p); }
    } else if (type === 'ice' && sig.payload?.candidate) {
      const p = peer(from);
      if (p.pc && p.remoteSet) { try { await p.pc.addIceCandidate(new RTCIceCandidate(sig.payload.candidate)); } catch (_) {} }
      else p.pending.push(sig.payload.candidate);
    } else if (type === 'end') {
      drop(from, 'left');
    } else if (type === 'decline') {
      status(sig.payload?.reason === 'busy' ? `${from} is on another call` : `${from} can't talk right now`);
      if (S.room) { S.room.declined = [...(S.room.declined || []), from]; layout(); }
      if (!S.everConnected) checkEnded();
    }
  }
  async function checkEnded() {
    try { S.room = await roomApi('heartbeat'); } catch (_) { return; }
    if (S.room.ended) reset('No one could talk right now');
  }

  async function poll() {
    if (!S.me || S.busy) return;
    if (S.quiet && !S.room && !S.invite) return;            // another screen in this app answers calls (see listen)
    S.busy = true;
    try {
      const d = await api(`/api/calls/signals?member=${encodeURIComponent(S.me)}&after_id=${S.cursor}`);
      for (const row of d.items || []) {
        S.cursor = Math.max(S.cursor, Number(row.id || 0));
        try { await handle(row); } catch (_) { /* one bad signal mustn't stop the rest */ }
      }
      try { localStorage.setItem(cursorKey(S.me), String(S.cursor)); } catch (_) {}
    } catch (_) { /* offline for a moment */ }
    S.busy = false;
  }

  // ---------------------------------------------------------------- choosing people
  let family = null;
  async function pick({ voice = false, adding = false } = {}) {
    if (!S.me) { alert('Sign in first so the call can say who it\'s from.'); return; }
    try { family = family || (await api('/api/calls/family')).family || []; } catch (err) { alert(err.message); return; }
    const already = new Set(S.room?.people || []);
    const list = family.filter((n) => !already.has(n));
    const room = adding ? Math.max(0, (S.room?.max || 6) - (S.room?.people?.length || 1)) : (S.room?.max || 6) - 1;
    const box = document.createElement('div');
    box.className = 'fc-pick';
    box.innerHTML = `<div class="box" role="dialog" aria-modal="true" aria-label="Who to call"><h3>${adding ? 'Add to this call' : 'Who do you want to call?'}</h3>
      <p>Pick one person or a few (up to ${room}).</p>
      <div class="ppl">${list.map((n) => `<button type="button" data-n="${esc(n)}" aria-pressed="false">${esc(n)}</button>`).join('') || '<span>No one else to call.</span>'}</div>
      <div class="acts"><button type="button" class="cancel" data-x>Cancel</button>${adding ? '<button type="button" class="go" data-go disabled>➕ Ring them</button>'
        : '<button type="button" class="go voice" data-voice disabled>📞 Voice call</button><button type="button" class="go" data-go disabled>📹 Video call</button>'}</div></div>`;
    document.body.appendChild(box);
    const chosen = () => [...box.querySelectorAll('.ppl .on')].map((b) => b.dataset.n);
    const close = () => box.remove();
    box.addEventListener('click', async (e) => {
      const b = e.target.closest('button');
      if (e.target === box || b?.hasAttribute('data-x')) { close(); return; }
      if (b?.dataset.n) {
        if (!b.classList.contains('on') && chosen().length >= room) return;
        b.classList.toggle('on'); b.setAttribute('aria-pressed', String(b.classList.contains('on')));
        box.querySelectorAll('[data-go],[data-voice]').forEach((x) => { x.disabled = !chosen().length; });
        return;
      }
      if (b?.hasAttribute('data-go') || b?.hasAttribute('data-voice')) {
        const names = chosen(); close();
        if (adding) { try { S.room = await roomApi('invite', { invite: names }); layout(); status(`Ringing ${names.join(', ')}…`); callButtons(); } catch (err) { status(err.message); } }
        else call(names, { voice: b.hasAttribute('data-voice') || voice });
      }
    });
    box.addEventListener('keydown', (e) => { if (e.key === 'Escape') close(); });
    box.querySelector('.ppl button')?.focus();
  }

  wrap.addEventListener('click', (e) => {
    const act = e.target.closest('[data-act]')?.dataset.act; if (!act) return;
    if (act === 'answer') answer(false);
    else if (act === 'audio') answer(true);
    else if (act === 'decline') decline();
    else if (act === 'leave') { if (S.invite) decline(); else hangUp(); }
    else if (act === 'add') pick({ adding: true });
    else if (act === 'mute' || act === 'cam') {
      const tracks = act === 'mute' ? S.local?.getAudioTracks() : S.local?.getVideoTracks();
      const on = (tracks || []).some((t) => t.enabled);
      (tracks || []).forEach((t) => { t.enabled = !on; });
      callButtons();
    }
  });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !wrap.hidden && S.room && !document.querySelector('.fc-pick')) hangUp(); });
  window.addEventListener('pagehide', () => {
    if (S.room) navigator.sendBeacon?.(`/api/calls/rooms/${encodeURIComponent(S.room.room)}/leave`, new Blob(['{}'], { type: 'application/json' }));
  });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });

  function init({ me } = {}) {
    me = String(me || '').trim();
    if (/^(administrator|admin|guest)$/i.test(me)) me = '';
    if (me === S.me && S.timer) return;
    S.me = me; S.ignored.clear(); family = null;
    // Mavae Android app: the Mavae tab answers calls; its other tabs (Messages, Hub, Fitness) only make them.
    if (S.quiet === undefined) S.quiet = /MavaeApp\//.test(navigator.userAgent) && !location.pathname.startsWith('/mavae/app');
    try { S.cursor = Number(localStorage.getItem(cursorKey(me)) || 0) || 0; } catch (_) { S.cursor = 0; }
    clearInterval(S.timer);
    if (me) { poll(); S.timer = setInterval(poll, 1500); }
  }

  // The Mavae Android app rang while closed and the person tapped Answer: pick up as soon as the invite shows here.
  function answerWhenRinging(room) {
    room = String(room || '');
    if (!room) return;
    if (S.invite?.session_id === room) { answer(false); return; }
    S.autoAnswer = room; S.ignored.delete(room);
    S.cursor = 0; poll();                                          // read the pending invite again, even if this page saw it
    setTimeout(() => { if (S.autoAnswer === room) S.autoAnswer = null; }, 60000);
  }

  // In the Mavae Android app every tab is a Home Hub page; only the Mavae tab listens for calls, so a call
  // doesn't ring four times. The others can still start calls (and take part in them).
  function listen(on) {
    S.quiet = !on;
    if (on) poll();
  }

  window.FamilyCall = { init, call, pick, answerWhenRinging, listen, get me() { return S.me; }, get inCall() { return !!(S.room || S.invite); } };
})();
