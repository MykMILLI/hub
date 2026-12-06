/* Family album player (Shared Family Album / Immich), used by the Home Screen and the
 * Mavae Screen. Photos and videos, like the Dashboard slideshow:
 *   ⏮ previous · ⏯ pause/play · ⏭ next · 🔀 shuffle · 🔊 sound for videos · ⛶ full screen
 * Videos start muted (browsers require it) and play through; tap 🔊 for sound, which is
 * remembered. Controls fade away after a few seconds and come back on a tap.
 *
 *   FamilyAlbum.mount(element, { seconds: 10, label: '📷 Family album', onError(msg) })
 */
(function () {
  var CSS = ''
    + '.fap{position:absolute;inset:0;overflow:hidden;background:#0f0a1f;color:#fff;font-family:inherit;user-select:none}'
    + '.fap .bg{position:absolute;inset:-10%;width:120%;height:120%;object-fit:cover;filter:blur(30px) brightness(.5);opacity:1}'
    + '.fap .media{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;opacity:0;transition:opacity 1s ease}'
    + '.fap .media.show{opacity:1}'
    + '.fap .label{position:absolute;left:1rem;top:.8rem;z-index:3;font-weight:800;text-shadow:0 2px 8px rgba(0,0,0,.6);font-size:.95em}'
    + '.fap .msg{position:absolute;inset:0;display:grid;place-items:center;text-align:center;padding:2rem;color:#e9d5ff;z-index:3}'
    + '.fap .bar{position:absolute;left:50%;bottom:.8rem;transform:translateX(-50%);z-index:4;display:flex;gap:.35rem;align-items:center;padding:.35rem;border-radius:999px;background:rgba(15,10,31,.62);backdrop-filter:blur(8px);transition:opacity .4s ease}'
    + '.fap.idle .bar,.fap.idle .count{opacity:0;pointer-events:none}'
    + '.fap .bar button{border:0;border-radius:999px;width:2.6em;height:2.6em;background:rgba(255,255,255,.14);color:#fff;font-size:1em;cursor:pointer;display:grid;place-items:center}'
    + '.fap .bar button.on{background:#7c3aed}'
    + '.fap .bar button[hidden]{display:none}'
    + '.fap .count{position:absolute;right:1rem;top:.8rem;z-index:3;font-size:.8em;font-weight:700;background:rgba(15,10,31,.55);padding:.2em .6em;border-radius:999px;transition:opacity .4s ease}'
    + '.fap .soundhint{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);z-index:4;border:0;border-radius:1rem;padding:.8em 1.2em;font-weight:800;background:rgba(0,0,0,.7);color:#fff;cursor:pointer}'
    + '.fap .soundhint[hidden]{display:none}'
    + '.fap:fullscreen{border-radius:0}';
  function addCss() {
    if (document.getElementById('fapCss')) return;
    var st = document.createElement('style'); st.id = 'fapCss'; st.textContent = CSS; document.head.appendChild(st);
  }
  function store(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (_) { return null; } return null; }
  function shuffled(list) { var a = list.slice(); for (var i = a.length - 1; i > 0; i--) { var j = Math.floor(Math.random() * (i + 1)); var t = a[i]; a[i] = a[j]; a[j] = t; } return a; }
  var url = function (a, kind) { return '/api/immich/assets/' + encodeURIComponent(a.id) + '/' + kind; };

  function mount(host, opts) {
    opts = opts || {};
    addCss();
    var seconds = opts.seconds || 10;
    var el = document.createElement('div');
    el.className = 'fap';
    el.innerHTML = '<img class="bg" alt="" aria-hidden="true"><img class="media" alt="Family photo"><img class="media" alt="Family photo">'
      + '<video class="media" playsinline webkit-playsinline preload="metadata"></video>'
      + (opts.label ? '<div class="label"></div>' : '') + '<div class="count"></div><div class="msg">Loading photos…</div>'
      + '<button type="button" class="soundhint" hidden>🔊 Tap for sound</button>'
      + '<div class="bar">'
      + '<button type="button" data-a="prev" title="Previous">⏮</button><button type="button" data-a="play" title="Pause">⏸</button>'
      + '<button type="button" data-a="next" title="Next">⏭</button><button type="button" data-a="shuffle" title="Shuffle">🔀</button>'
      + '<button type="button" data-a="sound" title="Video sound">🔇</button><button type="button" data-a="full" title="Full screen">⛶</button></div>';
    host.appendChild(el);
    if (opts.label) el.querySelector('.label').textContent = opts.label;
    var imgs = el.querySelectorAll('img.media');
    var video = el.querySelector('video');
    var bg = el.querySelector('.bg');
    var msg = el.querySelector('.msg');
    var count = el.querySelector('.count');
    var hint = el.querySelector('.soundhint');
    var s = { all: [], list: [], idx: 0, front: 0, timer: null, playing: true, shuffle: store('fapShuffle') !== '0',
      sound: store('fapSound') === '1', idle: null, active: true };

    function btn(a) { return el.querySelector('[data-a="' + a + '"]'); }
    function paint() {
      btn('play').textContent = s.playing ? '⏸' : '▶';
      btn('play').title = s.playing ? 'Pause' : 'Play';
      btn('shuffle').classList.toggle('on', s.shuffle);
      btn('sound').textContent = s.sound ? '🔊' : '🔇';
      btn('sound').classList.toggle('on', s.sound);
      btn('full').textContent = document.fullscreenElement === el ? '🗗' : '⛶';
    }
    function wake() {
      el.classList.remove('idle');
      clearTimeout(s.idle);
      s.idle = setTimeout(function () { el.classList.add('idle'); }, 4000);
    }
    function schedule() {
      clearTimeout(s.timer);
      if (!s.playing || !s.active || s.list.length < 2) return;
      var cur = s.list[s.idx];
      if (!s.active) return;  // hidden page: nothing moves on (or makes noise) until it's shown again
      if (cur && String(cur.type).toUpperCase() === 'VIDEO') return; // videos advance when they end
      s.timer = setTimeout(function () { go(1); }, seconds * 1000);
    }
    function show() {
      var a = s.list[s.idx]; if (!a) return;
      count.textContent = (s.idx + 1) + ' / ' + s.list.length;
      var isVideo = String(a.type).toUpperCase() === 'VIDEO';
      clearTimeout(s.timer);
      bg.src = url(a, 'thumbnail');
      if (isVideo) {
        imgs.forEach(function (i) { i.classList.remove('show'); });
        video.classList.add('show');
        video.poster = url(a, 'thumbnail');
        video.src = url(a, 'playback');
        video.muted = !s.sound;
        hint.hidden = s.sound;
        video.onended = function () { if (s.playing && s.active) go(1); };
        video.onerror = function () { setTimeout(function () { go(1); }, 1500); };
        if (s.playing && s.active) video.play().catch(function () { if (!s.active) return; video.muted = true; video.play().catch(function () {}); hint.hidden = false; });
      } else {
        video.pause(); video.removeAttribute('src'); video.load(); video.classList.remove('show');
        hint.hidden = true;
        var back = imgs[s.front ? 0 : 1];
        var pre = new Image();
        pre.onload = function () {
          if (s.list[s.idx] !== a) return;
          back.src = pre.src; back.classList.add('show'); imgs[s.front].classList.remove('show'); s.front = s.front ? 0 : 1;
          schedule();
        };
        pre.src = url(a, 'thumbnail');
        var nx = s.list[(s.idx + 1) % s.list.length];
        if (nx && String(nx.type).toUpperCase() !== 'VIDEO') { var p2 = new Image(); p2.src = url(nx, 'thumbnail'); }
      }
      paint();
    }
    function go(step) { if (!s.list.length) return; s.idx = (s.idx + step + s.list.length) % s.list.length; show(); }
    function setShuffle(on) {
      var cur = s.list[s.idx];
      s.shuffle = on; store('fapShuffle', on ? '1' : '0');
      s.list = on ? shuffled(s.all) : s.all.slice();
      var i = cur ? s.list.indexOf(cur) : 0; s.idx = i < 0 ? 0 : i;
      paint();
    }
    el.addEventListener('click', function (e) {
      wake();
      var b = e.target.closest('[data-a]');
      if (e.target === hint) { s.sound = true; store('fapSound', '1'); video.muted = false; if (s.active) video.play().catch(function () {}); hint.hidden = true; paint(); return; }
      if (!b) return;
      var a = b.getAttribute('data-a');
      if (a === 'prev') go(-1);
      if (a === 'next') go(1);
      if (a === 'play') {
        s.playing = !s.playing;
        if (video.classList.contains('show')) { if (s.playing) video.play().catch(function () {}); else video.pause(); }
        schedule(); paint();
      }
      if (a === 'shuffle') { setShuffle(!s.shuffle); }
      if (a === 'sound') { s.sound = !s.sound; store('fapSound', s.sound ? '1' : '0'); video.muted = !s.sound; hint.hidden = true; if (s.sound && s.active && s.playing && video.classList.contains('show')) video.play().catch(function () {}); paint(); }
      if (a === 'full') {
        if (document.fullscreenElement === el) document.exitFullscreen().catch(function () {});
        else if (el.requestFullscreen) el.requestFullscreen().catch(function () {});
      }
    });
    el.addEventListener('pointermove', wake, { passive: true });
    video.addEventListener('play', function () { if (!s.active || document.hidden) { video.muted = true; video.pause(); } });
    document.addEventListener('visibilitychange', function () { if (document.hidden) video.pause(); else if (s.active && s.playing && video.classList.contains('show')) video.play().catch(function () {}); });
    document.addEventListener('fullscreenchange', paint);
    el.addEventListener('keydown', function (e) { if (e.key === 'ArrowRight') go(1); if (e.key === 'ArrowLeft') go(-1); if (e.key === ' ') { e.preventDefault(); btn('play').click(); } });
    el.tabIndex = 0;

    fetch('/api/immich/shared-family-album', { credentials: 'same-origin' }).then(function (r) { return r.json(); }).then(function (body) {
      if (!body.ok) throw new Error(body.error || 'Could not load the family album.');
      s.all = (body.assets || []).filter(function (a) { return a && a.id; });
      if (!s.all.length) throw new Error('The family album has no photos yet.');
      msg.style.display = 'none';
      setShuffle(s.shuffle);
      show(); wake();
    }).catch(function (err) {
      var text = String(err.message || err);
      msg.textContent = '📷 ' + (/not configured|immich/i.test(text) ? 'Connect the Shared Family Album (Immich) in Settings to show photos here.' : text);
      if (opts.onError) opts.onError(text);
    });

    return {
      element: el,
      next: function () { go(1); },
      prev: function () { go(-1); },
      // Pause everything while hidden (e.g. another page of the Mavae Screen); resume when shown.
      setActive: function (on) {
        s.active = !!on;
        if (!on) { clearTimeout(s.timer); video.muted = true; video.pause(); if (document.fullscreenElement === el) document.exitFullscreen().catch(function () {}); }
        else { video.muted = !s.sound; if (video.classList.contains('show') && s.playing) video.play().catch(function () {}); schedule(); wake(); }
      },
      mute: function (on) { s.sound = !on; store('fapSound', s.sound ? '1' : '0'); video.muted = !s.sound; paint(); },
    };
  }

  window.FamilyAlbum = { mount: mount };
})();
