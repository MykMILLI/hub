/* Fitness → 🏆 Scores: a second ticker row with today's games for the teams you follow.
   Before the game: matchup, start time and channel. During: live score. After: the final.
   ⚙ picks teams (women's leagues first). Refreshes every minute. */
(() => {
  const F = window.FitnessPage; if (!F) return;
  const $ = (id) => document.getElementById(id);
  const { api, toast, esc } = F;
  const st = { data: null, leagues: null, league: null, x: 0, last: 0, run: false, timer: null };

  const css = document.createElement('style');
  css.textContent = `
  .ticker.scores { margin-top: -.6rem; height: 2.9rem; box-shadow: inset 0 -3px 0 #2563eb; border-color: rgba(96,165,250,.35); }
  .ticker.scores .tk-badge { background: linear-gradient(180deg, #1d4ed8, #1e3a8a); }
  .ticker.scores .tk-badge b { color: #93c5fd; }
  .sc { display: inline-flex; align-items: center; gap: .45rem; color: #e2e8f0; font-weight: 800; font-size: .88rem; padding: 0 .2rem; }
  .sc .lg { color: #93c5fd; font-size: .72rem; letter-spacing: .05em; }
  .sc img { width: 1.35rem; height: 1.35rem; object-fit: contain; }
  .sc .tm { display: inline-flex; align-items: center; gap: .3rem; }
  .sc .tm.mine { color: #facc15; }
  .sc .tm.win b { color: #fff; }
  .sc .tm.lose { opacity: .7; }
  .sc .pts { font-variant-numeric: tabular-nums; min-width: 1.2rem; text-align: right; }
  .sc .st { font-size: .75rem; padding: .12rem .45rem; border-radius: .3rem; background: #1e293b; color: #cbd5e1; letter-spacing: .03em; }
  .sc .st.live { background: #dc2626; color: #fff; }
  .sc .st.final { background: #334155; color: #fff; }
  .sc .tv { color: #93c5fd; font-size: .78rem; }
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
  function chip(g) {
    const [a, h] = g.teams, post = g.state === 'post', live = g.state === 'in';
    const side = (t) => {
      const cls = ['tm', t.mine ? 'mine' : '', post && t.winner ? 'win' : '', post && !t.winner ? 'lose' : ''].join(' ');
      return `<span class="${cls}">${t.logo ? `<img src="${esc(t.logo)}" alt="" referrerpolicy="no-referrer" loading="lazy">` : ''}<b>${esc(t.abbr || t.name)}</b>${g.state !== 'pre' ? `<span class="pts">${esc(t.score)}</span>` : ''}</span>`;
    };
    const status = live ? `<span class="st live">● ${esc(g.detail)}</span>` : post ? `<span class="st final">${esc(g.detail || 'FINAL').toUpperCase()}</span>`
      : `<span class="st">${new Date(g.start).toDateString() === new Date().toDateString() ? 'TODAY' : new Date(g.start).toLocaleDateString([], { weekday: 'short' }).toUpperCase()} ${esc(time(g.start))}</span>`;
    return `<span class="sc"><span class="lg">${g.emoji} ${esc(g.label)}</span>${side(a)}<span>${g.state === 'pre' ? '@' : '–'}</span>${side(h)}${status}${g.tv?.length && g.state !== 'post' ? `<span class="tv">📺 ${esc(g.tv.join(' / '))}</span>` : ''}</span>`;
  }

  async function load() {
    try { st.data = await api(`/api/sports/scores?tz=${new Date().getTimezoneOffset()}`); } catch (_) { return; }
    const d = st.data, track = $('scTrack');
    if (!d.follows.length) {
      track.innerHTML = '<span class="sc-empty">Follow your teams to see their scores here: WNBA, NWSL, college volleyball, softball and more<button type="button" id="scStart">Pick teams</button></span>';
      $('scStart').onclick = openPicker; track.style.transform = ''; st.x = 0; return;
    }
    if (!d.games.length) {
      track.innerHTML = `<span class="sc-empty">No games today for ${esc(d.follows.slice(0, 4).map((f) => f.abbr || f.name).join(', '))}${d.follows.length > 4 ? '…' : ''}. Check back on game day!</span>`;
      track.style.transform = ''; st.x = 0; return;
    }
    const html = d.games.map(chip).join('<span class="tk-dot">◆</span>') + '<span class="tk-dot">◆</span>';
    track.innerHTML = `<div class="tk-run">${html}</div>`;
    requestAnimationFrame(() => {
      const wide = track.firstElementChild.offsetWidth > $('scView').offsetWidth;
      if (wide) { track.innerHTML += `<div class="tk-run" aria-hidden="true">${html}</div>`; roll(); } else { track.style.transform = ''; st.x = 0; }
    });
  }

  // Scrolls only when the games don't fit; pauses on hover or a tap.
  function roll() {
    if (st.run) return;
    st.run = true;
    const step = (now) => {
      const track = $('scTrack'), box = $('scores');
      const dt = st.last ? Math.min(0.1, (now - st.last) / 1000) : 0; st.last = now;
      const runs = track.children, half = runs.length > 1 ? runs[0].offsetWidth : 0;
      if (half && !box.matches(':hover') && !box.classList.contains('paused') && !document.hidden) {
        st.x -= 55 * dt; if (-st.x >= half) st.x += half;
        track.style.transform = `translate3d(${st.x}px, 0, 0)`;
      }
      requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
  $('scView').addEventListener('click', () => $('scores').classList.toggle('paused'));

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
    $('tpMine').innerHTML = f.length ? `<div class="lg-head">YOUR TEAMS</div><div class="my-teams">${f.map((t) => `<span>${t.logo ? `<img src="${esc(t.logo)}" alt="" referrerpolicy="no-referrer">` : ''}${esc(t.name)} <small class="muted">${esc(t.league_label)}</small><button type="button" data-unf="${esc(t.league)}|${esc(t.team_id)}" aria-label="Unfollow">✕</button></span>`).join('')}</div>` : '';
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
    $('tpTeams').innerHTML = '<p class="muted">Loading teams…</p>';
    const q = $('tpQ').value.trim();
    let r; try { r = await api(`/api/sports/teams?league=${st.league}${q ? `&q=${encodeURIComponent(q)}` : ''}`); } catch (err) { $('tpTeams').innerHTML = `<p class="muted">${esc(err.message)}</p>`; return; }
    st.teams = r.teams;
    $('tpTeams').innerHTML = r.teams.map((t, i) => `<button type="button" class="team ${t.following ? 'on' : ''}" data-t="${i}">${t.logo ? `<img src="${esc(t.logo)}" alt="" referrerpolicy="no-referrer" loading="lazy">` : '<span></span>'}<span>${esc(t.name)}${t.following ? ' ✓' : ''}</span></button>`).join('')
      || `<p class="muted">${esc(r.error || 'No teams match.')}</p>`;
  }
  $('tpQ').addEventListener('input', () => { clearTimeout(qt); qt = setTimeout(teams, 300); });
  sheet.addEventListener('click', async (e) => {
    const lg = e.target.closest('[data-lg]'), tb = e.target.closest('[data-t]'), un = e.target.closest('[data-unf]');
    if (lg) { st.league = lg.dataset.lg; $('tpQ').value = ''; sheet.querySelectorAll('[data-lg]').forEach((b) => b.classList.toggle('on', b === lg)); teams(); }
    if (tb) { const t = st.teams[Number(tb.dataset.t)];
      try { const r = await api('/api/sports/follow', { method: 'POST', body: JSON.stringify({ league: st.league, team_id: t.id, name: t.name, abbr: t.abbr, logo: t.logo, follow: !t.following }) });
        t.following = !t.following; tb.classList.toggle('on', t.following); tb.querySelector('span:last-child').textContent = t.name + (t.following ? ' ✓' : ''); st.leagues.follows = r.follows; paintMine(); } catch (err) { toast(err.message); } }
    if (un) { const [league, team_id] = un.dataset.unf.split('|');
      try { const r = await api('/api/sports/follow', { method: 'POST', body: JSON.stringify({ league, team_id, follow: false }) }); st.leagues.follows = r.follows; paintMine(); if (league === st.league) teams(); } catch (err) { toast(err.message); } }
  });
  $('scPick').onclick = openPicker;

  load();
  st.timer = setInterval(() => { if (!document.hidden) load(); }, 60000);
})();
