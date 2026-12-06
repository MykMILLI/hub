/* Fitness → Food: today's food with calorie and macro targets, and the "Add food" sheet
   (tell Mavae, search, scan a barcode, snap a meal photo, saved meals and recents).
   Works in any browser; inside the Mavae Android app it uses the phone's own barcode
   scanner and camera through window.MavaeAndroid. */
(() => {
  const F = window.FitnessPage; if (!F) return;
  const $ = (id) => document.getElementById(id);
  const { api, toast, esc, fmt } = F;
  const MEALS = [['breakfast', '🍳 Breakfast'], ['lunch', '🥪 Lunch'], ['dinner', '🍝 Dinner'], ['snack', '🍎 Snacks']];
  const st = { day: null, data: null, review: [], meal: null, tab: 'tell', photo: '' };
  const todayIso = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
  const mealNow = () => { const h = new Date().getHours(); return h < 11 ? 'breakfast' : h < 15 ? 'lunch' : h < 17 ? 'snack' : 'dinner'; };

  // ---------------------------------------------------------------- the phone (Mavae Android app)
  const pending = {};
  window.MavaeBridge = window.MavaeBridge || {
    has: () => !!window.MavaeAndroid,
    call(action, args) {
      return new Promise((resolve) => {
        const id = `b${Date.now()}${Math.random().toString(36).slice(2, 6)}`;
        pending[id] = resolve;
        setTimeout(() => { if (pending[id]) { delete pending[id]; resolve({ ok: false, message: 'The phone did not answer.' }); } }, 120000);
        window.MavaeAndroid.postMessage(JSON.stringify(Object.assign({ id, action }, args || {})));
      });
    },
  };
  const prevReply = window.__mavaeAndroidReply;
  window.__mavaeAndroidReply = (id, result) => { if (pending[id]) { pending[id](result || {}); delete pending[id]; } else if (prevReply) prevReply(id, result); };

  // ---------------------------------------------------------------- styles
  const css = document.createElement('style');
  css.textContent = `
  .food-top { display: flex; align-items: center; justify-content: space-between; gap: .6rem; flex-wrap: wrap; }
  .food-day { display: flex; align-items: center; gap: .3rem; }
  .food-day button { background: #141a2b; border: 1px solid rgba(148,163,184,.2); color: #e2e8f0; border-radius: .6rem; padding: .25rem .6rem; cursor: pointer; }
  .macros { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: .6rem; margin: .8rem 0; }
  @media (max-width: 640px) { .macros { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  .macro { background: #141a2b; border-radius: .9rem; padding: .6rem .75rem; border: 1px solid transparent; }
  .macro .k { font-size: .72rem; color: #94a3b8; text-transform: uppercase; letter-spacing: .04em; }
  .macro .v { font-weight: 800; font-size: 1.15rem; margin: .1rem 0 .35rem; }
  .macro .v small { color: #94a3b8; font-weight: 600; font-size: .75rem; }
  .macro .bar { height: .45rem; background: rgba(148,163,184,.15); border-radius: 999px; overflow: hidden; }
  .macro .bar i { display: block; height: 100%; border-radius: 999px; }
  .meals-log { display: grid; grid-template-columns: repeat(auto-fit, minmax(15rem, 1fr)); gap: .7rem; }
  .meal-col { background: #141a2b; border-radius: .9rem; padding: .65rem .75rem; min-width: 0; }
  .meal-col h4 { margin: 0 0 .4rem; display: flex; justify-content: space-between; align-items: center; font-size: .95rem; }
  .meal-col h4 small { color: #94a3b8; font-weight: 600; }
  .fd { display: grid; grid-template-columns: auto minmax(0, 1fr) auto auto; gap: .4rem; align-items: center; padding: .3rem 0; border-top: 1px solid rgba(148,163,184,.1); font-size: .88rem; }
  .fd .nm { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .fd .nm small { color: #94a3b8; display: block; overflow: hidden; text-overflow: ellipsis; }
  .fd > span:first-child { width: 0; }
  .fd .x { background: none; border: 0; color: #64748b; cursor: pointer; font-size: .9rem; }
  .fd img { width: 1.8rem; height: 1.8rem; border-radius: .4rem; object-fit: cover; }
  .add-meal { width: 100%; margin-top: .4rem; background: none; border: 1px dashed rgba(148,163,184,.3); color: #a5b4fc; border-radius: .6rem; padding: .35rem; cursor: pointer; font: inherit; font-size: .85rem; }
  .food-tabs { display: flex; gap: .35rem; flex-wrap: wrap; margin: .6rem 0; }
  .food-tabs button { background: #141a2b; border: 1px solid rgba(148,163,184,.2); color: #e2e8f0; border-radius: 999px; padding: .4rem .8rem; cursor: pointer; font: inherit; font-size: .88rem; }
  .food-tabs button.on { background: #a3e635; color: #0b1020; border-color: #a3e635; font-weight: 700; }
  .food-pane textarea { width: 100%; min-height: 5rem; box-sizing: border-box; background: #0f1424; color: #eef2ff; border: 1px solid rgba(148,163,184,.25); border-radius: .8rem; padding: .7rem; font: inherit; }
  .food-results { display: grid; gap: .3rem; max-height: 14rem; overflow-y: auto; margin: .5rem 0; }
  .food-results button { text-align: left; display: grid; grid-template-columns: 1fr auto; gap: .5rem; background: #141a2b; border: 1px solid rgba(148,163,184,.18); color: #eef2ff; border-radius: .7rem; padding: .45rem .7rem; cursor: pointer; font: inherit; }
  .food-results small { color: #94a3b8; }
  .food-review { margin-top: .6rem; background: #0f1424; border: 1px solid rgba(163,230,53,.35); border-radius: .9rem; padding: .6rem .75rem; }
  .rv { display: grid; grid-template-columns: 1fr auto auto; gap: .5rem; align-items: center; padding: .35rem 0; border-bottom: 1px solid rgba(148,163,184,.1); font-size: .9rem; }
  .rv .q { display: flex; align-items: center; gap: .25rem; }
  .rv .q button { width: 1.7rem; height: 1.7rem; border-radius: 50%; border: 1px solid rgba(148,163,184,.3); background: #141a2b; color: #fff; cursor: pointer; }
  .chips2 { display: flex; flex-wrap: wrap; gap: .35rem; margin: .4rem 0; }
  .chips2 button { background: #141a2b; border: 1px solid rgba(148,163,184,.2); color: #e2e8f0; border-radius: 999px; padding: .3rem .7rem; cursor: pointer; font: inherit; font-size: .82rem; }
  .scanbox video { width: 100%; max-height: 16rem; border-radius: .8rem; background: #000; object-fit: cover; }
  .fx-sheet .foot { align-items: center; }
  .fd-act { display: flex; gap: .5rem; align-items: center; }
  .fx-sheet .fd-act select { width: auto; padding: .45rem .6rem; }
  .fd-save { display: flex; align-items: center; gap: .5rem; margin-top: .55rem; font-size: .85rem; color: #cbd5e1; flex-wrap: wrap; }
  .fx-sheet .fd-save input[type=checkbox] { width: 1.1rem; height: 1.1rem; padding: 0; }
  .fx-sheet .fd-save input[type=text] { flex: 1; min-width: 10rem; padding: .35rem .55rem; }
  .fx-sheet .rv .q button { padding: 0; }
  .food-photo-prev { max-width: 9rem; border-radius: .7rem; margin: .4rem 0; display: block; }`;
  document.head.appendChild(css);

  // ---------------------------------------------------------------- the card
  async function load(day) {
    st.day = day || st.day || todayIso();
    const who = F.member();
    try { st.data = await api(`/api/fitness/food?day=${st.day}${who ? `&member=${encodeURIComponent(who)}` : ''}`); } catch (err) { $('foodCard').innerHTML = `<p class="muted">${esc(err.message)}</p>`; return; }
    paint();
  }

  function bar(label, have, goal, color, unit, metric) {
    const pct = goal ? Math.min(100, (have / goal) * 100) : 0;
    return `<div class="macro tap" data-metric="${metric}"><div class="k">${label}</div><div class="v">${fmt(have)}${goal ? ` <small>/ ${fmt(goal)} ${unit}</small>` : ` <small>${unit}</small>`}</div>
      <div class="bar"><i style="width:${pct}%;background:${have > (goal || Infinity) * 1.05 ? '#f97316' : color}"></i></div></div>`;
  }

  function paint() {
    const d = st.data, t = d.totals, g = d.targets || {}, kid = d.minor;
    const isToday = d.day === todayIso();
    const label = isToday ? 'today' : new Date(d.day + 'T12:00').toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' });
    const byMeal = {}; d.entries.forEach((e) => (byMeal[e.meal] = byMeal[e.meal] || []).push(e));
    $('foodCard').innerHTML = `<div class="food-top"><h2 style="margin:0">🍽️ Food ${esc(label)} <small>${kid ? 'what you ate today' : 'tell Mavae, scan, search or snap a photo'}</small></h2>
        <div class="food-day"><button type="button" data-fd="prev" aria-label="Previous day">‹</button>${isToday ? '' : '<button type="button" data-fd="today">Today</button>'}<button type="button" data-fd="next" aria-label="Next day" ${isToday ? 'disabled' : ''}>›</button>
        <button class="btn go sm" type="button" data-fd="add">＋ Add food</button></div></div>
      ${kid ? '' : `<div class="macros">${bar('🔥 Calories', t.kcal, g.kcal, '#a3e635', 'kcal', 'eaten')}${bar('🥩 Protein', t.protein_g, g.protein_g, '#22d3ee', 'g', 'protein')}${bar('🍞 Carbs', t.carbs_g, g.carbs_g, '#facc15', 'g', 'carbs')}${bar('🥑 Fat', t.fat_g, g.fat_g, '#fb923c', 'g', 'fat')}</div>`}
      <div class="meals-log">${MEALS.map(([m, name]) => {
        const list = byMeal[m] || [], kcal = list.reduce((a, e) => a + e.kcal, 0);
        return `<div class="meal-col"><h4>${name}${kid || !list.length ? '' : `<small>${fmt(kcal)} kcal</small>`}</h4>
          ${list.map((e) => `<div class="fd">${e.photo ? `<img src="${esc(e.photo)}" alt="">` : '<span></span>'}<div class="nm">${esc(e.name)}<small>${esc([e.qty !== 1 ? `${+e.qty.toFixed(2)} ×` : '', e.unit, e.brand].filter(Boolean).join(' '))}</small></div>
            ${kid ? '<span></span>' : `<span class="muted">${fmt(e.kcal)}</span>`}<button class="x" type="button" data-del="${e.id}" aria-label="Remove ${esc(e.name)}">✕</button></div>`).join('')}
          <button class="add-meal" type="button" data-fd="add" data-meal="${m}">＋ Add to ${name.split(' ')[1].toLowerCase()}</button></div>`;
      }).join('')}</div>
      ${t.fiber_g && !kid ? `<p class="muted" style="font-size:.8rem;margin:.6rem 0 0">Fiber ${fmt(t.fiber_g)} g · sugar ${fmt(t.sugar_g)} g · sodium ${fmt(t.sodium_mg)} mg</p>` : ''}`;
  }

  $('foodCard').addEventListener('click', async (e) => {
    const b = e.target.closest('[data-fd]'), del = e.target.closest('[data-del]');
    if (del) { try { await api(`/api/fitness/food/${del.dataset.del}`, { method: 'POST', body: JSON.stringify({ delete: true }) }); await load(); F.reload(); } catch (err) { toast(err.message); } return; }
    if (!b) return;
    const shift = (n) => { const d = new Date(st.day + 'T12:00'); d.setDate(d.getDate() + n); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
    if (b.dataset.fd === 'prev') load(shift(-1));
    else if (b.dataset.fd === 'next') load(shift(1));
    else if (b.dataset.fd === 'today') load(todayIso());
    else if (b.dataset.fd === 'add') openSheet(b.dataset.meal);
  });

  // ---------------------------------------------------------------- the "Add food" sheet
  const sheet = document.createElement('div');
  sheet.className = 'fx-scrim'; sheet.id = 'foodSheet'; sheet.hidden = true;
  sheet.innerHTML = `<div class="fx-sheet" role="dialog" aria-label="Add food">
    <h3>Add food</h3><p class="sub">Say it like you'd tell a friend, scan the package, or snap a photo. You check it before it's logged.</p>
    <div class="food-tabs" id="fdTabs">
      <button type="button" data-tab="tell">💬 Tell Mavae</button><button type="button" data-tab="search">🔎 Search</button>
      <button type="button" data-tab="scan">📷 Scan barcode</button><button type="button" data-tab="photo">📸 Meal photo</button><button type="button" data-tab="saved">⭐ Saved &amp; recent</button>
    </div>
    <div class="food-pane" id="fdPane"></div>
    <div class="food-review" id="fdReview" hidden></div>
    <div class="foot"><button class="btn" type="button" data-close>Close</button>
      <span class="fd-act"><select id="fdMeal" aria-label="Which meal">${MEALS.map(([m, n]) => `<option value="${m}">${n}</option>`).join('')}</select>
      <button class="btn go" type="button" id="fdLog" disabled>Log it</button></span></div></div>`;
  document.body.appendChild(sheet);
  sheet.addEventListener('click', (e) => { if (e.target === sheet || e.target.closest('[data-close]')) close(); });

  let stream = null;
  function close() { sheet.hidden = true; stopCamera(); }
  function stopCamera() { if (stream) { stream.getTracks().forEach((t) => t.stop()); stream = null; } }

  function openSheet(meal) {
    st.review = []; st.photo = ''; st.meal = meal || mealNow();
    $('fdMeal').value = st.meal;
    sheet.hidden = false; tab(st.tab || 'tell'); paintReview();
  }

  function tab(name) {
    st.tab = name; stopCamera();
    $('fdTabs').querySelectorAll('button').forEach((b) => b.classList.toggle('on', b.dataset.tab === name));
    const pane = $('fdPane');
    if (name === 'tell') {
      pane.innerHTML = `<textarea id="fdText" placeholder="e.g. 2 scrambled eggs, a slice of wheat toast with butter and a coffee with creamer"></textarea>
        <div style="display:flex;gap:.5rem;margin-top:.5rem"><button class="btn go sm" type="button" id="fdRead">✨ Read it</button>${window.MavaeBridge.has() ? '<button class="btn sm" type="button" id="fdSay">🎙️ Say it</button>' : ''}</div>`;
      $('fdRead').onclick = readText;
      if ($('fdSay')) $('fdSay').onclick = async () => { const r = await window.MavaeBridge.call('listen'); if (r.ok && r.text) { $('fdText').value = r.text; readText(); } else toast(r.message || "I didn't catch that."); };
      setTimeout(() => $('fdText').focus(), 50);
    } else if (name === 'search') {
      pane.innerHTML = '<input class="pf-other" id="fdQ" placeholder="Search foods and brands: banana, Chobani, Big Mac…" autocomplete="off" style="width:100%"><div class="food-results" id="fdFound"></div>';
      let t = null;
      $('fdQ').oninput = () => { clearTimeout(t); const q = $('fdQ').value.trim(); if (q.length < 2) { $('fdFound').innerHTML = ''; return; }
        t = setTimeout(async () => { $('fdFound').innerHTML = '<small class="muted">Searching…</small>';
          try { const r = await api(`/api/fitness/food/search?q=${encodeURIComponent(q)}`); results(r.foods); } catch (err) { $('fdFound').innerHTML = `<small>${esc(err.message)}</small>`; } }, 300); };
      setTimeout(() => $('fdQ').focus(), 50);
    } else if (name === 'scan') {
      pane.innerHTML = `<div class="scanbox" id="fdScan"></div><div style="display:flex;gap:.5rem;margin-top:.5rem"><input class="pf-other" id="fdCode" inputmode="numeric" placeholder="or type the barcode number" style="flex:1"><button class="btn sm" type="button" id="fdCodeGo">Look up</button></div>`;
      $('fdCodeGo').onclick = () => lookup($('fdCode').value);
      startScan();
    } else if (name === 'photo') {
      pane.innerHTML = `<p class="muted" style="margin:.2rem 0 .6rem">Take it from above, with the whole plate in the picture. Mavae estimates each food and portion; you can fix anything before logging.</p>
        <div style="display:flex;gap:.5rem;flex-wrap:wrap"><button class="btn go sm" type="button" id="fdSnap">📸 Take a photo</button><button class="btn sm" type="button" id="fdPick">🖼️ Pick one</button></div>
        <input type="file" accept="image/*" capture="environment" id="fdCam" hidden><input type="file" accept="image/*" id="fdFile" hidden>
        <input class="pf-other" id="fdNote" placeholder="Anything she can't see? e.g. cooked in butter, large bowl" style="width:100%;margin-top:.5rem"><div id="fdPhotoOut"></div>`;
      $('fdSnap').onclick = () => snap('take_photo', 'fdCam');
      $('fdPick').onclick = () => snap('pick_photo', 'fdFile');
      $('fdCam').onchange = () => $('fdCam').files[0] && sendPhoto($('fdCam').files[0]);
      $('fdFile').onchange = () => $('fdFile').files[0] && sendPhoto($('fdFile').files[0]);
    } else {
      const d = st.data || {};
      pane.innerHTML = `${d.saved?.length ? `<b style="font-size:.9rem">⭐ Saved meals</b><div class="chips2">${d.saved.map((s) => `<button type="button" data-saved="${s.id}">${esc(s.name)} <small class="muted">· ${s.items.length} foods</small></button>`).join('')}</div>` : ''}
        <b style="font-size:.9rem">🕘 Recent</b>${d.recent?.length ? `<div class="food-results">${d.recent.map((x, i) => `<button type="button" data-recent="${i}"><span>${esc(x.name)}<br><small>${esc([x.unit, x.brand].filter(Boolean).join(' · '))}</small></span><small>${d.minor ? '' : `${fmt(x.kcal)} kcal`}</small></button>`).join('')}</div>` : '<p class="muted">Foods you log show up here for one-tap logging.</p>'}`;
      pane.onclick = async (e) => {
        const r = e.target.closest('[data-recent]'), s = e.target.closest('[data-saved]');
        if (r) addReview([Object.assign({}, d.recent[Number(r.dataset.recent)], { source: 'quick' })]);
        if (s) { try { await api('/api/fitness/food/saved', { method: 'POST', body: JSON.stringify({ log: true, id: Number(s.dataset.saved), meal: $('fdMeal').value, day: st.day, member: F.member() }) }); toast('Logged ✓'); close(); load(); F.reload(); } catch (err) { toast(err.message); } }
      };
    }
  }
  $('fdTabs').addEventListener('click', (e) => { const b = e.target.closest('[data-tab]'); if (b) tab(b.dataset.tab); });

  function results(list) {
    const kid = st.data?.minor;
    $('fdFound').innerHTML = (list || []).map((x, i) => `<button type="button" data-i="${i}"><span><b>${esc(x.name)}</b>${x.brand ? ` <small>${esc(x.brand)}</small>` : ''}<br><small>${esc(x.unit)}</small></span><small>${kid ? '' : `${fmt(x.kcal)} kcal · ${fmt(x.protein_g)} g P`}</small></button>`).join('')
      || '<small class="muted">Nothing found. Try another word, or tell Mavae instead.</small>';
    $('fdFound').onclick = (e) => { const b = e.target.closest('[data-i]'); if (b) { addReview([list[Number(b.dataset.i)]]); toast('Added below ↓'); } };
  }

  async function readText() {
    const text = $('fdText').value.trim(); if (!text) return;
    $('fdRead').disabled = true; $('fdRead').textContent = '✨ Reading…';
    try { const r = await api('/api/fitness/food/parse', { method: 'POST', body: JSON.stringify({ text, member: F.member() }) });
      if (r.meal) $('fdMeal').value = r.meal; addReview(r.items); if (r.note) toast(r.note); }
    catch (err) { toast(err.message); }
    finally { $('fdRead').disabled = false; $('fdRead').textContent = '✨ Read it'; }
  }

  async function lookup(code) {
    code = String(code || '').replace(/\D/g, ''); if (code.length < 6) { toast('That barcode looks too short.'); return; }
    try { const r = await api(`/api/fitness/food/barcode/${code}`); stopCamera(); addReview([r.food]); toast(`Found ${r.food.name}`); }
    catch (err) { toast(err.message); }
  }

  async function startScan() {
    const box = $('fdScan');
    if (window.MavaeBridge.has()) {
      box.innerHTML = '<button class="btn go" type="button" id="fdScanGo" style="width:100%">📷 Open the scanner</button>';
      const go = async () => { const r = await window.MavaeBridge.call('scan_barcode'); if (r.ok && r.code) lookup(r.code); else if (r.message) toast(r.message); };
      $('fdScanGo').onclick = go; go(); return;
    }
    if (!('BarcodeDetector' in window) || !navigator.mediaDevices?.getUserMedia) {
      box.innerHTML = '<p class="muted">This browser can\'t scan barcodes. Type the number under the barcode, or use the Mavae app on your phone.</p>'; return;
    }
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
      box.innerHTML = '<video id="fdVideo" playsinline muted></video><p class="muted" style="margin:.4rem 0 0">Hold the barcode inside the picture.</p>';
      const v = $('fdVideo'); v.srcObject = stream; await v.play();
      const det = new window.BarcodeDetector({ formats: ['ean_13', 'ean_8', 'upc_a', 'upc_e'] });
      const tick = async () => {
        if (!stream || sheet.hidden || st.tab !== 'scan') return;
        try { const found = await det.detect(v); if (found[0]?.rawValue) { lookup(found[0].rawValue); return; } } catch (_) {}
        setTimeout(tick, 250);
      };
      tick();
    } catch (_) { box.innerHTML = '<p class="muted">The camera is blocked. Allow it for this site, or type the barcode number.</p>'; }
  }

  async function snap(action, inputId) {
    if (window.MavaeBridge.has()) {
      const r = await window.MavaeBridge.call(action);
      if (!r.ok || !r.data) { if (r.message) toast(r.message); return; }
      const bin = atob(r.data), bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      sendPhoto(new File([bytes], 'meal.jpg', { type: r.mime || 'image/jpeg' }));
      return;
    }
    $(inputId).click();
  }

  async function sendPhoto(file) {
    const out = $('fdPhotoOut');
    out.innerHTML = `<img class="food-photo-prev" src="${URL.createObjectURL(file)}" alt=""><p class="muted">✨ Mavae is looking at your meal…</p>`;
    const fd = new FormData(); fd.append('photo', file, file.name || 'meal.jpg'); fd.append('note', $('fdNote').value || ''); if (F.member()) fd.append('member', F.member());
    try {
      const r = await fetch('/api/fitness/food/photo', { method: 'POST', body: fd, credentials: 'same-origin' });
      const b = await r.json().catch(() => ({}));
      if (b.photo) st.photo = b.photo;
      if (!r.ok || !b.ok) throw new Error(b.error || 'That photo could not be read.');
      if (b.meal) $('fdMeal').value = b.meal;
      out.querySelector('p').textContent = b.note || 'Here is what I see. Fix anything below, then log it.';
      addReview(b.items);
    } catch (err) { out.querySelector('p').textContent = err.message; }
  }

  // ---------------------------------------------------------------- review before logging
  const SCALE = ['grams', 'kcal', 'protein_g', 'carbs_g', 'fat_g', 'fiber_g', 'sugar_g', 'sodium_mg'];
  function addReview(items) { (items || []).forEach((x) => st.review.push(Object.assign({}, x, { _base: Number(x.qty) || 1 }))); paintReview(); }
  function setQty(i, q) {
    const x = st.review[i], f = q / (Number(x.qty) || 1);
    SCALE.forEach((k) => { if (x[k] != null) x[k] = Math.round(x[k] * f * 10) / 10; });
    x.qty = Math.round(q * 100) / 100; paintReview();
  }
  function paintReview() {
    const box = $('fdReview'), kid = st.data?.minor;
    box.hidden = !st.review.length; $('fdLog').disabled = !st.review.length;
    $('fdLog').textContent = st.review.length ? `Log ${st.review.length} food${st.review.length > 1 ? 's' : ''}` : 'Log it';
    if (!st.review.length) return;
    const tot = st.review.reduce((a, x) => ({ kcal: a.kcal + (x.kcal || 0), p: a.p + (x.protein_g || 0) }), { kcal: 0, p: 0 });
    box.innerHTML = `<b style="font-size:.9rem">Ready to log${kid ? '' : ` · ${fmt(tot.kcal)} kcal · ${fmt(tot.p)} g protein`}</b>
      ${st.review.map((x, i) => `<div class="rv"><div>${esc(x.name)}<br><small class="muted">${esc([x.unit, x.brand].filter(Boolean).join(' · '))}${kid ? '' : ` · ${fmt(x.kcal)} kcal`}</small></div>
        <div class="q"><button type="button" data-q="${i}" data-by="-0.5" aria-label="Less">−</button><b>${+Number(x.qty).toFixed(2)}</b><button type="button" data-q="${i}" data-by="0.5" aria-label="More">＋</button></div>
        <button class="x" type="button" data-rm="${i}" aria-label="Remove" style="background:none;border:0;color:#64748b;cursor:pointer">✕</button></div>`).join('')}
      <div class="fd-save"><input type="checkbox" id="fdSave" aria-label="Save as a meal I eat often"><span>Save as a meal I eat often</span><input type="text" id="fdSaveName" placeholder="name, e.g. Usual breakfast"></div>`;
  }
  $('fdReview').addEventListener('click', (e) => {
    const q = e.target.closest('[data-q]'), rm = e.target.closest('[data-rm]');
    if (q) { const i = Number(q.dataset.q), x = st.review[i]; setQty(i, Math.max(0.25, (Number(x.qty) || 1) + Number(q.dataset.by))); }
    if (rm) { st.review.splice(Number(rm.dataset.rm), 1); paintReview(); }
  });
  $('fdLog').addEventListener('click', async () => {
    const items = st.review.map((x) => { const y = Object.assign({}, x); delete y._base; return y; });
    const save = $('fdSave')?.checked ? ($('fdSaveName').value.trim() || items.map((x) => x.name).join(' + ').slice(0, 60)) : '';
    try {
      await api('/api/fitness/food', { method: 'POST', body: JSON.stringify({ member: F.member(), day: st.day, meal: $('fdMeal').value, items, source: items[0]?.source || 'manual', photo: st.photo, save_as: save }) });
      toast(`Logged ${items.length} food${items.length > 1 ? 's' : ''} ✓`); close(); await load(); F.reload();
    } catch (err) { toast(err.message); }
  });

  document.addEventListener('fitness:loaded', () => load());
  document.addEventListener('fitness:action', (e) => { if (e.detail.what === 'food') openSheet(); });
  if (F.data()) load();
})();
