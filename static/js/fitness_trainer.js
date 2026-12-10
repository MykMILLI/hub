/* Fitness → Coach Mavae as a personal trainer.
   1. 🗺️ Program roadmap: the goal line (weigh-ins, the projection, the goal dot), the phases with
      their "why", this week's sessions and what changed in each, and her weekly check-in.
   2. 🎯 Goals: the main goal with its projected date, milestones, and the habits behind it.
   3. The guided session (replaces the plain logger): warm-up and cardio in minutes, each lift
      with cues, tempo, today's target from last time, RPE per set, a rest timer, live
      heart-rate zones with a Bluetooth strap, Mavae's voice, then a 3-question debrief.
   Server: app/blueprints/fitness_trainer.py, rules in app/services/training.py. */
(() => {
  const F = window.FitnessPage; if (!F) return;
  const $ = (id) => document.getElementById(id);
  const { api, toast, esc } = F;
  const fmtDay = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString([], { month: 'short', day: 'numeric' });
  const member = () => F.member();
  const qs = () => (member() ? `?member=${encodeURIComponent(member())}` : '');

  // ---------------------------------------------------------------- her voice
  const voice = {
    on: localStorage.getItem('fx-voice') !== 'off',
    say(text) {
      if (!this.on || !text) return;
      if (window.Mavae?.say) window.Mavae.say(text);
      else if (window.speechSynthesis) { const u = new SpeechSynthesisUtterance(text); window.speechSynthesis.speak(u); }
    },
    toggle() { this.on = !this.on; localStorage.setItem('fx-voice', this.on ? 'on' : 'off'); if (!this.on) window.Mavae?.hush?.(); return this.on; },
  };
  window.FitnessVoice = voice;

  const css = document.createElement('style');
  css.textContent = `
  .rm-head { display: flex; flex-wrap: wrap; justify-content: space-between; gap: .6rem; align-items: flex-end; }
  .rm-kick { font-size: .72rem; font-weight: 800; letter-spacing: .12em; color: #a3e635; margin: 0; }
  .rm-title { margin: .2rem 0 0; font-size: 1.45rem; }
  .rm-stats { display: flex; flex-wrap: wrap; gap: 1rem; font-size: .82rem; color: #94a3b8; }
  .rm-stats b { color: #f8fafc; font-size: 1.15rem; }
  .rm-chart { width: 100%; height: auto; display: block; margin-top: .6rem; }
  .rm-legend { display: flex; flex-wrap: wrap; gap: 1rem; font-size: .74rem; color: #94a3b8; }
  .rm-phases { display: grid; grid-template-columns: repeat(auto-fit, minmax(12rem, 1fr)); gap: .6rem; margin-top: .9rem; }
  .rm-ph { background: #0f1424; border: 1px solid rgba(148,163,184,.15); border-radius: .9rem; padding: .7rem .85rem; }
  .rm-ph.now { border-color: #a3e635; background: #111b2b; }
  .rm-ph.done { opacity: .75; }
  .rm-ph .k { font-size: .68rem; font-weight: 800; letter-spacing: .08em; }
  .rm-ph h4 { margin: .25rem 0 .3rem; font-size: .95rem; }
  .rm-ph p { margin: 0; font-size: .8rem; color: #94a3b8; line-height: 1.45; }
  .rm-row { display: flex; flex-wrap: wrap; gap: .9rem; margin-top: .9rem; }
  .rm-week { flex: 999 1 26rem; min-width: 0; display: grid; gap: .45rem; align-content: start; }
  .rm-day { display: grid; grid-template-columns: 4.2rem minmax(0,1fr) auto; gap: .6rem; align-items: center; background: #0f1424; border-radius: .7rem; padding: .55rem .7rem; }
  .rm-day.today { outline: 1px solid #a3e635; }
  .rm-day .d { font-size: .78rem; font-weight: 800; }
  .rm-day small { display: block; color: #94a3b8; font-size: .78rem; line-height: 1.4; }
  .rm-day .tag { font-size: .7rem; font-weight: 800; border-radius: 999px; padding: .15rem .5rem; background: #1e293b; color: #cbd5e1; white-space: nowrap; }
  .rm-coach { flex: 1 1 17rem; background: linear-gradient(160deg, rgba(91,33,182,.35), rgba(15,20,36,.9) 70%); border: 1px solid rgba(139,92,246,.4); border-radius: 1rem; padding: .85rem 1rem; }
  .rm-coach p { margin: .5rem 0; font-size: .88rem; line-height: 1.55; }
  .rm-coach .btns { display: flex; flex-wrap: wrap; gap: .4rem; }
  .go-main { display: flex; flex-wrap: wrap; gap: 1rem; background: #0f1424; border-radius: .9rem; padding: .8rem .9rem; margin-bottom: .7rem; }
  .go-main .l { flex: 1 1 13rem; }
  .go-main dl { display: grid; grid-template-columns: auto 1fr; gap: .2rem .7rem; font-size: .8rem; margin: .5rem 0 0; }
  .go-main dt { color: #94a3b8; } .go-main dd { margin: 0; }
  .go-bar { height: .55rem; background: #1e293b; border-radius: 999px; overflow: hidden; margin-top: .45rem; }
  .go-bar i { display: block; height: 100%; background: #a3e635; border-radius: 999px; }
  .go-ms { list-style: none; margin: .3rem 0 0; padding: 0; display: grid; gap: .3rem; font-size: .82rem; }
  .go-ms li { display: grid; grid-template-columns: 1.2rem minmax(0,1fr) auto; gap: .5rem; }
  .go-hab { display: grid; gap: .55rem; margin-top: .6rem; font-size: .84rem; }
  .go-hab .top { display: flex; justify-content: space-between; gap: .5rem; }
  .go-note { font-size: .82rem; color: #c4b5fd; margin: .6rem 0 0; }
  /* the guided session */
  #sessSheet .fx-sheet { max-width: 60rem; }
  #detailSheet { z-index: 90; }   /* a how-to opened mid-workout sits on top of the session */
  .ss-blk .howto-btn { margin: .15rem 0 .35rem; font-size: .8rem; padding: .25rem .7rem; }
  .ss-head { display: flex; flex-wrap: wrap; justify-content: space-between; gap: .6rem; align-items: flex-start; }
  .ss-clock { font-size: 2.1rem; font-weight: 800; color: #a3e635; font-variant-numeric: tabular-nums; line-height: 1; }
  .ss-tools { display: flex; gap: .35rem; flex-wrap: wrap; justify-content: flex-end; }
  .ss-coach { display: grid; grid-template-columns: 2.4rem 1fr; gap: .7rem; align-items: center; background: linear-gradient(160deg, rgba(91,33,182,.35), rgba(15,20,36,.95) 70%);
    border: 1px solid rgba(139,92,246,.4); border-radius: .9rem; padding: .7rem .85rem; margin: .7rem 0; }
  .ss-coach .face { width: 2.4rem; height: 2.4rem; border-radius: 50%; background: radial-gradient(circle at 35% 30%, #e9d5ff, #8b5cf6 55%, #5b21b6); }
  .ss-coach p { margin: 0; font-size: .92rem; line-height: 1.5; }
  .ss-ready { background: rgba(249,115,22,.12); border: 1px solid rgba(249,115,22,.4); border-radius: .8rem; padding: .55rem .75rem; font-size: .84rem; margin-bottom: .6rem; }
  .ss-zone { background: #0f1424; border-radius: .9rem; padding: .6rem .8rem; margin-bottom: .7rem; }
  .ss-zone .row1 { display: flex; justify-content: space-between; gap: .5rem; flex-wrap: wrap; font-size: .85rem; }
  .ss-zone .bars { display: flex; gap: 3px; height: .7rem; margin-top: .45rem; }
  .ss-zone .bars i { flex: 1; border-radius: 3px; opacity: .35; }
  .ss-zone .bars i.on { opacity: 1; outline: 2px solid #fff; }
  .ss-blk { background: #0f1424; border: 1px solid rgba(148,163,184,.12); border-radius: 1rem; padding: .8rem .9rem; margin-bottom: .6rem; }
  .ss-blk.on { border-color: #a3e635; background: #111b2b; }
  .ss-blk.done { opacity: .7; }
  .ss-blk h4 { margin: 0; font-size: 1.02rem; display: flex; gap: .5rem; align-items: baseline; flex-wrap: wrap; }
  .ss-blk h4 small { color: #94a3b8; font-weight: 600; font-size: .8rem; }
  .ss-k { font-size: .68rem; font-weight: 800; letter-spacing: .1em; color: #22d3ee; }
  .ss-why { font-size: .8rem; color: #a3e635; margin: .3rem 0 0; }
  .ss-last { font-size: .78rem; color: #94a3b8; margin: .15rem 0 0; }
  .ss-cues { margin: .45rem 0 0; padding-left: 1.1rem; font-size: .84rem; line-height: 1.5; color: #cbd5e1; }
  .ss-sets { display: grid; gap: .35rem; margin-top: .55rem; }
  .ss-set { display: grid; grid-template-columns: 2.6rem 4.6rem 5.2rem minmax(0,1fr) auto; gap: .4rem; align-items: center; }
  .ss-set input { width: 100%; box-sizing: border-box; background: #0b1020; border: 1px solid rgba(148,163,184,.25); color: #f8fafc; border-radius: .5rem; padding: .45rem .5rem; font: inherit; }
  .ss-set .rpe { display: flex; gap: 2px; flex-wrap: wrap; }
  .ss-set .rpe button { background: #141a2b; border: 1px solid rgba(148,163,184,.2); color: #cbd5e1; border-radius: .4rem; padding: .35rem .45rem; font: inherit; font-size: .78rem; cursor: pointer; min-width: 1.9rem; }
  .ss-set .rpe button.on { background: #a3e635; color: #0b1020; border-color: #a3e635; font-weight: 800; }
  .ss-set .ok { background: #141a2b; border: 1px solid rgba(148,163,184,.25); color: #e2e8f0; border-radius: .5rem; padding: .45rem .7rem; cursor: pointer; font: inherit; font-weight: 800; }
  .ss-set.done .ok { background: #a3e635; color: #0b1020; border-color: #a3e635; }
  .ss-set .n { color: #94a3b8; font-size: .82rem; }
  .ss-timed { display: flex; flex-wrap: wrap; gap: .5rem; align-items: center; margin-top: .55rem; }
  .ss-timed .t { font-size: 1.6rem; font-weight: 800; font-variant-numeric: tabular-nums; min-width: 4.5rem; }
  .ss-acts { display: flex; gap: .35rem; flex-wrap: wrap; margin-top: .5rem; }
  .ss-media { margin-top: .5rem; }
  .ss-frames { position: relative; width: min(100%, 22rem); aspect-ratio: 4/3; background: #fff; border-radius: .6rem; overflow: hidden; }
  .ss-frames img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; }
  .ss-frames img.b { animation: ssFlip 2.4s ease-in-out infinite; }
  @keyframes ssFlip { 0%, 40% { opacity: 0; } 50%, 90% { opacity: 1; } 100% { opacity: 0; } }
  .ss-media video, .ss-media img { max-width: 100%; max-height: 14rem; border-radius: .6rem; background: #000; }
  .ss-rest { position: fixed; inset: auto 0 0 0; z-index: 2000; background: #140f2b; border-top: 1px solid rgba(139,92,246,.5); padding: .9rem 1rem 1.1rem; box-shadow: 0 -10px 30px rgba(0,0,0,.5); display: grid; gap: .35rem; justify-items: center; text-align: center; }
  .ss-rest[hidden] { display: none; }
  .ss-rest .t { font-size: 2.6rem; font-weight: 800; color: #c4b5fd; font-variant-numeric: tabular-nums; line-height: 1; }
  .db-scale { display: flex; gap: .3rem; flex-wrap: wrap; }
  .db-scale button { background: #141a2b; border: 1px solid rgba(148,163,184,.25); color: #e2e8f0; border-radius: .55rem; padding: .5rem .7rem; font: inherit; cursor: pointer; min-width: 2.6rem; }
  .db-scale button.on { background: #a3e635; color: #0b1020; border-color: #a3e635; font-weight: 800; }
  .ss-head { align-items: center; gap: .7rem; flex-wrap: nowrap; }
  .ss-bars { display: flex; gap: 4px; margin: .7rem 0 .2rem; }
  .ss-bars button { flex: 1; height: .5rem; min-width: .6rem; border: 0; border-radius: 999px; background: rgba(148,163,184,.2); cursor: pointer; padding: 0; }
  .ss-bars button.done { background: #a3e635; } .ss-bars button.on { background: #f97316; } .ss-bars button.next { background: rgba(249,115,22,.45); }
  .ss-name { font-size: 1.6rem !important; font-weight: 900; margin: .15rem 0 0 !important; line-height: 1.15; }
  .ss-dose { margin: .25rem 0 .5rem; color: #cbd5e1; font-size: .9rem; }
  .ss-target { background: #141a2b; border: 1px solid rgba(163,230,53,.3); border-radius: .8rem; padding: .6rem .8rem; font-size: .9rem; margin: .3rem 0 .6rem; }
  .ss-target b { color: #a3e635; } .ss-target span { color: #94a3b8; }
  .ss-row { width: 100%; display: grid; grid-template-columns: 3.6rem minmax(0,1fr) auto 2.4rem; gap: .6rem; align-items: center; text-align: left; background: #141a2b; color: #64748b;
    border: 1px solid transparent; border-radius: .8rem; padding: .55rem .7rem; font: inherit; cursor: pointer; min-height: 3rem; }
  .ss-row b { font-size: 1.1rem; } .ss-row small { color: #94a3b8; font-size: .75rem; }
  .ss-row i { font-style: normal; width: 2.2rem; height: 2.2rem; border-radius: .6rem; display: grid; place-items: center; font-weight: 900; background: #1b2338; color: #a3e635; }
  .ss-row.now { border-color: #a3e635; background: #182238; color: #eef2ff; }
  .ss-row.done { color: #a3e635; } .ss-row.done i { background: #a3e635; color: #0b1020; }
  .ss-nudge { display: flex; flex-wrap: wrap; align-items: center; gap: .4rem; padding: .5rem .7rem .7rem; font-size: .85rem; color: #94a3b8; }
  .ss-nudge .ng { display: inline-flex; align-items: center; gap: .4rem; margin-right: .8rem; } .ss-nudge .ng > span { min-width: 2.2rem; }
  .ss-nudge b { color: #f8fafc; min-width: 2.2rem; text-align: center; font-size: 1.05rem; }
  .ss-nudge .btn { min-width: 2.6rem; min-height: 2.6rem; font-size: 1.1rem; }
  .ss-nudge .feel { display: flex; gap: .3rem; flex-basis: 100%; } .ss-nudge .feel .on { background: #a3e635; color: #0b1020; }
  .ss-big { display: flex; align-items: baseline; gap: .8rem; margin: .3rem 0; } .ss-big .t { font-size: 2.8rem; font-weight: 900; font-variant-numeric: tabular-nums; color: #f8fafc; }
  .ss-prof { width: 100%; height: 40px; display: block; margin: .3rem 0 .5rem; }
  .ss-foot { position: sticky; bottom: -1.3rem; background: linear-gradient(transparent, #0f1424 25%); padding: 1rem 0 .3rem; margin-top: .4rem; display: grid; gap: .5rem; }
  .ss-next { background: #140f2b; border: 1px solid rgba(139,92,246,.45); border-radius: .8rem; padding: .55rem .8rem; font-size: .88rem; }
  .ss-next b { color: #c4b5fd; margin-right: .3rem; }
  .ss-go { display: grid; grid-template-columns: 3.2rem 1fr 3.2rem; gap: .5rem; } .ss-go .btn { min-height: 3.4rem; font-size: 1.05rem; }
  .ss-go .btn[disabled] { opacity: .35; }
  .ss-tools { display: flex; gap: .35rem; flex-wrap: wrap; margin-top: .5rem; }
  @media (max-width: 560px) { .ss-set { grid-template-columns: 2.2rem 1fr 1fr; } .ss-set .rpe { grid-column: 1 / -1; } .ss-set .ok { grid-column: 1 / -1; } }`;
  document.head.appendChild(css);

  // ================================================================ 1. roadmap
  let RM = null;
  async function loadRoadmap() {
    const card = $('roadmapCard'); if (!card) return;
    try { RM = await api(`/api/fitness/roadmap${qs()}`); } catch (_) { return; }
    card.hidden = false;
    paintWeek();
    paintRoadmap();
  }

  function chart(goal, plan) {
    const W = 1000, H = 250, L = 46, R = 20, T = 16, B = 30;
    const pts = (goal?.points || []).map((p) => ({ t: new Date(`${p.day}T12:00:00`).getTime(), v: p.v }));
    const day = 864e5, now = Date.now();
    const ends = [now];
    if (pts.length) ends.push(pts[0].t, pts[pts.length - 1].t);
    if (plan) { ends.push(new Date(`${plan.starts_on}T12:00:00`).getTime(), new Date(`${plan.blocks[plan.blocks.length - 1].to}T12:00:00`).getTime()); }
    const eta = goal?.eta ? new Date(`${goal.eta}T12:00:00`).getTime() : null;
    const due = goal?.due ? new Date(`${goal.due}T12:00:00`).getTime() : null;
    if (eta && eta - now < 400 * day) ends.push(eta);
    if (due) ends.push(due);
    const x0 = Math.min(...ends) - 3 * day, x1 = Math.max(...ends) + 7 * day;
    const vals = pts.map((p) => p.v).concat(goal ? [goal.target, goal.start].filter((v) => v != null) : []);
    const has = vals.length > 0;
    const lo = has ? Math.min(...vals) : 0, hi = has ? Math.max(...vals) : 1, pad = Math.max(1, (hi - lo) * 0.12);
    const y0 = lo - pad, y1 = hi + pad;
    const X = (t) => L + ((t - x0) / (x1 - x0)) * (W - L - R), Y = (v) => T + (1 - (v - y0) / (y1 - y0)) * (H - T - B);
    let s = `<svg class="rm-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(goal ? `${goal.title}: ${goal.current} ${goal.unit} now, goal ${goal.target}${goal.eta ? `, projected ${fmtDay(goal.eta)}` : ''}` : 'Program phases')}">`;
    const tint = { 1: '#22d3ee', 2: '#a3e635', 3: '#f97316', 4: '#ef4444', 5: '#a78bfa', 0: '#94a3b8' };
    if (plan) plan.blocks.forEach((b) => {
      const a = X(new Date(`${b.from}T00:00:00`).getTime()), z = X(new Date(`${b.to}T23:59:00`).getTime());
      s += `<rect x="${a.toFixed(1)}" y="${T}" width="${Math.max(2, z - a).toFixed(1)}" height="${H - T - B}" fill="${tint[b.phase]}" opacity="${b.status === 'now' ? 0.12 : 0.06}"/>`;
      s += `<text x="${(a + 6).toFixed(1)}" y="${T + 12}" font-size="11" fill="${tint[b.phase]}" font-weight="700">${esc(b.short)}</text>`;
    });
    if (has) for (let i = 0; i <= 3; i++) { const v = y0 + ((y1 - y0) * i) / 3; s += `<line x1="${L}" x2="${W - R}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}" stroke="#1e2940"/><text x="4" y="${(Y(v) + 4).toFixed(1)}" font-size="11" fill="#64748b">${v.toFixed(0)}</text>`; }
    const months = [];
    for (let d = new Date(x0); d.getTime() < x1; d.setDate(d.getDate() + 1)) if (d.getDate() === 1) months.push(new Date(d));
    months.forEach((m) => { s += `<text x="${X(m.getTime()).toFixed(1)}" y="${H - 8}" font-size="11" fill="#64748b">${m.toLocaleDateString([], { month: 'short' })}</text>`; });
    s += `<line x1="${X(now).toFixed(1)}" x2="${X(now).toFixed(1)}" y1="${T}" y2="${H - B}" stroke="#334155" stroke-dasharray="3 4"/>`;
    if (goal && goal.target != null) {
      s += `<line x1="${L}" x2="${W - R}" y1="${Y(goal.target).toFixed(1)}" y2="${Y(goal.target).toFixed(1)}" stroke="#a3e635" stroke-dasharray="2 6" opacity=".7"/>`;
      if (pts.length > 1) s += `<polyline points="${pts.map((p) => `${X(p.t).toFixed(1)},${Y(p.v).toFixed(1)}`).join(' ')}" fill="none" stroke="#e2e8f0" stroke-width="2.5" stroke-linejoin="round"/>`;
      pts.forEach((p) => { s += `<circle cx="${X(p.t).toFixed(1)}" cy="${Y(p.v).toFixed(1)}" r="3" fill="#e2e8f0"/>`; });
      const last = pts[pts.length - 1];
      const end = eta && eta - now < 400 * day ? eta : due;
      if (last && end) s += `<line x1="${X(last.t).toFixed(1)}" y1="${Y(last.v).toFixed(1)}" x2="${X(end).toFixed(1)}" y2="${Y(goal.target).toFixed(1)}" stroke="${eta ? '#22d3ee' : '#64748b'}" stroke-width="2.2" stroke-dasharray="7 6"/>`;
      if (last) s += `<circle cx="${X(last.t).toFixed(1)}" cy="${Y(last.v).toFixed(1)}" r="6" fill="#22d3ee" stroke="#070b16" stroke-width="3"/>`;
      if (end) s += `<circle cx="${X(end).toFixed(1)}" cy="${Y(goal.target).toFixed(1)}" r="8" fill="#a3e635" stroke="#070b16" stroke-width="3"/><text x="${Math.min(W - 60, X(end) + 10).toFixed(1)}" y="${(Y(goal.target) - 10).toFixed(1)}" font-size="11" font-weight="800" fill="#a3e635">${esc(fmtDay(new Date(end).toISOString().slice(0, 10)))}</text>`;
    }
    return `${s}</svg>`;
  }

  function paintRoadmap() {
    const card = $('roadmapCard'), d = RM, p = d.plan, g = d.goal;
    if (!p && !g) {
      card.innerHTML = `<div class="rm-head"><div><p class="rm-kick">YOUR PROGRAM</p><h2 class="rm-title">No program yet</h2></div></div>
        <p class="muted">${esc(d.checkin)}</p><button class="btn go" type="button" data-rm-ask="Build me a 12-week training plan for my goal">Build my program</button>`;
      return;
    }
    const kick = p ? `YOUR PROGRAM · WEEK ${p.week} OF ${p.weeks}` : 'YOUR GOAL';
    const stat = g ? `<div class="rm-stats"><span><b>${g.current ?? '–'}</b> ${esc(g.unit)} now</span>${g.changed ? `<span><b style="color:#a3e635">${g.changed > 0 ? '−' : '+'}${Math.abs(g.changed)}</b> ${esc(g.unit)} so far</span>` : ''}
      <span>Goal <b>${g.target}</b>${g.eta ? ` · on pace for <b style="color:#22d3ee">${fmtDay(g.eta)}</b>` : g.status === 'need_more' ? ' · a few more weigh-ins for a projection' : g.status === 'off_track' ? ' · <b style="color:#f97316">trend is the wrong way</b>' : ''}</span></div>` : '';
    const legend = g ? `<div class="rm-legend"><span>● weigh-ins</span><span style="color:#22d3ee">- - where you're heading${g.rate_week != null ? ` (${g.rate_week > 0 ? '+' : ''}${g.rate_week} ${esc(g.unit)}/week)` : ''}</span><span style="color:#a3e635">● goal</span>${p ? '<span>shaded = program phase</span>' : ''}</div>` : '';
    const phases = p ? `<div class="rm-phases">${p.blocks.map((b) => `<div class="rm-ph ${b.status}"><div class="k" style="color:${b.phase ? { 1: '#22d3ee', 2: '#a3e635', 3: '#f97316', 4: '#ef4444', 5: '#a78bfa' }[b.phase] : '#94a3b8'}">WEEK${b.start === b.end ? '' : 'S'} ${b.start}${b.start === b.end ? '' : `–${b.end}`}${b.status === 'now' ? ' · YOU ARE HERE' : b.status === 'done' ? ' · DONE ✓' : ''}</div>
      <h4>${esc(b.name)}</h4><p>${esc(b.focus)} <b style="color:#cbd5e1">Why:</b> ${esc(b.why)}</p></div>`).join('')}</div>` : '';
    const days = p ? `<div class="rm-week"><b>This week · what changes and why</b>${p.days.map((x) => `<div class="rm-day ${x.status === 'today' ? 'today' : ''}">
      <span class="d" style="color:${x.status === 'done' ? '#a3e635' : x.status === 'today' ? '#f8fafc' : x.status === 'missed' ? '#f97316' : '#64748b'}">${x.day}${x.status === 'done' ? ' ✓' : x.status === 'today' ? ' · today' : ''}</span>
      <div><b>${esc(x.title)}</b>${x.changes.length ? x.changes.map((c) => `<small>${esc(c.why)}</small>`).join('') : `<small>${esc(x.focus || 'Same as last week: own the reps.')}</small>`}</div>
      <span class="tag">${x.changes[0] ? esc(x.changes[0].label) : `${x.minutes} min`}</span></div>`).join('')}
      ${p.zone_min_week ? `<small class="muted">${p.zone_min_week} Target Zone minutes this week</small>` : ''}</div>` : '';
    card.innerHTML = `<div class="rm-head"><div><p class="rm-kick">${kick}</p><h2 class="rm-title">${esc(p ? p.title : g.title)}${g && p ? ` <small class="muted" style="font-size:.85rem">· ${esc(g.title)}</small>` : ''}</h2></div>
      <div style="display:flex;gap:.4rem;flex-wrap:wrap">${p ? '<button class="btn go sm" type="button" data-fx="start">▶ Start today\'s session</button>' : ''}<button class="btn sm" type="button" data-rm-goals>🎯 Goals</button></div></div>
      ${stat}${chart(g, p)}${legend}${phases}
      <div class="rm-row">${days}<aside class="rm-coach"><div class="who" style="display:flex;gap:.6rem;align-items:center"><div class="face" aria-hidden="true" style="width:2.2rem;height:2.2rem;border-radius:50%;background:radial-gradient(circle at 35% 30%,#e9d5ff,#8b5cf6 55%,#5b21b6)"></div><div><b>Coach Mavae</b><div class="muted" style="font-size:.75rem">${p ? `Week ${p.week} check-in` : 'Check-in'}</div></div></div>
        <p>${esc(d.checkin)}</p>${d.readiness?.why ? `<p class="muted" style="font-size:.78rem">Readiness ${d.readiness.score}/100: ${esc(d.readiness.why)}</p>` : ''}
        <div class="btns"><button class="btn sm" type="button" data-rm-ask="How do you feel about this week? Here's how I'm feeling: ">How I feel this week</button><button class="btn sm" type="button" data-rm-ask="Something hurts: ">Something hurts</button><button class="btn sm" type="button" data-rm-ask="Explain my program phases and what's coming next">What's next?</button></div></aside></div>`;
  }
  document.addEventListener('click', (e) => {
    const a = e.target.closest('[data-rm-ask]');
    if (a) {
      const text = a.dataset.rmAsk;
      if (/: $/.test(text)) { const box = $('coachInput'); box.value = text; box.focus(); box.scrollIntoView({ behavior: 'smooth', block: 'center' }); }
      else F.ask(text);
    }
    if (e.target.closest('[data-rm-goals]')) $('goalOverview')?.closest('.card')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });

  // Today tab: this week Mon–Sun (done, today, missed, rest) and Mavae's readiness call.
  function paintWeek() {
    const chip = $('readyChip'), r = RM?.readiness;
    if (chip && r) {
      chip.hidden = false;
      chip.textContent = `Ready ${r.score}/100`;
      chip.title = r.why ? `${r.why}. ${r.plan}` : r.plan;
      chip.style.color = r.call === 'go' ? '#a3e635' : r.call === 'easy' ? '#fb923c' : '#f87171';
    }
    const card = $('weekCard'), p = RM?.plan;
    if (!card) return;
    if (!p || !p.days.length) { card.hidden = true; return; }
    const start = new Date(`${p.starts_on}T12:00:00`); start.setDate(start.getDate() + (p.week - 1) * 7);
    const byDate = Object.fromEntries(p.days.map((d) => [d.date, d]));
    const cells = [];
    for (let k = 0; k < 7; k++) {
      const d = new Date(start); d.setDate(start.getDate() + k);
      const iso = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
      const x = byDate[iso], today = iso === new Date().toLocaleDateString('en-CA');
      const st = x ? x.status : today ? 'today' : 'rest';
      cells.push(`<div class="${st}" title="${esc(x ? x.title : 'Rest')}">${d.toLocaleDateString([], { weekday: 'short' })}<b>${st === 'done' ? '✓' : st === 'missed' ? '!' : st === 'today' ? '●' : x ? '○' : '–'}</b>${esc(x ? x.title : 'Rest')}</div>`);
    }
    card.hidden = false;
    $('weekStrip').innerHTML = cells.join('');
    $('weekSub').textContent = `${p.days.filter((d) => d.status === 'done').length} of ${p.days.length} done · week ${p.week} of ${p.weeks}`;
  }

  // Progress tab: 12 weeks of done / missed / rest, and the main lifts.
  let progLoaded = '';
  async function loadProgress(force) {
    const card = $('progressCard'); if (!card) return;
    if (!force && progLoaded === (member() || '')) return;
    let d; try { d = await api(`/api/fitness/progress${qs()}`); } catch (err) { card.innerHTML = `<p class="muted">${esc(err.message)}</p>`; return; }
    progLoaded = member() || '';
    const today = new Date().toLocaleDateString('en-CA');
    const pad = new Array(Math.max(0, 84 - d.calendar.length)).fill({ state: 'future' });
    const cal = d.calendar.concat(pad.map((x, k) => ({ ...x, day: '' })));
    const label = ['M', '', 'W', '', 'F', '', 'S'].map((x) => `<span>${x}</span>`).join('');
    const pct = d.planned ? Math.round((d.done / d.planned) * 100) : null;
    card.innerHTML = `<div class="g-prog">
      <div><h2>🗓️ Consistency · 12 weeks <small>${d.planned ? `${d.done} of ${d.planned} planned · ${pct}%` : 'every day you trained'}</small></h2>
        <div class="pg-cal">${label}${cal.map((c) => `<i class="${c.state}${c.day === today ? ' today' : ''}" title="${esc(c.day ? `${c.day}${c.what ? `: ${c.what}` : ''}` : '')}"></i>`).join('')}</div>
        <p class="muted" style="font-size:.75rem;margin:.5rem 0 0"><span style="color:#a3e635">■</span> trained · <span style="color:#fb923c">■</span> missed a planned day · <span style="color:#64748b">■</span> rest</p></div>
      <div><h2>💪 Your main lifts <small>best set · change over 4 weeks</small></h2>
        ${d.lifts.length ? `<table class="pg-t"><thead><tr><th scope="col">Lift</th><th scope="col">Best set</th><th scope="col">4 weeks</th><th scope="col">Last done</th></tr></thead><tbody>
          ${d.lifts.map((l) => `<tr><th scope="row" style="text-transform:none;letter-spacing:0;color:#eef2ff;font-size:.9rem">${esc(l.name)}</th><td>${esc(l.best)}</td><td class="${l.change.startsWith('+') ? 'up' : ''}">${esc(l.change)}</td><td class="muted">${l.last ? fmtDay(l.last) : ''}</td></tr>`).join('')}</tbody></table>`
          : '<p class="muted">Finish a guided session and your lifts show up here, with your best sets and how they’re climbing.</p>'}</div></div>`;
  }
  document.addEventListener('fitness:tab', (e) => { if (e.detail === 'progress') loadProgress(); });

  // ================================================================ 2. goals
  async function loadGoals() {
    const box = $('goalOverview'); if (!box) return;
    let d; try { d = await api(`/api/fitness/goals/overview${qs()}`); } catch (_) { return; }
    const g = d.main;
    const main = g ? `<div class="go-main"><div class="l"><div class="rm-kick" style="color:${g.status === 'on_track' || g.status === 'done' ? '#a3e635' : g.status === 'behind' || g.status === 'off_track' ? '#f97316' : '#94a3b8'}">MAIN GOAL · ${esc({ on_track: 'ON TRACK', behind: 'BEHIND', off_track: 'OFF TRACK', done: 'DONE', need_more: 'MORE WEIGH-INS NEEDED' }[g.status] || 'IN PROGRESS')}</div>
      <b style="font-size:1.05rem">${esc(g.title)}</b><div class="muted" style="font-size:.8rem">${g.start} → ${g.target} ${esc(g.unit)}</div>
      <div class="go-bar"><i style="width:${Math.round(g.progress * 100)}%"></i></div><small class="muted">${g.changed ? `${Math.abs(g.changed)} of ${Math.abs(g.start - g.target).toFixed(1)} ${esc(g.unit)} · ` : ''}${Math.round(g.progress * 100)}%</small>
      <dl>${g.needed_week != null ? `<dt>Pace needed</dt><dd>${Math.abs(g.needed_week)} ${esc(g.unit)} a week</dd>` : ''}${g.rate_week != null ? `<dt>Your pace</dt><dd style="color:#a3e635">${Math.abs(g.rate_week)} ${esc(g.unit)} a week</dd>` : ''}${g.eta ? `<dt>Projected</dt><dd style="color:#22d3ee">${fmtDay(g.eta)}</dd>` : ''}</dl></div>
      <div class="l"><b style="font-size:.9rem">Milestones</b><ul class="go-ms">${g.milestones.map((m) => `<li><span style="color:${m.done ? '#a3e635' : m.eta ? '#22d3ee' : '#64748b'}">${m.done ? '✓' : m.eta ? '→' : '○'}</span><span>${m.value} ${esc(g.unit)}</span><span class="muted">${m.done ? fmtDay(m.day) : m.eta ? `~${fmtDay(m.eta)}` : ''}</span></li>`).join('')}</ul></div></div>` : '';
    const habits = d.habits.length ? `<b style="font-size:.9rem">The habits that get you there</b><div class="go-hab">${d.habits.map((h) => `<div><div class="top"><span>${esc(h.name)}</span><b style="color:${h.progress >= .85 ? '#a3e635' : h.progress >= .6 ? '#22d3ee' : '#f97316'}">${esc(h.label)}</b></div>
      <div class="go-bar"><i style="width:${Math.round(h.progress * 100)}%;background:${h.progress >= .85 ? '#a3e635' : h.progress >= .6 ? '#22d3ee' : '#f97316'}"></i></div></div>`).join('')}</div>${d.note ? `<p class="go-note">Mavae: “${esc(d.note)}”</p>` : ''}` : '';
    const others = d.goals.filter((x) => x.eta).map((x) => `<small class="muted" style="display:block">${esc(x.title)}: projected ${fmtDay(x.eta)}</small>`).join('');
    box.innerHTML = main + habits + others + (main || habits ? '<hr style="border:0;border-top:1px solid rgba(148,163,184,.15);margin:.8rem 0">' : '');
  }

  // ================================================================ 3. the guided session
  // One move at a time. Each set shows today's target; "Done" logs it as written, and a tap on a
  // set nudges reps or weight with − / + when you did something different (no typing).
  // Supersets alternate (B1 set 1 → B2 set 1 → rest). Cardio blocks with treadmill segments
  // drive the treadmill (speed and incline) when Chrome is connected to it over Bluetooth.
  const SS = { data: null, started: 0, timer: null, blocks: [], view: 0, open: null, hr: null, bpm: 0, zoneSec: 0, hrSum: 0, hrN: 0, hrMax: 0,
    lastZone: 0, rest: null, timed: {}, tm: null, tmLib: null };
  const sheet = document.createElement('div');
  sheet.className = 'fx-scrim'; sheet.id = 'sessSheet'; sheet.hidden = true;
  sheet.innerHTML = '<div class="fx-sheet" role="dialog" aria-label="Workout session"><div id="ssBody"></div></div>';
  document.body.appendChild(sheet);
  const rest = document.createElement('div');
  rest.className = 'ss-rest'; rest.hidden = true;
  rest.innerHTML = '<small class="muted">REST</small><div class="t" id="restT">1:00</div><div id="restNext" style="font-size:.95rem"></div><div style="display:flex;gap:.4rem"><button class="btn sm" type="button" id="restMore">+15 s</button><button class="btn go sm" type="button" id="restSkip">I\'m ready</button></div>';
  document.body.appendChild(rest);

  const unit = () => (SS.data?.imperial ? 'lb' : 'kg');
  const showLoad = (kg) => (kg ? (SS.data.imperial ? Math.round((kg * 2.20462) / 2.5) * 2.5 : Math.round(kg * 2) / 2) : 0);
  const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
  const loadStep = (kg) => (SS.data.imperial ? ((kg || 0) < 9 ? 2.5 : 5) / 2.20462 : ((kg || 0) < 9 ? 1 : 2.5));
  const FEEL = [[6, 'Easy'], [7, 'Just right'], [9, 'Grind']];

  async function open(w) {
    if ((w.kind === 'treadmill' || /treadmill/i.test(w.title || '')) && window.FitnessTreadmill && !(w.exercises || []).length) { window.FitnessTreadmill.open(w.title); return; }
    sheet.hidden = false;
    $('ssBody').innerHTML = '<p class="muted">Coach Mavae is setting up your session…</p>';
    let d;
    try { d = await api('/api/fitness/session', { method: 'POST', body: JSON.stringify({ member: member(), title: w.title, kind: w.kind || 'strength', exercises: w.exercises || [] }) }); }
    catch (err) { $('ssBody').innerHTML = `<p class="muted">${esc(err.message)}</p><button class="btn" type="button" data-ss-close>Close</button>`; return; }
    const blocks = d.blocks.map((b) => {
      const kg = b.progress?.target_kg || null;
      return { ...b, done: [], rpes: {}, plan: Array.from({ length: b.sets }, () => ({ reps: b.hi, kg })) };
    });
    Object.assign(SS, { data: d, started: Date.now(), blocks, open: null, zoneSec: 0, hrSum: 0, hrN: 0, hrMax: 0, timed: {} });
    SS.view = upNext()?.[0] ?? 0;
    paintSession();
    clearInterval(SS.timer);
    SS.timer = setInterval(tick, 1000);
    say(`${d.readiness.call !== 'go' ? d.readiness.plan + ' ' : ''}${d.focus}`);
  }

  // the order sets are done in: straight through, except supersets alternate
  function steps() {
    const B = SS.blocks, out = [];
    for (let i = 0; i < B.length;) {
      const b = B[i], c = B[i + 1];
      if (b.group && c && c.group === b.group) {
        for (let s = 0; s < Math.max(b.sets, c.sets); s++) { if (s < b.sets) out.push([i, s]); if (s < c.sets) out.push([i + 1, s]); }
        i += 2;
      } else { for (let s = 0; s < b.sets; s++) out.push([i, s]); i++; }
    }
    return out;
  }
  const upNext = () => steps().find(([i, s]) => !SS.blocks[i].done.includes(s));
  const partner = (i) => { const b = SS.blocks[i]; if (!b.group) return null; const j = SS.blocks.findIndex((x, k) => k !== i && x.group === b.group); return j < 0 ? null : j; };

  function coachLine(text) { const el = $('ssSay'); if (el) el.textContent = text; }
  function say(text) { coachLine(text); voice.say(text); }

  function paintSession() {
    const d = SS.data, z = d.zones;
    $('ssBody').innerHTML = `<div class="ss-head">
        <button class="btn sm" type="button" data-ss-close aria-label="Close the workout">✕</button>
        <div style="flex:1;min-width:0"><div class="ss-k">${esc(d.phase || 'WORKOUT')}</div><h3 style="margin:.1rem 0 0">${esc(d.title)}</h3>
          <small class="muted">About ${d.minutes || 45} min · target effort ${SS.blocks.find((b) => b.type === 'sets')?.rpe || 7}/10</small></div>
        <div style="text-align:right"><div class="ss-clock" id="ssClock">0:00</div></div></div>
      <div class="ss-bars" id="ssBars"></div>
      ${d.readiness.call !== 'go' ? `<div class="ss-ready"><b>Readiness ${d.readiness.score}/100</b> (${esc(d.readiness.why)}). ${esc(d.readiness.plan)}</div>` : ''}
      <div class="ss-coach"><div class="face" aria-hidden="true"></div><p id="ssSay">${esc(d.focus)}</p></div>
      <div class="ss-zone" id="ssZone" ${SS.hr ? '' : 'hidden'}><div class="row1"><span><b id="ssBpm" style="font-size:1.3rem">–</b> bpm · <b id="ssZname">–</b></span><span><b id="ssTz" style="color:#f97316">0</b> of ${z.goal_min} Target Zone minutes (${z.target_from}+ bpm)</span></div>
        <div class="bars">${z.zones.map((x) => `<i data-z="${x.n}" style="background:${x.color}" title="${esc(x.name)} ${x.bpm_lo}-${x.bpm_hi}"></i>`).join('')}</div></div>
      <div id="ssFocus"></div>
      <div class="ss-foot" id="ssFoot"></div>
      <div class="ss-tools"><button class="btn sm" type="button" id="ssVoice">${voice.on ? '🔊 Voice on' : '🔇 Voice off'}</button>
        <button class="btn sm" type="button" id="ssHr">${SS.hr ? '❤️ Connected' : '❤️ Heart-rate strap'}</button>
        <button class="btn sm" type="button" data-fx="music">🎵 Music</button><button class="btn sm" type="button" data-fx="tv">📺 TV</button>
        <button class="btn sm" type="button" id="ssFinish">Finish &amp; save</button></div>
      <details style="margin:.6rem 0 0"><summary class="muted" style="cursor:pointer">The trainer rules I'm using</summary><ul class="ss-cues">${d.rules.map((r) => `<li>${esc(r)}</li>`).join('')}${(d.notes || []).map((r) => `<li>${esc(r)}</li>`).join('')}</ul></details>`;
    paintFocus();
  }

  function paintBars() {
    const nx = upNext();
    $('ssBars').innerHTML = SS.blocks.map((b, i) => {
      const state = b.done.length >= b.sets ? 'done' : i === SS.view ? 'on' : nx && nx[0] === i ? 'next' : '';
      return `<button type="button" class="${state}" data-go="${i}" title="${esc(`${b.label || i + 1} · ${b.name}`)}" aria-label="${esc(`Go to ${b.name}`)}"></button>`;
    }).join('');
  }

  // Every move gets a "How to" (video, photos, steps), even before anything is saved for it.
  const howtoBtn = (name) => name ? `<button type="button" class="howto-btn" data-metric="howto:${esc(name)}" title="How to do ${esc(name)}">🎥 How to do it</button>` : '';
  function media(b) {
    const yt = (id) => window.FitnessYouTube ? window.FitnessYouTube.frame(id, false) : '';
    const shot = b.youtube ? yt(b.youtube.id) : b.video ? `<video src="${esc(b.video)}" controls muted playsinline loop preload="none"></video>`
      : b.frames?.length === 2 ? `<div class="ss-frames" role="img" aria-label="Start and finish positions"><img src="${esc(b.frames[0])}" alt="" loading="lazy"><img class="b" src="${esc(b.frames[1])}" alt="" loading="lazy"></div>`
        : b.image || b.frames?.[0] ? `<img src="${esc(b.image || b.frames[0])}" alt="" loading="lazy">` : '';
    return shot || b.steps?.length ? `<details class="ss-media"${b.youtube ? '' : ` data-ythow="${esc(b.name || '')}"`}><summary class="muted" style="cursor:pointer">▶ Watch the demo</summary>${shot}${b.steps?.length ? `<ol class="ss-cues">${b.steps.map((t) => `<li>${esc(t)}</li>`).join('')}</ol>` : ''}</details>` : '';
  }
  const setText = (b, p) => `${p.kg ? `${showLoad(p.kg)} ${unit()} × ` : ''}${p.reps}${p.kg ? '' : ' reps'}`;

  function paintFocus() {
    paintBars();
    const i = SS.view, b = SS.blocks[i], j = partner(i);
    const cues = b.cues?.length ? `<ul class="ss-cues">${b.cues.map((c) => `<li>${esc(c)}</li>`).join('')}</ul>` : '';
    const kind = b.section === 'warmup' ? 'WARM-UP' : b.section === 'cooldown' ? 'COOL-DOWN' : b.section === 'finisher' ? 'FINISHER' : (b.pattern || 'strength').toUpperCase();
    const kick = [b.label || String(i + 1), kind].filter((x, n, a) => a.indexOf(x) === n).map(esc).join(' · ');
    let body = '';
    if (b.type === 'timed' && b.treadmill) body = treadView(i);
    else if (b.type === 'timed') {
      const t = SS.timed[i] || {}, sec = t.left ?? b.seconds;
      body = `<div class="ss-big"><span class="t" data-tleft="${i}">${mmss(sec)}</span>${b.sets > 1 ? `<small class="muted">round ${Math.min(b.done.length + 1, b.sets)} of ${b.sets}</small>` : ''}</div>
        <div class="ss-acts"><button class="btn go" type="button" data-tgo="${i}">${t.run ? '⏸ Pause' : '▶ Start the clock'}</button></div>`;
    } else {
      const pr = b.progress || {};
      const target = b.plan[0];
      body = `<div class="ss-target"><b>Today: ${esc(setText(b, target))}</b>${pr.why ? ` <span>· ${esc(pr.why)}</span>` : ''}${pr.last ? `<div class="ss-last">Last time: ${esc(pr.last)}</div>` : ''}</div>
        <div class="ss-sets">${b.plan.map((p, s) => {
          const done = b.done.includes(s), nx = upNext(), now = nx && nx[0] === i && nx[1] === s;
          return `<button type="button" class="ss-row ${done ? 'done' : now ? 'now' : ''}" data-open="${s}" aria-expanded="${SS.open === s}">
            <span class="n">Set ${s + 1}</span><b>${esc(setText(b, p))}</b>${b.rpes[s] ? `<small>${esc(FEEL.find((f) => f[0] === b.rpes[s])?.[1] || `RPE ${b.rpes[s]}`)}</small>` : '<small></small>'}<i>${done ? '✓' : now ? '•' : ''}</i></button>
            ${SS.open === s ? `<div class="ss-nudge"><span class="ng"><span>Reps</span><button type="button" class="btn sm" data-nudge="reps" data-d="-1" aria-label="One less rep">−</button><b>${p.reps}</b><button type="button" class="btn sm" data-nudge="reps" data-d="1" aria-label="One more rep">+</button></span>
              <span class="ng"><span>${unit()}</span><button type="button" class="btn sm" data-nudge="kg" data-d="-1" aria-label="Lighter">−</button><b>${p.kg ? showLoad(p.kg) : 'body'}</b><button type="button" class="btn sm" data-nudge="kg" data-d="1" aria-label="Heavier">+</button></span>
              ${done ? `<span class="feel">${FEEL.map(([v, l]) => `<button type="button" class="btn sm ${b.rpes[s] === v ? 'on' : ''}" data-feel="${v}">${l}</button>`).join('')}</span>` : ''}</div>` : ''}`;
        }).join('')}</div>
        <div class="ss-acts">${b.easier ? `<button class="btn sm" type="button" data-swap="${i}" data-to="${esc(b.easier)}">Easier: ${esc(b.easier)}</button>` : `<button class="btn sm" type="button" data-adj="${i}" data-f="0.9">Lighter</button>`}
          ${b.harder ? `<button class="btn sm" type="button" data-swap="${i}" data-to="${esc(b.harder)}">Harder: ${esc(b.harder)}</button>` : `<button class="btn sm" type="button" data-adj="${i}" data-f="1.1">Heavier</button>`}</div>`;
    }
    $('ssFocus').innerHTML = `<div class="ss-blk on" data-b="${i}"><div class="ss-k">${kick}</div>
      <h4 class="ss-name">${esc(b.name)}</h4>
      <p class="ss-dose">${esc(b.dose || '')}${b.type === 'sets' ? `${b.tempo ? ` · tempo ${esc(b.tempo)}` : ''} · rest ${b.rest_s}s` : ''}${j != null ? ` · superset with ${esc(SS.blocks[j].name)}` : ''}</p>
      ${b.was ? `<p class="ss-why">⬆ Level up from ${esc(b.was.toLowerCase())}</p>` : ''}${b.note ? `<p class="ss-last">${esc(b.note)}</p>` : ''}
      ${body}${cues}<div class="ss-acts">${howtoBtn(b.name)}</div>${media(b)}</div>`;
    paintFoot();
  }

  function paintFoot() {
    const i = SS.view, b = SS.blocks[i], nx = upNext();
    const mine = b.type === 'sets' ? (nx && nx[0] === i ? nx[1] : b.plan.findIndex((_, s) => !b.done.includes(s))) : -1;
    let label = '', next = '';
    if (!nx) { label = '✓ Finish & save'; next = 'That’s everything. Great work.'; }
    else if (b.type === 'sets' && mine >= 0) label = `Done · set ${mine + 1} of ${b.sets}`;
    else if (b.type === 'timed' && b.done.length < b.sets) label = b.treadmill ? 'Done with the treadmill' : b.sets > 1 ? `Done · round ${b.done.length + 1} of ${b.sets}` : 'Done';
    else label = `Go to ${SS.blocks[nx[0]].name}`;
    if (nx && !next) {
      const after = steps().filter(([k, s]) => !SS.blocks[k].done.includes(s));
      const n2 = after.find(([k]) => k !== i) || null;
      next = n2 ? `${esc(SS.blocks[n2[0]].label || '')} ${esc(SS.blocks[n2[0]].name)}` : 'Last one!';
    }
    $('ssFoot').innerHTML = `<div class="ss-next"><span><b>NEXT</b> ${next}</span></div>
      <div class="ss-go"><button class="btn" type="button" data-step="-1" ${i === 0 ? 'disabled' : ''} aria-label="Previous move">‹</button>
      <button class="btn go" type="button" id="ssDone">${label}</button>
      <button class="btn" type="button" data-step="1" ${i >= SS.blocks.length - 1 ? 'disabled' : ''} aria-label="Next move">›</button></div>`;
  }

  // ---- treadmill inside a workout
  function treadView(i) {
    const b = SS.blocks[i], t = SS.timed[i] || {}, segs = b.treadmill, k = t.seg || 0, sg = segs[Math.min(k, segs.length - 1)];
    const total = segs.reduce((a, s) => a + s.secs, 0); let x = 0;
    const prof = `<svg viewBox="0 0 300 40" preserveAspectRatio="none" class="ss-prof" aria-hidden="true">${segs.map((s, n) => { const w = (s.secs / total) * 300; const h = 8 + (s.mph / 8) * 24 + (s.incline / 12) * 8;
      const r = `<rect x="${x.toFixed(1)}" y="${(40 - h).toFixed(1)}" width="${Math.max(1, w - 1).toFixed(1)}" height="${h.toFixed(1)}" rx="2" fill="${{ warm: '#64748b', steady: '#22c55e', push: '#f97316', sprint: '#ef4444', recover: '#3b82f6', cool: '#64748b' }[s.zone]}" opacity="${n === k ? 1 : .55}"/>`; x += w; return r; }).join('')}</svg>`;
    const left = sg.secs - (t.segT || 0);
    return `<div class="ss-big"><span class="t" id="tmSegLeft">${mmss(left)}</span><small class="muted" id="tmSegName">${esc(sg.label)}</small></div>
      <div class="ss-target"><b id="tmSegSet">${sg.mph} mph · ${sg.incline}% incline</b> <span id="tmSegCue">· ${esc(sg.cue)}</span><div class="ss-last" id="tmDistTxt">${(t.dist || 0).toFixed(2)} mi so far</div></div>${prof}
      <div class="ss-acts"><button class="btn go" type="button" data-tgo="${i}">${t.run ? '⏸ Pause' : t.el ? '▶ Resume' : '▶ Start'}</button>
        <button class="btn sm" type="button" data-tskip="${i}">Skip segment</button>
        ${window.IFitTreadmill?.supported ? `<button class="btn sm" type="button" id="ssTm">${SS.tm ? `🔗 ${esc(SS.tm.info.model)}` : '🔗 Connect treadmill'}</button>` : ''}</div>
      <p class="ss-last">${SS.tm ? 'Speed and incline change by themselves, with a 10-second warning.' : 'Start the belt on the console with the safety key clipped on. Connected over Bluetooth, the Hub sets speed and incline for you; otherwise Mavae tells you what to press.'}</p>`;
  }
  async function tmApply(sg) {
    if (!SS.tm) return;
    try { await SS.tm.setSpeed(sg.mph); await SS.tm.setIncline(sg.incline); } catch (err) { toast(`Treadmill: ${err.message}`); }
  }
  function tmEnter(i, k) {
    const b = SS.blocks[i], t = SS.timed[i];
    if (k >= b.treadmill.length) { t.run = false; return finishTimed(i); }
    t.seg = k; t.segT = 0; t.warned = false;
    const sg = b.treadmill[k];
    say(`${sg.label}. ${sg.cue}${SS.tm ? '' : ` Set ${sg.mph} miles per hour, incline ${sg.incline}.`}`);
    tmApply(sg);
    if (SS.view === i) paintFocus();
  }
  async function tmConnect(btn) {
    if (SS.tm) return;
    try {
      if (!SS.tmLib) SS.tmLib = await api(`/api/fitness/treadmill${qs()}`);
      const tm = new window.IFitTreadmill();
      tm.onData((d) => { if (d.disconnected) { SS.tm = null; toast('Treadmill disconnected. Speed and incline are manual now.'); return; } SS.live = d; });
      await tm.connect((m) => { btn.textContent = `🔗 ${m}`; }, { codes: SS.tmLib?.activation_code ? [SS.tmLib.activation_code] : [] });
      if (tm.info.controllable) { SS.tm = tm; toast(`Connected to your ${tm.info.model}.`); const i = SS.view, t = SS.timed[i]; if (t?.run) tmApply(SS.blocks[i].treadmill[t.seg || 0]); }
      else { toast('The treadmill is connected read-only: Mavae will tell you what to press.'); try { tm.disconnect?.(); } catch (_) {} }
      paintFocus();
    } catch (err) { if (err.name !== 'NotFoundError') toast(err.message); btn.textContent = '🔗 Connect treadmill'; }
  }

  function tick() {
    if (sheet.hidden) return;
    const s = Math.floor((Date.now() - SS.started) / 1000);
    const c = $('ssClock'); if (c) c.textContent = mmss(s);
    for (const [k, t] of Object.entries(SS.timed)) {
      if (!t.run) continue;
      const i = Number(k), b = SS.blocks[i];
      t.el = (t.el || 0) + 1;
      if (b.treadmill) {
        const sg = b.treadmill[t.seg || 0];
        t.segT = (t.segT || 0) + 1;
        t.dist = (t.dist || 0) + ((SS.live?.running ? SS.live.mph : sg.mph) / 3600);
        const left = sg.secs - t.segT, nx = b.treadmill[(t.seg || 0) + 1];
        if (left === 10 && nx && !t.warned) { t.warned = true; say(`In 10 seconds: ${nx.label.toLowerCase()}, ${nx.mph} miles per hour, incline ${nx.incline}.`); }
        if (SS.view === i) { const el = $('tmSegLeft'); if (el) el.textContent = mmss(Math.max(0, left)); const dt = $('tmDistTxt'); if (dt) dt.textContent = `${t.dist.toFixed(2)} mi so far`; }
        if (left <= 0) tmEnter(i, (t.seg || 0) + 1);
        continue;
      }
      t.left = Math.max(0, (t.left ?? b.seconds) - 1);
      const el = document.querySelector(`[data-tleft="${i}"]`); if (el) el.textContent = mmss(t.left);
      if (t.left === Math.floor(b.seconds / 2) && b.seconds >= 120) say(`Halfway. ${b.cues?.[1] || 'Keep it steady.'}`);
      if (t.left === 10 && b.seconds >= 30) say('Ten seconds.');
      if (t.left === 0) { t.run = false; finishTimed(i); }
    }
    if (SS.hr && SS.bpm) {
      const z = SS.data.zones;
      const inZone = SS.bpm >= z.target_from;
      if (inZone) SS.zoneSec++;
      SS.hrSum += SS.bpm; SS.hrN++; SS.hrMax = Math.max(SS.hrMax, SS.bpm);
      const el = $('ssTz'); if (el) el.textContent = Math.floor(SS.zoneSec / 60);
      if (inZone && SS.zoneSec === 60 * z.goal_min) say(`That's ${z.goal_min} Target Zone minutes. Goal done for today!`);
    }
  }

  function finishTimed(i) {
    const b = SS.blocks[i], t = SS.timed[i] || {};
    if (b.done.length < b.sets) b.done.push(b.done.length);
    b.spent = (b.spent || 0) + (b.treadmill ? (t.el || 0) : (b.seconds - (t.left ?? b.seconds)) || b.seconds);
    if (b.treadmill) { b.dist = t.dist || 0; if (SS.tm) { try { SS.tm.setIncline(0); } catch (_) {} } }
    SS.timed[i] = b.treadmill ? { ...t, run: false } : { left: b.seconds, run: false };
    const nx = upNext();
    if (b.done.length < b.sets) { say(`Good. Rest ${b.rest_s} seconds, then go again.`); startRest(b.rest_s, `Round ${b.done.length + 1} of ${b.sets}.`); }
    else if (nx) { SS.view = nx[0]; const n = SS.blocks[nx[0]]; say(`Nice. Up next: ${n.name}. ${n.cues?.[0] || ''}`); }
    else say('That’s the last block. Tap Finish when you’re ready.');
    paintFocus();
  }

  function startRest(seconds, nextText) {
    clearInterval(SS.rest);
    if (!seconds) { rest.hidden = true; return; }
    let left = seconds;
    rest.hidden = false; $('restT').textContent = mmss(left); $('restNext').textContent = nextText;
    SS.rest = setInterval(() => {
      left--; $('restT').textContent = mmss(Math.max(0, left));
      if (left === 10) voice.say('Ten seconds.');
      if (left <= 0) { clearInterval(SS.rest); rest.hidden = true; say(nextText); }
    }, 1000);
    $('restMore').onclick = () => { left += 15; };
    $('restSkip').onclick = () => { left = 0.5; };
  }

  function completeSet(i, s) {
    const b = SS.blocks[i], p = b.plan[s];
    b.done.push(s); SS.open = null;
    // the rest of today's sets follow what you actually did
    for (let k = s + 1; k < b.sets; k++) if (!b.done.includes(k)) b.plan[k] = { ...b.plan[k], kg: p.kg };
    let line;
    if (p.reps < b.lo) line = `A little short of ${b.lo}. Rest the full time and go again: quality over quantity.`;
    else line = ['Strong set.', 'Nice and controlled.', 'That’s how it’s done.', 'Good work. Breathe.'][Math.floor(Math.random() * 4)];
    const nx = upNext(), j = partner(i);
    if (!nx) { say('That was the last set. Tap Finish when you’re ready.'); paintFocus(); return; }
    const n = SS.blocks[nx[0]];
    const straight = j != null && nx[0] === j;                      // superset: no rest between the pair
    SS.view = nx[0];
    paintFocus();
    if (straight) { say(`${line} Straight into ${n.name}.`); return; }
    const restS = n === b ? b.rest_s : Math.max(30, Math.round((j != null ? Math.max(b.rest_s, SS.blocks[j].rest_s) : b.rest_s) * (nx[0] === i ? 1 : 0.6)));
    const nextText = nx[0] === i ? `Set ${nx[1] + 1} of ${b.sets}. ${b.cues?.[nx[1] % (b.cues.length || 1)] || ''}` : `${n.label ? `${n.label}: ` : ''}${n.name}, set ${nx[1] + 1}. ${n.cues?.[0] || ''}`;
    say(line);
    startRest(restS, nextText);
  }

  sheet.addEventListener('click', async (e) => {
    const t = e.target;
    if (t.closest('[data-ss-close]')) { if (!SS.blocks.some((b) => b.done.length) || confirm('Leave without saving this workout?')) close(); return; }
    const go = t.closest('[data-go]'); if (go) { SS.view = Number(go.dataset.go); SS.open = null; paintFocus(); return; }
    const st = t.closest('[data-step]'); if (st) { SS.view = Math.max(0, Math.min(SS.blocks.length - 1, SS.view + Number(st.dataset.step))); SS.open = null; paintFocus(); return; }
    const row = t.closest('[data-open]'); if (row) { const s = Number(row.dataset.open); SS.open = SS.open === s ? null : s; paintFocus(); return; }
    const nu = t.closest('[data-nudge]');
    if (nu) {
      const b = SS.blocks[SS.view], p = b.plan[SS.open], d = Number(nu.dataset.d);
      if (nu.dataset.nudge === 'reps') p.reps = Math.max(0, p.reps + d);
      else p.kg = Math.max(0, (p.kg || 0) + d * loadStep(p.kg)) || null;
      paintFocus(); return;
    }
    const fe = t.closest('[data-feel]');
    if (fe) {
      const b = SS.blocks[SS.view], v = Number(fe.dataset.feel); b.rpes[SS.open] = v; SS.open = null; paintFocus();
      if (v <= 6) say('Felt easy? Next set: same weight, 3 seconds down and a pause at the bottom.');
      else if (v >= 9) say('That was a grind. Keep the next set at this weight and own every rep, or go lighter if your form slipped.');
      return;
    }
    if (t.closest('#ssDone')) {
      const i = SS.view, b = SS.blocks[i], nx = upNext();
      if (!nx) return finish();
      if (b.type === 'sets') { const s = nx[0] === i ? nx[1] : b.plan.findIndex((_, k) => !b.done.includes(k)); if (s >= 0) return completeSet(i, s); }
      else if (b.done.length < b.sets) { const tm = SS.timed[i]; if (tm) tm.run = false; return finishTimed(i); }
      SS.view = nx[0]; paintFocus(); return;
    }
    const tg = t.closest('[data-tgo]');
    if (tg) {
      const i = Number(tg.dataset.tgo), b = SS.blocks[i];
      const tm = SS.timed[i] || (SS.timed[i] = b.treadmill ? { seg: 0, segT: 0, el: 0, dist: 0, run: false } : { left: b.seconds, run: false });
      tm.run = !tm.run;
      if (b.treadmill) { if (tm.run && !tm.el) tmEnter(i, 0); else { say(tm.run ? 'Back at it.' : 'Paused. Slow the belt on the console if you need to.'); paintFocus(); } return; }
      tg.textContent = tm.run ? '⏸ Pause' : '▶ Resume';
      if (tm.run && tm.left === b.seconds) say(`${b.name}. ${b.cues?.[0] || ''}`);
      return;
    }
    const sk = t.closest('[data-tskip]'); if (sk) { const i = Number(sk.dataset.tskip), tm = SS.timed[i]; if (tm?.el) tmEnter(i, (tm.seg || 0) + 1); return; }
    if (t.closest('#ssTm')) return tmConnect(t.closest('#ssTm'));
    const sw = t.closest('[data-swap]');
    if (sw) { const b = SS.blocks[sw.dataset.swap]; b.was = b.name; b.name = sw.dataset.to; b.easier = null; b.harder = null; b.progress = { why: `Swapped to ${sw.dataset.to.toLowerCase()} for today.` }; paintFocus(); return; }
    const adj = t.closest('[data-adj]');
    if (adj) { const b = SS.blocks[adj.dataset.adj], f = Number(adj.dataset.f); b.plan.forEach((p, s) => { if (!b.done.includes(s) && p.kg) p.kg *= f; }); paintFocus(); return; }
    if (t.closest('#ssVoice')) { t.closest('#ssVoice').textContent = voice.toggle() ? '🔊 Voice on' : '🔇 Voice off'; return; }
    if (t.closest('#ssHr')) return connectStrap(t.closest('#ssHr'));
    if (t.closest('#ssFinish')) return finish();
  });

  // Opening "Watch the demo" finds a YouTube form video the first time (then it's saved for everyone).
  document.addEventListener('toggle', async (e) => {
    const box = e.target;
    if (!box.matches?.('details.ss-media') || !box.open) return;
    const name = box.dataset.ythow;
    if (name) {
      box.removeAttribute('data-ythow');
      try {
        const r = await api(`/api/fitness/howto-video?name=${encodeURIComponent(name)}`);
        if (r.video && window.FitnessYouTube) box.querySelector('summary').insertAdjacentHTML('afterend', window.FitnessYouTube.frame(r.video.id, false));
      } catch (_) { /* photos and steps are still there */ }
    }
    window.FitnessYouTube?.mount(box);                 // Piped when it's set up, else YouTube's player
  }, true);

  async function connectStrap(btn) {
    if (SS.hr) return;
    try {
      SS.hr = new window.HeartRateStrap();
      SS.hr.onBpm((bpm) => {
        SS.bpm = bpm; const z = SS.data.zones.zones.find((x) => bpm >= x.bpm_lo && bpm < (x.n === 5 ? 999 : x.bpm_hi)) || SS.data.zones.zones[0];
        const b = $('ssBpm'); if (b) b.textContent = bpm; const n = $('ssZname'); if (n) { n.textContent = z.n >= 4 ? `${z.name} · Target Zone` : z.name; n.style.color = z.color; }
        document.querySelectorAll('#ssZone [data-z]').forEach((el) => el.classList.toggle('on', Number(el.dataset.z) === z.n));
        if (z.n >= 4 && SS.lastZone < 4) voice.say('You’re in the Target Zone.');
        SS.lastZone = z.n;
      });
      const name = await SS.hr.connect();
      btn.textContent = `❤️ ${name}`; $('ssZone').hidden = false;
    } catch (err) { SS.hr = null; if (err.name !== 'NotFoundError') toast(err.message); }
  }

  async function finish() {
    const d = SS.data, sets = [];
    let dist = 0;
    SS.blocks.forEach((b) => {
      if (b.type === 'timed') {
        if (b.done.length) {
          if (b.dist) dist += b.dist;
          sets.push({ exercise: b.name, seconds: b.spent || b.seconds * b.done.length, distance_mi: b.dist ? Math.round(b.dist * 100) / 100 : undefined });
        }
        return;
      }
      b.done.forEach((s) => { const p = b.plan[s]; sets.push({ exercise: b.name, ex_id: b.ex_id || null, reps: p.reps || null, weight_kg: p.kg || null, rpe: b.rpes[s] || undefined }); });
    });
    if (!sets.length) { toast('Tick off at least one set or block first.'); return; }
    const body = { member: member(), title: d.title, kind: d.kind || 'strength', started_at: new Date(SS.started).toISOString(),
      duration_min: Math.max(1, Math.round((Date.now() - SS.started) / 60000)), sets, distance_mi: dist ? Math.round(dist * 100) / 100 : undefined,
      zone_min: SS.hr ? Math.round(SS.zoneSec / 6) / 10 : undefined, avg_hr: SS.hrN ? Math.round(SS.hrSum / SS.hrN) : undefined, max_hr: SS.hrMax || undefined };
    let saved;
    try { saved = await api('/api/fitness/workouts', { method: 'POST', body: JSON.stringify(body) }); } catch (err) { toast(err.message); return; }
    clearInterval(SS.timer); clearInterval(SS.rest); rest.hidden = true;
    debrief(saved.workout.id, saved.message);
  }

  function debrief(id, message) {
    const st = { effort: null, energy: null, pain: false };
    $('ssBody').innerHTML = `<h3 style="margin-top:0">Nice work. Three quick questions</h3><p class="muted">${esc(message || 'Saved.')}</p>
      <p style="margin:.8rem 0 .3rem"><b>How hard was that overall?</b> <small class="muted">1 = easy, 10 = everything you had</small></p><div class="db-scale" id="dbEffort">${Array.from({ length: 10 }, (_, k) => `<button type="button" data-v="${k + 1}">${k + 1}</button>`).join('')}</div>
      <p style="margin:.8rem 0 .3rem"><b>How's your energy now?</b></p><div class="db-scale" id="dbEnergy">${['😫 Wiped', '😕 Low', '🙂 OK', '😀 Good', '🔥 Great'].map((x, k) => `<button type="button" data-v="${k + 1}">${x}</button>`).join('')}</div>
      <p style="margin:.8rem 0 .3rem"><b>Did anything hurt?</b></p><div class="db-scale" id="dbPain"><button type="button" data-v="0" class="on">No</button><button type="button" data-v="1">Yes</button></div>
      <input class="pf-other" id="dbWhere" placeholder="Where? (left knee, lower back…)" hidden style="margin-top:.4rem;width:100%">
      <div class="foot" style="margin-top:1rem"><button class="btn go" type="button" id="dbSend">Send to Coach Mavae</button><button class="btn" type="button" data-ss-close>Skip</button></div><div id="dbOut"></div>`;
    const pick = (box, key) => $(box).addEventListener('click', (e) => { const b = e.target.closest('[data-v]'); if (!b) return; st[key] = Number(b.dataset.v); $(box).querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b)); if (key === 'pain') $('dbWhere').hidden = !st.pain; });
    pick('dbEffort', 'effort'); pick('dbEnergy', 'energy'); pick('dbPain', 'pain');
    $('dbSend').onclick = async () => {
      let r;
      try { r = await api('/api/fitness/debrief', { method: 'POST', body: JSON.stringify({ member: member(), workout_id: id, effort: st.effort, energy: st.energy, pain: !!st.pain, pain_where: $('dbWhere').value.trim() }) }); }
      catch (err) { toast(err.message); return; }
      say(r.recap);
      $('ssBody').innerHTML = `<div class="ss-coach"><div class="face" aria-hidden="true"></div><p id="ssSay">${esc(r.recap)}</p></div>
        ${r.next_time.length ? `<b>Next time</b><ul class="ss-cues">${r.next_time.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}
        <div class="foot" style="margin-top:1rem"><button class="btn go" type="button" data-ss-close>Done</button></div>`;
      SS.blocks = [];
    };
  }

  function close() {
    sheet.hidden = true; rest.hidden = true; clearInterval(SS.timer); clearInterval(SS.rest);
    try { SS.hr?.disconnect(); } catch (_) {} SS.hr = null;
    window.Mavae?.hush?.();
    F.reload();                                   // fires fitness:loaded, which repaints the roadmap and goals
  }

  window.FitnessSession = { open };
  const onLoaded = () => { loadRoadmap(); loadGoals(); progLoaded = ''; if (location.hash === '#progress') loadProgress(true); };
  document.addEventListener('fitness:loaded', onLoaded);
  if (F.data()) onLoaded();                       // the page loaded before this script did
})();
