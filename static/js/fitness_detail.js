/* Fitness: tap any card for the story behind it (a chart over 7, 30 or 90 days, averages,
   best days, what the number means), and add your own lines to the motivation ticker. */
(() => {
  const F = window.FitnessPage; if (!F) return;
  const $ = (id) => document.getElementById(id);
  const { api, toast, esc } = F;
  const st = { metric: null, days: 30 };

  const css = document.createElement('style');
  css.textContent = `
  .dt-head { display: flex; justify-content: space-between; align-items: center; gap: .6rem; flex-wrap: wrap; }
  .dt-head h3 { margin: 0; }
  .dt-period { display: flex; gap: .3rem; }
  .dt-period button { background: #141a2b; border: 1px solid rgba(148,163,184,.2); color: #e2e8f0; border-radius: 999px; padding: .25rem .7rem; cursor: pointer; font: inherit; font-size: .82rem; }
  .dt-period button.on { background: #a3e635; color: #0b1020; border-color: #a3e635; font-weight: 800; }
  .dt-chart { width: 100%; height: 12.5rem; display: block; margin: .7rem 0 .2rem; }
  .dt-chart text { font-size: 11px; fill: #94a3b8; }
  .dt-legend { display: flex; gap: .8rem; flex-wrap: wrap; font-size: .78rem; color: #94a3b8; }
  .dt-legend i { display: inline-block; width: .7rem; height: .7rem; border-radius: .2rem; margin-right: .3rem; vertical-align: -1px; }
  .dt-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(7.5rem, 1fr)); gap: .5rem; margin: .7rem 0; }
  .dt-stats div { background: #141a2b; border-radius: .8rem; padding: .5rem .65rem; }
  .dt-stats small { display: block; color: #94a3b8; font-size: .7rem; text-transform: uppercase; letter-spacing: .05em; }
  .dt-stats b { font-size: 1.15rem; }
  .dt-about { background: #0f1424; border-left: 3px solid #a3e635; border-radius: .6rem; padding: .6rem .75rem; color: #cbd5e1; font-size: .9rem; line-height: 1.45; }
  .dt-sec { margin-top: .8rem; }
  .dt-sec h4 { margin: 0 0 .3rem; font-size: .9rem; color: #e2e8f0; }
  .dt-row { display: flex; justify-content: space-between; gap: 1rem; padding: .35rem 0; border-bottom: 1px solid rgba(148,163,184,.1); font-size: .88rem; }
  .dt-row span:first-child { color: #94a3b8; }
  .dt-row span:last-child { text-align: right; font-weight: 700; }
  .dt-media { margin: .7rem 0; border-radius: .9rem; overflow: hidden; background: #fff; display: grid; place-items: center; }
  .dt-yt { margin: .7rem 0 .3rem; border-radius: .9rem; overflow: hidden; background: #000; aspect-ratio: 16/9; }
  .dt-yt iframe, .dt-yt video { width: 100%; height: 100%; border: 0; display: block; background: #000; }
  .dt-ytbar { display: flex; flex-wrap: wrap; gap: .4rem; align-items: center; margin-bottom: .5rem; }
  .dt-ytbar small { flex: 1 1 12rem; color: #94a3b8; }
  .dt-ytform { display: flex; gap: .4rem; margin: .3rem 0 .6rem; }
  .dt-ytform input { flex: 1; min-width: 0; background: #0b1020; border: 1px solid rgba(148,163,184,.25); color: #f8fafc; border-radius: .5rem; padding: .45rem .55rem; font: inherit; }
  .dt-ytsetup { background: #0f1424; border-radius: .7rem; padding: .6rem .75rem; margin: .5rem 0; font-size: .85rem; color: #cbd5e1; }
  .dt-frames { position: relative; width: 100%; aspect-ratio: 4/3; max-height: 18rem; background: #fff; }
  .dt-frames img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; }
  .dt-frames img.b { animation: dtFlip 2.4s ease-in-out infinite; }
  .dt-frames .lab { position: absolute; left: .5rem; bottom: .5rem; background: rgba(15,23,42,.75); color: #fff; font-size: .72rem; font-weight: 700; padding: .15rem .45rem; border-radius: .4rem; }
  @keyframes dtFlip { 0%, 40% { opacity: 0; } 50%, 90% { opacity: 1; } 100% { opacity: 0; } }
  @media (prefers-reduced-motion: reduce) { .dt-frames img.b { animation: none; opacity: 0; } }
  .dt-steps { margin: .3rem 0 0; padding-left: 1.2rem; font-size: .88rem; line-height: 1.55; }
  .dt-steps li { margin-bottom: .25rem; }
  .dt-media img, .dt-media video { width: 100%; max-height: 18rem; object-fit: contain; display: block; }
  .dt-links { display: flex; gap: .5rem; flex-wrap: wrap; margin-top: .8rem; }
  .dt-note { color: #64748b; font-size: .75rem; margin-top: .8rem; }
  .qt-list { display: grid; gap: .35rem; margin-top: .6rem; max-height: 14rem; overflow-y: auto; }
  .qt-item { display: grid; grid-template-columns: 1fr auto; gap: .5rem; align-items: center; background: #141a2b; border-radius: .7rem; padding: .45rem .65rem; font-size: .88rem; }
  .qt-item button { background: none; border: 0; color: #64748b; cursor: pointer; }
`;
  document.head.appendChild(css);

  // ---------------------------------------------------------------- the detail sheet
  const sheet = document.createElement('div');
  sheet.className = 'fx-scrim'; sheet.id = 'detailSheet'; sheet.hidden = true;
  sheet.innerHTML = '<div class="fx-sheet" role="dialog" aria-label="Details"><div id="dtBody"></div><div class="foot"><button class="btn" type="button" data-close>Close</button><span id="dtFoot"></span></div></div>';
  document.body.appendChild(sheet);
  sheet.addEventListener('click', (e) => {
    if (e.target === sheet || e.target.closest('[data-close]')) sheet.hidden = true;
    const p = e.target.closest('[data-days]'); if (p) { st.days = Number(p.dataset.days); load(); }
    const ask = e.target.closest('[data-ask]'); if (ask) { sheet.hidden = true; const i = $('coachInput'); if (i) { i.value = ask.dataset.ask; i.form?.requestSubmit(); i.scrollIntoView({ behavior: 'smooth', block: 'center' }); } }
  });

  const num = (v, d = 0) => v == null || isNaN(v) ? '–' : Number(v).toLocaleString(undefined, { maximumFractionDigits: d });
  const dur = (m) => m == null ? '–' : `${Math.floor(m / 60)}h ${Math.round(m % 60)}m`;
  function show(v, fmt, unit) {
    if (v == null) return '–';
    const signed = fmt && fmt.endsWith('+'), base = signed ? fmt.slice(0, -1) : fmt;
    const s = base === 'duration' ? dur(Math.abs(v)) : num(Math.abs(v), Math.abs(v) < 10 && !Number.isInteger(v) ? 1 : 0);
    const sign = signed ? (v > 0 ? '+' : v < 0 ? '−' : '') : (v < 0 ? '−' : '');
    return `${sign}${s}${base === 'duration' || !unit ? '' : ` <small>${esc(unit)}</small>`}`;
  }

  // An in-app demo: a video if the library has one, else the start and finish photos taking turns.
  // Videos play inside the sheet. Through Piped when an admin has set it up and it answers (a plain
  // <video>, no YouTube page at all); otherwise YouTube's regular player with origin + a referrer
  // (youtube-nocookie without them made YouTube ask "Sign in to confirm you're not a bot").
  const ytIframe = (id, auto) => `<iframe src="https://www.youtube.com/embed/${encodeURIComponent(id)}?rel=0&playsinline=1&origin=${encodeURIComponent(location.origin)}${auto ? '&autoplay=1&mute=1' : ''}" title="How-to video" referrerpolicy="strict-origin-when-cross-origin" allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowfullscreen></iframe>`;
  const ytFrame = (id, auto) => `<div class="dt-yt" data-ytid="${esc(id)}" data-auto="${auto ? 1 : 0}"></div>`;
  async function ytMount(root) {
    for (const box of [...(root || document).querySelectorAll('[data-ytid]:not([data-ready])')]) {
      box.dataset.ready = '1';
      const id = box.dataset.ytid, auto = box.dataset.auto === '1';
      let p = null;
      try { p = (await api(`/api/fitness/howto-video/play?id=${encodeURIComponent(id)}`)).piped; } catch (_) { /* YouTube's player */ }
      const v = document.createElement('video');
      const src = p?.src || (p?.hls && v.canPlayType('application/vnd.apple.mpegurl') ? p.hls : '');
      if (!src) { box.innerHTML = ytIframe(id, auto); continue; }
      Object.assign(v, { src, controls: true, playsInline: true, muted: auto, autoplay: auto, preload: 'metadata' });
      if (p.poster) v.poster = p.poster;
      v.onerror = () => { box.innerHTML = ytIframe(id, auto); };          // Piped couldn't fetch it: YouTube instead
      box.replaceChildren(v);
    }
  }
  window.FitnessYouTube = { frame: ytFrame, mount: ytMount };

  function ytTools(m) {
    if (!m.youtube_name) return '';
    const v = m.youtube;
    return `<div class="dt-ytbar">${v ? `<small>${v.title ? `${esc(v.title)}${v.channel ? ` · ${esc(v.channel)}` : ''}` : 'Video picked by the family'}</small>` : ''}
        ${v?.more ? '<button class="btn sm" type="button" data-ytnext>↻ Another video</button>' : ''}
        <button class="btn sm" type="button" data-ytpaste>${v ? 'Use a different video' : '＋ Add a YouTube video'}</button>
        ${m.youtube_admin ? '<button class="btn sm" type="button" data-ytsrc>⚙ Video source</button>' : ''}</div>
      ${m.youtube_admin ? `<form class="dt-ytsetup" data-ytsrcform hidden><b>Play videos through Piped</b><br>Piped streams the video itself, so YouTube's player (and its “not a bot” check) isn't used. YouTube blocks most public Piped servers; one running at home works best. Leave empty to use YouTube's player.
        <div class="dt-ytform" style="margin-bottom:0"><input type="url" placeholder="Piped API address, e.g. https://pipedapi.example.com" aria-label="Piped API address"><button class="btn go sm" type="submit">Save</button></div><small class="muted" data-ytsrcnote></small></form>` : ''}
      <form class="dt-ytform" data-ytform hidden><input type="url" inputmode="url" placeholder="Paste a YouTube link" aria-label="YouTube link" required><button class="btn go sm" type="submit">Save</button></form>
      ${m.youtube_setup ? `<form class="dt-ytsetup" data-ytkey><b>Find form videos automatically</b><br>Paste a free YouTube Data API key (Google Cloud console → APIs &amp; Services → enable “YouTube Data API v3” → Credentials → Create API key). It's stored encrypted on the Hub and never sent to anyone's browser.
        <div class="dt-ytform" style="margin-bottom:0"><input type="password" autocomplete="off" placeholder="YouTube API key" aria-label="YouTube API key" required><button class="btn go sm" type="submit">Save key</button></div></form>` : ''}`;
  }

  function demo(d) {
    const m = d.media || {};
    if (m.youtube) return ytFrame(m.youtube.id, true) + ytTools(m);
    const tools = ytTools(m);
    if (m.video) return tools + `<div class="dt-media"><video src="${esc(m.video)}" controls playsinline loop muted autoplay ${m.image || m.frames?.[0] ? `poster="${esc(m.image || m.frames[0])}"` : ''}></video></div>`;
    if (m.frames?.length === 2) return tools + `<div class="dt-media"><div class="dt-frames" role="img" aria-label="${esc(d.title)}: start and finish positions"><img src="${esc(m.frames[0])}" alt=""><img class="b" src="${esc(m.frames[1])}" alt=""><span class="lab">start ⇄ finish</span></div></div>`;
    const one = m.image || m.frames?.[0];
    return tools + (one ? `<div class="dt-media"><img src="${esc(one)}" alt="${esc(d.title)}"></div>` : '');
  }

  function chart(d) {
    const W = 640, H = 200, L = 44, R = 8, T = 10, B = 24;
    const pts = d.series || [], stack = d.stack?.series;
    if (!pts.length && !stack) return '';
    const totals = stack ? stack.map((s) => s.values.reduce((a, b) => a + b, 0)) : pts.map((p) => p.value);
    const vals = totals.filter((v) => v != null);
    if (!vals.length) return '<p class="muted" style="margin:.7rem 0">No readings in this period yet.</p>';
    let lo = d.chart === 'line' ? Math.min(...vals, d.goal ?? Infinity) : 0, hi = Math.max(...vals, d.goal ?? -Infinity);
    if (d.fmt === 'onoff') { lo = 0; hi = 1; }
    if (hi === lo) hi = lo + 1;
    const pad = (hi - lo) * (d.chart === 'line' ? 0.12 : 0.06); hi += pad; if (d.chart === 'line') lo -= pad;
    const n = (stack || pts).length, bw = (W - L - R) / n;
    const x = (i) => L + (d.chart === 'line' && n > 1 ? i * (W - L - R) / (n - 1) : (i + 0.5) * bw);
    const y = (v) => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
    const lab = (v) => d.fmt === 'duration' ? `${Math.round(v / 60)}h` : d.fmt === 'onoff' ? '' : (Math.abs(v) >= 1000 ? `${(v / 1000).toFixed(1)}k` : num(v, v < 10 ? 1 : 0));
    let g = '';
    [lo, (lo + hi) / 2, hi].forEach((v) => { g += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="rgba(148,163,184,.12)"/><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${lab(v)}</text>`; });
    if (stack) {
      stack.forEach((s, i) => { let acc = 0; s.values.forEach((v, k) => { if (!v) return; g += `<rect x="${x(i) - bw * 0.35}" y="${y(acc + v)}" width="${bw * 0.7}" height="${Math.max(0, y(acc) - y(acc + v))}" fill="${d.stack.colors[k]}" rx="2"/>`; acc += v; }); });
    } else if (d.chart === 'line') {
      const p = pts.map((q, i) => q.value != null ? [x(i), y(q.value)] : null).filter(Boolean);
      if (p.length > 1) g += `<polyline fill="none" stroke="#22d3ee" stroke-width="2.5" points="${p.map((q) => q.join(',')).join(' ')}"/>`;
      g += p.map((q) => `<circle cx="${q[0]}" cy="${q[1]}" r="3" fill="#22d3ee"/>`).join('');
    } else {
      pts.forEach((q, i) => { if (q.value == null) return; const hit = d.goal != null && q.value >= d.goal;
        g += `<rect x="${x(i) - bw * 0.35}" y="${y(Math.max(q.value, lo))}" width="${bw * 0.7}" height="${Math.max(1, y(lo) - y(Math.max(q.value, lo)))}" rx="2" fill="${d.fmt === 'onoff' ? '#a3e635' : hit ? '#a3e635' : '#22d3ee'}"/>`; });
    }
    if (d.goal != null && d.fmt !== 'onoff') g += `<line x1="${L}" x2="${W - R}" y1="${y(d.goal)}" y2="${y(d.goal)}" stroke="#facc15" stroke-dasharray="5 4"/><text x="${W - R}" y="${y(d.goal) - 4}" text-anchor="end" style="fill:#facc15">goal ${lab(d.goal)}</text>`;
    const step = Math.max(1, Math.ceil(n / 7));
    (stack || pts).forEach((q, i) => { if (i % step === 0 || i === n - 1) g += `<text x="${x(i)}" y="${H - 6}" text-anchor="middle">${new Date(q.day + 'T12:00').toLocaleDateString([], { month: 'short', day: 'numeric' })}</text>`; });
    const legend = stack ? `<div class="dt-legend">${d.stack.labels.map((l, i) => `<span><i style="background:${d.stack.colors[i]}"></i>${esc(l)}</span>`).join('')}</div>` : '';
    return `<svg class="dt-chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="${esc(d.title)} chart">${g}</svg>${legend}`;
  }

  async function load() {
    $('dtBody').innerHTML = '<p class="muted">Loading…</p>';
    const who = F.member(), viewer = F.data()?.viewer;
    const q = new URLSearchParams({ metric: st.metric, days: st.days }); if (who && who !== viewer) q.set('member', who);
    let d;
    try { d = await api(`/api/fitness/detail?${q}`); } catch (err) { $('dtBody').innerHTML = `<p class="muted">${esc(err.message)}</p>`; return; }
    const timeless = !d.series?.length && !d.stack;
    $('dtBody').innerHTML = `<div class="dt-head"><h3>${d.icon || ''} ${esc(d.title)}</h3>${timeless ? '' : `<div class="dt-period">${[7, 30, 90].map((n) => `<button type="button" data-days="${n}" class="${st.days === n ? 'on' : ''}">${n} days</button>`).join('')}</div>`}</div>
      ${chart(d)}
      ${demo(d)}
      ${d.steps?.length ? `<div class="dt-sec"><h4>How to do it</h4><ol class="dt-steps">${d.steps.map((t) => `<li>${esc(t)}</li>`).join('')}</ol></div>` : ''}
      ${d.cues?.length ? `<div class="dt-sec"><h4>Coach Mavae's cues</h4><ul class="dt-steps">${d.cues.map((t) => `<li>${esc(t)}</li>`).join('')}</ul></div>` : ''}
      ${d.say ? `<div class="dt-links"><button class="btn sm" type="button" data-say>🔊 Read it to me</button></div>` : ''}
      ${d.stats?.length ? `<div class="dt-stats">${d.stats.map(([l, v, f]) => `<div><small>${esc(l)}</small><b>${show(v, f || d.fmt, f === 'count' && d.fmt !== 'duration' ? d.unit : '')}</b></div>`).join('')}</div>` : ''}
      ${d.about ? `<div class="dt-about">${esc(d.about)}</div>` : ''}
      ${(d.sections || []).map((s) => `<div class="dt-sec"><h4>${esc(s.title)}</h4>${s.rows.map(([a, b]) => `<div class="dt-row"><span>${esc(a)}</span><span>${esc(b)}</span></div>`).join('')}</div>`).join('')}
      ${(d.links || []).length ? `<div class="dt-links">${d.links.map((l) => `<a class="btn go sm" href="${esc(l.url)}" target="_blank" rel="noopener" style="text-decoration:none">${esc(l.label)}</a>`).join('')}</div>` : ''}
      ${d.credit ? `<p class="dt-note">${esc(d.credit)}</p>` : ''}
      ${d.about ? `<p class="dt-note">${esc(d.disclaimer || '')}</p>` : ''}`;
    const body = $('dtBody'), ytName = d.media?.youtube_name;
    const ytPost = async (b) => { try { await api('/api/fitness/howto-video', { method: 'POST', body: JSON.stringify({ name: ytName, ...b }) }); load(); } catch (err) { toast(err.message); } };
    body.querySelector('[data-ytnext]')?.addEventListener('click', () => ytPost({ another: true }));
    body.querySelector('[data-ytpaste]')?.addEventListener('click', () => { const f = body.querySelector('[data-ytform]'); f.hidden = !f.hidden; if (!f.hidden) f.querySelector('input').focus(); });
    body.querySelector('[data-ytform]')?.addEventListener('submit', (e) => { e.preventDefault(); ytPost({ url: e.target.querySelector('input').value }); });
    body.querySelector('[data-ytkey]')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const input = e.target.querySelector('input');
      try { await api('/api/fitness/youtube-key', { method: 'POST', body: JSON.stringify({ key: input.value.trim() }) }); input.value = ''; toast('Saved. Finding a video…'); load(); } catch (err) { toast(err.message); }
    });
    body.querySelector('[data-ytsrc]')?.addEventListener('click', async () => {
      const f = body.querySelector('[data-ytsrcform]'); f.hidden = !f.hidden; if (f.hidden) return;
      try { const r = await api('/api/fitness/youtube-key'); f.querySelector('input').value = r.piped || '';
        f.querySelector('[data-ytsrcnote]').textContent = `YouTube API key: ${r.configured ? 'saved' : 'not set'}${r.piped_from_env ? ' · Piped address comes from the server settings' : ''}`; } catch (_) {}
      f.querySelector('input').focus();
    });
    body.querySelector('[data-ytsrcform]')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      try { await api('/api/fitness/youtube-key', { method: 'POST', body: JSON.stringify({ piped: e.target.querySelector('input').value.trim() }) }); toast('Saved.'); load(); } catch (err) { toast(err.message); }
    });
    ytMount(body);
    const sayBtn = $('dtBody').querySelector('[data-say]');
    if (sayBtn) sayBtn.onclick = () => { if (window.Mavae?.say) window.Mavae.say(d.say); else if (window.speechSynthesis) window.speechSynthesis.speak(new SpeechSynthesisUtterance(d.say)); };   // asked for, so it speaks even with workout voice off
    const ask = d.ask || `Look at my ${d.title.toLowerCase()} for the last ${st.days} days. What should I do?`;
    $('dtFoot').innerHTML = d.title ? `<button class="btn hot" type="button" data-ask="${esc(ask)}">💬 Ask Coach Mavae about this</button>` : '';
  }

  function open(metric) { st.metric = metric; sheet.hidden = false; load(); }

  document.addEventListener('click', (e) => {
    const card = e.target.closest('[data-metric]');
    if (!card || !card.closest('.fx, .fx-sheet')) return;
    const inner = e.target.closest('button, a, input, select, textarea, label');
    if (inner && inner !== card) return;            // a button inside a card does its own thing
    open(card.dataset.metric);
  });
  document.addEventListener('keydown', (e) => { if (e.key === 'Enter' && e.target.matches?.('.fx [data-metric]')) open(e.target.dataset.metric); });
  window.FitnessDetail = { open };

  // ---------------------------------------------------------------- your own motivation
  const qs = document.createElement('div');
  qs.className = 'fx-scrim'; qs.id = 'quoteSheet'; qs.hidden = true;
  qs.innerHTML = `<div class="fx-sheet" role="dialog" aria-label="Add to the ticker"><h3>Add to the ticker</h3>
    <p class="sub">A line that gets you going, or a personal message for someone in the family. It rolls by at the top of their Fitness page. Family wins (workouts, records, goals) show up there on their own.</p>
    <label>Who sees it <select id="qtTo"><option value="everyone">👪 Everyone in the family</option><option value="me">🔒 Just me</option></select></label>
    <label style="margin-top:.5rem"><span id="qtTextLabel">Quote</span> <textarea id="qtText" maxlength="300" rows="2" placeholder="e.g. Nobody who ever gave their best regretted it."></textarea></label>
    <label style="margin-top:.5rem" id="qtByBox">Who said it (optional) <input id="qtBy" maxlength="80" placeholder="e.g. Grandpa, Coach Dana, me"></label>
    <div class="qt-list" id="qtList"></div>
    <div class="foot"><button class="btn" type="button" data-close>Close</button><button class="btn go" type="button" id="qtSave">＋ Add it</button></div></div>`;
  document.body.appendChild(qs);
  qs.addEventListener('click', async (e) => {
    if (e.target === qs || e.target.closest('[data-close]')) qs.hidden = true;
    const del = e.target.closest('[data-del]');
    if (del) { try { paintMine(await api('/api/fitness/quotes', { method: 'POST', body: JSON.stringify({ delete: Number(del.dataset.del) }) })); F.reload(); } catch (err) { toast(err.message); } }
  });
  function paintMine(r) {
    const sel = $('qtTo'), keep = sel.value;
    sel.innerHTML = '<option value="everyone">👪 Everyone in the family</option><option value="me">🔒 Just me</option>'
      + (r.family || []).map((n) => `<option value="${esc(n)}">💌 A message for ${esc(n.split(' ')[0])}</option>`).join('');
    sel.value = [...sel.options].some((o) => o.value === keep) ? keep : 'everyone';
    $('qtList').innerHTML = r.mine.length ? `<small class="muted">Yours (${r.mine.length})</small>` + r.mine.map((q) => `<div class="qt-item"><span>${q.to ? `<small class="muted">💌 to ${esc(q.to.split(' ')[0])}:</small> ` : ''}“${esc(q.text)}”${q.by ? ` <small class="muted">— ${esc(q.by)}</small>` : ''}${!q.to && !q.shared ? ' <small class="muted">🔒 just you</small>' : ''}</span><button type="button" data-del="${q.id}" aria-label="Remove">✕</button></div>`).join('') : '';
  }
  const toChanged = () => { const msg = !['everyone', 'me'].includes($('qtTo').value);
    $('qtTextLabel').textContent = msg ? 'Your message' : 'Quote'; $('qtByBox').hidden = msg;
    $('qtText').placeholder = msg ? `e.g. So proud of you this week. Crush that run today!` : 'e.g. Nobody who ever gave their best regretted it.'; };
  qs.addEventListener('change', (e) => { if (e.target.id === 'qtTo') toChanged(); });
  $('qtSave').onclick = async () => {
    try { const r = await api('/api/fitness/quotes', { method: 'POST', body: JSON.stringify({ text: $('qtText').value, author: ['everyone', 'me'].includes($('qtTo').value) ? $('qtBy').value : '', to: $('qtTo').value }) });
      const to = $('qtTo').value; $('qtText').value = ''; $('qtBy').value = ''; paintMine(r);
      toast(['everyone', 'me'].includes(to) ? 'Added to the ticker 🔥' : `Sent! It rolls across ${to.split(' ')[0]}'s ticker 💌`); F.reload(); }
    catch (err) { toast(err.message); }
  };
  const add = $('tkAdd');
  if (add) add.onclick = async () => { qs.hidden = false; try { paintMine(await api('/api/fitness/quotes')); } catch (_) {} setTimeout(() => $('qtText').focus(), 50); };
  // Tap the ticker on a phone to pause or resume it.
  const tk = $('ticker'); if (tk) $('tkView').addEventListener('click', () => tk.classList.toggle('paused'));
})();
