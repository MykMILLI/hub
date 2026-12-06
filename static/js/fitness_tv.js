/* Fitness → 📺 TV, inside the Music & TV pop-up: Live channels, Movies, Shows (show → season →
   episode) and MILLITOP TV's video playlists, with a queue (⏮ ⏭, shuffle).

   One <video> element lives for the whole visit. It sits in the pop-up while that is open; close
   the pop-up (or press 📌) and it docks onto the dashboard: a column beside the cards on wide
   screens (the cards reflow around it), a floating mini player on phones. ⧉ pops it out into the
   browser's picture-in-picture window, so you can watch from any tab while you work out. */
(() => {
  const F = window.FitnessPage; if (!F) return;
  const $ = (id) => document.getElementById(id);
  const { api, toast, esc } = F;
  const tv = { mode: 'live', q: '', group: '', game: null, key: null, now: null, queue: [], qi: -1, show: null, season: null, hls: null, ts: null, docked: false };

  const css = document.createElement('style');
  css.textContent = `
  .tvx { background: #000; border-radius: .9rem; overflow: hidden; margin-bottom: .6rem; }
  .tvx video { width: 100%; aspect-ratio: 16/9; display: block; background: #000; }
  .tvx .tv-bar { display: flex; justify-content: space-between; align-items: center; gap: .4rem; padding: .4rem .55rem; background: #0f1424; }
  .tvx .tv-bar .t { min-width: 0; }
  .tvx .tv-bar .t b, .tvx .tv-bar .t small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .tvx .tv-bar .t b { font-size: .9rem; } .tvx .tv-bar .t small { color: #94a3b8; font-size: .72rem; }
  .tvx .acts { display: flex; gap: .1rem; flex-shrink: 0; }
  .tvx .acts button, .tvx .acts a { background: none; border: 0; color: #e2e8f0; font-size: 1.05rem; cursor: pointer; padding: .25rem .35rem; border-radius: .4rem; text-decoration: none; line-height: 1; }
  .tvx .acts button:hover, .tvx .acts a:hover { background: #1e293b; }
  .tv-modes { display: flex; gap: .3rem; flex-wrap: wrap; margin: .2rem 0 .5rem; }
  .tv-modes button { background: #141a2b; border: 1px solid rgba(148,163,184,.2); color: #e2e8f0; border-radius: .6rem; padding: .35rem .75rem; cursor: pointer; font: inherit; font-size: .86rem; font-weight: 700; }
  .tv-modes button.on { background: #22d3ee; color: #0b1020; border-color: #22d3ee; }
  .tv-upnext { font-size: .78rem; color: #94a3b8; margin: -.2rem 0 .5rem; display: flex; gap: .4rem; align-items: center; flex-wrap: wrap; }
  .tv-upnext b { color: #e2e8f0; }
  .posters { display: grid; grid-template-columns: repeat(auto-fill, minmax(7.2rem, 1fr)); gap: .55rem; margin-top: .5rem; max-height: 24rem; overflow-y: auto; }
  .pst { background: #141a2b; border: 1px solid transparent; border-radius: .7rem; overflow: hidden; cursor: pointer; text-align: left; color: #e2e8f0; font: inherit; padding: 0; }
  .pst:hover, .pst.on { border-color: rgba(34,211,238,.6); }
  .pst img, .pst .ph { width: 100%; aspect-ratio: 2/3; object-fit: cover; display: grid; place-items: center; font-size: 2rem; background: linear-gradient(135deg,#1e293b,#312e81); }
  .pst b { display: block; font-size: .76rem; padding: .3rem .4rem 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .pst small { display: block; font-size: .66rem; color: #94a3b8; padding: 0 .4rem .35rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .show-head { display: grid; grid-template-columns: 5rem 1fr; gap: .8rem; align-items: center; margin: .3rem 0 .5rem; }
  .show-head img, .show-head .ph { width: 5rem; aspect-ratio: 2/3; object-fit: cover; border-radius: .5rem; background: #1e293b; display: grid; place-items: center; font-size: 1.8rem; }
  .show-head h4 { margin: 0 0 .3rem; font-size: 1.05rem; }
  .show-head .btns { display: flex; gap: .35rem; flex-wrap: wrap; }
  .eps { display: grid; gap: .2rem; max-height: 20rem; overflow-y: auto; margin-top: .4rem; }
  .ep { display: grid; grid-template-columns: 3.2rem 1fr auto; gap: .5rem; align-items: center; padding: .35rem .45rem; border-radius: .55rem; cursor: pointer; background: #0f1424; font-size: .84rem; }
  .ep:hover, .ep.on { background: #1e293b; }
  .ep .n { color: #22d3ee; font-weight: 800; font-size: .76rem; }
  .ep .t { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .pl-row { display: grid; grid-template-columns: 1fr auto; gap: .5rem; align-items: center; background: #141a2b; border-radius: .8rem; padding: .55rem .7rem; margin-top: .45rem; }
  .pl-row small { color: #94a3b8; display: block; }
  .pl-row .btns { display: flex; gap: .3rem; }
  .linkish.back { margin: .2rem 0 .3rem; }
  /* the dock: a column beside the dashboard cards, or a mini player on small screens */
  .fx.tv-docked { display: grid; grid-template-columns: minmax(0, 1fr) clamp(19rem, 30vw, 30rem); column-gap: 1rem; align-items: start; }
  .fx.tv-docked > * { grid-column: 1; }
  .fx.tv-docked > .tv-dock { grid-column: 2; grid-row: 1 / span 60; position: sticky; top: .8rem; }
  .tv-dock { animation: tvIn .45s ease both; }
  .tv-dock .tvx { margin: 0; box-shadow: 0 12px 40px rgba(0,0,0,.45); border: 1px solid rgba(34,211,238,.35); }
  .tv-dock[hidden] { display: none; }
  @keyframes tvIn { from { opacity: 0; transform: translateY(8px) scale(.97); } to { opacity: 1; transform: none; } }
  /* with the TV docked the dashboard column is narrower: stack the hero and halve the stat rows */
  .fx.tv-docked .g-hero, .fx.tv-docked .g-2 { grid-template-columns: 1fr; }
  .fx.tv-docked .g-stats { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  /* phones and narrow windows: a floating mini player (lives on <body>, so nothing clips it) */
  .tv-dock.float { position: fixed; left: .7rem; bottom: 5.2rem; width: min(22rem, 64vw); z-index: 85; }
  .tv-dock.float .tvx .acts { flex-wrap: wrap; justify-content: flex-end; }`;
  document.head.appendChild(css);

  // ---------------------------------------------------------------- the one player
  const box = document.createElement('div');
  box.className = 'tvx';
  box.innerHTML = `<video controls playsinline></video><div class="tv-bar"><div class="t"><b id="tvTitle"></b><small id="tvSub"></small></div>
    <span class="acts"><button type="button" id="tvPrev" title="Previous" hidden>⏮</button><button type="button" id="tvNext" title="Next" hidden>⏭</button>
    <button type="button" id="tvPip" title="Picture in picture: keep watching in a small window">⧉</button>
    <button type="button" id="tvDockBtn" title="Dock it on the dashboard">📌</button><button type="button" id="tvBig" title="Open the TV pop-up">⤢</button>
    <button type="button" id="tvFs" title="Full screen">⛶</button><a id="tvOpen" target="_blank" rel="noopener" title="Open in MILLITOP TV">↗</a>
    <button type="button" id="tvStop" title="Stop">✕</button></span></div>`;
  const video = box.querySelector('video');
  const pb = (id) => box.querySelector(`#${id}`);
  const dock = document.createElement('aside');
  dock.className = 'tv-dock'; dock.hidden = true; dock.setAttribute('aria-label', 'TV');
  const fx = $('fx');
  if (fx) fx.prepend(dock);
  const playing = () => !!tv.now;

  function teardown() {
    try { tv.hls?.destroy(); } catch (_) {} try { tv.ts?.destroy(); } catch (_) {}
    tv.hls = tv.ts = null; video.pause(); video.removeAttribute('src'); video.load();
  }
  function stop() {
    teardown(); tv.now = null; tv.key = null; tv.queue = []; tv.qi = -1;
    if (document.pictureInPictureElement === video) document.exitPictureInPicture().catch(() => {});
    box.remove(); undock(); paintMarks();
  }
  function placeInPane() { const slot = $('tvSlot'); if (slot && playing()) { slot.appendChild(box); undock(); } }
  const narrow = window.matchMedia('(max-width: 1000px)');
  function dockIt() {
    if (!playing() || !fx) return;
    if (narrow.matches) { if (dock.parentNode !== document.body) document.body.appendChild(dock); dock.classList.add('float'); fx.classList.remove('tv-docked'); }
    else { if (dock.parentNode !== fx) fx.prepend(dock); dock.classList.remove('float'); fx.classList.add('tv-docked'); }
    if (box.parentNode !== dock) dock.appendChild(box);
    dock.hidden = false; tv.docked = true;
    pb('tvDockBtn').hidden = true; pb('tvBig').hidden = false;
    if (video.paused) video.play().catch(() => {});
  }
  function undock() { dock.hidden = true; fx?.classList.remove('tv-docked'); tv.docked = false; pb('tvDockBtn').hidden = false; pb('tvBig').hidden = true; }

  narrow.addEventListener?.('change', () => { if (tv.docked) dockIt(); });
  pb('tvStop').onclick = stop;
  pb('tvDockBtn').onclick = () => { window.FitnessMusic?.close(); dockIt(); };
  pb('tvBig').onclick = () => window.FitnessMusic?.open('tv');
  pb('tvFs').onclick = () => (video.requestFullscreen || video.webkitEnterFullscreen || (() => {})).call(video);
  pb('tvPip').onclick = async () => {
    try {
      if (document.pictureInPictureElement) await document.exitPictureInPicture();
      else if (document.pictureInPictureEnabled && video.requestPictureInPicture) await video.requestPictureInPicture();
      else toast('This browser has no picture-in-picture button here. In Firefox, hover the video and use its pop-out button. 📌 docks it on the dashboard instead.');
    } catch (err) { toast(`Couldn't pop it out: ${err.message}`); }
  };
  pb('tvPrev').onclick = () => next(-1);
  pb('tvNext').onclick = () => next(1);
  video.addEventListener('ended', () => next(1));
  // Leaving the tab while docked hands over to picture-in-picture, so the show keeps going.
  document.addEventListener('visibilitychange', () => {
    if (document.hidden && tv.docked && !video.paused && document.pictureInPictureEnabled && !document.pictureInPictureElement) video.requestPictureInPicture?.().catch(() => {});
  });

  const loadScript = (src) => new Promise((ok, no) => { if (document.querySelector(`script[src="${src}"]`)) return ok(); const s2 = document.createElement('script'); s2.src = src; s2.onload = ok; s2.onerror = no; document.head.appendChild(s2); });

  async function watch(key, quiet) {
    let w;
    try { w = await api(`/api/tv/watch/${encodeURIComponent(key)}`); } catch (err) { if (!quiet) toast(err.message); return false; }
    window.FitnessMusic?.pause();
    teardown(); tv.key = key; tv.now = w;
    pb('tvTitle').textContent = `${w.kind === 'live' ? '📺' : w.kind === 'movie' ? '🎬' : '🎞️'} ${w.channel.title}`;
    pb('tvSub').textContent = [w.kind === 'live' ? 'Live' : '', w.channel.group, w.channel.source].filter(Boolean).join(' · ');
    pb('tvOpen').href = w.open_url;
    if (!box.isConnected) { if (tv.docked || !$('tvSlot')) dockIt(); else $('tvSlot').appendChild(box); }
    paintQueue(); paintMarks();
    const fallback = async () => {
      if (!w.ts) { toast("That won't play here. Try ↗ Open in MILLITOP TV."); return; }
      try { await loadScript('https://cdn.jsdelivr.net/npm/mpegts.js@1.7.3/dist/mpegts.js');
        if (!window.mpegts?.isSupported()) throw new Error('unsupported');
        tv.ts = window.mpegts.createPlayer({ type: 'mpegts', isLive: w.kind === 'live', url: new URL(w.ts, location.href).href }, { enableWorker: true, liveBufferLatencyChasing: w.kind === 'live' });
        tv.ts.attachMediaElement(video); tv.ts.load(); tv.ts.play();
      } catch (_) { toast("That won't play in this browser. Try ↗ Open in MILLITOP TV."); }
    };
    if (w.file) {
      video.src = w.file;
      video.onerror = () => { video.onerror = null; toast(/\.mkv/i.test(w.file) ? "This browser can't play that file type (MKV). Try ↗ Open in MILLITOP TV." : "That file won't play here. Try ↗ Open in MILLITOP TV."); };
      video.play().catch(() => {}); return true;
    }
    video.onerror = null;
    if (w.hls) {
      if (video.canPlayType('application/vnd.apple.mpegurl')) { video.src = w.hls; video.onerror = () => { video.onerror = null; fallback(); }; video.play().catch(() => {}); return true; }
      try {
        await loadScript('https://cdn.jsdelivr.net/npm/hls.js@1.5.17/dist/hls.min.js');
        if (window.Hls?.isSupported()) {
          tv.hls = new window.Hls({ lowLatencyMode: w.kind === 'live', backBufferLength: 30 });
          tv.hls.on(window.Hls.Events.ERROR, (_e, data) => { if (data.fatal) { try { tv.hls.destroy(); } catch (_) {} tv.hls = null; fallback(); } });
          tv.hls.loadSource(w.hls); tv.hls.attachMedia(video); video.play().catch(() => {}); return true;
        }
      } catch (_) { /* fall through */ }
    }
    fallback(); return true;
  }

  // ---------------------------------------------------------------- the queue
  const shuffle = (list) => { const a = list.slice(); for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; };
  async function playList(items, start = 0, mix = false) {
    const list = mix ? shuffle(items) : items.slice(start);
    if (!list.length) { toast('Nothing to play there.'); return; }
    tv.queue = list; tv.qi = -1; next(1);
  }
  async function next(step) {
    for (let i = tv.qi + step, tries = 0; i >= 0 && i < tv.queue.length && tries < 5; i += step, tries++) {
      tv.qi = i;
      if (await watch(tv.queue[i].key, true)) return;
    }
    if (step > 0 && tv.qi >= tv.queue.length - 1 && tv.queue.length) toast('That’s the end of the list.');
  }
  function paintQueue() {
    const many = tv.queue.length > 1;
    pb('tvPrev').hidden = !many || tv.qi <= 0; pb('tvNext').hidden = !many || tv.qi >= tv.queue.length - 1;
    const up = $('tvUpNext');
    if (up) {
      const rest = tv.queue.slice(tv.qi + 1, tv.qi + 4);
      up.innerHTML = rest.length ? `Up next: ${rest.map((x) => `<b>${esc(x.title)}</b>`).join(' · ')}${tv.queue.length - tv.qi - 1 > 3 ? ` <span>+${tv.queue.length - tv.qi - 4} more</span>` : ''}` : '';
    }
  }
  function paintMarks() {
    document.querySelectorAll('#muPane .on[data-play], #muPane .ch.on').forEach((x) => x.classList.remove('on'));
    if (tv.key) document.querySelectorAll(`#muPane [data-play="${CSS.escape(tv.key)}"], #muPane .ch[data-ch="${CSS.escape(tv.key)}"]`).forEach((x) => x.classList.add('on'));
  }

  // ---------------------------------------------------------------- the pane
  const MODES = [['live', '📡 Live'], ['movies', '🎬 Movies'], ['shows', '📺 Shows'], ['lists', '🔀 Playlists']];
  function pane() {
    $('muPane').innerHTML = `<div id="tvSlot"></div><div class="tv-upnext" id="tvUpNext"></div>
      <div class="tv-modes" id="tvModes">${MODES.map(([k, label]) => `<button type="button" data-mode="${k}" class="${tv.mode === k ? 'on' : ''}">${label}</button>`).join('')}</div>
      <div id="tvTop"></div><div class="tv-groups" id="tvGroups"></div><div id="tvList"></div>`;
    placeInPane(); paintQueue();
    $('tvModes').onclick = (e) => { const b = e.target.closest('[data-mode]'); if (!b) return; tv.mode = b.dataset.mode; tv.q = ''; tv.group = ''; tv.show = null; tv.game = null; pane(); };
    $('tvList').onclick = onListClick;
    $('tvGroups').onclick = (e) => { const b = e.target.closest('[data-g]'); if (!b) return; tv.group = tv.group === b.dataset.g ? '' : b.dataset.g; refresh(); };
    if (tv.mode === 'lists') return lists();
    if (tv.mode === 'shows' && tv.show) return showView();
    $('tvTop').innerHTML = `<input class="pf-other" id="tvQ" style="width:100%" autocomplete="off" value="${esc(tv.q)}" placeholder="${tv.mode === 'live' ? 'Search channels: ESPN, news, cartoons…' : tv.mode === 'movies' ? 'Search movies…' : 'Search TV shows…'}">`;
    let t = null;
    $('tvQ').oninput = () => { clearTimeout(t); t = setTimeout(() => { tv.q = $('tvQ').value.trim(); tv.group = ''; tv.game = null; refresh(); }, 300); };
    refresh();
  }
  const refresh = () => (tv.mode === 'live' ? (tv.game ? game() : live()) : vod());

  async function onListClick(e) {
    const fav = e.target.closest('[data-fav]'), ch = e.target.closest('[data-ch]'), pl = e.target.closest('[data-play]'), sh = e.target.closest('[data-show]');
    const act = e.target.closest('[data-act]');
    if (fav) { e.stopPropagation(); try { const r = await api('/api/tv/favorite', { method: 'POST', body: JSON.stringify({ key: fav.dataset.fav }) }); toast(r.favorite ? 'Added to favorites ⭐' : 'Removed from favorites'); live(); } catch (err) { toast(err.message); } return; }
    if (act) return listAction(act);
    if (ch) { tv.queue = []; tv.qi = -1; return watch(ch.dataset.ch); }
    if (sh) { tv.show = { key: sh.dataset.show }; tv.season = null; tv.mode = 'shows'; return pane(); }
    if (pl) {
      const all = [...$('tvList').querySelectorAll('[data-play]')].map((x) => ({ key: x.dataset.play, title: x.dataset.title || x.textContent.trim() }));
      const i = all.findIndex((x) => x.key === pl.dataset.play);
      if (tv.mode === 'movies') { tv.queue = []; tv.qi = -1; return watch(pl.dataset.play); }
      tv.queue = all; tv.qi = i - 1; return next(1);
    }
  }

  // Live channels (search, categories, favorites, recent) and "watch this game"
  async function live(refreshList) {
    const q = new URLSearchParams(); if (tv.q) q.set('q', tv.q); if (tv.group) q.set('group', tv.group); if (refreshList) q.set('refresh', '1');
    $('tvList').innerHTML = '<p class="muted">Loading channels from MILLITOP TV…</p>';
    let d; try { d = await api(`/api/tv/channels?${q}`); } catch (err) { $('tvList').innerHTML = `<p class="muted">${esc(err.message)}</p>`; return; }
    const favKeys = new Set(d.favorites.map((f) => f.key));
    $('tvGroups').innerHTML = d.groups.slice(0, 24).map((g) => `<button type="button" data-g="${esc(g.name)}" class="${tv.group === g.name ? 'on' : ''}">${esc(g.name)} <small>${g.count}</small></button>`).join('');
    const card = (c) => `<div class="ch" data-ch="${esc(c.key)}" title="${esc(c.title)}"><button type="button" class="fav ${favKeys.has(c.key) ? 'on' : ''}" data-fav="${esc(c.key)}" aria-label="Favorite">⭐</button>
      ${c.logo ? `<img src="${esc(c.logo)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.outerHTML='<div class=ph>📺</div>'">` : '<div class="ph">📺</div>'}<b>${esc(c.title)}</b><small>${esc(c.group || c.source || '')}</small></div>`;
    if (!d.count) { $('tvList').innerHTML = `<p class="muted">${esc(d.error || 'No channels yet. Add a Live TV source in MILLITOP TV (Settings → Live TV), then come back.')}</p>`; return; }
    if (tv.q || tv.group) {
      $('tvList').innerHTML = d.results.length ? `<div class="tv-sec">${d.results.length}${d.results.length === 60 ? '+' : ''} channels</div><div class="chs">${d.results.map(card).join('')}</div>` : '<p class="muted">No channels match that. Try another word.</p>';
    } else {
      $('tvList').innerHTML = (d.favorites.length ? `<div class="tv-sec">⭐ Favorites</div><div class="chs">${d.favorites.map(card).join('')}</div>` : '')
        + (d.recent.length ? `<div class="tv-sec">🕘 Recently watched</div><div class="chs">${d.recent.map(card).join('')}</div>` : '')
        + `<p class="muted" style="margin-top:.7rem">${d.count.toLocaleString()} channels. Search above or pick a category.${d.sources?.some((x) => x.error) ? ` (Couldn't load: ${esc(d.sources.filter((x) => x.error).map((x) => x.name).join(', '))}.)` : ''} <button class="linkish" type="button" id="tvRefresh">↻ Refresh list</button></p>`;
      const rf = $('tvRefresh'); if (rf) rf.onclick = () => live(true);
    }
    paintMarks();
  }
  async function game() {
    const g = tv.game;
    $('tvGroups').innerHTML = '';
    $('tvList').innerHTML = `<p class="muted">Finding ${esc(g.channels.join(' / ') || 'the game')} in your channels…</p>`;
    let r;
    try { r = await api(`/api/tv/match?${g.channels.map((n) => `n=${encodeURIComponent(n)}`).join('&')}`); }
    catch (err) { $('tvList').innerHTML = `<p class="muted">${esc(err.message)}</p>`; return; }
    const head = `<div class="tv-game"><b>🏆 ${esc(g.title)}</b> <small>${esc(g.league)}${g.channels.length ? ` · on ${esc(g.channels.join(' / '))}` : ''}</small>
      <button class="linkish" type="button" id="tvAll">All channels ›</button></div>`;
    if (!r.results.length) {
      $('tvList').innerHTML = head + `<p class="muted">${esc(r.error || (g.channels.length ? `None of your channels look like ${g.channels.join(' or ')} (for CBS, ABC, NBC, FOX and CW that means the Cleveland station). It may be on a streaming app. Search above to look yourself.` : "The scoreboard doesn't list a channel for this game. Search above."))}</p>`;
    } else {
      const card = (c) => `<div class="ch" data-ch="${esc(c.key)}" title="${esc(c.title)}">
        ${c.logo ? `<img src="${esc(c.logo)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.outerHTML='<div class=ph>📺</div>'">` : '<div class="ph">📺</div>'}<b>${esc(c.title)}</b><small>${esc(c.network)}${c.source ? ` · ${esc(c.source)}` : ''}</small></div>`;
      $('tvList').innerHTML = head + `<div class="tv-sec">${r.results.length} channel${r.results.length === 1 ? '' : 's'} showing it. Tap another to switch if one won't play.</div><div class="chs">${r.results.map(card).join('')}</div>`;
      if (!r.results.some((c) => c.key === tv.key)) { tv.queue = []; tv.qi = -1; watch(r.results[0].key); }
    }
    $('tvAll').onclick = () => { tv.game = null; tv.q = ''; live(); };
    paintMarks();
  }

  // Movies and shows
  const poster = (x, icon) => x.poster ? `<img src="${esc(x.poster)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.outerHTML='<div class=ph>${icon}</div>'">` : `<div class="ph">${icon}</div>`;
  async function vod(refreshList) {
    const kind = tv.mode;
    const q = new URLSearchParams({ kind }); if (tv.q) q.set('q', tv.q); if (tv.group) q.set('group', tv.group); if (refreshList) q.set('refresh', '1');
    $('tvList').innerHTML = `<p class="muted">Loading ${kind === 'movies' ? 'movies' : 'shows'} from MILLITOP TV… (the first time can take a minute)</p>`;
    let d; try { d = await api(`/api/tv/vod?${q}`); } catch (err) { $('tvList').innerHTML = `<p class="muted">${esc(err.message)}</p>`; return; }
    if (tv.mode !== kind) return;
    $('tvGroups').innerHTML = d.groups.slice(0, 30).map((g) => `<button type="button" data-g="${esc(g.name)}" class="${tv.group === g.name ? 'on' : ''}">${esc(g.name)} <small>${g.count}</small></button>`).join('');
    if (!d.count) { $('tvList').innerHTML = `<p class="muted">${esc(d.error || `No ${kind} in your MILLITOP TV sources. Movies and series lists are set up in MILLITOP TV (Settings → Live TV).`)}</p>`; return; }
    const card = kind === 'movies'
      ? (m) => `<button type="button" class="pst" data-play="${esc(m.key)}" data-title="${esc(m.title)}" title="${esc(m.title)}">${poster(m, '🎬')}<b>${esc(m.title)}</b><small>${esc(m.group || m.source || '')}</small></button>`
      : (s) => `<button type="button" class="pst" data-show="${esc(s.key)}" title="${esc(s.title)}">${poster(s, '📺')}<b>${esc(s.title)}</b><small>${s.count ? `${s.count} episodes` : esc(s.group || s.source || '')}</small></button>`;
    $('tvList').innerHTML = (tv.q || tv.group)
      ? (d.results.length ? `<div class="tv-sec">${d.results.length}${d.results.length === 120 ? '+' : ''} ${kind}</div><div class="posters">${d.results.map(card).join('')}</div>` : `<p class="muted">No ${kind} match that. Try another word.</p>`)
      : `<p class="muted" style="margin-top:.5rem">${d.count.toLocaleString()} ${kind}. Search above or pick a category. <button class="linkish" type="button" id="tvRefresh">↻ Refresh list</button></p>`;
    const rf = $('tvRefresh'); if (rf) rf.onclick = () => vod(true);
    paintMarks();
  }

  async function showView() {
    $('tvTop').innerHTML = `<button class="linkish back" type="button" id="tvBack">‹ All shows</button>`;
    $('tvBack').onclick = () => { tv.show = null; pane(); };
    $('tvGroups').innerHTML = '';
    $('tvList').innerHTML = '<p class="muted">Loading seasons…</p>';
    let d; try { d = await api(`/api/tv/show/${encodeURIComponent(tv.show.key)}`); } catch (err) { $('tvList').innerHTML = `<p class="muted">${esc(err.message)}</p>`; return; }
    tv.show = d;
    if (!d.seasons.length) { $('tvList').innerHTML = `<p class="muted">${esc(d.error || 'No episodes found for this show.')}</p>`; return; }
    const seasonNo = tv.season ?? d.seasons[0].season;
    const se = d.seasons.find((x) => x.season === seasonNo) || d.seasons[0];
    const all = d.seasons.flatMap((x) => x.episodes);
    $('tvGroups').innerHTML = d.seasons.length > 1 ? d.seasons.map((x) => `<button type="button" data-season="${x.season}" class="${x.season === se.season ? 'on' : ''}">Season ${x.season} <small>${x.episodes.length}</small></button>`).join('') : '';
    $('tvGroups').onclick = (e) => { const b = e.target.closest('[data-season]'); if (b) { tv.season = Number(b.dataset.season); showView(); } };
    $('tvList').innerHTML = `<div class="show-head">${poster(d.show, '📺')}<div><h4>${esc(d.show.title)}</h4><div class="muted" style="font-size:.8rem;margin-bottom:.4rem">${d.seasons.length} season${d.seasons.length === 1 ? '' : 's'} · ${all.length} episodes</div>
      <div class="btns"><button class="btn sm go" type="button" data-act="show-start">▶ Play from S${d.seasons[0].season} E${d.seasons[0].episodes[0].episode}</button><button class="btn sm" type="button" data-act="show-shuffle">🔀 Shuffle show</button></div></div></div>
      <div class="tv-sec">Season ${se.season}</div><div class="eps">${se.episodes.map((e) => `<div class="ep" data-play="${esc(e.key)}" data-title="${esc(`S${e.season} E${e.episode} · ${e.title}`)}"><span class="n">E${e.episode}</span><span class="t">${esc(e.title)}</span><span>▶</span></div>`).join('')}</div>`;
    paintMarks();
  }

  // MILLITOP TV playlists
  async function lists(refreshList) {
    $('tvTop').innerHTML = ''; $('tvGroups').innerHTML = '';
    $('tvList').innerHTML = '<p class="muted">Loading your MILLITOP TV playlists…</p>';
    let d; try { d = await api(`/api/tv/playlists${refreshList ? '?refresh=1' : ''}`); } catch (err) { $('tvList').innerHTML = `<p class="muted">${esc(err.message)}</p>`; return; }
    tv.lists = d.playlists;
    if (!d.playlists.length) { $('tvList').innerHTML = `<p class="muted">${esc(d.error || 'No video playlists yet. Make one in MILLITOP TV (add channels, movies or episodes to a playlist) and it shows up here.')}</p>`; return; }
    $('tvList').innerHTML = d.playlists.map((p, i) => `<div class="pl-row"><div><b>${esc(p.name)}</b><small>${p.items.length} item${p.items.length === 1 ? '' : 's'}${p.profile ? ` · ${esc(p.profile)}` : ''} · ${esc(p.items.slice(0, 3).map((x) => x.title).join(', '))}${p.items.length > 3 ? '…' : ''}</small></div>
      <div class="btns"><button class="btn sm go" type="button" data-act="pl-play" data-i="${i}">▶ Play</button><button class="btn sm" type="button" data-act="pl-shuffle" data-i="${i}">🔀 Shuffle</button></div></div>`).join('')
      + '<p class="muted" style="margin-top:.6rem"><button class="linkish" type="button" id="tvRefresh">↻ Refresh playlists</button></p>';
    $('tvRefresh').onclick = () => lists(true);
  }
  async function expand(items) {
    // A show in a playlist plays its episodes.
    const out = [];
    for (const it of items) {
      if (it.key) out.push({ key: it.key, title: it.title });
      else if (it.show) {
        try { const d = await api(`/api/tv/show/${encodeURIComponent(it.show)}`); for (const se of d.seasons) for (const e of se.episodes) out.push({ key: e.key, title: `${it.title} · S${e.season} E${e.episode}` }); }
        catch (_) { /* skip a show that's gone */ }
      }
    }
    return out;
  }
  async function listAction(b) {
    const act = b.dataset.act;
    if (act === 'show-start' || act === 'show-shuffle') {
      const all = tv.show.seasons.flatMap((x) => x.episodes.map((e) => ({ key: e.key, title: `S${e.season} E${e.episode} · ${e.title}` })));
      return playList(all, 0, act === 'show-shuffle');
    }
    const p = tv.lists?.[Number(b.dataset.i)]; if (!p) return;
    b.disabled = true;
    try { await playList(await expand(p.items), 0, act === 'pl-shuffle'); } finally { b.disabled = false; }
  }

  window.FitnessTV = {
    pane,
    leave() { if (playing()) dockIt(); },             // the pop-up closed or switched to music
    playing,
    mount(el) { if (!playing() || !el) return false; el.appendChild(box); undock(); return true; },   // e.g. inside the treadmill screen
    pause() { if (playing()) video.pause(); },          // music started
    watchGame(g) { tv.mode = 'live'; tv.game = g; tv.q = ''; tv.show = null; },
    reset() { tv.game = null; },
  };
})();
