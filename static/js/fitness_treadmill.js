/* Fitness → 🏃 Treadmill: iFit-style workouts for the ProForm 705 CST.
   A library of workouts scaled to your paces, and a full-screen player: scenic route video,
   your TV/movies, or just Coach Mavae; the workout profile; live numbers; and, when Chrome is
   connected to the treadmill over Bluetooth (static/js/ifit_ble.js), automatic speed and incline
   changes with a 10-second spoken warning. Without the connection it tells you what to press.
   Your own speed changes are remembered and your paces follow them.
   Safety: the belt is only ever started from the console, with the safety key clipped on. */
(() => {
  const F = window.FitnessPage; if (!F) return;
  const $ = (id) => document.getElementById(id);
  const { api, toast, esc } = F;
  const voice = () => window.FitnessVoice || { say() {}, on: false, toggle() { return false; } };
  const member = () => F.member();
  const qs = () => (member() ? `?member=${encodeURIComponent(member())}` : '');
  const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
  const ZC = { warm: '#64748b', steady: '#22c55e', push: '#f97316', sprint: '#ef4444', recover: '#3b82f6', cool: '#64748b' };
  const ZN = { warm: 'Warm-up', steady: 'Steady', push: 'Push', sprint: 'Sprint', recover: 'Recover', cool: 'Cool-down' };
  const T = { lib: null, w: null, seg: 0, segT: 0, el: 0, run: false, dist: 0, tm: null, live: null, hr: null, bpm: 0, zoneSec: 0, hrSum: 0, hrN: 0, hrMax: 0,
    over: {}, overrides: [], mode: localStorage.getItem('tm-video') || 'scenic', scenic: localStorage.getItem('tm-scenic') || '', timer: null, mileAt: null, warned: -1, cruiseT: 0 };

  const css = document.createElement('style');
  css.textContent = `
  .tm-lib { display: grid; grid-template-columns: repeat(auto-fill, minmax(14rem, 1fr)); gap: .6rem; margin-top: .7rem; }
  .tm-w { background: #0f1424; border: 1px solid rgba(148,163,184,.15); border-radius: .9rem; padding: .7rem .8rem; text-align: left; color: #e2e8f0; font: inherit; cursor: pointer; }
  .tm-w:hover { border-color: #f97316; }
  .tm-w b { display: block; } .tm-w small { color: #94a3b8; font-size: .78rem; line-height: 1.4; display: block; margin-top: .2rem; }
  .tm-w svg { width: 100%; height: 34px; display: block; margin-top: .45rem; }
  .tm-tag { font-size: .68rem; font-weight: 800; letter-spacing: .08em; color: #f97316; }
  .tm-paces { display: flex; flex-wrap: wrap; gap: .5rem; align-items: end; margin-top: .7rem; font-size: .8rem; }
  .tm-paces label { display: grid; gap: .15rem; color: #94a3b8; }
  .tm-paces input { width: 4.4rem; background: #0b1020; border: 1px solid rgba(148,163,184,.25); color: #f8fafc; border-radius: .5rem; padding: .35rem .45rem; font: inherit; }
  #tmSheet .fx-sheet { max-width: 72rem; width: calc(100% - 1.4rem); }
  .tm-top { display: flex; flex-wrap: wrap; justify-content: space-between; gap: .5rem; align-items: center; }
  .tm-top .tools { display: flex; gap: .35rem; flex-wrap: wrap; }
  .tm-safe { font-size: .78rem; color: #fbbf24; background: rgba(251,191,36,.1); border: 1px solid rgba(251,191,36,.35); border-radius: .6rem; padding: .4rem .6rem; margin: .5rem 0; }
  .tm-main { display: flex; flex-wrap: wrap; gap: .8rem; margin-top: .5rem; }
  .tm-video { flex: 999 1 34rem; min-width: 0; position: relative; background: #000; border-radius: 1rem; aspect-ratio: 16/9; overflow: hidden; display: grid; place-items: center; }
  .tm-video iframe, .tm-video .tvx, .tm-video .tvx video { width: 100%; height: 100%; border: 0; display: block; }
  .tm-video .tvx { margin: 0; border-radius: 0; } .tm-video .tvx .tv-bar { display: none; }
  .tm-ov { position: absolute; background: rgba(7,11,22,.82); border-radius: .8rem; padding: .5rem .8rem; pointer-events: none; }
  .tm-ov .k { font-size: .7rem; font-weight: 800; letter-spacing: .1em; }
  .tm-ov .v { font-size: 1.6rem; font-weight: 800; color: #f8fafc; line-height: 1.1; }
  .tm-cue { position: absolute; left: .8rem; right: .8rem; bottom: .8rem; background: rgba(27,20,64,.9); border-radius: .8rem; padding: .55rem .8rem; font-size: .95rem; color: #f8fafc; pointer-events: none; }
  .tm-side { flex: 1 1 17rem; display: grid; grid-template-columns: repeat(2, minmax(0,1fr)); gap: .5rem; align-content: start; }
  .tm-st { background: #0f1424; border: 1px solid rgba(148,163,184,.15); border-radius: .8rem; padding: .5rem .7rem; }
  .tm-st small { display: block; font-size: .68rem; font-weight: 800; color: #94a3b8; letter-spacing: .06em; }
  .tm-st b { font-size: 1.45rem; color: #f8fafc; font-variant-numeric: tabular-nums; }
  .tm-ctl { grid-column: 1 / -1; display: grid; grid-template-columns: repeat(2, minmax(0,1fr)); gap: .35rem; }
  .tm-ctl button { min-height: 2.8rem; }
  .tm-prof { margin-top: .7rem; background: #0f1424; border-radius: .9rem; padding: .6rem .7rem; }
  .tm-prof svg { width: 100%; height: auto; display: block; }
  .tm-modes { display: flex; gap: .3rem; flex-wrap: wrap; margin-top: .5rem; }
  .tm-track { position: absolute; inset: 0; background: #0b3d1f; box-sizing: border-box; padding: 3.8rem .6rem 3.6rem; }
  .tm-track svg { width: 100%; height: 100%; display: block; }
  .tm-scenic .btn.on, .tm-modes button.on { background: #22d3ee; color: #0b1020; border-color: #22d3ee; }
  .tm-scenic { display: flex; flex-wrap: wrap; gap: .4rem; align-items: center; margin-top: .4rem; font-size: .82rem; }
  .tm-scenic select, .tm-scenic input { background: #0b1020; border: 1px solid rgba(148,163,184,.25); color: #f8fafc; border-radius: .5rem; padding: .35rem .45rem; font: inherit; }`;
  document.head.appendChild(css);

  // ---------------------------------------------------------------- dashboard card
  function spark(w, h = 34) {
    const total = w.segments.reduce((a, s) => a + s.secs, 0), maxM = Math.max(...w.segments.map((s) => s.mph)) || 1;
    let x = 0;
    return `<svg viewBox="0 0 300 ${h}" preserveAspectRatio="none" aria-hidden="true">${w.segments.map((s) => {
      const wd = (s.secs / total) * 300, ht = Math.max(4, (s.mph / maxM) * (h - 4)) + (s.incline / 12) * 6;
      const r = `<rect x="${x.toFixed(1)}" y="${(h - Math.min(h, ht)).toFixed(1)}" width="${Math.max(1, wd - 1).toFixed(1)}" height="${Math.min(h, ht).toFixed(1)}" fill="${ZC[s.zone]}" rx="2"/>`;
      x += wd; return r;
    }).join('')}</svg>`;
  }
  async function loadLib() {
    const card = $('treadCard'); if (!card) return;
    try { T.lib = await api(`/api/fitness/treadmill${qs()}`); } catch (_) { return; }
    card.hidden = false;
    const p = T.lib.paces, tests = T.lib.mile_tests;
    card.innerHTML = `<h2>🏃 Treadmill workouts <small>ProForm 705 CST · ${window.IFitTreadmill?.supported ? 'Bluetooth ready in this browser' : 'open in Chrome on an Android tablet or laptop for auto speed and incline'}</small></h2>
      <div class="tm-lib">${T.lib.workouts.map((w, i) => `<button type="button" class="tm-w" data-tw="${i}"><span class="tm-tag">${esc(w.tag.toUpperCase())} · ${w.minutes} MIN${w.target_min ? ` · ${w.target_min} HARD` : ''}</span><b>${esc(w.title)}</b><small>${esc(w.about)}</small>${spark(w)}</button>`).join('')}</div>
      <details style="margin-top:.6rem"><summary class="muted" style="cursor:pointer">Your paces (mph) · workouts scale to these, and they learn from your speed changes</summary>
        <div class="tm-paces">${[['walk', 'Walk'], ['steady', 'Steady'], ['push', 'Push'], ['sprint', 'Sprint'], ['incline', 'Base incline %']].map(([k, l]) => `<label>${l}<input type="number" step="0.1" min="0" max="12" data-pace="${k}" value="${p[k]}"></label>`).join('')}
        <button class="btn sm" type="button" id="tmPaceSave">Save paces</button></div></details>
      ${tests.length ? `<p class="muted" style="font-size:.8rem;margin:.5rem 0 0">1-mile walk tests: ${tests.slice(-5).map((t) => `${t.day.slice(5)} ${mmss(t.seconds)}`).join(' · ')}</p>` : ''}`;
    card.querySelectorAll('[data-tw]').forEach((b) => { b.onclick = () => open(T.lib.workouts[Number(b.dataset.tw)]); });
    $('tmPaceSave').onclick = async () => {
      const body = { member: member() }; card.querySelectorAll('[data-pace]').forEach((i) => { body[i.dataset.pace] = Number(i.value); });
      try { await api('/api/fitness/treadmill/paces', { method: 'POST', body: JSON.stringify(body) }); toast('Paces saved. Workouts now use them.'); loadLib(); } catch (err) { toast(err.message); }
    };
  }

  // ---------------------------------------------------------------- the player
  const sheet = document.createElement('div');
  sheet.className = 'fx-scrim'; sheet.id = 'tmSheet'; sheet.hidden = true;
  sheet.innerHTML = '<div class="fx-sheet" role="dialog" aria-label="Treadmill workout"><div id="tmBody"></div></div>';
  document.body.appendChild(sheet);

  const segs = () => T.w.segments;
  const seg = () => segs()[T.seg];
  const target = () => { const s = seg(); const o = T.over[T.seg] || { mph: 0, incline: 0 }; return { mph: Math.round((s.mph + o.mph) * 10) / 10, incline: Math.max(0, s.incline + o.incline) }; };
  const totalSecs = () => segs().reduce((a, s) => a + s.secs, 0);

  async function open(w) {
    if (typeof w === 'string') {                   // from a plan day: find the workout by name
      if (!T.lib) await loadLib();
      const name = w.toLowerCase();
      w = T.lib?.workouts.find((x) => x.id === w)            // a plan's library id (e.g. "ladder20")
        || T.lib?.workouts.find((x) => name.includes(x.title.toLowerCase().split(' ')[0].toLowerCase()) || name.includes(x.title.toLowerCase())) || T.lib?.workouts[0];
      if (!w) return;
    }
    Object.assign(T, { w, seg: 0, segT: 0, el: 0, run: false, dist: 0, zoneSec: 0, hrSum: 0, hrN: 0, hrMax: 0, over: {}, overrides: [], mileAt: null, warned: -1, laps: [], lapAt: 0, goalHit: false, runAt: 0 });
    if (w.track) T.mode = 'track';
    sheet.hidden = false;
    paint();
    say(`${w.title}. ${w.about} Clip the safety key on and start the belt on the console when you're ready, then press Start here.`);
  }

  function say(text) { const el = $('tmCue'); if (el) el.textContent = text; voice().say(text); }

  // ---------------------------------------------------------------- the virtual track
  // A 400 m Olympic track (84.39 m straights, 36.5 m inside radius, 8 lanes of 1.22 m), run
  // counter-clockwise from the finish line. Your distance moves the runner round lane 1.
  const TRK = { S: 84.39, R: 36.5, LANE: 1.22, scale: 4.6 };
  TRK.r1 = TRK.R + 0.3;                                         // the running line in lane 1 measures 400 m
  function trackPos(m) {
    const { S, r1 } = TRK, C = Math.PI * r1, d = ((m % 400) + 400) % 400;
    if (d < C) { const a = Math.PI / 2 - d / r1; return [S / 2 + r1 * Math.cos(a), r1 * Math.sin(a)]; }
    if (d < C + S) return [S / 2 - (d - C), -r1];
    if (d < 2 * C + S) { const a = -Math.PI / 2 - (d - C - S) / r1; return [-S / 2 + r1 * Math.cos(a), r1 * Math.sin(a)]; }
    return [-S / 2 + (d - 2 * C - S), r1];
  }
  function oval(r) { const h = TRK.S / 2; return `M${h},${r} A${r},${r} 0 0 0 ${h},${-r} L${-h},${-r} A${r},${r} 0 0 0 ${-h},${r} Z`; }
  function trackHtml() {
    const { R, LANE, S, scale } = TRK, out = R + 8 * LANE, k = scale;
    const W = (S + 2 * out + 8) * k, H = (2 * out + 8) * k;
    const lanes = Array.from({ length: 9 }, (_, n) => `<path d="${oval(R + n * LANE)}" fill="none" stroke="#fff" stroke-width="${n === 0 || n === 8 ? 0.35 : 0.12}" opacity=".9"/>`).join('');
    return `<div class="tm-track"><svg viewBox="${-W / 2 / k} ${-H / 2 / k} ${W / k} ${H / k}" role="img" aria-label="Virtual 400 metre track showing your position and laps">
      <path d="${oval(out + 3)}" fill="#14532d"/>
      <path d="${oval(out)} ${oval(R)}" fill="#b4432a" fill-rule="evenodd"/>
      <path d="${oval(R)}" fill="#166534"/><path d="${oval(R - 10)}" fill="#15803d" opacity=".55"/>
      ${lanes}
      <line x1="${S / 2}" y1="${R}" x2="${S / 2}" y2="${out}" stroke="#fff" stroke-width="0.6"/>
      <text x="${S / 2 + 1}" y="${out + 2.6}" font-size="2.2" fill="#e2e8f0" font-weight="700">FINISH</text>
      ${Array.from({ length: 8 }, (_, n) => `<text x="${S / 2 - 4}" y="${R + (n + 0.75) * LANE}" font-size="0.9" fill="#fff" opacity=".8">${n + 1}</text>`).join('')}
      <path id="trkLap" d="${oval(TRK.r1)}" pathLength="400" fill="none" stroke="#facc15" stroke-width="0.7" stroke-linecap="round" stroke-dasharray="0 400" opacity=".95"/>
      <circle id="trkMe" r="1.6" cx="${S / 2}" cy="${TRK.r1}" fill="#22d3ee" stroke="#0b1020" stroke-width="0.5"/>
      <text x="0" y="-9" text-anchor="middle" font-size="4.2" font-weight="800" fill="#f8fafc" id="trkLaps">LAP 1</text>
      <text x="0" y="-1" text-anchor="middle" font-size="7.5" font-weight="900" fill="#f8fafc" id="trkMeters">0 m</text>
      <text x="0" y="6" text-anchor="middle" font-size="2.6" fill="#d9f99d" id="trkSplit">lap time 0:00</text>
      <text x="0" y="11" text-anchor="middle" font-size="2.3" fill="#cbd5e1" id="trkLast"></text>
    </svg></div>`;
  }
  function paintTrack() {
    const m = T.dist * 1609.344, me = $('trkMe'); if (!me) return;
    const [x, y] = trackPos(m);
    me.setAttribute('cx', x.toFixed(2)); me.setAttribute('cy', y.toFixed(2));
    $('trkLap').setAttribute('stroke-dasharray', `${(m % 400).toFixed(1)} 400`);
    $('trkLaps').textContent = `LAP ${T.laps.length + 1}`;
    $('trkMeters').textContent = `${Math.round(m).toLocaleString()} m`;
    $('trkSplit').textContent = `lap time ${mmss(T.el - (T.lapAt || 0))}`;
    const best = T.laps.length ? Math.min(...T.laps) : null;
    $('trkLast').textContent = T.laps.length ? `last ${mmss(T.laps[T.laps.length - 1])} · best ${mmss(best)} · ${T.laps.length} lap${T.laps.length === 1 ? '' : 's'}` : '400 m a lap · lane 1';
  }
  function countLaps() {
    const done = Math.floor((T.dist * 1609.344) / 400);
    while (T.laps.length < done) {
      const t = T.el - (T.lapAt || 0); T.laps.push(t); T.lapAt = T.el;
      const best = Math.min(...T.laps);
      say(`Lap ${T.laps.length}: ${Math.floor(t / 60)} minutes ${t % 60} seconds${T.laps.length > 1 && t === best ? '. Your fastest lap!' : '.'}`);
    }
  }

  function videoHtml() {
    if (T.mode === 'track') return trackHtml();
    if (T.mode === 'scenic') {
      const pick = T.scenic || T.lib?.scenic?.[0]?.id;
      return pick ? `<iframe src="https://www.youtube.com/embed/${esc(pick)}?autoplay=1&mute=1&loop=1&playlist=${esc(pick)}&controls=0&rel=0&playsinline=1&origin=${encodeURIComponent(location.origin)}" title="Scenic route" referrerpolicy="strict-origin-when-cross-origin" allow="autoplay; encrypted-media; picture-in-picture" allowfullscreen></iframe>`
        : '<p class="muted" style="padding:1rem;text-align:center">Add a scenic route below: paste a YouTube link to any treadmill walking or running route video (search YouTube for “treadmill virtual walk 4K”).</p>';
    }
    if (T.mode === 'tv') return '<div id="tmTv" style="width:100%;height:100%;display:grid;place-items:center"><button class="btn" type="button" id="tmPickTv">📺 Pick a channel, movie or show</button></div>';
    return `<div style="text-align:center"><div style="font-size:4rem;font-weight:800;color:#f8fafc" id="tmBig">${(T.live?.mph ?? target().mph).toFixed(1)}</div><div class="muted">mph${T.live ? '' : ' (target)'} · Coach Mavae only</div></div>`;
  }

  function paint() {
    const w = T.w, sc = T.lib?.scenic || [];
    $('tmBody').innerHTML = `<div class="tm-top"><div><div class="tm-tag">${esc(w.tag.toUpperCase())} · ${w.minutes} MIN</div><h3 style="margin:.15rem 0 0">${esc(w.title)}</h3></div>
      <div class="tools"><button class="btn sm" type="button" id="tmConn">${T.tm ? `🔗 ${esc(T.tm.info.model)}` : '🔗 Connect treadmill'}</button><button class="btn sm" type="button" id="tmHrBtn">${T.hr ? '❤️ Strap on' : '❤️ Heart-rate strap'}</button>
        <button class="btn sm" type="button" id="tmVoice">${voice().on ? '🔊 Voice on' : '🔇 Voice off'}</button><button class="btn sm" type="button" id="tmClose">Close</button></div></div>
      <div class="tm-safe">Safety: clip the safety key to your clothes and start the belt on the console. Coach Mavae then changes speed and incline for you${T.tm ? '' : ' (or tells you what to press if the treadmill isn’t connected)'}. Pull the key or press Stop anytime.</div>
      <div class="tm-modes"><button class="btn sm ${T.mode === 'track' ? 'on' : ''}" type="button" data-vm="track">🏟️ Track</button><button class="btn sm ${T.mode === 'scenic' ? 'on' : ''}" type="button" data-vm="scenic">🌄 Scenic route</button><button class="btn sm ${T.mode === 'tv' ? 'on' : ''}" type="button" data-vm="tv">📺 TV &amp; movies</button><button class="btn sm ${T.mode === 'coach' ? 'on' : ''}" type="button" data-vm="coach">🎯 Coach only</button></div>
      ${w.track ? `<div class="tm-scenic"><span class="muted">Run until</span>${[[0, 'I stop'], [1609.344, '1 mile'], [3218.7, '2 miles'], [5000, '5K'], [10000, '10K']].map(([m, l]) => `<button class="btn sm ${(T.goalM || 0) === m ? 'on' : ''}" type="button" data-goal="${m}">${l}</button>`).join('')}<span class="muted">${T.goalM ? `${Math.ceil(T.goalM / 400 * 4) / 4} laps` : 'open run · laps counted'}</span></div>` : ''}
      ${T.mode === 'scenic' ? `<div class="tm-scenic">${sc.length ? `<label class="muted">Route <select id="tmRoute">${sc.map((x) => `<option value="${esc(x.id)}" ${x.id === (T.scenic || sc[0].id) ? 'selected' : ''}>${esc(x.title)}</option>`).join('')}</select></label>` : ''}
        <input id="tmUrl" placeholder="Paste a YouTube route link" style="flex:1 1 14rem"><input id="tmUrlName" placeholder="Name (optional)" style="width:9rem"><button class="btn sm" type="button" id="tmAddRoute">Add route</button></div>` : ''}
      <div class="tm-main"><div class="tm-video" id="tmVideo">${videoHtml()}
          <div class="tm-ov" style="left:.8rem;top:.8rem"><div class="k" id="tmSegK" style="color:${ZC[seg().zone]}">${esc(ZN[seg().zone].toUpperCase())} · ${mmss(seg().secs)} LEFT</div><div class="v" id="tmSegV">${target().mph} mph · ${target().incline}%</div></div>
          <div class="tm-ov" style="right:.8rem;top:.8rem;text-align:right" id="tmNextBox"></div>
          <div class="tm-cue" id="tmCue"></div></div>
        <aside class="tm-side">
          <div class="tm-st"><small>TIME</small><b id="tmTime">0:00</b><small style="font-weight:600">of ${mmss(totalSecs())}</small></div>
          <div class="tm-st"><small>DISTANCE</small><b id="tmDist">0.00</b><small style="font-weight:600">miles</small></div>
          <div class="tm-st"><small>SPEED · INCLINE</small><b id="tmNow">–</b><small style="font-weight:600" id="tmNowSrc">${T.tm ? 'from the treadmill' : 'set it on the console'}</small></div>
          <div class="tm-st"><small>HEART RATE</small><b id="tmHr">–</b><small style="font-weight:600" id="tmZone">${T.hr ? '' : 'connect a strap for zones'}</small></div>
          <div class="tm-st" style="grid-column:1/-1"><small>TARGET ZONE MINUTES</small><b id="tmTz" style="color:#f97316">0</b> <small style="display:inline;font-weight:600">goal ${T.lib?.zones?.goal_min || 12} · ${T.lib?.zones?.target_from || ''}+ bpm</small></div>
          <div class="tm-ctl"><button class="btn" type="button" data-adj="mph" data-d="-0.2" aria-label="Speed down">Speed −</button><button class="btn" type="button" data-adj="mph" data-d="0.2" aria-label="Speed up">Speed +</button>
            <button class="btn" type="button" data-adj="incline" data-d="-0.5" aria-label="Incline down">Incline −</button><button class="btn" type="button" data-adj="incline" data-d="0.5" aria-label="Incline up">Incline +</button>
            <button class="btn go" type="button" id="tmGo">${T.run ? '⏸ Pause' : '▶ Start'}</button><button class="btn" type="button" id="tmSkip">⏭ Next segment</button>
            <button class="btn" type="button" id="tmStop" style="grid-column:1/-1;background:#ef4444;color:#fff;border-color:#ef4444">■ Stop belt &amp; end</button></div>
          <p class="muted" style="grid-column:1/-1;font-size:.75rem;margin:0">Your changes hold until the next segment, and your paces learn from them.</p>
        </aside></div>
      <div class="tm-prof" id="tmProf">${profile()}</div>`;
    paintNext();
    if (T.mode === 'tv') mountTv();
    if (T.mode === 'track') paintTrack();
  }

  function profile() {
    const S = segs(), total = totalSecs(), W = 1000, H = 120, maxM = Math.max(...S.map((s) => s.mph)) * 1.1;
    let x = 0, bars = '', inc = [];
    S.forEach((s, i) => {
      const w = (s.secs / total) * W, h = (s.mph / maxM) * (H - 20);
      bars += `<rect x="${x.toFixed(1)}" y="${(H - h).toFixed(1)}" width="${Math.max(1, w - 1.5).toFixed(1)}" height="${h.toFixed(1)}" fill="${ZC[s.zone]}" opacity="${i < T.seg ? 0.35 : i === T.seg ? 1 : 0.7}" rx="2"/>`;
      inc.push(`${x.toFixed(1)},${(H - 6 - (s.incline / 12) * (H - 30)).toFixed(1)}`, `${(x + w).toFixed(1)},${(H - 6 - (s.incline / 12) * (H - 30)).toFixed(1)}`);
      x += w;
    });
    const at = (T.el / total) * W;
    return `<svg viewBox="0 0 ${W} ${H + 14}" role="img" aria-label="Workout profile: speed bars coloured by zone, incline line, your position"><g>${bars}</g>
      <polyline points="${inc.join(' ')}" fill="none" stroke="#a78bfa" stroke-width="2.2"/>
      <line x1="${at.toFixed(1)}" x2="${at.toFixed(1)}" y1="0" y2="${H}" stroke="#fff" stroke-width="2"/><text x="${Math.min(W - 70, at + 6).toFixed(1)}" y="12" font-size="12" fill="#fff" font-weight="700">${mmss(T.el)}</text>
      <text x="0" y="${H + 12}" font-size="11" fill="#94a3b8">bars = speed (colour = zone) · purple line = incline</text></svg>`;
  }
  function paintNext() {
    const n = segs()[T.seg + 1], box = $('tmNextBox');
    if (box) box.innerHTML = n ? `<div class="k" style="color:#94a3b8">NEXT · ${esc(ZN[n.zone].toUpperCase())} ${mmss(n.secs)}</div><div class="v" style="font-size:1.1rem;color:${ZC[n.zone]}">${n.mph} mph · ${n.incline}%</div>` : '<div class="k" style="color:#94a3b8">LAST SEGMENT</div>';
  }

  async function mountTv() {
    const box = $('tmTv'); if (!box) return;
    if (window.FitnessTV?.playing?.()) { box.innerHTML = ''; window.FitnessTV.mount(box); }
    const btn = $('tmPickTv'); if (btn) btn.onclick = () => { sheet.hidden = true; T.waitingTv = true; window.FitnessMusic?.open('tv'); };
  }
  // Coming back from the TV picker: the player moves into the treadmill screen.
  document.addEventListener('click', (e) => {
    if (!T.waitingTv || !e.target.closest('#musicSheet [data-close], #musicSheet') || !$('musicSheet')?.hidden) return;
    setTimeout(() => { if (T.waitingTv && $('musicSheet').hidden) { T.waitingTv = false; sheet.hidden = false; T.mode = 'tv'; paint(); } }, 50);
  }, true);

  // ---------------------------------------------------------------- driving the treadmill
  async function apply(why) {
    const t = target();
    if (T.tm) {
      try { await T.tm.setSpeed(t.mph); await T.tm.setIncline(t.incline); }
      catch (err) { toast(`Treadmill: ${err.message}`); }
    } else if (why) say(why);
    const v = $('tmSegV'); if (v) v.textContent = `${t.mph} mph · ${t.incline}%`;
  }

  function enterSegment(i) {
    if (i >= segs().length) return finish(true);
    T.seg = i; T.segT = 0; T.warned = -1;
    if (T.w.track && segs()[i]?.zone === 'steady') T.runAt = T.el;
    const s = seg();
    const t = target();
    say(`${s.label}. ${s.cue}${T.tm ? '' : ` Set ${t.mph} miles per hour, incline ${t.incline}.`}`);
    apply();
    if (T.w.distance_mi && s.zone === 'push') T.mileAt = { start: T.dist, t0: T.el };
    const k = $('tmSegK'); if (k) k.style.color = ZC[s.zone];
    paintNext(); $('tmProf').innerHTML = profile();
  }

  function tick() {
    if (!T.run) return;
    T.el++; T.segT++;
    const s = seg();
    const mph = T.live?.running ? T.live.mph : target().mph;
    T.dist += mph / 3600;
    const left = s.secs - T.segT;
    const n = segs()[T.seg + 1];
    if (left === 10 && n && T.warned !== T.seg) {
      T.warned = T.seg;
      const changes = [n.mph !== s.mph ? `speed ${n.mph > s.mph ? 'up' : 'down'} to ${n.mph}` : '', n.incline !== s.incline ? `incline to ${n.incline}%` : ''].filter(Boolean).join(' and ');
      say(`In 10 seconds: ${ZN[n.zone].toLowerCase()}${changes ? `, ${changes}` : ''}.`);
    }
    if (T.w.distance_mi && T.mileAt && T.dist - T.mileAt.start >= T.w.distance_mi) {
      T.mileTime = T.el - T.mileAt.t0; T.mileAt = null;
      say(`One mile in ${Math.floor(T.mileTime / 60)} minutes ${T.mileTime % 60} seconds. Test done!`);
      return enterSegment(T.seg + 1);
    }
    if (T.w.hr_zone && T.hr && T.bpm && T.tm && s.zone === 'steady' && ++T.cruiseT % 20 === 0) {
      const z = T.lib.zones.zones.find((x) => x.n === T.w.hr_zone);
      if (T.bpm > z.bpm_hi) { T.over[T.seg] = { ...(T.over[T.seg] || { incline: 0 }), mph: (T.over[T.seg]?.mph || 0) - 0.1 }; apply(); }
      else if (T.bpm < z.bpm_lo) { T.over[T.seg] = { ...(T.over[T.seg] || { incline: 0 }), mph: (T.over[T.seg]?.mph || 0) + 0.1 }; apply(); }
    }
    if (T.hr && T.bpm) {
      T.hrSum += T.bpm; T.hrN++; T.hrMax = Math.max(T.hrMax, T.bpm);
      if (T.bpm >= T.lib.zones.target_from) { T.zoneSec++; if (T.zoneSec === 60 * T.lib.zones.goal_min) say(`${T.lib.zones.goal_min} Target Zone minutes. You did it!`); }
      $('tmTz').textContent = Math.floor(T.zoneSec / 60);
    }
    countLaps();
    if (T.w.track && T.goalM && !T.goalHit && T.dist * 1609.344 >= T.goalM && seg().zone === 'steady') {
      T.goalHit = true; say(`That's your ${T.goalM >= 5000 ? `${T.goalM / 1000}K` : `${Math.round(T.goalM / 1609.344)} mile${T.goalM > 2000 ? 's' : ''}`} in ${mmss(T.el - (T.runAt || 0))}. Cool-down time.`);
      return enterSegment(T.seg + 1);
    }
    if (T.mode === 'track') paintTrack();
    $('tmTime').textContent = mmss(T.el); $('tmDist').textContent = T.dist.toFixed(2);
    const big = $('tmBig'); if (big && !T.live) big.textContent = target().mph.toFixed(1);
    $('tmSegK').textContent = `${ZN[s.zone].toUpperCase()} · ${mmss(Math.max(0, left))} LEFT`;
    if (T.el % 5 === 0) $('tmProf').innerHTML = profile();
    if (left <= 0) {
      const o = T.over[T.seg];
      if (o && o.mph) T.overrides.push({ zone: s.zone, mph_delta: o.mph });
      enterSegment(T.seg + 1);
    }
  }

  async function finish(completed) {
    T.run = false; clearInterval(T.timer);
    if (T.tm) { try { await T.tm.setSpeed(T.lib.paces.walk); await T.tm.setIncline(0); } catch (_) {} }
    if (T.el < 60) { say('Workout stopped.'); return; }
    let r;
    try {
      r = await api('/api/fitness/treadmill/done', { method: 'POST', body: JSON.stringify({ member: member(), title: T.w.title, kind: T.w.kind, seconds: T.el,
        distance_mi: Math.round(T.dist * 100) / 100, avg_hr: T.hrN ? Math.round(T.hrSum / T.hrN) : undefined, max_hr: T.hrMax || undefined,
        zone_min: T.hr ? Math.round(T.zoneSec / 6) / 10 : undefined, overrides: T.overrides, mile_time_s: T.mileTime || undefined }) });
    } catch (err) { toast(err.message); return; }
    say(`${completed ? 'Workout complete!' : 'Workout ended.'} ${r.message} Press stop on the console when you're ready.`);
    $('tmGo').disabled = true;
    T.lastId = r.workout_id;
    F.reload();
  }

  sheet.addEventListener('click', async (e) => {
    const t = e.target;
    if (t.closest('#tmClose')) { if (T.run && !confirm('End this workout? It will be saved.')) return; if (T.run) await finish(false); close(); return; }
    const gl = t.closest('[data-goal]');
    if (gl) { T.goalM = Number(gl.dataset.goal) || 0; paint(); return; }
    const vm = t.closest('[data-vm]');
    if (vm) { T.mode = vm.dataset.vm; localStorage.setItem('tm-video', T.mode); paint(); return; }
    if (t.closest('#tmAddRoute')) {
      try { const r = await api('/api/fitness/treadmill/scenic', { method: 'POST', body: JSON.stringify({ member: member(), url: $('tmUrl').value, title: $('tmUrlName').value }) });
        T.lib.scenic = r.scenic; T.scenic = r.scenic[r.scenic.length - 1].id; localStorage.setItem('tm-scenic', T.scenic); paint(); } catch (err) { toast(err.message); }
      return;
    }
    if (t.closest('#tmVoice')) { t.closest('#tmVoice').textContent = voice().toggle() ? '🔊 Voice on' : '🔇 Voice off'; return; }
    if (t.closest('#tmConn')) return connect();
    if (t.closest('#tmHrBtn')) return strap();
    if (t.closest('#tmGo')) {
      T.run = !T.run;
      t.closest('#tmGo').textContent = T.run ? '⏸ Pause' : '▶ Resume';
      if (T.run && T.el === 0) enterSegment(0);
      else say(T.run ? 'Back at it.' : 'Paused. Slow the belt on the console if you need to.');
      clearInterval(T.timer); if (T.run) T.timer = setInterval(tick, 1000);
      return;
    }
    if (t.closest('#tmSkip')) { if (T.run || T.el) enterSegment(T.seg + 1); return; }
    if (t.closest('#tmStop')) {
      if (T.tm) { try { await T.tm.pause(); } catch (_) {} }
      await finish(false); return;
    }
    const adj = t.closest('[data-adj]');
    if (adj) {
      const o = T.over[T.seg] || (T.over[T.seg] = { mph: 0, incline: 0 });
      o[adj.dataset.adj] = Math.round((o[adj.dataset.adj] + Number(adj.dataset.d)) * 10) / 10;
      const lim = T.lib.limits, tt = target();
      if (tt.mph > lim.mph) o.mph -= tt.mph - lim.mph;
      if (tt.incline > lim.incline) o.incline -= tt.incline - lim.incline;
      apply(T.tm ? '' : `Set ${target().mph} mph, incline ${target().incline}% on the console.`);
    }
  });
  sheet.addEventListener('change', (e) => { if (e.target.id === 'tmRoute') { T.scenic = e.target.value; localStorage.setItem('tm-scenic', T.scenic); paint(); } });

  async function connect() {
    if (T.tm) return;
    if (T.tmRead) { try { T.tmRead.disconnect(); } catch (_) {} T.tmRead = null; }
    if (!window.IFitTreadmill?.supported) { toast('Bluetooth needs Chrome on an Android tablet or a laptop near the treadmill (iPhone and iPad browsers can’t do it).'); return; }
    const btn = $('tmConn');
    try {
      const tm = new window.IFitTreadmill();
      tm.onData((d) => {
        if (d.disconnected) { T.tm = null; toast('Treadmill disconnected. Speed and incline are manual now.'); $('tmConn').textContent = '🔗 Reconnect treadmill'; return; }
        T.live = d;
        const el = $('tmNow'); if (el) el.textContent = `${d.mph} · ${d.incline}%`;
        const src = $('tmNowSrc'); if (src) src.textContent = d.running ? 'from the treadmill' : `treadmill: ${d.mode}`;
        const big = $('tmBig'); if (big) big.textContent = d.mph.toFixed(1);
        if (!T.hr && d.pulse) { T.bpm = d.pulse; $('tmHr').textContent = d.pulse; }
      });
      await tm.connect((m) => { btn.textContent = `🔗 ${m}`; }, { codes: T.lib?.activation_code ? [T.lib.activation_code] : [] });
      if (tm.info.controllable) {
        T.tm = tm; T.tmRead = null;
        btn.textContent = `🔗 ${tm.info.model}`;
        toast(`Connected to your ${tm.info.model}. Start the belt on the console, then press Start.`);
        if (T.run) apply();
      } else {
        T.tmRead = tm;                 // live speed, incline and heart rate still come in; Mavae says what to press
        btn.textContent = '🔗 Connected (read-only)';
        showDiag(tm);
      }
      sendDiag(tm);
    } catch (err) { if (err.name !== 'NotFoundError') toast(err.message); btn.textContent = '🔗 Connect treadmill'; }
  }
  // When the treadmill won't hand over control: what it said, to copy to Claude / the handoff.
  function showDiag(tm) {
    let box = $('tmDiag');
    if (!box) { box = document.createElement('div'); box.id = 'tmDiag'; box.className = 'tm-safe'; $('tmBody').querySelector('.tm-safe').after(box); }
    box.style.color = '#e2e8f0';
    box.innerHTML = `<b>Connected read-only.</b> The treadmill shows its speed, incline and pulse here, but it didn't accept any of the ${tm.diag.filter((l) => /: (treadmill said no|the treadmill did not answer)/.test(l)).length} activation codes, so set speed and incline on the console (Mavae tells you when).
      <div style="margin-top:.5rem">Your treadmill needs its own unlock code, which the iFit app sends when it connects. Once you have it (Claude can pull it from an Android Bluetooth log), paste it here:</div>
      <div style="display:flex;gap:.4rem;flex-wrap:wrap;margin-top:.35rem"><input id="tmCode" placeholder="72-character activation code" autocomplete="off" spellcheck="false" value="${esc(T.lib?.activation_code || '')}" style="flex:1 1 20rem;background:#0b1020;border:1px solid rgba(148,163,184,.3);color:#f8fafc;border-radius:.5rem;padding:.4rem .5rem;font:inherit;font-family:ui-monospace,monospace;font-size:.78rem">
        <button class="btn sm go" type="button" id="tmCodeSave">Save &amp; reconnect</button></div>
      <details style="margin-top:.3rem"><summary style="cursor:pointer">Connection details</summary><pre style="white-space:pre-wrap;font-size:.72rem;max-height:12rem;overflow:auto;margin:.3rem 0">${esc(tm.diagnostics())}</pre>
      <button class="btn sm" type="button" id="tmDiagCopy">Copy details</button></details>`;
    $('tmCodeSave').onclick = async () => {
      try {
        await api('/api/fitness/treadmill/code', { method: 'POST', body: JSON.stringify({ member: member(), code: $('tmCode').value }) });
        T.lib.activation_code = $('tmCode').value.replace(/[^0-9a-f]/gi, '').toLowerCase();
        try { T.tmRead?.disconnect(); } catch (_) {} T.tmRead = null; T.tm = null;
        toast('Saved. Tap Connect treadmill again (Chrome asks you to pick it once more).');
        $('tmConn').textContent = '🔗 Connect treadmill';
      } catch (err) { toast(err.message); }
    };
    $('tmDiagCopy').onclick = () => navigator.clipboard?.writeText(tm.diagnostics()).then(() => toast('Copied. Paste it to Claude.'), () => toast('Select the text and copy it.'));
  }
  function sendDiag(tm) {
    api('/api/fitness/treadmill/diag', { method: 'POST', body: JSON.stringify({ member: member(), controllable: !!tm.info.controllable, text: tm.diagnostics() }) }).catch(() => {});
  }

  async function strap() {
    if (T.hr) return;
    try {
      T.hr = new window.HeartRateStrap();
      T.hr.onBpm((bpm) => {
        T.bpm = bpm; $('tmHr').textContent = bpm;
        const z = T.lib.zones.zones.find((x) => bpm >= x.bpm_lo && bpm < (x.n === 5 ? 999 : x.bpm_hi)) || T.lib.zones.zones[0];
        const el = $('tmZone'); if (el) { el.textContent = z.n >= 4 ? `${z.name} · Target Zone` : z.name; el.style.color = z.color; }
      });
      const name = await T.hr.connect();
      $('tmHrBtn').textContent = `❤️ ${name}`;
    } catch (err) { T.hr = null; if (err.name !== 'NotFoundError') toast(err.message); }
  }
  function close() {
    T.run = false; clearInterval(T.timer); sheet.hidden = true; window.Mavae?.hush?.();
    try { T.hr?.disconnect(); } catch (_) {} T.hr = null;
    if (window.FitnessTV?.playing?.()) window.FitnessTV.leave();
  }

  window.FitnessTreadmill = { open };
  document.addEventListener('fitness:action', (e) => { if (e.detail.what === 'treadmill') { $('treadCard')?.scrollIntoView({ behavior: 'smooth', block: 'start' }); if (!T.lib) loadLib(); } });
  document.addEventListener('fitness:loaded', () => { if (!T.lib) loadLib(); });
})();
