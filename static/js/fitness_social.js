/* Fitness → 👥 Family feed: follow family members, cheer and comment on workouts, records
   and wins, post your own (with a photo), share a picture card to Instagram or texts, and
   turn on an optional public profile page. */
(() => {
  const F = window.FitnessPage; if (!F) return;
  const $ = (id) => document.getElementById(id);
  const { api, toast, esc } = F;
  const st = { scope: 'following', data: null };
  const ago = (iso) => { const s = (Date.now() - new Date(iso)) / 1000; if (s < 60) return 'just now'; if (s < 3600) return `${Math.floor(s / 60)}m`; if (s < 86400) return `${Math.floor(s / 3600)}h`; if (s < 604800) return `${Math.floor(s / 86400)}d`; return new Date(iso).toLocaleDateString([], { month: 'short', day: 'numeric' }); };
  const VIS = { family: '👪 Family', public: '🌍 Public', private: '🔒 Only me' };

  const css = document.createElement('style');
  css.textContent = `
  .feed-top { display: flex; justify-content: space-between; align-items: center; gap: .6rem; flex-wrap: wrap; }
  .feed-tabs { display: flex; gap: .3rem; }
  .feed-tabs button, .people button { background: #141a2b; border: 1px solid rgba(148,163,184,.2); color: #e2e8f0; border-radius: 999px; padding: .3rem .75rem; cursor: pointer; font: inherit; font-size: .85rem; }
  .feed-tabs button.on { background: #a3e635; color: #0b1020; border-color: #a3e635; font-weight: 700; }
  .people { display: flex; gap: .35rem; flex-wrap: wrap; margin: .7rem 0; }
  .people button.on { border-color: #22d3ee; color: #67e8f9; }
  .posts { display: grid; gap: .7rem; }
  .post { background: #141a2b; border-radius: 1rem; padding: .8rem .9rem; }
  .post .hd { display: flex; align-items: center; gap: .6rem; }
  .post .av { width: 2.2rem; height: 2.2rem; border-radius: 50%; display: grid; place-items: center; font-weight: 800; background: linear-gradient(135deg,#7c3aed,#0891b2); flex: none; }
  .post .who { flex: 1; min-width: 0; font-size: .85rem; color: #94a3b8; }
  .post .who b { color: #eef2ff; }
  .post h4 { margin: .5rem 0 .2rem; font-size: 1.05rem; }
  .post p { margin: .2rem 0; color: #cbd5e1; font-size: .92rem; white-space: pre-line; }
  .post .st { display: flex; gap: .35rem; flex-wrap: wrap; margin: .45rem 0; }
  .post .st span { background: #0f1424; border-radius: .6rem; padding: .25rem .55rem; font-size: .82rem; }
  .post .st span b { margin-right: .25rem; }
  .post img.ph { width: 100%; max-height: 16rem; object-fit: cover; border-radius: .8rem; margin: .4rem 0; }
  .cheers { display: flex; gap: .3rem; flex-wrap: wrap; align-items: center; margin-top: .4rem; }
  .cheers button { background: #0f1424; border: 1px solid rgba(148,163,184,.18); color: #fff; border-radius: 999px; padding: .2rem .55rem; cursor: pointer; font: inherit; font-size: .9rem; }
  .cheers button.mine { border-color: #a3e635; background: rgba(163,230,53,.12); }
  .cheers .by { color: #94a3b8; font-size: .78rem; margin-left: .3rem; }
  .post .acts { display: flex; gap: .35rem; flex-wrap: wrap; margin-left: auto; }
  .post .acts button, .post .acts select { background: none; border: 1px solid rgba(148,163,184,.2); color: #cbd5e1; border-radius: .6rem; padding: .2rem .5rem; cursor: pointer; font: inherit; font-size: .78rem; }
  .cmts { margin-top: .5rem; display: grid; gap: .25rem; font-size: .86rem; }
  .cmts div b { margin-right: .3rem; }
  .cmt-form { display: flex; gap: .4rem; margin-top: .45rem; }
  .cmt-form input { flex: 1; background: #0f1424; border: 1px solid rgba(148,163,184,.2); color: #eef2ff; border-radius: .6rem; padding: .35rem .6rem; font: inherit; font-size: .86rem; }
  .feed-settings { background: #0f1424; border-radius: .9rem; padding: .7rem .8rem; margin: .6rem 0; font-size: .88rem; display: grid; gap: .45rem; }
  .feed-settings input[type=text] { background: #141a2b; border: 1px solid rgba(148,163,184,.25); color: #eef2ff; border-radius: .5rem; padding: .35rem .5rem; font: inherit; }`;
  document.head.appendChild(css);

  async function load() {
    try { st.data = await api(`/api/fitness/feed?scope=${st.scope}&origin=${encodeURIComponent(location.origin)}`); } catch (err) { $('feedCard').innerHTML = `<p class="muted">${esc(err.message)}</p>`; return; }
    paint();
  }

  function paint() {
    const d = st.data, set = d.settings;
    const others = d.people.filter((p) => !p.me);
    $('feedCard').innerHTML = `<div class="feed-top"><h2 style="margin:0">👥 Family feed <small>cheer each other on</small></h2>
      <div style="display:flex;gap:.4rem;align-items:center;flex-wrap:wrap"><div class="feed-tabs">${[['following', 'Following'], ['family', 'Everyone'], ['mine', 'Mine']].map(([k, n]) => `<button type="button" data-scope="${k}" class="${st.scope === k ? 'on' : ''}">${n}</button>`).join('')}</div>
      <button class="btn go sm" type="button" data-feed="post">＋ Post a win</button><button class="btn sm" type="button" data-feed="settings" aria-label="Sharing settings">⚙️</button></div></div>
      <div class="feed-settings" id="feedSettings" hidden>
        <label><input type="checkbox" id="fsAuto" ${set.auto_share ? 'checked' : ''}> Post my workouts and new records to the family feed automatically</label>
        ${set.can_go_public ? `<label><input type="checkbox" id="fsPublic" ${set.public_on ? 'checked' : ''}> Public profile page that friends outside the family can follow <small class="muted">(only posts you mark 🌍 Public show there)</small></label>
        <div id="fsPubBox" ${set.public_on ? '' : 'hidden'} style="display:grid;gap:.4rem">
          <label class="muted">Your link: ${esc(location.origin)}/p/<input type="text" id="fsSlug" value="${esc(set.public_slug)}" size="14"></label>
          <label class="muted">About you <input type="text" id="fsBio" value="${esc(set.public_bio)}" maxlength="300" placeholder="e.g. Dad of 3, training for my first half marathon" style="width:100%"></label>
          <div style="display:flex;gap:.4rem;flex-wrap:wrap"><button class="btn sm" type="button" id="fsSave">Save</button>${set.public_url ? `<button class="btn sm" type="button" id="fsCopy">Copy my link</button><a class="btn sm" href="${esc(set.public_url)}" target="_blank" rel="noopener" style="text-decoration:none">Open it ↗</a>` : ''}</div></div>` : ''}
      </div>
      ${others.length ? `<div class="people">${others.map((p) => `<button type="button" data-follow="${esc(p.name)}" class="${p.following ? 'on' : ''}">${p.following ? '✓ Following' : '＋ Follow'} ${esc(p.name.split(' ')[0])}</button>`).join('')}</div>` : ''}
      <div class="posts">${d.posts.map(postHtml).join('') || `<p class="muted">${st.scope === 'following' && !others.some((p) => p.following) ? 'Follow someone above to see their workouts and wins here, or tap Everyone.' : 'Nothing here yet. Finish a workout or post a win!'}</p>`}</div>`;
  }

  function postHtml(p) {
    return `<article class="post" data-id="${p.id}"><div class="hd"><div class="av">${esc(p.member[0] || '?')}</div>
      <div class="who"><b>${esc(p.member.split(' ')[0])}</b> · ${ago(p.at)}${p.visibility !== 'family' ? ` · ${VIS[p.visibility]}` : ''}</div>
      <div class="acts"><button type="button" data-act="share">📤 Share</button>${p.mine ? `<select data-act="vis" aria-label="Who can see this">${Object.entries(VIS).map(([k, n]) => `<option value="${k}" ${p.visibility === k ? 'selected' : ''}>${n}</option>`).join('')}</select><button type="button" data-act="delete" aria-label="Delete">🗑️</button>` : ''}</div></div>
      <h4>${p.icon} ${esc(p.title)}</h4>${p.body ? `<p>${esc(p.body)}</p>` : ''}
      ${p.stats?.length ? `<div class="st">${p.stats.map(([v, l]) => `<span><b>${esc(v)}</b>${esc(l)}</span>`).join('')}</div>` : ''}
      ${p.photo ? `<img class="ph" src="${esc(p.photo)}" alt="" loading="lazy">` : ''}
      <div class="cheers">${st.data.cheers.map((e) => { const c = p.cheers.find((x) => x.emoji === e); return `<button type="button" data-cheer="${e}" class="${p.my_cheer === e ? 'mine' : ''}">${e}${c ? ` ${c.n}` : ''}</button>`; }).join('')}
        ${p.cheered_by?.length ? `<span class="by">${esc(p.cheered_by.map((n) => n.split(' ')[0]).join(', '))}</span>` : ''}</div>
      ${p.comments?.length ? `<div class="cmts">${p.comments.map((c) => `<div><b>${esc(c.member.split(' ')[0])}</b>${esc(c.text)}</div>`).join('')}</div>` : ''}
      <form class="cmt-form"><input maxlength="500" placeholder="Say something nice…" aria-label="Comment"><button class="btn sm" type="submit">Send</button></form></article>`;
  }

  async function act(id, body) {
    try { const r = await api(`/api/fitness/feed/${id}`, { method: 'POST', body: JSON.stringify(body) }); if (r.deleted) return load();
      const i = st.data.posts.findIndex((p) => p.id === id); if (i >= 0) st.data.posts[i] = r.post; paint(); return r; }
    catch (err) { toast(err.message); }
  }

  async function share(p) {
    // The picture card first (Instagram, texts…); a public link when the post is public.
    try {
      const blob = await (await fetch(p.card, { credentials: 'same-origin' })).blob();
      const file = new File([blob], `homehub-${p.kind}.png`, { type: 'image/png' });
      const text = `${p.icon} ${p.title}${p.share_url ? `\n${p.share_url}` : ''}`;
      if (navigator.canShare && navigator.canShare({ files: [file] })) { await navigator.share({ files: [file], text, title: p.title }); return; }
      if (p.share_url && navigator.share) { await navigator.share({ url: p.share_url, text: `${p.icon} ${p.title}` }); return; }
      const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = file.name; a.click();
      if (p.share_url) { try { await navigator.clipboard.writeText(p.share_url); toast('Card downloaded, link copied'); } catch (_) { toast('Card downloaded'); } }
      else toast('Card downloaded. Make the post 🌍 Public to get a link too.');
    } catch (err) { if (err?.name !== 'AbortError') toast('Sharing did not work on this device.'); }
  }

  $('feedCard').addEventListener('click', async (e) => {
    const t = e.target;
    const scope = t.closest('[data-scope]'), fol = t.closest('[data-follow]'), fe = t.closest('[data-feed]');
    if (scope) { st.scope = scope.dataset.scope; return load(); }
    if (fol) { const following = fol.classList.contains('on'); try { await api('/api/fitness/follow', { method: 'POST', body: JSON.stringify({ member: fol.dataset.follow, follow: !following }) }); load(); } catch (err) { toast(err.message); } return; }
    if (fe?.dataset.feed === 'post') return openComposer();
    if (fe?.dataset.feed === 'settings') { $('feedSettings').hidden = !$('feedSettings').hidden; return; }
    if (t.id === 'fsSave') { try { const r = await api('/api/fitness/social-settings', { method: 'POST', body: JSON.stringify({ public_slug: $('fsSlug').value, public_bio: $('fsBio').value, origin: location.origin }) }); toast('Saved'); load(); } catch (err) { toast(err.message); } return; }
    if (t.id === 'fsCopy') { try { await navigator.clipboard.writeText(st.data.settings.public_url); toast('Link copied'); } catch (_) { toast(st.data.settings.public_url); } return; }
    const post = t.closest('.post'); if (!post) return;
    const id = Number(post.dataset.id), p = st.data.posts.find((x) => x.id === id);
    const ch = t.closest('[data-cheer]'), a = t.closest('[data-act]');
    if (ch) act(id, { action: 'cheer', emoji: ch.dataset.cheer });
    else if (a?.dataset.act === 'share') share(p);
    else if (a?.dataset.act === 'delete' && confirm('Delete this post?')) act(id, { action: 'delete' });
  });
  $('feedCard').addEventListener('change', async (e) => {
    const t = e.target;
    if (t.id === 'fsAuto') { await api('/api/fitness/social-settings', { method: 'POST', body: JSON.stringify({ auto_share: t.checked }) }).catch((err) => toast(err.message)); return; }
    if (t.id === 'fsPublic') { try { await api('/api/fitness/social-settings', { method: 'POST', body: JSON.stringify({ public_on: t.checked, origin: location.origin }) }); load(); } catch (err) { toast(err.message); t.checked = false; } return; }
    if (t.dataset.act === 'vis') { const id = Number(t.closest('.post').dataset.id); const r = await act(id, { action: 'visibility', visibility: t.value }); if (r?.post?.share_url) toast('Public: anyone with the link can see this post'); }
  });
  $('feedCard').addEventListener('submit', (e) => {
    const f = e.target.closest('.cmt-form'); if (!f) return; e.preventDefault();
    const input = f.querySelector('input'), text = input.value.trim(); if (!text) return;
    act(Number(f.closest('.post').dataset.id), { action: 'comment', text }); input.value = '';
  });

  // ---------------------------------------------------------------- composer
  const sheet = document.createElement('div');
  sheet.className = 'fx-scrim'; sheet.id = 'postSheet'; sheet.hidden = true;
  sheet.innerHTML = `<div class="fx-sheet" role="dialog" aria-label="Post a win"><h3>Post a win</h3>
    <p class="sub">A new record, a progress photo, a tough day you showed up anyway. The family can cheer you on.</p>
    <div class="food-tabs" id="psKind">${[['note', '⭐ Win'], ['pr', '🏆 Personal record'], ['photo', '📸 Progress photo'], ['streak', '🔥 Streak'], ['weight', '📉 Progress']].map(([k, n], i) => `<button type="button" data-k="${k}" class="${i ? '' : 'on'}">${n}</button>`).join('')}</div>
    <label style="display:grid;gap:.2rem;margin:.4rem 0">Title <input class="pf-other" id="psTitle" maxlength="160" placeholder="e.g. First pull-up ever!"></label>
    <label style="display:grid;gap:.2rem;margin:.4rem 0">More (optional) <textarea id="psBody" maxlength="1000" style="min-height:4rem;background:#0f1424;color:#eef2ff;border:1px solid rgba(148,163,184,.25);border-radius:.8rem;padding:.6rem;font:inherit"></textarea></label>
    <label class="btn sm" style="display:inline-block;cursor:pointer">📷 Add a photo<input type="file" accept="image/*" id="psPhoto" hidden></label> <small class="muted" id="psPhotoName"></small>
    <div class="foot"><button class="btn" type="button" data-close>Cancel</button><span class="fd-act"><select id="psVis" aria-label="Who can see it">${Object.entries(VIS).map(([k, n]) => `<option value="${k}">${n}</option>`).join('')}</select> <button class="btn go" type="button" id="psGo">Post</button></span></div></div>`;
  document.body.appendChild(sheet);
  let kind = 'note';
  sheet.addEventListener('click', (e) => { if (e.target === sheet || e.target.closest('[data-close]')) sheet.hidden = true; const k = e.target.closest('[data-k]'); if (k) { kind = k.dataset.k; sheet.querySelectorAll('[data-k]').forEach((b) => b.classList.toggle('on', b === k)); } });
  $('psPhoto').onchange = () => { $('psPhotoName').textContent = $('psPhoto').files[0]?.name || ''; };
  function openComposer() {
    kind = 'note'; $('psTitle').value = ''; $('psBody').value = ''; $('psPhoto').value = ''; $('psPhotoName').textContent = '';
    const kid = F.data()?.is_child; $('psVis').querySelector('[value=public]').hidden = !!kid; $('psVis').value = 'family';
    sheet.querySelector('[data-k=weight]').hidden = !!kid;
    sheet.querySelectorAll('[data-k]').forEach((b, i) => b.classList.toggle('on', i === 0)); sheet.hidden = false; setTimeout(() => $('psTitle').focus(), 50);
  }
  $('psGo').onclick = async () => {
    const fd = new FormData(); fd.append('kind', kind); fd.append('title', $('psTitle').value.trim()); fd.append('body', $('psBody').value.trim()); fd.append('visibility', $('psVis').value);
    if ($('psPhoto').files[0]) fd.append('photo', $('psPhoto').files[0]);
    try { await api('/api/fitness/feed', { method: 'POST', body: fd }); sheet.hidden = true; toast('Posted 🎉'); st.scope = 'mine'; load(); } catch (err) { toast(err.message); }
  };

  document.addEventListener('fitness:loaded', () => { if (!st.data) load(); });
  document.addEventListener('fitness:action', (e) => { if (e.detail.what === 'share' || e.detail.what === 'feed') { $('feedCard').scrollIntoView({ behavior: 'smooth' }); if (e.detail.what === 'share') openComposer(); } });
  if (F.data()) load();
})();
