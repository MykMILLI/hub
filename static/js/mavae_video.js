// Video messages for Mavae (home screen, Mavae app, Send page).
//   MavaeVideo.record()         -> Promise<{blob, seconds} | null>  full-screen recorder, up to 3 minutes
//   MavaeVideo.play(url, title) -> full-screen player
//   MavaeVideo.ext(blob)        -> file extension for the upload
(() => {
  if (window.MavaeVideo) return;
  const MAX = 180;                       // seconds: the server allows 3 minutes
  const css = `
  .mv-wrap { position: fixed; inset: 0; z-index: 2147483000; background: #05030d; color: #fff; display: flex; flex-direction: column; font-family: Inter, "Segoe UI", system-ui, sans-serif; }
  .mv-stage { flex: 1; min-height: 0; display: grid; place-items: center; position: relative; }
  .mv-stage video { max-width: 100%; max-height: 100%; width: 100%; height: 100%; object-fit: contain; background: #000; }
  .mv-stage video.mirror { transform: scaleX(-1); }
  .mv-top { position: absolute; top: max(.8rem, env(safe-area-inset-top)); left: 0; right: 0; display: flex; justify-content: center; gap: .6rem; pointer-events: none; }
  .mv-pill { background: rgba(0,0,0,.55); border-radius: 999px; padding: .35rem .9rem; font-weight: 800; font-variant-numeric: tabular-nums; }
  .mv-pill.live::before { content: ''; display: inline-block; width: .65rem; height: .65rem; border-radius: 50%; background: #ef4444; margin-right: .45rem; animation: mvblink 1s infinite; }
  @keyframes mvblink { 50% { opacity: .2; } }
  .mv-bar { display: flex; gap: .7rem; justify-content: center; align-items: center; flex-wrap: wrap; padding: .9rem 1rem calc(1rem + env(safe-area-inset-bottom)); background: #0d0920; }
  .mv-bar button { font: inherit; font-weight: 800; font-size: 1.05rem; border: 0; border-radius: 999px; padding: .85rem 1.4rem; cursor: pointer; background: #2a2145; color: #fff; }
  .mv-bar button.go { background: #7c3aed; }
  .mv-bar button.rec { background: #dc2626; min-width: 9rem; }
  .mv-bar button:focus-visible { outline: 3px solid #c4b5fd; outline-offset: 2px; }
  .mv-msg { padding: 1rem; text-align: center; max-width: 30rem; line-height: 1.4; }`;
  const style = document.createElement('style'); style.textContent = css; document.head.appendChild(style);

  const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
  const pickType = () => ['video/webm;codecs=vp9,opus', 'video/webm;codecs=vp8,opus', 'video/webm', 'video/mp4;codecs=avc1,mp4a', 'video/mp4']
    .find((t) => window.MediaRecorder && MediaRecorder.isTypeSupported(t)) || '';
  const ext = (blob) => (String(blob?.type || '').includes('mp4') ? 'mp4' : 'webm');

  function shell() {
    const wrap = document.createElement('div');
    wrap.className = 'mv-wrap';
    wrap.setAttribute('role', 'dialog'); wrap.setAttribute('aria-modal', 'true');
    document.body.appendChild(wrap);
    return wrap;
  }

  function record() {
    return new Promise((resolve) => {
      if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
        alert('This browser can\'t record video. Try Chrome, Edge or Safari (the page needs https).');
        resolve(null); return;
      }
      const wrap = shell();
      wrap.setAttribute('aria-label', 'Record a video message');
      wrap.innerHTML = `<div class="mv-stage"><video class="mirror" playsinline muted autoplay></video>
          <div class="mv-top"><span class="mv-pill" data-t>Up to 3:00</span></div></div>
        <div class="mv-bar"><button type="button" data-cancel>Cancel</button><button type="button" data-flip hidden>🔄 Flip</button>
          <button type="button" class="rec" data-rec>● Record</button></div>`;
      const v = wrap.querySelector('video'), t = wrap.querySelector('[data-t]'), bar = wrap.querySelector('.mv-bar');
      let stream = null, mr = null, chunks = [], started = 0, tick = null, facing = 'user', result = null, done = false;

      const stopStream = () => { stream?.getTracks().forEach((x) => x.stop()); stream = null; };
      const finish = (value) => {
        if (done) return; done = true;
        clearInterval(tick); stopStream();
        if (mr && mr.state === 'recording') { mr.onstop = null; try { mr.stop(); } catch (_) {} }
        document.removeEventListener('keydown', onKey, true);
        if (v.src && v.src.startsWith('blob:') && !value) URL.revokeObjectURL(v.src);
        wrap.remove(); resolve(value);
      };
      const onKey = (e) => { if (e.key === 'Escape') { e.preventDefault(); finish(null); } };
      document.addEventListener('keydown', onKey, true);

      async function camera() {
        stopStream();
        try {
          stream = await navigator.mediaDevices.getUserMedia({
            video: { facingMode: facing, width: { ideal: 960 }, height: { ideal: 540 }, frameRate: { ideal: 24, max: 30 } },
            audio: { echoCancellation: true, noiseSuppression: true },
          });
        } catch (err) {
          wrap.querySelector('.mv-stage').innerHTML = `<div class="mv-msg">Camera or microphone not available.<br><small>Allow them for this site in the browser, then try again.</small></div>`;
          wrap.querySelector('[data-rec]').hidden = true; wrap.querySelector('[data-flip]').hidden = true;
          return false;
        }
        v.srcObject = stream; v.muted = true; v.controls = false; v.classList.toggle('mirror', facing === 'user');
        v.play().catch(() => {});
        return true;
      }
      // Phones and tablets have a back camera too.
      navigator.mediaDevices.enumerateDevices?.().then((list) => {
        if (list.filter((d) => d.kind === 'videoinput').length > 1) wrap.querySelector('[data-flip]').hidden = false;
      }).catch(() => {});

      function start() {
        const type = pickType();
        mr = new MediaRecorder(stream, Object.assign({ videoBitsPerSecond: 800000, audioBitsPerSecond: 64000 }, type ? { mimeType: type } : {}));
        chunks = []; started = Date.now();
        mr.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
        mr.onstop = review;
        mr.start(1000);
        t.classList.add('live');
        bar.innerHTML = `<button type="button" class="rec" data-stop>■ Stop</button>`;
        bar.querySelector('[data-stop]').focus();
        tick = setInterval(() => {
          const s = (Date.now() - started) / 1000;
          t.textContent = `${mmss(s)} / 3:00`;
          if (s >= MAX) { try { mr.stop(); } catch (_) {} }
        }, 250);
      }
      function review() {
        clearInterval(tick);
        const seconds = Math.min(MAX, Math.round((Date.now() - started) / 1000));
        stopStream();
        t.classList.remove('live');
        if (seconds < 1 || !chunks.length) { t.textContent = 'Too short. Try again.'; ready(); return; }
        const base = String(mr.mimeType || pickType() || 'video/webm').split(';')[0];
        const blob = new Blob(chunks, { type: base });
        result = { blob, seconds };
        t.textContent = `${mmss(seconds)} video`;
        v.srcObject = null; v.classList.remove('mirror'); v.muted = false; v.controls = true;
        v.src = URL.createObjectURL(blob); v.play().catch(() => {});
        bar.innerHTML = `<button type="button" data-retake>↺ Retake</button><button type="button" class="go" data-use>✓ Use this video</button>`;
        bar.querySelector('[data-use]').focus();
      }
      async function ready() {
        bar.innerHTML = `<button type="button" data-cancel>Cancel</button><button type="button" data-flip ${wrap.dataset.multi ? '' : 'hidden'}>🔄 Flip</button><button type="button" class="rec" data-rec>● Record</button>`;
        if (await camera()) bar.querySelector('[data-rec]').focus();
      }
      bar.addEventListener('click', async (e) => {
        const b = e.target.closest('button'); if (!b) return;
        if (b.hasAttribute('data-cancel')) finish(null);
        else if (b.hasAttribute('data-rec')) { if (stream) start(); }
        else if (b.hasAttribute('data-stop')) { try { mr.stop(); } catch (_) {} }
        else if (b.hasAttribute('data-flip')) { wrap.dataset.multi = '1'; facing = facing === 'user' ? 'environment' : 'user'; await camera(); }
        else if (b.hasAttribute('data-retake')) { if (v.src) URL.revokeObjectURL(v.src); v.removeAttribute('src'); result = null; t.textContent = 'Up to 3:00'; await ready(); }
        else if (b.hasAttribute('data-use')) finish(result);
      });
      camera().then((ok) => { if (ok) wrap.querySelector('[data-rec]').focus(); });
    });
  }

  function play(url, title) {
    const wrap = shell();
    wrap.setAttribute('aria-label', title || 'Video message');
    wrap.innerHTML = `<div class="mv-stage"><video playsinline controls autoplay></video>${title ? `<div class="mv-top"><span class="mv-pill"></span></div>` : ''}</div>
      <div class="mv-bar"><button type="button" class="go" data-close>Done</button></div>`;
    if (title) wrap.querySelector('.mv-pill').textContent = title;
    const v = wrap.querySelector('video');
    v.src = url;
    v.play().catch(() => { v.muted = true; v.play().catch(() => {}); });   // a screen nobody has touched may need muted autoplay
    const close = () => { v.pause(); v.removeAttribute('src'); v.load(); document.removeEventListener('keydown', onKey, true); wrap.remove(); };
    const onKey = (e) => { if (e.key === 'Escape') { e.preventDefault(); close(); } };
    document.addEventListener('keydown', onKey, true);
    wrap.querySelector('[data-close]').addEventListener('click', close);
    wrap.querySelector('[data-close]').focus();
    return { close, video: v };
  }

  window.MavaeVideo = { record, play, ext, MAX };
})();
