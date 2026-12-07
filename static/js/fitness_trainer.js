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
  @media (max-width: 560px) { .ss-set { grid-template-columns: 2.2rem 1fr 1fr; } .ss-set .rpe { grid-column: 1 / -1; } .ss-set .ok { grid-column: 1 / -1; } }`;
  document.head.appendChild(css);

  // ================================================================ 1. roadmap
  let RM = null;
  async function loadRoadmap() {
    const card = $('roadmapCard'); if (!card) return;
    try { RM = await api(`/api/fitness/roadmap${qs()}`); } catch (_) { return; }
    card.hidden = false;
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
  const SS = { data: null, started: 0, timer: null, blocks: [], hr: null, bpm: 0, zoneSec: 0, hrSum: 0, hrN: 0, hrMax: 0, lastZone: 0, rest: null, timed: {} };
  const sheet = document.createElement('div');
  sheet.className = 'fx-scrim'; sheet.id = 'sessSheet'; sheet.hidden = true;
  sheet.innerHTML = '<div class="fx-sheet" role="dialog" aria-label="Workout session"><div id="ssBody"></div></div>';
  document.body.appendChild(sheet);
  const rest = document.createElement('div');
  rest.className = 'ss-rest'; rest.hidden = true;
  rest.innerHTML = '<small class="muted">REST</small><div class="t" id="restT">1:00</div><div id="restNext" style="font-size:.9rem"></div><div style="display:flex;gap:.4rem"><button class="btn sm" type="button" id="restMore">+15 s</button><button class="btn go sm" type="button" id="restSkip">I\'m ready</button></div>';
  document.body.appendChild(rest);

  const unit = () => (SS.data?.imperial ? 'lb' : 'kg');
  const toKgVal = (v) => (v === '' || v == null ? null : SS.data?.imperial ? Number(v) / 2.20462 : Number(v));
  const showLoad = (kg) => (kg ? (SS.data.imperial ? Math.round((kg * 2.20462) / 2.5) * 2.5 : Math.round(kg * 2) / 2) : '');
  const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

  async function open(w) {
    if ((w.kind === 'treadmill' || /treadmill/i.test(w.title || '')) && window.FitnessTreadmill) { window.FitnessTreadmill.open(w.title); return; }
    sheet.hidden = false;
    $('ssBody').innerHTML = '<p class="muted">Coach Mavae is setting up your session…</p>';
    let d;
    try { d = await api('/api/fitness/session', { method: 'POST', body: JSON.stringify({ member: member(), title: w.title, kind: w.kind || 'strength', exercises: w.exercises || [] }) }); }
    catch (err) { $('ssBody').innerHTML = `<p class="muted">${esc(err.message)}</p><button class="btn" type="button" data-ss-close>Close</button>`; return; }
    Object.assign(SS, { data: d, started: Date.now(), blocks: d.blocks.map((b) => ({ ...b, done: [], rpes: {} })), zoneSec: 0, hrSum: 0, hrN: 0, hrMax: 0, timed: {} });
    paintSession();
    clearInterval(SS.timer);
    SS.timer = setInterval(tick, 1000);
    say(`${d.readiness.call !== 'go' ? d.readiness.plan + ' ' : ''}${d.focus}`);
  }

  function coachLine(text) { const el = $('ssSay'); if (el) el.textContent = text; }
  function say(text) { coachLine(text); voice.say(text); }

  function paintSession() {
    const d = SS.data;
    const z = d.zones;
    $('ssBody').innerHTML = `<div class="ss-head"><div><div class="ss-k">${esc(d.phase || 'WORKOUT')}</div><h3 style="margin:.2rem 0 0">${esc(d.title)}</h3>
        <small class="muted">${SS.blocks.length} blocks · Target RPE ${SS.blocks.find((b) => b.type === 'sets')?.rpe || 7} · ${esc(d.phase_why || '')}</small></div>
      <div style="text-align:right"><div class="ss-clock" id="ssClock">0:00</div><div class="ss-tools">
        <button class="btn sm" type="button" id="ssVoice">${voice.on ? '🔊 Voice on' : '🔇 Voice off'}</button>
        <button class="btn sm" type="button" id="ssHr">${SS.hr ? '❤️ Connected' : '❤️ Heart-rate strap'}</button>
        <button class="btn sm" type="button" data-ss-close>Close</button></div></div></div>
      ${d.readiness.call !== 'go' ? `<div class="ss-ready"><b>Readiness ${d.readiness.score}/100</b> (${esc(d.readiness.why)}). ${esc(d.readiness.plan)}</div>` : ''}
      <div class="ss-coach"><div class="face" aria-hidden="true"></div><p id="ssSay">${esc(d.focus)}</p></div>
      <div class="ss-zone" id="ssZone" ${SS.hr ? '' : 'hidden'}><div class="row1"><span><b id="ssBpm" style="font-size:1.3rem">–</b> bpm · <b id="ssZname">–</b></span><span><b id="ssTz" style="color:#f97316">0</b> of ${z.goal_min} Target Zone minutes (${z.target_from}+ bpm)</span></div>
        <div class="bars">${z.zones.map((x) => `<i data-z="${x.n}" style="background:${x.color}" title="${esc(x.name)} ${x.bpm_lo}-${x.bpm_hi}"></i>`).join('')}</div></div>
      <div id="ssBlocks">${SS.blocks.map(blockHtml).join('')}</div>
      <details style="margin:.6rem 0"><summary class="muted" style="cursor:pointer">The trainer rules I'm using</summary><ul class="ss-cues">${d.rules.map((r) => `<li>${esc(r)}</li>`).join('')}</ul></details>
      <div class="foot" style="display:flex;gap:.5rem;flex-wrap:wrap"><button class="btn go" type="button" id="ssFinish">✓ Finish workout</button><button class="btn" type="button" data-fx="music">🎵 Music</button></div>`;
    markCurrent();
  }

  // Opening "How to do it" finds a YouTube form video the first time (then it's saved for everyone).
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

  // Every move gets a "How to" (video, photos, steps), even before anything is saved for it.
  const howtoBtn = (name) => name ? `<button type="button" class="howto-btn" data-metric="howto:${esc(name)}" title="How to do ${esc(name)}">🎥 How to do it</button>` : '';

  function blockHtml(b, i) {
    const cues = b.cues?.length ? `<ul class="ss-cues">${b.cues.map((c) => `<li>${esc(c)}</li>`).join('')}</ul>` : '';
    const yt = (id) => window.FitnessYouTube ? window.FitnessYouTube.frame(id, false) : '';
    const shot = b.youtube ? yt(b.youtube.id) : b.video ? `<video src="${esc(b.video)}" controls muted playsinline loop preload="none"></video>`
      : b.frames?.length === 2 ? `<div class="ss-frames" role="img" aria-label="Start and finish positions"><img src="${esc(b.frames[0])}" alt="" loading="lazy"><img class="b" src="${esc(b.frames[1])}" alt="" loading="lazy"></div>`
        : b.image || b.frames?.[0] ? `<img src="${esc(b.image || b.frames[0])}" alt="" loading="lazy">` : '';
    const media = shot || b.steps?.length ? `<details class="ss-media"${b.youtube ? '' : ` data-ythow="${esc(b.name || '')}"`}><summary class="muted" style="cursor:pointer">▶ How to do it</summary>${shot}${b.steps?.length ? `<ol class="ss-cues">${b.steps.map((t) => `<li>${esc(t)}</li>`).join('')}</ol>` : ''}</details>` : '';
    if (b.type === 'timed') {
      const sec = SS.timed[i]?.left ?? b.seconds;
      return `<div class="ss-blk ${b.done.length >= b.sets ? 'done' : ''}" data-b="${i}"><div class="ss-k">${i + 1} · ${/warm/i.test(b.name) ? 'WARM-UP' : /cool/i.test(b.name) ? 'COOL-DOWN' : b.pattern === 'core' ? 'HOLD' : 'CARDIO'}</div>
        <h4>${esc(b.name)} <small>${b.sets > 1 ? `${b.sets} × ` : ''}${mmss(b.seconds)}</small></h4>${howtoBtn(b.name)}${cues}
        <div class="ss-timed"><span class="t" data-tleft="${i}">${mmss(sec)}</span><button class="btn go sm" type="button" data-tgo="${i}">${SS.timed[i]?.run ? '⏸ Pause' : '▶ Start'}</button>
        <button class="btn sm" type="button" data-tdone="${i}">✓ Done${b.sets > 1 ? ` (${b.done.length}/${b.sets})` : ''}</button>
        ${b.pattern === 'cardio' ? `<span class="muted" style="font-size:.8rem;display:inline-flex;gap:.3rem;align-items:center">Distance <input type="number" step="0.01" min="0" data-tdist="${i}" aria-label="Distance in miles (optional)" style="width:5rem;background:#0b1020;border:1px solid rgba(148,163,184,.25);color:#f8fafc;border-radius:.5rem;padding:.35rem .45rem"> mi</span>` : ''}</div>${media}</div>`;
    }
    const pr = b.progress || {};
    const target = pr.target_kg ? showLoad(pr.target_kg) : '';
    const rows = Array.from({ length: b.sets }, (_, s) => {
      const done = b.done.includes(s);
      return `<div class="ss-set ${done ? 'done' : ''}" data-b="${i}" data-s="${s}"><span class="n">Set ${s + 1}</span>
        <label style="position:absolute;left:-9999px" for="r${i}_${s}">Set ${s + 1} reps</label><input id="r${i}_${s}" type="number" inputmode="numeric" min="0" value="${b.hi}" aria-label="reps">
        <label style="position:absolute;left:-9999px" for="w${i}_${s}">Set ${s + 1} weight</label><input id="w${i}_${s}" type="number" inputmode="decimal" step="0.5" min="0" placeholder="${unit()}" value="${target}" aria-label="weight in ${unit()}">
        <div class="rpe" role="group" aria-label="How hard (RPE)">${[5, 6, 7, 8, 9, 10].map((r) => `<button type="button" data-rpe="${r}" class="${b.rpes[s] === r ? 'on' : ''}" title="${{ 5: 'easy', 6: '4 left', 7: '3 left', 8: '2 left', 9: '1 left', 10: 'max' }[r]}">${r}</button>`).join('')}</div>
        <button class="ok" type="button" data-setdone>${done ? '✓' : 'Done'}</button></div>`;
    }).join('');
    return `<div class="ss-blk ${b.done.length >= b.sets ? 'done' : ''}" data-b="${i}"><div class="ss-k">${i + 1} · ${esc((b.pattern || '').toUpperCase() || 'STRENGTH')}</div>
      <h4>${esc(b.name)} <small>${b.sets} × ${esc(b.reps)}${b.tempo ? ` · tempo ${esc(b.tempo)}` : ''} · RPE ${b.rpe} · rest ${b.rest_s}s</small></h4>${howtoBtn(b.name)}
      ${b.was ? `<p class="ss-why">⬆ Level up from ${esc(b.was.toLowerCase())}</p>` : ''}${pr.why ? `<p class="ss-why">${esc(pr.why)}</p>` : ''}${pr.last ? `<p class="ss-last">Last time: ${esc(pr.last)}</p>` : ''}
      ${b.note ? `<p class="ss-last">${esc(b.note)}</p>` : ''}${cues}
      <div class="ss-sets">${rows}</div>
      <div class="ss-acts">${b.easier ? `<button class="btn sm" type="button" data-swap="${i}" data-to="${esc(b.easier)}">Easier: ${esc(b.easier)}</button>` : `<button class="btn sm" type="button" data-adj="${i}" data-f="0.9">Lighter</button>`}
        ${b.harder ? `<button class="btn sm" type="button" data-swap="${i}" data-to="${esc(b.harder)}">Harder: ${esc(b.harder)}</button>` : `<button class="btn sm" type="button" data-adj="${i}" data-f="1.1">Heavier</button>`}</div>${media}</div>`;
  }

  function current() { return SS.blocks.findIndex((b) => b.done.length < b.sets); }
  function markCurrent() {
    const c = current();
    document.querySelectorAll('#ssBlocks .ss-blk').forEach((el) => el.classList.toggle('on', Number(el.dataset.b) === c));
  }
  function repaintBlock(i) { const el = document.querySelector(`#ssBlocks .ss-blk[data-b="${i}"]`); if (el) el.outerHTML = blockHtml(SS.blocks[i], i); markCurrent(); }

  function tick() {
    if (sheet.hidden) return;
    const s = Math.floor((Date.now() - SS.started) / 1000);
    const c = $('ssClock'); if (c) c.textContent = mmss(s);
    for (const [i, t] of Object.entries(SS.timed)) {
      if (!t.run) continue;
      t.left = Math.max(0, t.left - 1);
      const el = document.querySelector(`[data-tleft="${i}"]`); if (el) el.textContent = mmss(t.left);
      const b = SS.blocks[i];
      if (t.left === Math.floor(b.seconds / 2) && b.seconds >= 120) say(`Halfway. ${b.cues?.[1] || 'Keep it steady.'}`);
      if (t.left === 10 && b.seconds >= 30) say('Ten seconds.');
      if (t.left === 0) { t.run = false; finishTimed(Number(i)); }
    }
    if (SS.hr && SS.bpm) {
      const z = SS.data.zones;
      const inZone = SS.bpm >= z.target_from;
      if (inZone) SS.zoneSec++;
      SS.hrSum += SS.bpm; SS.hrN++; SS.hrMax = Math.max(SS.hrMax, SS.bpm);
      const tz = Math.floor(SS.zoneSec / 60);
      const el = $('ssTz'); if (el) el.textContent = tz;
      if (inZone && SS.zoneSec === 60 * z.goal_min) say(`That's ${z.goal_min} Target Zone minutes. Goal done for today!`);
    }
  }

  function finishTimed(i) {
    const b = SS.blocks[i];
    if (!b.done.includes(b.done.length)) b.done.push(b.done.length);
    SS.timed[i] = { left: b.seconds, run: false };
    repaintBlock(i);
    const next = SS.blocks[current()];
    say(b.done.length < b.sets ? `Good. Rest ${b.rest_s} seconds, then hold again.` : next ? `Nice. Up next: ${next.name}. ${next.cues?.[0] || ''}` : 'That’s the last block. Tap Finish when you’re ready.');
  }

  function startRest(seconds, nextText) {
    clearInterval(SS.rest);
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

  function setDone(row) {
    const i = Number(row.dataset.b), s = Number(row.dataset.s), b = SS.blocks[i];
    const reps = Number(row.querySelector(`#r${i}_${s}`).value) || 0;
    if (b.done.includes(s)) { b.done = b.done.filter((x) => x !== s); repaintBlock(i); return; }
    b.done.push(s);
    const rpe = b.rpes[s];
    repaintBlock(i);
    let line;
    if (rpe && rpe <= 6 && reps >= b.hi) line = 'That looked easy. Next set: same weight, 3 seconds down and a pause at the bottom.';
    else if (rpe && rpe >= 9) line = 'That was a grind. Keep the next set at this weight and own every rep, or drop 10% if your form slipped.';
    else if (reps && reps < b.lo) line = `A little short of ${b.lo}. Rest the full time and go again: quality over quantity.`;
    else line = ['Strong set.', 'Nice and controlled.', 'That’s how it’s done.', 'Good work. Breathe.'][Math.floor(Math.random() * 4)];
    const moreSets = b.done.length < b.sets;
    const next = moreSets ? b : SS.blocks[current()];
    const nextText = !next ? 'That was the last set. Tap Finish when you’re ready.'
      : moreSets ? `Set ${b.done.length + 1} of ${b.sets}. ${b.cues?.[b.done.length % (b.cues.length || 1)] || ''}`
        : `Next up: ${next.name}. ${next.cues?.[0] || ''}`;
    say(line);
    if (next) startRest(moreSets ? b.rest_s : Math.max(30, Math.round(b.rest_s / 2)), nextText);
  }

  sheet.addEventListener('click', async (e) => {
    const t = e.target;
    if (t.closest('[data-ss-close]')) { if (!SS.blocks.some((b) => b.done.length) || confirm('Leave without saving this workout?')) close(); return; }
    const rpe = t.closest('[data-rpe]');
    if (rpe) { const row = rpe.closest('.ss-set'); const b = SS.blocks[row.dataset.b]; b.rpes[row.dataset.s] = Number(rpe.dataset.rpe); row.querySelectorAll('[data-rpe]').forEach((x) => x.classList.toggle('on', x === rpe)); return; }
    if (t.closest('[data-setdone]')) return setDone(t.closest('.ss-set'));
    const go = t.closest('[data-tgo]');
    if (go) { const i = go.dataset.tgo; const tm = SS.timed[i] || (SS.timed[i] = { left: SS.blocks[i].seconds, run: false }); tm.run = !tm.run; go.textContent = tm.run ? '⏸ Pause' : '▶ Start'; if (tm.run && tm.left === SS.blocks[i].seconds) say(`${SS.blocks[i].name}. ${SS.blocks[i].cues?.[0] || ''}`); return; }
    const td = t.closest('[data-tdone]');
    if (td) { const i = Number(td.dataset.tdone); const tm = SS.timed[i]; if (tm && tm.run) tm.run = false; SS.timed[i] = { ...(tm || {}), spent: (SS.blocks[i].seconds - (tm?.left ?? SS.blocks[i].seconds)) || SS.blocks[i].seconds }; finishTimed(i); return; }
    const sw = t.closest('[data-swap]');
    if (sw) { const b = SS.blocks[sw.dataset.swap]; b.was = b.name; b.name = sw.dataset.to; b.easier = null; b.harder = null; b.progress = { why: `Swapped to ${sw.dataset.to.toLowerCase()} for today.` }; repaintBlock(Number(sw.dataset.swap)); return; }
    const adj = t.closest('[data-adj]');
    if (adj) {
      const i = Number(adj.dataset.adj), f = Number(adj.dataset.f);
      document.querySelectorAll(`.ss-set[data-b="${i}"]`).forEach((row) => { const w = row.querySelector('input[aria-label^="weight"]'); if (w.value) w.value = SS.data.imperial ? Math.round((w.value * f) / 2.5) * 2.5 : Math.round(w.value * f * 2) / 2; });
      return;
    }
    if (t.closest('#ssVoice')) { t.closest('#ssVoice').textContent = voice.toggle() ? '🔊 Voice on' : '🔇 Voice off'; return; }
    if (t.closest('#ssHr')) return connectStrap(t.closest('#ssHr'));
    if (t.closest('#ssFinish')) return finish();
  });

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
    SS.blocks.forEach((b, i) => {
      if (b.type === 'timed') {
        if (b.done.length) {
          const dist = document.querySelector(`[data-tdist="${i}"]`)?.value;
          sets.push({ exercise: b.name, seconds: (SS.timed[i]?.spent || b.seconds) * b.done.length, distance_mi: dist ? Number(dist) : undefined });
        }
        return;
      }
      b.done.forEach((s) => {
        const reps = Number(document.getElementById(`r${i}_${s}`)?.value) || null;
        const w = document.getElementById(`w${i}_${s}`)?.value;
        sets.push({ exercise: b.name, ex_id: b.ex_id || null, reps, weight_kg: toKgVal(w), rpe: b.rpes[s] || undefined });
      });
    });
    if (!sets.length) { toast('Tick off at least one set or block first.'); return; }
    const body = { member: member(), title: d.title, kind: d.kind || 'strength', started_at: new Date(SS.started).toISOString(),
      duration_min: Math.max(1, Math.round((Date.now() - SS.started) / 60000)), sets,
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
  document.addEventListener('fitness:loaded', () => { loadRoadmap(); loadGoals(); });
})();
