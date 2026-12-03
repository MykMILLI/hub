/* Mavae's face: a glass globe full of living plasma with a glowing cube at its heart.
 * Original artwork, drawn live on a 2D canvas. It never sits still: the globe drifts,
 * the plasma reaches for new places on the glass, the cube spins up and settles,
 * pulses and scans roll through, and the colours move through the MILLITOP palette.
 *
 *   const orb = MavaeOrb.mount(element, { state: 'idle' });   // fills the element
 *   orb.setState('idle' | 'listening' | 'thinking' | 'speaking' | 'error');
 *   orb.setLevel(0..1);   // optional voice loudness while speaking
 *   orb.destroy();
 */
(function (root) {
  'use strict';
  var TAU = Math.PI * 2;
  // MILLITOP palette: teal, blue, violet, plus a rare warm spark.
  var PAL = { teal: [110, 237, 224], blue: [88, 168, 246], violet: [150, 96, 255], amber: [245, 194, 107], red: [255, 90, 106], white: [235, 250, 255] };
  var RAMP = [PAL.teal, PAL.blue, PAL.violet, PAL.blue];
  var STATES = {
    idle:      { spin: 0.35, plasma: 1.0, hue: 0.045, arms: 6, glow: 0.8 },
    listening: { spin: 0.2,  plasma: 0.8, hue: 0.03,  arms: 7, glow: 1.0, bias: 0.15 },
    thinking:  { spin: 1.6,  plasma: 1.5, hue: 0.16,  arms: 9, glow: 1.15, bias: 0.55 },
    speaking:  { spin: 0.7,  plasma: 1.3, hue: 0.08,  arms: 8, glow: 1.2, bias: 0.3 },
    error:     { spin: 0.15, plasma: 0.7, hue: 0.0,   arms: 5, glow: 0.8, bias: 0, red: true }
  };
  function rgba(c, a) { return 'rgba(' + (c[0] | 0) + ',' + (c[1] | 0) + ',' + (c[2] | 0) + ',' + Math.max(0, Math.min(1, a)).toFixed(3) + ')'; }
  function mix(a, b, t) { return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t]; }
  function ramp(p) { p = ((p % 1) + 1) % 1 * RAMP.length; var i = Math.floor(p); var t = p - i; t = t * t * (3 - 2 * t); return mix(RAMP[i % RAMP.length], RAMP[(i + 1) % RAMP.length], t); }
  function rnd(a, b) { return a + Math.random() * (b - a); }
  function ease(t) { return t * t * (3 - 2 * t); }

  var orbs = [];
  var raf = 0;
  var last = 0;
  var REDUCED = false;
  try { REDUCED = !!(root.matchMedia && root.matchMedia('(prefers-reduced-motion: reduce)').matches); } catch (e) { /* default */ }

  function Orb(el, opts) {
    opts = opts || {};
    this.el = el;
    this.canvas = document.createElement('canvas');
    this.canvas.setAttribute('aria-hidden', 'true');
    this.canvas.style.cssText = 'display:block;width:100%;height:100%';
    el.appendChild(this.canvas);
    this.ctx = this.canvas.getContext('2d');
    this.state = STATES[opts.state] ? opts.state : 'idle';
    this.k = Object.assign({}, STATES[this.state]);
    this.level = 0; this.levelS = 0;
    this.t = Math.random() * 100;
    this.hueP = Math.random();
    this.rot = [rnd(0, TAU), rnd(0, TAU), rnd(0, TAU)];
    this.vel = [rnd(0.3, 0.7), rnd(0.3, 0.7), rnd(0.1, 0.4)];
    this.velT = this.vel.slice();
    this.drift = { x: 0, y: 0, tx: 0, ty: 0, at: 0 };
    this.flash = 0; this.shock = -1; this.scan = -1; this.nextEvent = rnd(1.2, 3);
    this.arms = [];
    for (var i = 0; i < 10; i++) this.arms.push({ a: rnd(0, TAU), ta: rnd(0, TAU), at: 0, seed: rnd(0, 100), len: rnd(0.8, 1), w: rnd(0.7, 1.2) });
    this.motes = [];
    for (var j = 0; j < 16; j++) this.motes.push({ r: rnd(0.15, 0.85), a: rnd(0, TAU), v: rnd(-0.6, 0.6), z: rnd(0.4, 1) });
    this.size = 0; this.dpr = 1; this.visible = true;
    var self = this;
    this.ro = ('ResizeObserver' in root) ? new ResizeObserver(function () { self.resize(); }) : null;
    if (this.ro) this.ro.observe(el);
    this.io = ('IntersectionObserver' in root) ? new IntersectionObserver(function (es) { self.visible = es[es.length - 1].isIntersecting; }) : null;
    if (this.io) this.io.observe(el);
    this.resize();
  }
  Orb.prototype.resize = function () {
    var w = this.el.clientWidth || 64, h = this.el.clientHeight || w;
    var s = Math.max(24, Math.min(w, h));
    this.dpr = Math.min(2, root.devicePixelRatio || 1);
    this.size = s;
    this.canvas.width = Math.round(w * this.dpr); this.canvas.height = Math.round(h * this.dpr);
    this.w = w; this.h = h;
  };
  Orb.prototype.setState = function (s) { if (STATES[s]) { this.state = s; if (s === 'thinking' || s === 'speaking') this.pulse(); } };
  Orb.prototype.setLevel = function (v) { this.level = Math.max(0, Math.min(1, +v || 0)); };
  Orb.prototype.pulse = function () { this.flash = 1; this.shock = 0; };
  Orb.prototype.destroy = function () {
    if (this.ro) this.ro.disconnect(); if (this.io) this.io.disconnect();
    orbs = orbs.filter(function (o) { return o !== this; }, this);
    if (this.canvas.parentNode) this.canvas.parentNode.removeChild(this.canvas);
  };

  // A cheap smooth noise from stacked sines (no tables, no allocation).
  function noise(x, y) { return (Math.sin(x * 1.7 + y * 2.3) + Math.sin(x * 0.9 - y * 1.9 + 1.7) * 0.7 + Math.sin(x * 3.1 + y * 0.7 + 4.1) * 0.35) / 2.05; }

  Orb.prototype.events = function (dt) {
    var slow = REDUCED ? 0.3 : 1;
    this.nextEvent -= dt;
    if (this.nextEvent <= 0) {
      var busy = this.state === 'thinking' ? 0.4 : this.state === 'speaking' ? 0.6 : 1;
      this.nextEvent = rnd(1.8, 5.5) * busy;
      var r = Math.random();
      if (r < 0.26) { this.flash = 1; this.shock = 0; }                 // pulse out to the glass
      else if (r < 0.46) { this.scan = 0; }                              // a scan line sweeps down
      else if (r < 0.7) { this.velT = [rnd(-2.2, 2.2), rnd(-2.2, 2.2), rnd(-1.4, 1.4)]; }  // the cube spins up
      else if (r < 0.88) { this.velT = [rnd(-0.4, 0.4), rnd(-0.4, 0.4), rnd(-0.2, 0.2)]; } // and settles
      else { this.hueP += rnd(0.15, 0.4); this.flash = 0.6; }            // colour shift
    }
    var d = this.drift; d.at -= dt;
    if (d.at <= 0) { d.at = rnd(1.5, 4); d.tx = REDUCED ? 0 : rnd(-1, 1); d.ty = REDUCED ? 0 : rnd(-1, 1); }
    d.x += (d.tx - d.x) * Math.min(1, dt * 0.9 * slow); d.y += (d.ty - d.y) * Math.min(1, dt * 0.9 * slow);
    for (var i = 0; i < 3; i++) this.vel[i] += (this.velT[i] - this.vel[i]) * Math.min(1, dt * 0.8);
    for (var j = 0; j < this.arms.length; j++) {
      var a = this.arms[j]; a.at -= dt;
      if (a.at <= 0) { a.at = rnd(0.5, 2.6); a.ta = Math.random() < 0.3 ? this.arms[(j + 1) % this.arms.length].a + rnd(-0.5, 0.5) : rnd(0, TAU); }
      var diff = Math.atan2(Math.sin(a.ta - a.a), Math.cos(a.ta - a.a));
      a.a += diff * Math.min(1, dt * (1.2 + this.k.plasma));
    }
  };

  Orb.prototype.draw = function (dt) {
    var ctx = this.ctx, k = this.k, S = this.size, dpr = this.dpr;
    var target = STATES[this.state];
    for (var key in target) { if (typeof target[key] === 'number') k[key] += (target[key] - k[key]) * Math.min(1, dt * 3); else k[key] = target[key]; }
    var speed = REDUCED ? 0.3 : 1;
    this.t += dt * speed;
    this.hueP += dt * k.hue * speed;
    this.levelS += (this.level - this.levelS) * Math.min(1, dt * 12);
    this.events(dt * speed);
    this.flash = Math.max(0, this.flash - dt * 1.4);
    if (this.shock >= 0) { this.shock += dt * 0.9; if (this.shock > 1) this.shock = -1; }
    if (this.scan >= 0) { this.scan += dt * 0.8; if (this.scan > 1) this.scan = -1; }
    var talk = this.state === 'speaking' ? (this.levelS > 0.02 ? this.levelS : 0.35 + 0.35 * Math.abs(Math.sin(this.t * 7.3) * Math.sin(this.t * 2.9))) : 0;
    var energy = Math.min(1.6, k.glow * (0.85 + this.flash * 0.5 + talk * 0.5));

    var col = ramp(this.hueP + (k.bias || 0));
    var col2 = ramp(this.hueP + 0.33 + (k.bias || 0));
    if (k.red) { col = mix(col, PAL.red, 0.8); col2 = mix(col2, PAL.red, 0.6); }
    var cx = this.w / 2 + this.drift.x * S * 0.035, cy = this.h / 2 + this.drift.y * S * 0.035;
    var breathe = 1 + Math.sin(this.t * 1.3) * 0.012 + talk * 0.035 + this.flash * 0.02;
    var R = S * 0.4 * breathe;
    var small = S < 72;

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, this.w, this.h);
    ctx.globalCompositeOperation = 'source-over';

    // halo: the light the globe throws into the room
    var halo = ctx.createRadialGradient(cx, cy, R * 0.8, cx, cy, R * 1.3);
    halo.addColorStop(0, rgba(col, 0.28 * energy)); halo.addColorStop(1, rgba(col, 0));
    ctx.fillStyle = halo; ctx.fillRect(0, 0, this.w, this.h);

    ctx.save();
    ctx.beginPath(); ctx.arc(cx, cy, R, 0, TAU); ctx.clip();

    // the body of the globe, dark glass lit from inside
    var body = ctx.createRadialGradient(cx, cy, 0, cx, cy, R);
    body.addColorStop(0, rgba(mix(col, PAL.white, 0.25), 0.72 * energy));
    body.addColorStop(0.5, rgba(col2, 0.42 * energy));
    body.addColorStop(1, 'rgba(10,22,48,0.75)');
    ctx.fillStyle = '#050b18'; ctx.fillRect(cx - R, cy - R, R * 2, R * 2);
    ctx.fillStyle = body; ctx.fillRect(cx - R, cy - R, R * 2, R * 2);

    ctx.globalCompositeOperation = 'lighter';

    // slow plasma haze: big soft blobs orbiting inside
    for (var b = 0; b < 4; b++) {
      var ba = this.t * (0.22 + b * 0.09) + b * 1.7, br = R * (0.28 + 0.18 * Math.sin(this.t * 0.4 + b));
      var bx = cx + Math.cos(ba) * br, by = cy + Math.sin(ba * 1.1) * br;
      var hz = ctx.createRadialGradient(bx, by, 0, bx, by, R * 0.62);
      hz.addColorStop(0, rgba(b % 2 ? col : col2, 0.2 * energy)); hz.addColorStop(1, rgba(col, 0));
      ctx.fillStyle = hz; ctx.fillRect(cx - R, cy - R, R * 2, R * 2);
    }

    // beams of light that pour out through the cube
    var beams = small ? 4 : 8;
    for (var q = 0; q < beams; q++) {
      var qa = this.t * 0.25 + q * TAU / beams + Math.sin(this.t * 0.6 + q) * 0.15;
      var half = 0.07 + 0.03 * Math.sin(this.t * 1.1 + q * 2);
      var g = ctx.createRadialGradient(cx, cy, 0, cx, cy, R);
      g.addColorStop(0, rgba(PAL.white, 0.5 * energy)); g.addColorStop(0.5, rgba(col, 0.16 * energy)); g.addColorStop(1, rgba(col, 0));
      ctx.fillStyle = g;
      ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(cx + Math.cos(qa - half) * R * 1.05, cy + Math.sin(qa - half) * R * 1.05); ctx.lineTo(cx + Math.cos(qa + half) * R * 1.05, cy + Math.sin(qa + half) * R * 1.05); ctx.closePath(); ctx.fill();
    }

    // plasma arms: filaments from the cube to the glass, always reaching somewhere new
    var armCount = Math.min(this.arms.length, small ? 4 : Math.round(k.arms));
    for (var i = 0; i < armCount; i++) {
      var arm = this.arms[i];
      var ex = cx + Math.cos(arm.a) * R * 0.97 * arm.len, ey = cy + Math.sin(arm.a) * R * 0.97 * arm.len;
      var nx = -Math.sin(arm.a), ny = Math.cos(arm.a);
      var steps = small ? 8 : 16, pts = [];
      for (var s = 0; s <= steps; s++) {
        var f = s / steps;
        var amp = Math.sin(f * Math.PI) * R * 0.2 * k.plasma * (0.6 + talk * 0.8);
        var off = noise(f * 4 + arm.seed, this.t * (1.4 + k.plasma * 0.6) + arm.seed) * amp;
        pts.push([cx + (ex - cx) * f + nx * off, cy + (ey - cy) * f + ny * off]);
      }
      for (var pass = 0; pass < 3; pass++) {
        ctx.beginPath(); ctx.moveTo(pts[0][0], pts[0][1]);
        for (var p = 1; p < pts.length; p++) ctx.lineTo(pts[p][0], pts[p][1]);
        ctx.lineCap = 'round'; ctx.lineJoin = 'round';
        if (pass === 0) { ctx.lineWidth = Math.max(1.5, R * 0.1 * arm.w); ctx.strokeStyle = rgba(col2, 0.08 * energy); }
        else if (pass === 1) { ctx.lineWidth = Math.max(1, R * 0.035 * arm.w); ctx.strokeStyle = rgba(col, 0.38 * energy); }
        else { ctx.lineWidth = Math.max(0.6, R * 0.011 * arm.w); ctx.strokeStyle = rgba(PAL.white, 0.85 * Math.min(1, energy)); }
        ctx.stroke();
      }
      // a side branch halfway along
      if (!small) {
        var mid = pts[Math.floor(steps / 2)], bl = R * 0.28, ba2 = arm.a + Math.sin(this.t * 1.7 + arm.seed) * 1.1;
        ctx.beginPath(); ctx.moveTo(mid[0], mid[1]);
        ctx.quadraticCurveTo(mid[0] + Math.cos(ba2 + 0.6) * bl * 0.5, mid[1] + Math.sin(ba2 + 0.6) * bl * 0.5, mid[0] + Math.cos(ba2) * bl, mid[1] + Math.sin(ba2) * bl);
        ctx.lineWidth = Math.max(0.6, R * 0.008); ctx.strokeStyle = rgba(col, 0.55 * energy); ctx.stroke();
      }
      // where it touches the glass
      var tip = pts[pts.length - 1], tg = ctx.createRadialGradient(tip[0], tip[1], 0, tip[0], tip[1], R * 0.2);
      tg.addColorStop(0, rgba(PAL.white, 0.55 * energy)); tg.addColorStop(0.4, rgba(col, 0.3 * energy)); tg.addColorStop(1, rgba(col, 0));
      ctx.fillStyle = tg; ctx.fillRect(tip[0] - R * 0.2, tip[1] - R * 0.2, R * 0.4, R * 0.4);
    }

    // motes of data drifting through the plasma
    if (!small) {
      for (var m = 0; m < this.motes.length; m++) {
        var mo = this.motes[m]; mo.a += mo.v * 0.01 * speed * (1 + k.spin * 0.4);
        var mx = cx + Math.cos(mo.a) * mo.r * R, my = cy + Math.sin(mo.a * 1.3) * mo.r * R * 0.9;
        var mr = R * 0.012 * mo.z * (1 + Math.sin(this.t * 3 + m) * 0.4);
        ctx.fillStyle = rgba(PAL.white, 0.6 * mo.z); ctx.beginPath(); ctx.arc(mx, my, Math.max(0.5, mr), 0, TAU); ctx.fill();
      }
    }

    // the cube
    this.rot[0] += this.vel[0] * dt * speed * k.spin; this.rot[1] += this.vel[1] * dt * speed * k.spin; this.rot[2] += this.vel[2] * dt * speed * k.spin;
    this.cube(ctx, cx, cy, R * (0.27 + talk * 0.03 + this.flash * 0.02), col, energy, 1, 1);
    if (!small) this.cube(ctx, cx, cy, R * 0.13, mix(col, PAL.white, 0.5), energy, -1.6, 0.8);

    // pulse ring from the cube to the glass
    if (this.shock >= 0) {
      var sr = ease(this.shock) * R;
      ctx.lineWidth = Math.max(1, R * 0.02); ctx.strokeStyle = rgba(col, (1 - this.shock) * 0.6 * energy);
      ctx.beginPath(); ctx.arc(cx, cy, Math.max(1, sr), 0, TAU); ctx.stroke();
    }
    // scan line sweeping down through the globe
    if (this.scan >= 0) {
      var sy = cy - R + this.scan * R * 2, sg = ctx.createLinearGradient(0, sy - R * 0.12, 0, sy + R * 0.12);
      sg.addColorStop(0, rgba(col, 0)); sg.addColorStop(0.5, rgba(PAL.white, 0.5 * Math.sin(this.scan * Math.PI))); sg.addColorStop(1, rgba(col, 0));
      ctx.fillStyle = sg; ctx.fillRect(cx - R, sy - R * 0.12, R * 2, R * 0.24);
    }
    ctx.restore();

    // the glass: fresnel rim, highlight, edge
    ctx.globalCompositeOperation = 'lighter';
    var rim = ctx.createRadialGradient(cx, cy, R * 0.72, cx, cy, R);
    rim.addColorStop(0, rgba(col, 0)); rim.addColorStop(1, rgba(col, 0.38 * energy));
    ctx.fillStyle = rim; ctx.beginPath(); ctx.arc(cx, cy, R, 0, TAU); ctx.fill();
    ctx.globalCompositeOperation = 'source-over';
    ctx.lineWidth = Math.max(1, R * 0.016); ctx.strokeStyle = rgba(mix(col, PAL.white, 0.35), 0.75);
    ctx.beginPath(); ctx.arc(cx, cy, R, 0, TAU); ctx.stroke();
    var sp = ctx.createRadialGradient(cx - R * 0.42, cy - R * 0.5, 0, cx - R * 0.42, cy - R * 0.5, R * 0.45);
    sp.addColorStop(0, 'rgba(255,255,255,0.32)'); sp.addColorStop(1, 'rgba(255,255,255,0)');
    ctx.fillStyle = sp; ctx.beginPath(); ctx.ellipse(cx - R * 0.38, cy - R * 0.48, R * 0.3, R * 0.17, -0.7, 0, TAU); ctx.fill();
  };

  // A glass cube with light inside: translucent faces, bright edges, a white-hot core.
  var V = [[-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1], [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]];
  var E = [[0, 1], [1, 2], [2, 3], [3, 0], [4, 5], [5, 6], [6, 7], [7, 4], [0, 4], [1, 5], [2, 6], [3, 7]];
  var F = [[0, 1, 2, 3], [4, 5, 6, 7], [0, 1, 5, 4], [2, 3, 7, 6], [1, 2, 6, 5], [0, 3, 7, 4]];
  Orb.prototype.cube = function (ctx, cx, cy, r, col, energy, dir, alpha) {
    var ax = this.rot[0] * dir, ay = this.rot[1] * dir, az = this.rot[2] * dir;
    var sx = Math.sin(ax), cxr = Math.cos(ax), sy = Math.sin(ay), cyr = Math.cos(ay), sz = Math.sin(az), czr = Math.cos(az);
    var pts = V.map(function (v) {
      var x = v[0], y = v[1], z = v[2], t;
      t = y * cxr - z * sx; z = y * sx + z * cxr; y = t;
      t = x * cyr + z * sy; z = -x * sy + z * cyr; x = t;
      t = x * czr - y * sz; y = x * sz + y * czr; x = t;
      var persp = 1 / (1 - z * 0.18);
      return { x: cx + x * r * persp, y: cy + y * r * persp, z: z };
    });
    // core glow, lit from within
    var core = ctx.createRadialGradient(cx, cy, 0, cx, cy, r * 2.2);
    core.addColorStop(0, rgba(PAL.white, 0.85 * alpha * Math.min(1, energy))); core.addColorStop(0.35, rgba(col, 0.4 * alpha * energy)); core.addColorStop(1, rgba(col, 0));
    ctx.fillStyle = core; ctx.fillRect(cx - r * 2.2, cy - r * 2.2, r * 4.4, r * 4.4);
    // faces, back to front
    var faces = F.map(function (f) { return { f: f, z: (pts[f[0]].z + pts[f[1]].z + pts[f[2]].z + pts[f[3]].z) / 4 }; }).sort(function (a, b) { return a.z - b.z; });
    for (var i = 0; i < faces.length; i++) {
      var fc = faces[i], a = 0.07 + (fc.z + 1) * 0.07;
      ctx.beginPath(); ctx.moveTo(pts[fc.f[0]].x, pts[fc.f[0]].y);
      for (var j = 1; j < 4; j++) ctx.lineTo(pts[fc.f[j]].x, pts[fc.f[j]].y);
      ctx.closePath(); ctx.fillStyle = rgba(mix(col, PAL.white, 0.3), a * alpha * energy); ctx.fill();
    }
    ctx.lineJoin = 'round'; ctx.lineCap = 'round';
    for (var pass = 0; pass < 2; pass++) {
      ctx.beginPath();
      for (var e = 0; e < E.length; e++) { ctx.moveTo(pts[E[e][0]].x, pts[E[e][0]].y); ctx.lineTo(pts[E[e][1]].x, pts[E[e][1]].y); }
      if (pass === 0) { ctx.lineWidth = Math.max(2, r * 0.22); ctx.strokeStyle = rgba(col, 0.16 * alpha * energy); }
      else { ctx.lineWidth = Math.max(0.8, r * 0.06); ctx.strokeStyle = rgba(PAL.white, 0.92 * alpha); }
      ctx.stroke();
    }
  };

  function frame(now) {
    raf = 0;
    if (!orbs.length) return;
    var dt = Math.min(0.05, (now - (last || now)) / 1000); last = now;
    for (var i = 0; i < orbs.length; i++) { var o = orbs[i]; if (o.visible && !document.hidden) { if (o.size && o.canvas.isConnected) o.draw(dt); } }
    raf = root.requestAnimationFrame(frame);
  }
  function start() { if (!raf) { last = 0; raf = root.requestAnimationFrame(frame); } }

  var MavaeOrb = {
    mount: function (el, opts) {
      var o = new Orb(el, opts);
      orbs.push(o); start();
      return { setState: function (s) { o.setState(s); }, setLevel: function (v) { o.setLevel(v); }, pulse: function () { o.pulse(); }, destroy: function () { o.destroy(); }, resize: function () { o.resize(); } };
    }
  };
  root.MavaeOrb = MavaeOrb;
})(typeof window !== 'undefined' ? window : globalThis);
