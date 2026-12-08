/* Fitness → 🏆 Game Day: scoreboard tiles (not a ticker) for today's games of the teams you follow.
   Before the game: matchup, start time and channel. During: live score; tap to watch it on Live TV
   (every channel carrying it is listed so you can switch). After: the final.
   ⚙ Teams picks teams (women's leagues first). Refreshes every minute. */
(() => {
  const F = window.FitnessPage; if (!F) return;
  const $ = (id) => document.getElementById(id);
  const { api, toast, esc } = F;
  const st = { data: null, leagues: null, league: null, timer: null };

  const css = document.createElement('style');
  css.textContent = `
  .sboard { margin: -.4rem 0 1rem; background: #0b1020; border: 1px solid rgba(96,165,250,.3); border-radius: 1rem; padding: .55rem .6rem .6rem; }
  .sb-head { display: flex; justify-content: space-between; align-items: center; margin: 0 .2rem .45rem; font-weight: 900; font-size: .8rem; letter-spacing: .08em; color: #e2e8f0; }
  .sb-head b { color: #93c5fd; }
  .sb-pick { background: #141a2b; border: 1px solid rgba(148,163,184,.25); color: #cbd5e1; border-radius: 999px; padding: .2rem .65rem; font: inherit; font-size: .75rem; cursor: pointer; letter-spacing: 0; }
  .sb-strip { display: flex; gap: .5rem; overflow-x: auto; scroll-snap-type: x mandatory; padding-bottom: .2rem; scrollbar-width: thin; }
  .sbt { flex: 0 0 12.5rem; scroll-snap-align: start; background: linear-gradient(180deg, #141a2b, #0f1424); border: 1px solid rgba(148,163,184,.18); border-radius: .75rem; padding: .45rem .6rem .5rem; color: #e2e8f0; text-align: left; font: inherit; }
  button.sbt { cursor: pointer; }
  .sbt.live { border-color: #dc2626; box-shadow: 0 0 0 1px rgba(220,38,38,.35), 0 0 18px rgba(220,38,38,.18); }
  .sbt .lg { display: flex; justify-content: space-between; font-size: .68rem; font-weight: 800; letter-spacing: .05em; color: #93c5fd; margin-bottom: .25rem; }
  .sbt .row { display: grid; grid-template-columns: 1.5rem 1fr auto; align-items: center; gap: .4rem; padding: .12rem 0; font-weight: 800; }
  .sbt .row img, .sbt .row .ph { width: 1.5rem; height: 1.5rem; object-fit: contain; }
  .sbt .row.mine .nm { color: #facc15; }
  .sbt .row.lose { opacity: .6; }
  .sbt .pts { font-variant-numeric: tabular-nums; font-size: 1.05rem; }
  .sbt .foot { display: flex; justify-content: space-between; align-items: center; gap: .3rem; margin-top: .3rem; font-size: .72rem; color: #94a3b8; }
  .sbt .st { padding: .08rem .4rem; border-radius: .3rem; background: #1e293b; color: #cbd5e1; font-weight: 800; white-space: nowrap; }
  .sbt .st.live { background: #dc2626; color: #fff; }
  .sbt .st.final { background: #334155; color: #fff; }
  .sbt .tv { color: #93c5fd; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .sbt .watch { color: #fca5a5; font-weight: 800; }
  .sc-empty { color: #94a3b8; font-weight: 700; font-size: .88rem; padding: 0 .6rem; }
  .sc-empty button { background: #facc15; color: #111827; border: 0; border-radius: .35rem; font-weight: 900; padding: .15rem .5rem; cursor: pointer; margin-left: .4rem; }
  .lg-row { display: flex; gap: .3rem; flex-wrap: wrap; margin: .5rem 0; }
  .lg-row button { background: #141a2b; border: 1px solid rgba(148,163,184,.2); color: #e2e8f0; border-radius: 999px; padding: .3rem .7rem; cursor: pointer; font: inherit; font-size: .82rem; }
  .lg-row button.on { background: #a3e635; color: #0b1020; border-color: #a3e635; font-weight: 800; }
  .lg-row button.w { border-color: rgba(244,114,182,.5); }
  .lg-head { font-size: .78rem; color: #f9a8d4; font-weight: 800; letter-spacing: .05em; margin-top: .5rem; }
  .teams { display: grid; grid-template-columns: repeat(auto-fill, minmax(8.5rem, 1fr)); gap: .45rem; max-height: 20rem; overflow-y: auto; margin-top: .5rem; }
  .team { display: grid; grid-template-columns: 2rem 1fr; gap: .45rem; align-items: center; background: #141a2b; border: 1px solid transparent; border-radius: .7rem; padding: .4rem .5rem; cursor: pointer; text-align: left; color: #e2e8f0; font: inherit; font-size: .8rem; }
  .team img { width: 2rem; height: 2rem; object-fit: contain; }
  .team.on { border-color: #facc15; background: rgba(250,204,21,.1); }
  .my-teams { display: flex; gap: .35rem; flex-wrap: wrap; margin-top: .4rem; }
  .my-teams span { display: inline-flex; align-items: center; gap: .3rem; background: rgba(250,204,21,.12); border: 1px solid rgba(250,204,21,.4); border-radius: 999px; padding: .15rem .5rem .15rem .25rem; font-size: .78rem; }
  .my-teams img { width: 1.2rem; height: 1.2rem; object-fit: contain; }
  .my-teams button { background: none; border: 0; color: #94a3b8; cursor: pointer; }`;
  document.head.appendChild(css);

  const time = (iso) => new Date(iso).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  const dayWord = (iso) => new Date(iso).toDateString() === new Date().toDateString() ? 'Today' : new Date(iso).toLocaleDateString([], { weekday: 'short' });
  function tile(g, i) {
    const post = g.state === 'post', live = g.state === 'in';
    const row = (t) => `<div class="row ${t.mine ? 'mine' : ''} ${post && !t.winner ? 'lose' : ''}">${t.logo ? `<img src="${esc(t.logo)}" alt="" referrerpolicy="no-referrer" loading="lazy">` : '<span class="ph"></span>'}<span class="nm">${esc(t.abbr || t.name)}</span><span class="pts">${g.state !== 'pre' ? esc(t.score) : ''}</span></div>`;
    const status = live ? `<span class="st live">● ${esc(g.detail || 'LIVE')}</span>` : post ? `<span class="st final">${esc((g.detail || 'Final').toUpperCase())}</span>`
      : `<span class="st">${esc(dayWord(g.start))} ${esc(time(g.start))}</span>`;
    const tv = g.tv?.length && !post ? `<span class="${live ? 'watch' : 'tv'}">${live ? '▶ Watch' : '📺 ' + esc(g.tv.join(' / '))}</span>` : '';
    const inner = `<div class="lg"><span>${g.emoji} ${esc(g.label)}</span>${live && g.tv?.length ? `<span>📺 ${esc(g.tv[0])}</span>` : ''}</div>${row(g.teams[0])}${row(g.teams[1])}<div class="foot">${status}${tv}</div>`;
    return live ? `<button type="button" class="sbt live" data-game="${i}" title="Watch on Live TV">${inner}</button>` : `<div class="sbt">${inner}</div>`;
  }

  async function load() {
    try { st.data = await api(`/api/sports/scores?tz=${new Date().getTimezoneOffset()}`); } catch (_) { return; }
    const d = st.data, track = $('scTrack');
    if (!d.follows.length) {
      track.innerHTML = '<span class="sc-empty">Follow your teams to see their scores here: WNBA, NWSL, college volleyball, softball and more<button type="button" id="scStart">Pick teams</button></span>';
      $('scStart').onclick = openPicker; return;
    }
    if (!d.games.length) {
      track.innerHTML = `<span class="sc-empty">No games today for ${esc(d.follows.slice(0, 4).map((f) => f.abbr || f.name).join(', '))}${d.follows.length > 4 ? '…' : ''}. Check back on game day!</span>`;
      return;
    }
    const x = track.scrollLeft;
    track.innerHTML = d.games.map(tile).join('');
    track.scrollLeft = x;
  }
  $('scTrack').addEventListener('click', (e) => {
    const b = e.target.closest('[data-game]'); if (!b) return;
    const g = st.data?.games?.[Number(b.dataset.game)]; if (!g) return;
    const [a, h] = g.teams;
    document.dispatchEvent(new CustomEvent('fitness:action', { detail: { what: 'watchgame', game: { title: `${a.abbr || a.name} @ ${h.abbr || h.name}`, league: g.label, channels: g.tv || [] } } }));
  });

  // ---------------------------------------------------------------- team picker
  const sheet = document.createElement('div');
  sheet.className = 'fx-scrim'; sheet.id = 'teamSheet'; sheet.hidden = true;
  sheet.innerHTML = `<div class="fx-sheet" role="dialog" aria-label="Pick your teams"><h3>🏆 Pick your teams</h3>
    <p class="sub">Their games show up under the ticker: start time and channel on game day, then the live score and the final.</p>
    <div id="tpMine"></div><div id="tpLeagues"></div>
    <input class="pf-other" id="tpQ" placeholder="Search teams in this league…" style="width:100%;margin-top:.3rem" autocomplete="off">
    <div class="teams" id="tpTeams"></div>
    <div class="foot"><button class="btn" type="button" data-close>Done</button></div></div>`;
  document.body.appendChild(sheet);
  sheet.addEventListener('click', (e) => { if (e.target === sheet || e.target.closest('[data-close]')) { sheet.hidden = true; load(); } });

  function paintMine() {
    const f = st.leagues?.follows || [];
    $('tpMine').innerHTML = f.length ? `<div class="lg-head">YOUR TEAMS &amp; PLAYERS</div><div class="my-teams">${f.map((t) => `<span>${t.logo ? `<img src="${esc(t.logo)}" alt="" referrerpolicy="no-referrer">` : ''}${esc(t.name)} <small class="muted">${esc(t.league_label)}</small><button type="button" data-unf="${esc(t.league)}|${esc(t.team_id)}" aria-label="Unfollow">✕</button></span>`).join('')}</div>` : '';
  }
  async function openPicker() {
    sheet.hidden = false;
    try { st.leagues = await api('/api/sports/leagues'); } catch (err) { toast(err.message); return; }
    const L = st.leagues.leagues;
    st.league = st.league || L[0].key;
    const row = (list) => `<div class="lg-row">${list.map((l) => `<button type="button" data-lg="${l.key}" class="${l.women ? 'w' : ''} ${l.key === st.league ? 'on' : ''}">${l.emoji} ${esc(l.label)}</button>`).join('')}</div>`;
    $('tpLeagues').innerHTML = `<div class="lg-head">⭐ WOMEN'S SPORTS</div>${row(L.filter((l) => l.women))}<div class="lg-head" style="color:#93c5fd">MORE LEAGUES</div>${row(L.filter((l) => !l.women))}`;
    paintMine(); teams();
  }
  let qt = null;
  async function teams() {
    const isPlayers = !!(st.leagues?.leagues || []).find((l) => l.key === st.league)?.players;   // tennis: follow players
    $('tpQ').placeholder = isPlayers ? 'Search players (e.g. Gauff)…' : 'Search teams in this league…';
    $('tpTeams').innerHTML = `<p class="muted">Loading ${isPlayers ? 'players' : 'teams'}…</p>`;
    const q = $('tpQ').value.trim();
    let r; try { r = await api(`/api/sports/teams?league=${st.league}${q ? `&q=${encodeURIComponent(q)}` : ''}`); } catch (err) { $('tpTeams').innerHTML = `<p class="muted">${esc(err.message)}</p>`; return; }
    st.teams = r.teams;
    $('tpTeams').innerHTML = r.teams.map((t, i) => `<button type="button" class="team ${t.following ? 'on' : ''}" data-t="${i}">${t.logo ? `<img src="${esc(t.logo)}" alt="" referrerpolicy="no-referrer" loading="lazy">` : '<span></span>'}<span>${t.rank ? `<small class="muted">#${esc(t.rank)}</small> ` : ''}${esc(t.name)}${t.following ? ' ✓' : ''}</span></button>`).join('')
      || `<p class="muted">${esc(r.error || (isPlayers ? 'No ranked players match.' : 'No teams match.'))}</p>`;
  }
  $('tpQ').addEventListener('input', () => { clearTimeout(qt); qt = setTimeout(teams, 300); });
  sheet.addEventListener('click', async (e) => {
    const lg = e.target.closest('[data-lg]'), tb = e.target.closest('[data-t]'), un = e.target.closest('[data-unf]');
    if (lg) { st.league = lg.dataset.lg; $('tpQ').value = ''; sheet.querySelectorAll('[data-lg]').forEach((b) => b.classList.toggle('on', b === lg)); teams(); }
    if (tb) { const t = st.teams[Number(tb.dataset.t)];
      try { const r = await api('/api/sports/follow', { method: 'POST', body: JSON.stringify({ league: st.league, team_id: t.id, name: t.name, abbr: t.abbr, logo: t.logo, follow: !t.following }) });
        t.following = !t.following; tb.classList.toggle('on', t.following); tb.querySelector('span:last-child').innerHTML = `${t.rank ? `<small class="muted">#${esc(t.rank)}</small> ` : ''}${esc(t.name)}${t.following ? ' ✓' : ''}`; st.leagues.follows = r.follows; paintMine(); } catch (err) { toast(err.message); } }
    if (un) { const [league, team_id] = un.dataset.unf.split('|');
      try { const r = await api('/api/sports/follow', { method: 'POST', body: JSON.stringify({ league, team_id, follow: false }) }); st.leagues.follows = r.follows; paintMine(); if (league === st.league) teams(); } catch (err) { toast(err.message); } }
  });
  $('scPick').onclick = openPicker;

  load();
  st.timer = setInterval(() => { if (!document.hidden) load(); }, 60000);
})();
