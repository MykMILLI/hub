/* Live camera player for Home Hub / Mavae screens.
 *
 * Plays /api/cameras/<id>/live.mp4 (the camera's own H.264 video, shared by all
 * viewers) with Media Source Extensions: full quality, smooth motion, low delay.
 * It never stays black: if no video arrives or the picture freezes, it reconnects
 * by itself (with a "Reconnecting…" note), and it catches up to "now" if it falls
 * behind. Browsers without MSE get the old JPEG stream, refreshed on errors.
 *
 *   const p = CamPlayer.create(el, { id: 'front-yard', stream: 'sub' });
 *   p.setStream('main'); p.setMuted(false); p.reconnect(); p.destroy();
 *   p.hasAudio  // true once we know the camera sends sound
 */
(function () {
  'use strict';
  if (window.CamPlayer) return;

  var STALL_MS = 10000;      // no new video for this long: reconnect
  var LIVE_LAG = 1.6;        // seconds behind live before jumping ahead
  var KEEP_SECONDS = 20;     // buffer kept behind the play position

  function css() {
    if (document.getElementById('camPlayerCss')) return;
    var s = document.createElement('style');
    s.id = 'camPlayerCss';
    s.textContent = '.cp-wrap{position:absolute;inset:0;background:#000;overflow:hidden}' +
      '.cp-wrap video,.cp-wrap img{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;display:block;transform-origin:0 0}' +
      '.cp-note{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);color:#e5e7eb;font:700 .85em system-ui,sans-serif;' +
      'background:rgba(0,0,0,.55);padding:.35em .8em;border-radius:999px;pointer-events:none;white-space:nowrap}' +
      '.cp-note[hidden]{display:none}';
    document.head.appendChild(s);
  }

  function findBox(bytes, name) {
    var a = name.charCodeAt(0), b = name.charCodeAt(1), c = name.charCodeAt(2), d = name.charCodeAt(3);
    for (var i = 4; i < bytes.length - 4; i++) {
      if (bytes[i] === a && bytes[i + 1] === b && bytes[i + 2] === c && bytes[i + 3] === d) return i;
    }
    return -1;
  }
  function hex(n) { return (n < 16 ? '0' : '') + n.toString(16); }
  // Where the init segment (ftyp+moov) ends, or -1 if we don't have all of it yet.
  function initEnd(bytes) {
    var off = 0;
    while (off + 8 <= bytes.length) {
      var size = ((bytes[off] << 24) >>> 0) + (bytes[off + 1] << 16) + (bytes[off + 2] << 8) + bytes[off + 3];
      var kind = String.fromCharCode(bytes[off + 4], bytes[off + 5], bytes[off + 6], bytes[off + 7]);
      if (size < 8) return -1;
      if (off + size > bytes.length) return -1;
      off += size;
      if (kind === 'moov') return off;
    }
    return -1;
  }
  function mimeFor(init) {
    var codecs = [];
    var avc = findBox(init, 'avcC');
    var hev = findBox(init, 'hvcC');
    if (avc > 0) codecs.push('avc1.' + hex(init[avc + 5]) + hex(init[avc + 6]) + hex(init[avc + 7]));
    else if (hev > 0) codecs.push('hvc1.1.6.L150.90');
    else codecs.push('avc1.640028');
    var audio = findBox(init, 'mp4a') > 0;
    if (audio) codecs.push('mp4a.40.2');
    return { mime: 'video/mp4; codecs="' + codecs.join(', ') + '"', audio: audio };
  }
  function concat(a, b) {
    var out = new Uint8Array(a.length + b.length);
    out.set(a, 0); out.set(b, a.length);
    return out;
  }

  function Player(el, opts) {
    css();
    this.el = el;
    this.id = opts.id;
    this.stream = opts.stream === 'main' ? 'main' : 'sub';
    this.muted = opts.muted !== false;
    this.fallbackFps = opts.fps || 6;
    this.onstate = opts.onstate || null;
    this.hasAudio = false;
    this.dead = false;
    this.backoff = 1000;
    this.wrap = document.createElement('div');
    this.wrap.className = 'cp-wrap';
    this.note = document.createElement('div');
    this.note.className = 'cp-note';
    this.note.textContent = 'Connecting…';
    this.wrap.appendChild(this.note);
    el.appendChild(this.wrap);
    this.useMse = !!(window.MediaSource || window.ManagedMediaSource) && opts.mjpeg !== true;
    var self = this;
    this.onVisible = function () { if (!document.hidden && !self.dead) self.check(true); };
    document.addEventListener('visibilitychange', this.onVisible);
    window.addEventListener('online', this.onVisible);
    this.start();
    this.timer = setInterval(function () { self.check(false); }, 1000);
  }

  Player.prototype.say = function (text) {
    this.note.hidden = !text;
    if (text) this.note.textContent = text;
    if (this.onstate) this.onstate(text ? 'waiting' : 'playing', this);
  };

  Player.prototype.start = function () {
    if (this.dead) return;
    this.stop();
    this.lastData = Date.now();
    this.lastTime = -1;
    this.lastMove = Date.now();
    if (this.useMse) this.startMse(); else this.startJpeg();
  };

  Player.prototype.stop = function () {
    if (this.abort) { try { this.abort.abort(); } catch (_) {} this.abort = null; }
    if (this.video) {
      try { this.video.pause(); } catch (_) {}
      this.video.removeAttribute('src');
      try { this.video.load(); } catch (_) {}
      this.video.remove(); this.video = null;
    }
    if (this.objectUrl) { URL.revokeObjectURL(this.objectUrl); this.objectUrl = null; }
    if (this.img) { this.img.removeAttribute('src'); this.img.remove(); this.img = null; }
    this.ms = null; this.sb = null; this.pending = [];
  };

  Player.prototype.reconnect = function (why) {
    if (this.dead) return;
    this.say(why || 'Reconnecting…');
    var self = this;
    this.stop();
    clearTimeout(this.retryT);
    this.retryT = setTimeout(function () { self.start(); }, this.backoff);
    this.backoff = Math.min(this.backoff * 2, 15000);
  };

  // ---------------------------------------------------------------- MSE (smooth, full quality)
  Player.prototype.startMse = function () {
    var self = this;
    var MS = window.ManagedMediaSource || window.MediaSource;
    var video = document.createElement('video');
    video.muted = this.muted; video.autoplay = true; video.playsInline = true;
    video.setAttribute('playsinline', ''); video.setAttribute('muted', '');
    video.disableRemotePlayback = true;
    this.wrap.insertBefore(video, this.note);
    this.video = video;
    this.pending = [];
    var head = new Uint8Array(0);
    var abort = new AbortController();
    this.abort = abort;
    var url = '/api/cameras/' + encodeURIComponent(this.id) + '/live.mp4?stream=' + this.stream + '&t=' + Date.now();
    fetch(url, { credentials: 'same-origin', cache: 'no-store', signal: abort.signal }).then(function (r) {
      if (!r.ok || !r.body) throw new Error('HTTP ' + r.status);
      var reader = r.body.getReader();
      function pump() {
        return reader.read().then(function (res) {
          if (self.abort !== abort) return;
          if (res.done) { self.reconnect(); return; }
          self.lastData = Date.now();
          var chunk = res.value;
          if (!self.sb) {
            head = concat(head, chunk);
            var end = initEnd(head);
            if (end < 0) { if (head.length > 4e6) throw new Error('no init'); return pump(); }
            var info = mimeFor(head.subarray(0, end));
            if (!(MS.isTypeSupported && MS.isTypeSupported(info.mime))) {
              // e.g. an H.265 camera on a browser that can't play it
              self.useMse = false; self.start(); return;
            }
            self.hasAudio = info.audio;
            return self.openSource(MS, info.mime).then(function () { self.feed(head); head = null; return pump(); });
          }
          self.feed(chunk);
          return pump();
        });
      }
      return pump();
    }).catch(function (err) {
      if (self.abort !== abort || (err && err.name === 'AbortError')) return;
      self.reconnect();
    });
  };

  Player.prototype.openSource = function (MS, mime) {
    var self = this;
    return new Promise(function (resolve, reject) {
      var ms = new MS();
      self.ms = ms;
      self.objectUrl = URL.createObjectURL(ms);
      if (window.ManagedMediaSource && ms instanceof window.ManagedMediaSource) self.video.disableRemotePlayback = true;
      ms.addEventListener('sourceopen', function () {
        try {
          var sb = ms.addSourceBuffer(mime);
          try { sb.mode = 'sequence'; } catch (_) {}   // skipped fragments leave no gap
          sb.addEventListener('updateend', function () { self.drain(); });
          sb.addEventListener('error', function () { self.reconnect(); });
          self.sb = sb;
          resolve();
        } catch (err) { reject(err); }
      }, { once: true });
      self.video.src = self.objectUrl;
    });
  };

  Player.prototype.feed = function (bytes) {
    this.pending.push(bytes);
    if (this.pending.length > 120) this.pending.splice(0, this.pending.length - 60);
    this.drain();
  };

  Player.prototype.drain = function () {
    var sb = this.sb;
    if (!sb || sb.updating || !this.pending.length || !this.ms || this.ms.readyState !== 'open') return;
    var v = this.video;
    try {
      if (v && sb.buffered.length && v.currentTime - sb.buffered.start(0) > KEEP_SECONDS + 10) {
        sb.remove(sb.buffered.start(0), v.currentTime - KEEP_SECONDS);
        return;
      }
      var next = this.pending.shift();
      sb.appendBuffer(next);
    } catch (err) {
      if (err && err.name === 'QuotaExceededError' && v && sb.buffered.length) {
        try { sb.remove(sb.buffered.start(0), Math.max(sb.buffered.start(0) + 1, v.currentTime - 2)); } catch (_) { this.reconnect(); }
      } else {
        this.reconnect();
      }
    }
  };

  // ---------------------------------------------------------------- JPEG fallback
  Player.prototype.startJpeg = function () {
    var self = this;
    var img = document.createElement('img');
    img.alt = '';
    img.onload = function () { self.lastData = Date.now(); self.say(''); };
    img.onerror = function () { self.reconnect(); };
    img.src = '/api/cameras/' + encodeURIComponent(this.id) + '/stream?stream=' + this.stream + '&fps=' + this.fallbackFps + '&t=' + Date.now();
    this.wrap.insertBefore(img, this.note);
    this.img = img;
    this.jpegStarted = Date.now();
  };

  // ---------------------------------------------------------------- watchdog
  Player.prototype.check = function (wake) {
    if (this.dead) return;
    var now = Date.now();
    if (!this.el.isConnected) { this.destroy(); return; }
    if (document.hidden) return;
    if (this.img) {
      // A JPEG stream can't tell us when it freezes, so refresh it now and then.
      if (wake || now - this.jpegStarted > 10 * 60 * 1000) this.start();
      return;
    }
    var v = this.video;
    if (!v) return;
    if (v.paused && v.readyState >= 2) { var p = v.play(); if (p && p.catch) p.catch(function () {}); }
    var buf = this.sb && this.sb.buffered.length ? this.sb.buffered : null;
    if (buf) {
      var end = buf.end(buf.length - 1);
      if (end - v.currentTime > LIVE_LAG) { try { v.currentTime = Math.max(buf.start(buf.length - 1), end - 0.3); } catch (_) {} }
    }
    if (v.currentTime !== this.lastTime) {
      this.lastTime = v.currentTime; this.lastMove = now;
      if (v.currentTime > 0) { this.say(''); this.backoff = 1000; }
    }
    if (wake || now - this.lastData > STALL_MS || now - this.lastMove > STALL_MS + 4000) this.reconnect();
  };

  // ---------------------------------------------------------------- controls
  Player.prototype.setStream = function (stream) {
    stream = stream === 'main' ? 'main' : 'sub';
    if (stream === this.stream) return;
    this.stream = stream; this.backoff = 1000; this.say('Switching…'); this.start();
  };
  Player.prototype.setMuted = function (muted) {
    this.muted = !!muted;
    if (this.video) { this.video.muted = this.muted; if (!this.muted) { var p = this.video.play(); if (p && p.catch) p.catch(function () {}); } }
  };
  Player.prototype.surface = function () { return this.video || this.img || null; };
  Player.prototype.destroy = function () {
    if (this.dead) return;
    this.dead = true;
    clearInterval(this.timer); clearTimeout(this.retryT);
    document.removeEventListener('visibilitychange', this.onVisible);
    window.removeEventListener('online', this.onVisible);
    this.stop();
    if (this.wrap.parentNode) this.wrap.parentNode.removeChild(this.wrap);
  };

  window.CamPlayer = {
    create: function (el, opts) { return new Player(el, opts || {}); },
    _mimeFor: mimeFor, _initEnd: initEnd,
  };
})();
