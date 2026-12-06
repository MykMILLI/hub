/* Fitness → 🎵 Workout music: Mavae's mix for today's workout (saved to your own Music
   account), your playlists, and search, with a player that keeps going while you train. */
(() => {
  const F = window.FitnessPage; if (!F) return;
  const $ = (id) => document.getElementById(id);
  const { api, toast, esc } = F;
  const st = { status: null, tab: 'mix', mix: null, list: null, queue: [], i: -1, audio: new Audio() };
  const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
  const cover = (id, size = 96) => id ? `/api/music/cover/${encodeURIComponent(id)}?size=${size}` : '';
  const KINDS = [['strength', '🏋️ Strength'], ['hiit', '⚡ HIIT'], ['running', '🏃 Run'], ['cycling', '🚴 Ride'], ['cardio', '💓 Cardio'], ['walking', '🚶 Walk'], ['sport', '⚽ Sport'], ['yoga', '🧘 Yoga'], ['mobility', '🤸 Stretch']];

  const css = document.createElement('style');
  css.textContent = `
  .mu-kinds { display: flex; gap: .3rem; flex-wrap: wrap; margin: .5rem 0; }
  .mu-kinds button { background: #141a2b; border: 1px solid rgba(148,163,184,.2); color: #e2e8f0; border-radius: 999px; padding: .3rem .7rem; cursor: pointer; font: inherit; font-size: .85rem; }
  .mu-kinds button.on { background: #a3e635; color: #0b1020; border-color: #a3e635; font-weight: 700; }
  .mu-row { display: flex; gap: .5rem; flex-wrap: wrap; align-items: center; }
  .mu-row input { background: #0f1424; border: 1px solid rgba(148,163,184,.25); color: #eef2ff; border-radius: .6rem; padding: .45rem .6rem; font: inherit; }
  .tracks { display: grid; gap: .15rem; max-height: 22rem; overflow-y: auto; margin-top: .6rem; }
  .trk { display: grid; grid-template-columns: 2.4rem 1fr auto auto; gap: .55rem; align-items: center; padding: .3rem .35rem; border-radius: .6rem; cursor: pointer; }
  .trk:hover, .trk.on { background: #141a2b; }
  .trk img, .trk .ph { width: 2.4rem; height: 2.4rem; border-radius: .4rem; object-fit: cover; background: #1e293b; }
  .trk .t { min-width: 0; font-size: .88rem; }
  .trk .t b, .trk .t small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .trk .t small { color: #94a3b8; }
  .trk .d { color: #94a3b8; font-size: .8rem; }
  .trk button { background: none; border: 0; color: #a5b4fc; cursor: pointer; font-size: 1rem; padding: .2rem .35rem; }
  .trk-acts { display: flex; gap: .1rem; }
  .trk { grid-template-columns: 2.4rem 1fr auto auto; }
  .q-now { display: grid; grid-template-columns: 4rem 1fr auto; gap: .8rem; align-items: center; background: linear-gradient(135deg, rgba(124,58,237,.35), rgba(8,145,178,.25)); border-radius: 1rem; padding: .7rem; }
  .q-now img, .q-now .ph { width: 4rem; height: 4rem; border-radius: .6rem; object-fit: cover; background: #1e293b; }
  .q-now small { color: #c4b5fd; display: block; }
  .q-row { display: grid; grid-template-columns: 1.6rem 2.2rem 1fr auto; gap: .5rem; align-items: center; padding: .3rem .2rem; border-bottom: 1px solid rgba(148,163,184,.08); font-size: .86rem; }
  .q-row img, .q-row .ph { width: 2.2rem; height: 2.2rem; border-radius: .35rem; object-fit: cover; background: #1e293b; }
  .q-row .n { color: #64748b; text-align: right; }
  .q-row .t { min-width: 0; } .q-row .t b, .q-row .t small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .q-row .t small { color: #94a3b8; }
  .q-row .acts button { background: none; border: 0; color: #a5b4fc; cursor: pointer; font-size: .95rem; padding: .15rem .3rem; }
  #muQCount:not(:empty) { background: #a3e635; color: #0b1020; border-radius: 999px; padding: 0 .4rem; font-size: .72rem; font-weight: 800; margin-left: .2rem; }
  .tv-player { background: #000; border-radius: .9rem; overflow: hidden; margin-bottom: .6rem; }
  .tv-player video { width: 100%; aspect-ratio: 16/9; display: block; background: #000; }
  .tv-bar { display: flex; justify-content: space-between; align-items: center; gap: .5rem; padding: .45rem .6rem; background: #0f1424; flex-wrap: wrap; }
  .tv-bar b { font-size: .95rem; }
  .tv-bar .acts { display: flex; gap: .35rem; flex-wrap: wrap; }
  .tv-groups { display: flex; gap: .3rem; flex-wrap: wrap; margin: .5rem 0; max-height: 4.6rem; overflow: hidden; }
  .tv-groups button { background: #141a2b; border: 1px solid rgba(148,163,184,.2); color: #cbd5e1; border-radius: 999px; padding: .2rem .6rem; cursor: pointer; font: inherit; font-size: .78rem; }
  .tv-groups button.on { background: #22d3ee; color: #0b1020; border-color: #22d3ee; font-weight: 700; }
  .chs { display: grid; grid-template-columns: repeat(auto-fill, minmax(9.5rem, 1fr)); gap: .5rem; margin-top: .5rem; max-height: 22rem; overflow-y: auto; }
  .ch { position: relative; background: #141a2b; border: 1px solid transparent; border-radius: .8rem; padding: .55rem; cursor: pointer; text-align: center; }
  .ch:hover, .ch.on { border-color: rgba(34,211,238,.6); }
  .ch img, .ch .ph { width: 100%; height: 3.2rem; object-fit: contain; display: grid; place-items: center; font-size: 1.6rem; }
  .ch b { display: block; font-size: .82rem; margin-top: .35rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .ch small { color: #94a3b8; font-size: .7rem; display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .ch .fav { position: absolute; top: .25rem; right: .3rem; background: none; border: 0; cursor: pointer; font-size: .95rem; opacity: .55; }
  .ch .fav.on { opacity: 1; }
  .tv-game { display: flex; align-items: center; gap: .5rem; flex-wrap: wrap; background: rgba(220,38,38,.12); border: 1px solid rgba(220,38,38,.45); border-radius: .7rem; padding: .5rem .7rem; margin: .5rem 0; }
  .tv-game small { color: #cbd5e1; }
  .tv-game .linkish { margin-left: auto; }
  .tv-sec { margin-top: .7rem; font-size: .85rem; color: #94a3b8; font-weight: 700; }
  .pls { display: grid; grid-template-columns: repeat(auto-fill, minmax(9rem, 1fr)); gap: .6rem; margin-top: .6rem; }
  .pl { background: #141a2b; border-radius: .9rem; padding: .5rem; cursor: pointer; border: 1px solid transparent; }
  .pl:hover { border-color: rgba(163,230,53,.5); }
  .pl img, .pl .ph { width: 100%; aspect-ratio: 1; border-radius: .6rem; object-fit: cover; background: linear-gradient(135deg,#7c3aed,#0891b2); display: grid; place-items: center; font-size: 2rem; }
  .pl b { display: block; font-size: .85rem; margin-top: .35rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .pl small { color: #94a3b8; }
  .mu-player { position: fixed; left: 50%; transform: translateX(-50%); bottom: .8rem; width: min(40rem, calc(100% - 1.6rem)); z-index: 80;
    background: rgba(17, 12, 35, .96); border: 1px solid rgba(167,139,250,.35); border-radius: 1.1rem; padding: .5rem .7rem; display: grid;
    grid-template-columns: 2.8rem 1fr auto; gap: .6rem; align-items: center; box-shadow: 0 10px 40px rgba(0,0,0,.45); backdrop-filter: blur(8px); }
  .mu-player[hidden] { display: none; }
  .mu-player img { width: 2.8rem; height: 2.8rem; border-radius: .5rem; object-fit: cover; background: #1e293b; }
  .mu-player .t { min-width: 0; font-size: .85rem; }
  .mu-player .t b, .mu-player .t small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .mu-player .t small { color: #a5b4fc; }
  .mu-player .prog { height: .25rem; background: rgba(148,163,184,.2); border-radius: 999px; margin-top: .3rem; cursor: pointer; }
  .mu-player .prog i { display: block; height: 100%; width: 0; background: #a3e635; border-radius: 999px; }
  .mu-player .ctl { display: flex; gap: .15rem; }
  .mu-player .ctl button { background: none; border: 0; color: #fff; font-size: 1.2rem; cursor: pointer; padding: .3rem; }`;
  document.head.appendChild(css);

  // ---------------------------------------------------------------- the modal
  const sheet = document.createElement('div');
  sheet.className = 'fx-scrim'; sheet.id = 'musicSheet'; sheet.hidden = true;
  sheet.innerHTML = `<div class="fx-sheet" role="dialog" aria-label="Workout music"><h3>🎵 Music &amp; 📺 TV</h3><p class="sub" id="muSub">Your own music, picked by Mavae for the workout.</p>
    <div class="food-tabs" id="muTabs"><button type="button" data-tab="mix">✨ Mavae's mix</button><button type="button" data-tab="mine">📚 My playlists</button><button type="button" data-tab="search">🔎 Search</button><button type="button" data-tab="queue">🎶 Up next <span id="muQCount"></span></button><button type="button" data-tab="tv">📺 Live TV</button></div>
    <div id="muPane"></div>
    <div class="foot"><button class="btn" type="button" data-close>Close</button><span id="muFoot"></span></div></div>`;
  document.body.appendChild(sheet);
  sheet.addEventListener('click', (e) => { if (e.target === sheet || e.target.closest('[data-close]')) { sheet.hidden = true; stopTv(); } });
  $('muTabs').addEventListener('click', (e) => { const b = e.target.closest('[data-tab]'); if (b) tab(b.dataset.tab); });

  async function open(tabName) {
    if (typeof tabName === 'string') st.tab = tabName;
    sheet.hidden = false;
    if (st.tab === 'tv') { $('muTabs').hidden = false; $('muSub').textContent = 'Every channel from MILLITOP TV, right here.'; return tab('tv'); }
    try { st.status = await api('/api/music/status'); } catch (err) { $('muPane').innerHTML = `<p class="muted">${esc(err.message)}</p>`; return; }
    if (!st.status.linked) return linkForm();
    $('muTabs').hidden = false; $('muSub').textContent = `Signed in as ${st.status.username}. Playlists Mavae saves show up in MILLITOP TV too.`;
    tab(st.tab);
  }

  function linkForm(msg) {
    $('muTabs').hidden = true; $('muFoot').innerHTML = '';
    $('muSub').textContent = 'Sign in once with your Music (Navidrome) login: the same one you use in MILLITOP TV. Home Hub keeps it encrypted.';
    $('muPane').innerHTML = `<div style="display:grid;gap:.5rem;max-width:24rem">
      <label class="muted">Music server <input class="pf-other" id="muUrl" value="${esc(st.status?.url || '')}"></label>
      <label class="muted">Username <input class="pf-other" id="muUser" autocomplete="username"></label>
      <label class="muted">Password <input class="pf-other" id="muPass" type="password" autocomplete="current-password"></label>
      ${msg ? `<p style="color:#fca5a5;margin:0">${esc(msg)}</p>` : ''}<button class="btn go" type="button" id="muLink">Connect my Music</button></div>`;
    $('muLink').onclick = async () => {
      try { await api('/api/music/link', { method: 'POST', body: JSON.stringify({ url: $('muUrl').value, username: $('muUser').value, password: $('muPass').value }) }); toast('Music connected 🎵'); open(); }
      catch (err) { linkForm(err.message); }
    };
  }

  function tab(name) {
    st.tab = name;
    $('muTabs').querySelectorAll('button').forEach((b) => b.classList.toggle('on', b.dataset.tab === name));
    $('muFoot').innerHTML = '';
    if (name !== 'tv') stopTv();
    if (name === 'mix') return mixPane();
    if (name === 'mine') return minePane();
    if (name === 'queue') return queuePane();
    if (name === 'tv') return tvPane();
    return searchPane();
  }

  function mixPane() {
    const s = st.status.suggest || {}, k = st.mixKind || s.kind || 'strength';
    $('muPane').innerHTML = `<div class="mu-kinds" id="muKinds">${KINDS.map(([v, n]) => `<button type="button" data-k="${v}" class="${v === k ? 'on' : ''}">${n}</button>`).join('')}</div>
      <div class="mu-row"><label class="muted">Minutes <input id="muMin" type="number" min="5" max="240" value="${s.minutes || 45}" style="width:5rem"></label>
        <input id="muVibe" placeholder="Vibe (optional): 2000s hip-hop, rock, no slow songs…" style="flex:1;min-width:12rem">
        <button class="btn go sm" type="button" id="muMake">✨ Make my mix</button></div>
      <div id="muMixOut">${st.mix ? '' : `<p class="muted" style="margin-top:.7rem">${s.title ? `Today's workout: <b>${esc(s.title)}</b>. ` : ''}Mavae picks from your own library: songs that fit the workout, warm-up first and a cool-down at the end, as long as your session.</p>`}</div>`;
    $('muKinds').onclick = (e) => { const b = e.target.closest('[data-k]'); if (!b) return; st.mixKind = b.dataset.k; $('muKinds').querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b)); };
    $('muMake').onclick = () => makeMix(false);
    if (st.mix) paintMix();
  }

  async function makeMix(save) {
    const kind = st.mixKind || st.status.suggest?.kind || 'strength';
    $('muMake').disabled = true; $('muMake').textContent = '✨ Picking songs…';
    try {
      st.mix = await api('/api/music/curate', { method: 'POST', body: JSON.stringify({ kind, minutes: Number($('muMin').value) || 45, vibe: $('muVibe').value, title: st.status.suggest?.title || '', save }) });
      paintMix();
    } catch (err) { if (/connect your music/i.test(err.message)) return linkForm(); toast(err.message); }
    finally { if ($('muMake')) { $('muMake').disabled = false; $('muMake').textContent = '✨ Make my mix'; } }
  }

  function paintMix() {
    const m = st.mix;
    $('muMixOut').innerHTML = `<div class="mu-row" style="margin-top:.7rem;justify-content:space-between"><div><b>${esc(m.name)}</b><br><small class="muted">${m.songs.length} songs · ${Math.round(m.seconds / 60)} min${m.id ? ' · saved to your Music ✓' : ''}</small></div>
      <div class="mu-row"><button class="btn go sm" type="button" id="muPlayMix">▶ Play</button><button class="btn sm" type="button" id="muRemix">🔄 Remix</button>${m.id ? '' : '<button class="btn sm" type="button" id="muSaveMix">💾 Save to my Music</button>'}</div></div>${tracksHtml(m.songs, true)}`;
    $('muPlayMix').onclick = () => play(m.songs, 0);
    $('muRemix').onclick = () => makeMix(false);
    if ($('muSaveMix')) $('muSaveMix').onclick = async () => {
      try { const r = await api('/api/music/playlists', { method: 'POST', body: JSON.stringify({ name: m.name, song_ids: m.songs.map((s) => s.id) }) }); m.id = r.id; toast('Saved to your Music ✓'); paintMix(); }
      catch (err) { toast(err.message); }
    };
    bindTracks($('muMixOut'), m.songs, true);
  }

  function tracksHtml(songs, removable) {
    return `<div class="tracks">${songs.map((s, i) => `<div class="trk" data-i="${i}">${s.cover ? `<img src="${cover(s.cover)}" alt="" loading="lazy">` : '<div class="ph"></div>'}
      <div class="t"><b>${esc(s.title)}</b><small>${esc([s.artist, s.genre, s.bpm ? `${s.bpm} bpm` : ''].filter(Boolean).join(' · '))}</small></div><span class="d">${mmss(s.seconds)}</span>
      ${removable ? `<button type="button" data-rm="${i}" aria-label="Remove">✕</button>` : `<span class="trk-acts"><button type="button" data-next="${i}" aria-label="Play next" title="Play next">⤴</button><button type="button" data-add="${i}" aria-label="Add to the end of the queue" title="Add to queue">＋</button></span>`}</div>`).join('')}</div>`;
  }
  function bindTracks(root, songs, removable) {
    root.querySelector('.tracks').onclick = (e) => {
      const rm = e.target.closest('[data-rm]'), add = e.target.closest('[data-add]'), nxt = e.target.closest('[data-next]'), row = e.target.closest('[data-i]');
      if (rm) { songs.splice(Number(rm.dataset.rm), 1); if (st.mix && st.mix.songs === songs) { st.mix.id = ''; st.mix.seconds = songs.reduce((a, s) => a + s.seconds, 0); paintMix(); } return; }
      if (nxt) { enqueue(songs[Number(nxt.dataset.next)], true); return; }
      if (add) { enqueue(songs[Number(add.dataset.add)], false); return; }
      if (row) play(songs, Number(row.dataset.i));
    };
  }

  async function minePane() {
    $('muPane').innerHTML = '<p class="muted">Loading your playlists…</p>';
    try { st.list = (await api('/api/music/playlists')).playlists; } catch (err) { if (/connect your music/i.test(err.message)) return linkForm(); $('muPane').innerHTML = `<p class="muted">${esc(err.message)}</p>`; return; }
    const list = st.list.slice().sort((a, b) => b.mavae - a.mavae);
    $('muPane').innerHTML = list.length ? `<div class="pls">${list.map((p) => `<div class="pl" data-pl="${esc(p.id)}">${p.cover ? `<img src="${cover(p.cover, 300)}" alt="" loading="lazy">` : `<div class="ph">${p.mavae ? '✨' : '🎵'}</div>`}<b>${esc(p.name.replace(/^Curated by Mavae · /, '✨ '))}</b><small>${p.songs} songs · ${Math.round(p.seconds / 60)} min</small></div>`).join('')}</div>`
      : '<p class="muted">No playlists yet. Make a mix with Mavae, or search for songs.</p>';
    $('muPane').onclick = async (e) => {
      const card = e.target.closest('[data-pl]'); if (!card) return;
      try { const p = await api(`/api/music/playlist/${encodeURIComponent(card.dataset.pl)}`); const meta = st.list.find((x) => x.id === card.dataset.pl);
        $('muPane').onclick = null;
        $('muPane').innerHTML = `<div class="mu-row" style="justify-content:space-between"><button class="btn sm" type="button" id="muBack">‹ Playlists</button><b>${esc(p.name)}</b>
          <span class="mu-row"><button class="btn go sm" type="button" id="muPlayPl">▶ Play</button><button class="btn sm" type="button" id="muShufPl">🔀 Shuffle</button>${meta?.mavae ? '<button class="btn sm" type="button" id="muDelPl">🗑️</button>' : ''}</span></div>${tracksHtml(p.songs, false)}`;
        $('muBack').onclick = minePane; $('muPlayPl').onclick = () => play(p.songs, 0);
        $('muShufPl').onclick = () => { const q = p.songs.slice().sort(() => Math.random() - 0.5); play(q, 0); };
        if ($('muDelPl')) $('muDelPl').onclick = async () => { if (!confirm(`Delete "${p.name}" from your Music?`)) return; await api(`/api/music/playlist/${encodeURIComponent(p.id)}`, { method: 'POST', body: JSON.stringify({ delete: true }) }); minePane(); };
        bindTracks($('muPane'), p.songs, false);
      } catch (err) { toast(err.message); }
    };
  }

  function searchPane() {
    $('muPane').innerHTML = '<input class="pf-other" id="muQ" placeholder="Songs, artists, albums…" style="width:100%" autocomplete="off"><div id="muFound"></div>';
    let t = null;
    $('muQ').oninput = () => { clearTimeout(t); const q = $('muQ').value.trim(); if (q.length < 2) { $('muFound').innerHTML = ''; return; }
      t = setTimeout(async () => {
        try { const r = await api(`/api/music/search?q=${encodeURIComponent(q)}`);
          $('muFound').innerHTML = (r.albums.length ? `<div class="pls">${r.albums.slice(0, 6).map((a) => `<div class="pl" data-album="${esc(a.id)}">${a.cover ? `<img src="${cover(a.cover, 300)}" alt="" loading="lazy">` : '<div class="ph">💿</div>'}<b>${esc(a.name)}</b><small>${esc(a.artist)}</small></div>`).join('')}</div>` : '')
            + (r.songs.length ? tracksHtml(r.songs, false) : '<p class="muted">No songs found.</p>');
          if (r.songs.length) bindTracks($('muFound'), r.songs, false);
          $('muFound').querySelectorAll('[data-album]').forEach((el) => { el.onclick = async () => { const a = await api(`/api/music/album/${encodeURIComponent(el.dataset.album)}`); play(a.songs, 0); }; });
          $('muFoot').innerHTML = r.songs.length ? '<button class="btn sm" type="button" id="muMakePl">💾 Save these as a playlist</button>' : '';
          if ($('muMakePl')) $('muMakePl').onclick = async () => { const name = prompt('Playlist name', `${q} mix`); if (!name) return;
            try { await api('/api/music/playlists', { method: 'POST', body: JSON.stringify({ name, song_ids: r.songs.map((s) => s.id) }) }); toast('Saved to your Music ✓'); } catch (err) { toast(err.message); } };
        } catch (err) { if (/connect your music/i.test(err.message)) return linkForm(); $('muFound').innerHTML = `<p class="muted">${esc(err.message)}</p>`; }
      }, 300); };
    setTimeout(() => $('muQ').focus(), 50);
  }

  // ---------------------------------------------------------------- the queue ("Up next")
  function enqueue(song, next) {
    if (st.i < 0 || !st.queue.length) { play([song], 0); toast(`Playing ${song.title}`); return; }
    if (next) st.queue.splice(st.i + 1, 0, song); else st.queue.push(song);
    toast(next ? `Plays next: ${song.title}` : `Added to the queue: ${song.title}`);
    paintCount(); if (st.tab === 'queue' && !sheet.hidden) queuePane();
  }
  function paintCount() { const n = st.i >= 0 ? Math.max(0, st.queue.length - st.i - 1) : 0; const el = $('muQCount'); if (el) el.textContent = n ? String(n) : ''; }
  function queuePane() {
    $('muFoot').innerHTML = '';
    if (st.i < 0 || !st.queue.length) { $('muPane').innerHTML = '<p class="muted">Nothing playing yet. Start a mix or a playlist, or tap ⤴ / ＋ next to any song in Search to line it up.</p>'; return; }
    const now = st.queue[st.i], next = st.queue.slice(st.i + 1);
    $('muPane').innerHTML = `<div class="q-now">${now.cover ? `<img src="${cover(now.cover, 200)}" alt="">` : '<div class="ph"></div>'}<div><small>NOW PLAYING</small><b>${esc(now.title)}</b><small>${esc(now.artist)}</small></div>
        <button class="btn go sm" type="button" id="qPlay">${st.audio.paused ? '▶' : '⏸'}</button></div>
      <div class="mu-row" style="justify-content:space-between;margin:.7rem 0 .2rem"><b>Up next · ${next.length} song${next.length === 1 ? '' : 's'}${next.length ? ` · ${Math.round(next.reduce((a, x) => a + x.seconds, 0) / 60)} min` : ''}</b>
        <span class="mu-row">${next.length > 1 ? '<button class="btn sm" type="button" id="qShuf">🔀 Shuffle</button>' : ''}${next.length ? '<button class="btn sm" type="button" id="qClear">Clear</button>' : ''}${next.length ? '<button class="btn sm" type="button" id="qSave">💾 Save</button>' : ''}</span></div>
      <div class="tracks" id="qList">${next.map((x, k) => { const at = st.i + 1 + k; return `<div class="q-row" data-at="${at}"><span class="n">${k + 1}</span>${x.cover ? `<img src="${cover(x.cover)}" alt="" loading="lazy">` : '<div class="ph"></div>'}
        <div class="t"><b>${esc(x.title)}</b><small>${esc(x.artist)} · ${mmss(x.seconds)}</small></div>
        <span class="acts"><button type="button" data-q="play" title="Play now" aria-label="Play now">▶</button><button type="button" data-q="up" title="Move up" aria-label="Move up" ${k === 0 ? 'disabled' : ''}>▲</button><button type="button" data-q="down" title="Move down" aria-label="Move down" ${k === next.length - 1 ? 'disabled' : ''}>▼</button><button type="button" data-q="rm" title="Remove" aria-label="Remove">✕</button></span></div>`; }).join('')
        || '<p class="muted">That\'s the last song. Add more from Search.</p>'}</div>`;
    $('qPlay').onclick = () => { st.audio.paused ? st.audio.play() : st.audio.pause(); setTimeout(queuePane, 100); };
    if ($('qShuf')) $('qShuf').onclick = () => { const rest = st.queue.splice(st.i + 1); rest.sort(() => Math.random() - 0.5); st.queue.push(...rest); queuePane(); };
    if ($('qClear')) $('qClear').onclick = () => { st.queue.splice(st.i + 1); paintCount(); queuePane(); };
    if ($('qSave')) $('qSave').onclick = async () => { const name = prompt('Save the queue as a playlist named…', 'My queue'); if (!name) return;
      try { await api('/api/music/playlists', { method: 'POST', body: JSON.stringify({ name, song_ids: st.queue.slice(st.i).map((x) => x.id) }) }); toast('Saved to your Music ✓'); } catch (err) { toast(err.message); } };
    $('qList').onclick = (e) => {
      const b = e.target.closest('[data-q]'); if (!b) return;
      const at = Number(b.closest('[data-at]').dataset.at), act = b.dataset.q;
      if (act === 'play') { go(at); }
      else if (act === 'rm') st.queue.splice(at, 1);
      else { const to = act === 'up' ? at - 1 : at + 1; if (to > st.i && to < st.queue.length) [st.queue[at], st.queue[to]] = [st.queue[to], st.queue[at]]; }
      paintCount(); queuePane();
    };
  }

  // ---------------------------------------------------------------- Live TV
  const tv = { data: null, group: '', q: '', hls: null, ts: null, key: null };
  const loadScript = (src) => new Promise((ok, no) => { if (document.querySelector(`script[src="${src}"]`)) return ok(); const s2 = document.createElement('script'); s2.src = src; s2.onload = ok; s2.onerror = no; document.head.appendChild(s2); });
  function stopTv() {
    try { tv.hls?.destroy(); } catch (_) {} try { tv.ts?.destroy(); } catch (_) {}
    tv.hls = tv.ts = null; const v = $('tvVideo'); if (v) { v.pause(); v.removeAttribute('src'); v.load(); }
  }
  async function tvPane(refresh) {
    $('muFoot').innerHTML = '';
    $('muPane').innerHTML = `<div id="tvPlayer"></div><input class="pf-other" id="tvQ" placeholder="Search channels: ESPN, news, cartoons…" style="width:100%" autocomplete="off" value="${esc(tv.q)}">
      <div class="tv-groups" id="tvGroups"></div><div id="tvList"><p class="muted">Loading channels from MILLITOP TV…</p></div>`;
    let t = null;
    $('tvQ').oninput = () => { clearTimeout(t); t = setTimeout(() => { tv.q = $('tvQ').value.trim(); tv.group = ''; loadTv(); }, 300); };
    $('tvGroups').onclick = (e) => { const b = e.target.closest('[data-g]'); if (!b) return; tv.group = tv.group === b.dataset.g ? '' : b.dataset.g; loadTv(); };
    $('tvList').onclick = async (e) => {
      const fav = e.target.closest('[data-fav]'), ch = e.target.closest('[data-ch]');
      if (fav) { e.stopPropagation(); try { const r = await api('/api/tv/favorite', { method: 'POST', body: JSON.stringify({ key: fav.dataset.fav }) }); toast(r.favorite ? 'Added to favorites ⭐' : 'Removed from favorites'); loadTv(); } catch (err) { toast(err.message); } return; }
      if (ch) watch(ch.dataset.ch);
    };
    if (tv.game) return loadGame();
    if (tv.key) watch(tv.key, true);
    loadTv(refresh);
  }
  // 🏆 Watch a live game from the Game Day scoreboard: every channel carrying it, best match playing.
  async function loadGame() {
    const g = tv.game;
    $('tvGroups').innerHTML = '';
    $('tvQ').placeholder = 'Search all channels…';
    $('tvQ').oninput = () => { tv.game = null; tv.q = $('tvQ').value.trim(); tv.group = ''; loadTv(); };
    $('tvList').innerHTML = `<p class="muted">Finding ${esc(g.channels.join(' / ') || 'the game')} in your channels…</p>`;
    let r;
    try { r = await api(`/api/tv/match?${g.channels.map((n) => `n=${encodeURIComponent(n)}`).join('&')}`); }
    catch (err) { $('tvList').innerHTML = `<p class="muted">${esc(err.message)}</p>`; return; }
    const head = `<div class="tv-game"><b>🏆 ${esc(g.title)}</b> <small>${esc(g.league)}${g.channels.length ? ` · on ${esc(g.channels.join(' / '))}` : ''}</small>
      <button class="linkish" type="button" id="tvAll">All channels ›</button></div>`;
    if (!r.results.length) {
      $('tvList').innerHTML = head + `<p class="muted">${esc(r.error || (g.channels.length ? `None of your channels look like ${g.channels.join(' or ')}. It may be on a streaming app, or a local channel with another name. Search above to look yourself.` : "The scoreboard doesn't list a channel for this game. Search above."))}</p>`;
    } else {
      const card = (c) => `<div class="ch ${tv.key === c.key ? 'on' : ''}" data-ch="${esc(c.key)}" title="${esc(c.title)}">
        ${c.logo ? `<img src="${esc(c.logo)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.outerHTML='<div class=ph>📺</div>'">` : '<div class="ph">📺</div>'}<b>${esc(c.title)}</b><small>${esc(c.network)}${c.source ? ` · ${esc(c.source)}` : ''}</small></div>`;
      $('tvList').innerHTML = head + `<div class="tv-sec">${r.results.length} channel${r.results.length === 1 ? '' : 's'} showing it. Tap another to switch if one won't play.</div><div class="chs">${r.results.map(card).join('')}</div>`;
      if (!r.results.some((c) => c.key === tv.key)) watch(r.results[0].key);
    }
    $('tvAll').onclick = () => { tv.game = null; tv.q = ''; $('tvQ').placeholder = 'Search channels: ESPN, news, cartoons…'; loadTv(); };
  }
  async function loadTv(refresh) {
    const q = new URLSearchParams(); if (tv.q) q.set('q', tv.q); if (tv.group) q.set('group', tv.group); if (refresh) q.set('refresh', '1');
    try { tv.data = await api(`/api/tv/channels?${q}`); } catch (err) { $('tvList').innerHTML = `<p class="muted">${esc(err.message)}</p>`; return; }
    const d = tv.data, favKeys = new Set(d.favorites.map((f) => f.key));
    $('tvGroups').innerHTML = d.groups.slice(0, 24).map((g) => `<button type="button" data-g="${esc(g.name)}" class="${tv.group === g.name ? 'on' : ''}">${esc(g.name)} <small>${g.count}</small></button>`).join('');
    const card = (c) => `<div class="ch ${tv.key === c.key ? 'on' : ''}" data-ch="${esc(c.key)}" title="${esc(c.title)}"><button type="button" class="fav ${favKeys.has(c.key) ? 'on' : ''}" data-fav="${esc(c.key)}" aria-label="Favorite">⭐</button>
      ${c.logo ? `<img src="${esc(c.logo)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.outerHTML='<div class=ph>📺</div>'">` : '<div class="ph">📺</div>'}<b>${esc(c.title)}</b><small>${esc(c.group || c.source || '')}</small></div>`;
    if (!d.count) { $('tvList').innerHTML = `<p class="muted">${esc(d.error || 'No channels yet. Add a Live TV source in MILLITOP TV (Settings → Live TV), then come back.')}</p>`; return; }
    if (tv.q || tv.group) {
      $('tvList').innerHTML = d.results.length ? `<div class="tv-sec">${d.results.length}${d.results.length === 60 ? '+' : ''} channels</div><div class="chs">${d.results.map(card).join('')}</div>` : '<p class="muted">No channels match that. Try another word.</p>';
    } else {
      $('tvList').innerHTML = (d.favorites.length ? `<div class="tv-sec">⭐ Favorites</div><div class="chs">${d.favorites.map(card).join('')}</div>` : '')
        + (d.recent.length ? `<div class="tv-sec">🕘 Recently watched</div><div class="chs">${d.recent.map(card).join('')}</div>` : '')
        + `<p class="muted" style="margin-top:.7rem">${d.count.toLocaleString()} channels. Search above or pick a category.${d.sources?.some((x) => x.error) ? ` (Couldn't load: ${esc(d.sources.filter((x) => x.error).map((x) => x.name).join(', '))}.)` : ''} <button class="linkish" type="button" id="tvRefresh">↻ Refresh list</button></p>`;
      const rf = $('tvRefresh'); if (rf) rf.onclick = () => loadTv(true);
    }
  }
  async function watch(key, quiet) {
    let w;
    try { w = await api(`/api/tv/watch/${encodeURIComponent(key)}`); } catch (err) { if (!quiet) toast(err.message); return; }
    tv.key = key; st.audio.pause();
    $('tvPlayer').innerHTML = `<div class="tv-player"><video id="tvVideo" controls playsinline autoplay></video><div class="tv-bar"><b>📺 ${esc(w.channel.title)}</b>
      <span class="acts"><button class="btn sm" type="button" id="tvFs">⛶ Full screen</button><a class="btn sm" href="${esc(w.open_url)}" target="_blank" rel="noopener" style="text-decoration:none">Open in MILLITOP TV ↗</a><button class="btn sm" type="button" id="tvStop">■ Stop</button></span></div></div>`;
    $('tvStop').onclick = () => { stopTv(); tv.key = null; $('tvPlayer').innerHTML = ''; };
    $('tvFs').onclick = () => { const v = $('tvVideo'); (v.requestFullscreen || v.webkitEnterFullscreen || (() => {})).call(v); };
    document.querySelectorAll('.ch.on').forEach((x) => x.classList.remove('on'));
    document.querySelector(`.ch[data-ch="${CSS.escape(key)}"]`)?.classList.add('on');
    stopTv(); const v = $('tvVideo');
    const fallback = async () => {
      if (!w.ts) { toast("That channel won't play here. Try Open in MILLITOP TV."); return; }
      try { await loadScript('https://cdn.jsdelivr.net/npm/mpegts.js@1.7.3/dist/mpegts.js');
        if (!window.mpegts?.isSupported()) throw new Error('unsupported');
        tv.ts = window.mpegts.createPlayer({ type: 'mpegts', isLive: true, url: new URL(w.ts, location.href).href }, { enableWorker: true, liveBufferLatencyChasing: true });
        tv.ts.attachMediaElement(v); tv.ts.load(); tv.ts.play();
      } catch (_) { toast("That channel won't play in this browser. Try Open in MILLITOP TV."); }
    };
    if (w.hls) {
      if (v.canPlayType('application/vnd.apple.mpegurl')) { v.src = w.hls; v.onerror = () => { v.onerror = null; fallback(); }; v.play().catch(() => {}); return; }
      try {
        await loadScript('https://cdn.jsdelivr.net/npm/hls.js@1.5.17/dist/hls.min.js');
        if (window.Hls?.isSupported()) {
          tv.hls = new window.Hls({ lowLatencyMode: true, backBufferLength: 30 });
          tv.hls.on(window.Hls.Events.ERROR, (_e, data) => { if (data.fatal) { try { tv.hls.destroy(); } catch (_) {} tv.hls = null; fallback(); } });
          tv.hls.loadSource(w.hls); tv.hls.attachMedia(v); v.play().catch(() => {}); return;
        }
      } catch (_) { /* fall through */ }
    }
    fallback();
  }

  // ---------------------------------------------------------------- the player
  const bar = document.createElement('div');
  bar.className = 'mu-player'; bar.hidden = true;
  bar.innerHTML = `<img id="mpArt" alt=""><div class="t"><b id="mpTitle"></b><small id="mpArtist"></small><div class="prog" id="mpProg"><i id="mpBar"></i></div></div>
    <div class="ctl"><button type="button" id="mpPrev" aria-label="Previous">⏮</button><button type="button" id="mpPlay" aria-label="Play or pause">⏸</button><button type="button" id="mpNext" aria-label="Next">⏭</button><button type="button" id="mpOpen" aria-label="Open music">🎵</button><button type="button" id="mpClose" aria-label="Stop">✕</button></div>`;
  document.body.appendChild(bar);
  const a = st.audio; a.preload = 'auto';
  function play(list, i) { stopTv(); st.queue = list.slice(); go(i); }
  function go(i) {
    if (i < 0 || i >= st.queue.length) { a.pause(); $('mpPlay').textContent = '▶'; return; }
    st.i = i; const s = st.queue[i];
    a.src = `/api/music/stream/${encodeURIComponent(s.id)}`; a.play().catch(() => {});
    bar.hidden = false; $('mpTitle').textContent = s.title; $('mpArtist').textContent = s.artist; $('mpArt').src = cover(s.cover);
    if ('mediaSession' in navigator) {
      navigator.mediaSession.metadata = new MediaMetadata({ title: s.title, artist: s.artist, album: s.album, artwork: s.cover ? [{ src: cover(s.cover, 512), sizes: '512x512' }] : [] });
      navigator.mediaSession.setActionHandler('previoustrack', () => go(st.i - 1));
      navigator.mediaSession.setActionHandler('nexttrack', () => go(st.i + 1));
    }
    document.querySelectorAll('.trk.on').forEach((x) => x.classList.remove('on'));
    paintCount();
    if (st.tab === 'queue' && !sheet.hidden) queuePane();
  }
  a.onplay = () => { $('mpPlay').textContent = '⏸'; };
  a.onpause = () => { $('mpPlay').textContent = '▶'; };
  a.onended = () => go(st.i + 1);
  a.onerror = () => { if (st.i >= 0) { toast("That song wouldn't play. Skipping."); go(st.i + 1); } };
  a.ontimeupdate = () => { $('mpBar').style.width = a.duration ? `${(a.currentTime / a.duration) * 100}%` : '0'; };
  $('mpProg').onclick = (e) => { const r = e.currentTarget.getBoundingClientRect(); if (a.duration) a.currentTime = ((e.clientX - r.left) / r.width) * a.duration; };
  $('mpPlay').onclick = () => (a.paused ? a.play() : a.pause());
  $('mpPrev').onclick = () => (a.currentTime > 5 ? (a.currentTime = 0) : go(st.i - 1));
  $('mpNext').onclick = () => go(st.i + 1);
  $('mpOpen').onclick = open;
  $('mpClose').onclick = () => { a.pause(); a.removeAttribute('src'); bar.hidden = true; st.i = -1; };

  // the workout logger gets a music button too
  const lg = $('lgTitle');
  if (lg) { const b = document.createElement('button'); b.type = 'button'; b.className = 'btn sm'; b.textContent = '🎵 Music'; b.style.marginLeft = '.6rem'; b.onclick = open; lg.after(b); }

  document.addEventListener('fitness:action', (e) => {
    if (e.detail.what === 'music') open(st.tab === 'tv' ? 'mix' : undefined);
    if (e.detail.what === 'tv') { tv.game = null; open('tv'); }
    if (e.detail.what === 'watchgame') { tv.game = e.detail.game; open('tv'); }
  });
  if (new URLSearchParams(location.search).get('music')) setTimeout(open, 400);
})();
